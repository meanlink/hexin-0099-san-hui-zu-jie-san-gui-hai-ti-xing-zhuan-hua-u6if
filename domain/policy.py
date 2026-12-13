"""Choose a bookable reminder slot under consent, station and credit constraints."""
from datetime import timedelta
import math

from domain import loans, models, returns, touches
from runtime.errors import BusinessError

GRID = timedelta(minutes=30)
EXPECTED_ARRIVAL = timedelta(minutes=25)
CONTACT_SPACING = timedelta(hours=3)
STATION_QUOTA = 12
DELIVERY_VALUE = 12.0


def slot_axis(now, checkout, due):
    start = max(now + timedelta(minutes=5), checkout + timedelta(minutes=30), due - timedelta(hours=8))
    end = min(due + timedelta(hours=24), now + timedelta(hours=24))
    offset = math.ceil(start.timestamp() / GRID.total_seconds())
    point = start + timedelta(seconds=offset * GRID.total_seconds() - start.timestamp())
    while point <= end:
        yield point
        point += GRID


def day_slot(at):
    return at.astimezone(loans.LOCAL).date().isoformat()


def quota(conn, stop, at):
    row = conn.execute("SELECT booked FROM station_quotas WHERE station=? AND local_date=?", (stop, day_slot(at))).fetchone()
    return row["booked"] if row else 0


def candidate_stop(conn, data, loan):
    station = loans.station(conn, data.get("station", loan["pickup_station"]))
    if not station["active"]:
        return None
    return station


def spacing(conn, loan, at):
    begin, end = (loans.stamp(at + difference) for difference in (-CONTACT_SPACING, CONTACT_SPACING))
    return not conn.execute(
        """SELECT 1 FROM reminder_deliveries d
           JOIN contact_grants g ON g.borrower=d.borrower AND g.revision=d.grant_revision
           WHERE d.loan=? AND d.planned>? AND d.planned<?""", (loan, begin, end),
    ).fetchone()


def blocked(current, point):
    return loans.between(loans.local_minute(point), current["quiet_from"], current["quiet_to"])


def candidate(conn, station, loan, grant, model, at):
    arrival = at + EXPECTED_ARRIVAL
    if not loans.service_available(conn, station, arrival):
        return None, "station_closed"
    if not loans.usable(grant, at) or blocked(grant, at):
        return None, "quiet_or_expired"
    if quota(conn, station["code"], at) >= STATION_QUOTA:
        return None, "station_quota"
    if not spacing(conn, loan["code"], at):
        return None, "contact_spacing"
    credit = returns.available_offer(conn, loan["code"], station["code"], arrival)
    channel = grant["channel"]
    hour = loans.local_minute(at) // 60
    choices = []
    for template in ("return", "credit") if credit else ("return",):
        score = models.estimate(*model, channel, template, hour)
        liability = credit["cents"] / 100 if template == "credit" else 0
        effect = score["expected_attributed_return"]
        expected_value = round(effect * (DELIVERY_VALUE - liability) - touches.COST[channel], 6)
        choices.append((expected_value, score, credit if template == "credit" else None))
    value, score, chosen_offer = max(choices, key=lambda item: (item[0], item[1]["template"] == "return"))
    return {"station": station["code"], "station_revision": station["revision"], "planned": loans.stamp(at),
            "channel": channel, "template": score["template"], "credit": chosen_offer["ticket"] if chosen_offer else None,
            "grant_revision": grant["revision"], "model": score, "expected_value": value}, None


def recommend(conn, data, role):
    loan = loans.get(conn, data.get("loan"))
    now = loans.clock(data)
    base = {"loan": loan["code"], "as_of": loans.stamp(now), "choices": []}
    grant = loans.head(conn, loan["borrower"])
    if touches.latest_return(conn, loan["code"]):
        return {**base, "status": "loan_returned"}
    if not loans.usable(grant, now):
        return {**base, "status": "no_contact_grant"}
    station = candidate_stop(conn, data, loan)
    if station is None:
        return {**base, "status": "station_unavailable"}
    limit = loans.index(data.get("limit", 5), "limit", 1, 12)
    model = models.rollup(conn, now, ignore=loan["code"])
    choices, reasons = [], {}
    for point in slot_axis(now, loans.time(loan["checkout"]), loans.time(loan["due"])):
        option, reason = candidate(conn, station, loan, grant, model, point)
        if option:
            choices.append(option)
        elif reason:
            reasons[reason] = reasons.get(reason, 0) + 1
    choices.sort(key=lambda item: (-item["expected_value"], item["planned"], item["template"]))
    return {**base, "status": "available" if choices else "no_eligible_slot", "choices": choices[:limit],
            "excluded_slots": reasons, "dataset": model[1]}


def book(conn, data, role):
    code = loans.reference(data.get("reminder"), "reminder")
    planned = loans.time(data.get("planned"))
    now = loans.clock(data)
    loan = loans.get(conn, data.get("loan"))
    if touches.latest_return(conn, loan["code"]):
        raise BusinessError("Umbrella already returned", code="loan_returned")
    grant = loans.head(conn, loan["borrower"])
    grant_version = loans.index(data.get("grant_revision"), "grant_revision", 1, 1_000_000)
    if not loans.usable(grant, now) or grant["revision"] != grant_version:
        raise BusinessError("Contact consent changed since preview", code="grant_inactive")
    point = candidate_stop(conn, data, loan)
    station_version = loans.index(data.get("station_revision"), "station_revision", 1, 1_000_000)
    if not point or point["revision"] != station_version:
        raise BusinessError("Collection point changed since preview", code="station_inactive")
    if planned not in slot_axis(now, loans.time(loan["checkout"]), loans.time(loan["due"])):
        raise BusinessError("Selected reminder time is outside current schedule", code="wrong_slot")
    existing = conn.execute(
        "SELECT 1 FROM reminder_deliveries WHERE code=? OR (loan=? AND planned=?)",
        (code, loan["code"], loans.stamp(planned)),
    ).fetchone()
    if existing:
        raise BusinessError("Reminder reference or same time is already booked", code="duplicate_booking")
    snapshot = models.rollup(conn, now, ignore=loan["code"])
    chosen, rejection = candidate(conn, point, loan, grant, snapshot, planned)
    if chosen is None:
        raise BusinessError("Selected reminder can no longer be delivered", code=rejection)
    if chosen["model"]["dataset"] != data.get("dataset") or chosen["template"] != data.get("template"):
        raise BusinessError("Attribution or offer changed since score preview", code="model_changed")
    model = chosen["model"]
    conn.execute(
        "INSERT INTO reminder_deliveries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (code, loan["code"], loan["borrower"], grant["revision"], point["code"], point["revision"],
         grant["channel"], chosen["template"], loans.stamp(planned), model["ctr"]["mean"], model["cvr"]["mean"],
         model["dataset"]),
    )
    conn.execute(
        """INSERT INTO station_quotas VALUES (?,?,1) ON CONFLICT(station,local_date)
           DO UPDATE SET booked=booked+1""", (point["code"], day_slot(planned)),
    )
    return {"reminder": code, **chosen}
