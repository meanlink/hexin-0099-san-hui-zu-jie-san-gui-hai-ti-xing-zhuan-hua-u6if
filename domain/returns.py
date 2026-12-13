"""Authoritative umbrella returns, correcting receipts, and last-touch credit."""
from datetime import timedelta

from domain import loans, touches
from runtime.errors import BusinessError

RETURN_WINDOW = timedelta(hours=12)


def receipt(conn, data, role):
    loan = loans.get(conn, data.get("loan"))
    station = loans.station(conn, data.get("station"))
    key = loans.reference(data.get("receipt"), "receipt")
    previous = touches.latest_return(conn, loan["code"])
    expected = loans.index(data.get("revision", 0), "revision", 0, 1_000_000)
    if expected != (previous["revision"] if previous else 0):
        raise BusinessError("Return was already updated; use the latest version", code="return_version")
    if previous is not None and role != "admin":
        raise BusinessError("Receipt correction requires supervisor", 403, code="correction_forbidden")
    returned = loans.time(data.get("returned"))
    ground = loans.time(loan["checkout"])
    if not ground < returned <= ground + timedelta(days=21):
        raise BusinessError("Return time is outside the checked-out period", code="invalid_return_time")
    if not loans.service_available(conn, station, returned):
        raise BusinessError("Collection station cannot confirm this return time", code="station_closed")
    later_checkout = conn.execute(
        """SELECT MIN(checkout) AS checkout FROM umbrella_loans
           WHERE umbrella=? AND checkout>?""", (loan["umbrella"], loan["checkout"]),
    ).fetchone()["checkout"]
    if later_checkout and loans.stamp(returned) > later_checkout:
        raise BusinessError("Corrected return overlaps a later checkout", code="return_overlap")
    if previous and (previous["returned"], previous["station"]) == (loans.stamp(returned), station["code"]):
        raise BusinessError("Corrected receipt must change its time or station", code="return_unchanged")
    if conn.execute("SELECT 1 FROM return_receipts WHERE receipt=?", (key,)).fetchone():
        raise BusinessError("Receipt exists for another return revision", code="receipt_reused")
    reason = loans.text(data.get("reason"), "reason")
    conn.execute(
        "INSERT INTO return_receipts VALUES (?,?,?,?,?,?)",
        (loan["code"], expected + 1, key, station["code"], loans.stamp(returned), reason),
    )
    return touches.latest_return(conn, loan["code"])


def offer(conn, data, role):
    loan = loans.get(conn, data.get("loan"))
    point = loans.station(conn, data.get("station"))
    ticket = loans.reference(data.get("ticket"), "ticket")
    begin = loans.time(data.get("starts"))
    end = loans.time(data.get("ends"))
    value = loans.index(data.get("cents"), "cents", 1, 1000)
    if (not point["active"] or end <= begin or begin < loans.time(loan["checkout"]) or
            end > loans.time(loan["due"]) + timedelta(days=2) or touches.latest_return(conn, loan["code"])):
        raise BusinessError("Credit offer falls outside this active loan", code="inactive_offer")
    if conn.execute("SELECT 1 FROM credit_offers WHERE loan=? OR ticket=?", (loan["code"], ticket)).fetchone():
        raise BusinessError("Loan already reserved this credit or ticket", code="offer_conflict")
    conn.execute("INSERT INTO credit_offers VALUES (?,?,?,?,?,?)", (
        loan["code"], ticket, point["code"], loans.stamp(begin), loans.stamp(end), value,
    ))
    return {"offer": ticket, "loan": loan["code"], "cents": value, "station": point["code"]}


def available_offer(conn, loan, station, at):
    stamp = loans.stamp(at)
    row = conn.execute(
        "SELECT * FROM credit_offers WHERE loan=? AND station=? AND valid_from<=? AND valid_until>?",
        (loan, station, stamp, stamp),
    ).fetchone()
    return dict(row) if row else None


def link(conn, booking, at, returned):
    snapshot = touches.touch_window(conn, booking, at)
    if snapshot is None:
        return None
    return_time = loans.time(returned["returned"]) if returned and returned["returned"] <= loans.stamp(at) else None
    effective = [(when, click) for when, click in snapshot["clicks"] if return_time is None or when < return_time]
    last_click = effective[-1][0] if effective else None
    qualifying = [
        (when, click) for when, click in effective
        if return_time is not None and return_time <= when + RETURN_WINDOW
    ]
    closer = return_time is not None and return_time <= snapshot["exposure_at"]
    return {
        "reminder": booking["code"], "channel": booking["channel"], "template": booking["template"],
        "slot": loans.local_minute(loans.time(booking["planned"])) // 60,
        "exposure_event": snapshot["exposure_event"],
        "eligible_for_ctr": not closer and (bool(snapshot["clicks"]) or snapshot["closed"] or return_time is not None),
        "clicked": bool(snapshot["clicks"]) and not closer,
        "eligible_for_cvr": last_click is not None and (return_time is not None or at >= last_click + RETURN_WINDOW),
        "qualifying": qualifying[-1] if qualifying else None, "conversion": False,
    }


def facts(conn, loan, at):
    returned = touches.latest_return(conn, loan["code"])
    records = conn.execute(
        "SELECT * FROM reminder_deliveries WHERE loan=? AND planned<=? ORDER BY planned,code",
        (loan["code"], loans.stamp(at)),
    ).fetchall()
    grouped = [fact for row in records if (fact := link(conn, dict(row), at, returned)) is not None]
    eligible = [candidate for candidate in grouped if candidate["qualifying"] is not None]
    winner = max(eligible, key=lambda item: (item["qualifying"][0], item["reminder"])) if eligible else None
    if winner:
        winner["conversion"] = True
    return grouped, returned


def trace(conn, data, role):
    loan = loans.get(conn, data.get("loan"))
    at = loans.clock(data)
    rows, returned = facts(conn, loan, at)
    links = []
    for row in rows:
        clicked = row["qualifying"]
        if clicked:
            item = {"when": loans.stamp(clicked[0]), "click": clicked[1]}
        else:
            item = None
        links.append({**row, "qualifying": item})
    return {"loan": loan["code"], "return": returned if returned and returned["returned"] <= loans.stamp(at) else None,
            "contacts": links, "credited_reminder": next((row["reminder"] for row in rows if row["conversion"]), None)}


def history(conn, data, role):
    loan = loans.get(conn, data.get("loan"))
    rows = conn.execute("SELECT * FROM return_receipts WHERE loan=? ORDER BY revision", (loan["code"],))
    return {"loan": loan["code"], "receipts": [dict(row) for row in rows]}
