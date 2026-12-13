"""Bayesian CTR and post-click CVR from matured, consent-filtered outcomes."""
from datetime import timedelta
from hashlib import sha256
from random import Random

from domain import loans, returns
from runtime.dispatch import canonical
from runtime.errors import BusinessError

ORIGIN = (2.0, 8.0)
CONVERSION = (1.0, 7.0)
MIN_EXACT = 6
LOOKBACK = timedelta(days=28)


def digest(data):
    return sha256(canonical(data).encode()).hexdigest()


def rollup(conn, at, ignore=None):
    begin = loans.stamp(at - LOOKBACK)
    end = loans.stamp(at)
    participants = conn.execute(
        """SELECT DISTINCT l.* FROM umbrella_loans l JOIN reminder_deliveries d ON d.loan=l.code
           WHERE d.planned>=? AND d.planned<=? ORDER BY l.code""", (begin, end),
    ).fetchall()
    facts = []
    versions = []
    for record in participants:
        if record["code"] == ignore:
            continue
        edges, receipt = returns.facts(conn, dict(record), at)
        if edges:
            versions.append([record["code"], receipt["revision"] if receipt else 0])
        deliveries = conn.execute(
            "SELECT code FROM reminder_deliveries WHERE loan=? AND planned BETWEEN ? AND ?",
            (record["code"], begin, end),
        )
        included = {row["code"] for row in deliveries}
        facts.extend(row for row in edges if row["reminder"] in included)
    fingerprint = digest({"receipts": versions, "facts": [
        {**row, "qualifying": [loans.stamp(row["qualifying"][0]), row["qualifying"][1]] if row["qualifying"] else None}
        for row in facts
    ]})
    return facts, fingerprint


def counts(rows, denominator, success):
    eligible = [row for row in rows if row[denominator]]
    return sum(row[success] for row in eligible), len(eligible)


def beta(rows, other, denominator, success, prior, salt):
    wins, total = counts(rows, denominator, success)
    broader_success, broader_total = counts(other, denominator, success)
    prior_wins, prior_misses = prior
    if total < MIN_EXACT and broader_total:
        scale = min(8, broader_total) / broader_total
        prior_wins += broader_success * scale
        prior_misses += (broader_total - broader_success) * scale
        tier = "channel_prior"
    elif total < MIN_EXACT:
        tier = "global_prior"
    else:
        tier = "slot_evidence"
    alpha = prior_wins + wins
    beta_value = prior_misses + total - wins
    generator = Random(int(digest([salt, alpha, beta_value])[:16], 16))
    draws = sorted(generator.betavariate(alpha, beta_value) for _ in range(385))
    return {"mean": round(alpha / (alpha + beta_value), 6), "lower90": round(draws[19], 6),
            "upper90": round(draws[-20], 6), "successes": wins, "observations": total,
            "comparison_observations": broader_total, "tier": tier}


def estimate(facts, fingerprint, channel, template, hour):
    exact = [row for row in facts if row["channel"] == channel and row["template"] == template and row["slot"] == hour]
    elsewhere = [
        row for row in facts if row["channel"] == channel and (row["template"], row["slot"]) != (template, hour)
    ]
    salt = [fingerprint, channel, template, hour]
    ctr = beta(exact, elsewhere, "eligible_for_ctr", "clicked", ORIGIN, [*salt, "ctr"])
    cvr = beta(exact, elsewhere, "eligible_for_cvr", "conversion", CONVERSION, [*salt, "cvr"])
    return {"channel": channel, "template": template, "hour": hour, "ctr": ctr, "cvr": cvr,
            "expected_attributed_return": round(ctr["mean"] * cvr["mean"], 6), "dataset": fingerprint}


def query(conn, data, role):
    selected = loans.channel(data.get("channel"))
    hour = loans.index(data.get("hour"), "hour", 0, 23)
    template = data.get("template", "return")
    if template not in ("return", "credit"):
        raise BusinessError("Unknown reminder template", 400, code="bad_template")
    at = loans.clock(data)
    rows, fingerprint = rollup(conn, at)
    return estimate(rows, fingerprint, selected, template, hour)


def checkpoint(conn):
    """Checkpoint live cohorts with actual mature outcomes for the operations desk."""
    at = loans.now()
    horizon = loans.stamp(at - LOOKBACK)
    slots = conn.execute(
        """SELECT DISTINCT channel,template,planned FROM reminder_deliveries
           WHERE planned>=? AND planned<=? ORDER BY channel,template,planned LIMIT 1000""",
        (horizon, loans.stamp(at)),
    ).fetchall()
    if not slots:
        return 0
    selected = {(row["channel"], row["template"], loans.local_minute(loans.time(row["planned"])) // 60)
                for row in slots}
    rows, fingerprint = rollup(conn, at)
    for channel, template, hour in sorted(selected):
        report = estimate(rows, fingerprint, channel, template, hour)
        conn.execute(
            """INSERT INTO model_checkpoints VALUES (?,?,?,?,?) ON CONFLICT(channel,slot) DO UPDATE SET
               collected=excluded.collected,digest=excluded.digest,document=excluded.document
               WHERE digest<>excluded.digest""",
            (channel, f"{template}:{hour:02}", loans.stamp(at), fingerprint, canonical(report)),
        )
    return len(selected)


def compare_hours(conn, data, role):
    """Show mature observations beside model intervals and local checkpoint drift."""
    channel = loans.channel(data.get("channel"))
    hours = data.get("hours")
    if not isinstance(hours, list) or not 1 <= len(hours) <= 12:
        raise BusinessError("Supply one to twelve local hours", 400, code="bad_hour_set")
    selected = sorted({loans.index(value, "hour", 0, 23) for value in hours})
    template = data.get("template", "return")
    if template not in ("return", "credit"):
        raise BusinessError("Unknown reminder template", 400, code="bad_template")
    at = loans.clock(data)
    data, fingerprint = rollup(conn, at)
    ratings = []
    for hour in selected:
        fitted = estimate(data, fingerprint, channel, template, hour)
        row = conn.execute(
            "SELECT collected,digest FROM model_checkpoints WHERE channel=? AND slot=?",
            (channel, f"{template}:{hour:02}"),
        ).fetchone()
        comparable = [item for item in data if item["slot"] == hour and
                      (item["channel"], item["template"]) == (channel, template)]
        ratings.append({
            **fitted,
            "pending_ctr": sum(not item["eligible_for_ctr"] for item in comparable),
            "pending_cvr": sum(item["clicked"] and not item["eligible_for_cvr"] for item in comparable),
            "worker_checkpoint": row["collected"] if row else None,
            "worker_snapshot_matches": bool(row and row["digest"] == fingerprint),
        })
    return {"channel": channel, "snapshot": fingerprint, "as_of": loans.stamp(at), "hours": ratings}
