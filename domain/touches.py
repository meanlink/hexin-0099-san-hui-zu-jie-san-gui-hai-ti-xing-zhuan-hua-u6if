"""Delivery and click events can arrive in either order, with immutable receipt keys."""
from datetime import timedelta

from domain import loans
from runtime.errors import BusinessError

CLICK_WINDOW = timedelta(hours=3)
DELIVERY_GRACE = timedelta(minutes=10)
COST = {"sms": 0.12, "email": 0.03}


def delivery(conn, key):
    row = conn.execute(
        "SELECT * FROM reminder_deliveries WHERE code=?", (loans.reference(key, "reminder"),),
    ).fetchone()
    if not row:
        raise BusinessError("Reminder booking does not exist", 404, code="unknown_reminder")
    return dict(row)


def latest_return(conn, loan):
    row = conn.execute(
        "SELECT * FROM return_receipts WHERE loan=? ORDER BY revision DESC LIMIT 1", (loan,),
    ).fetchone()
    return dict(row) if row else None


def append(conn, table, key, booking, moment):
    old = conn.execute(f"SELECT reminder,happened FROM {table} WHERE code=?", (key,)).fetchone()
    if old:
        if (old["reminder"], old["happened"]) != (booking, moment):
            raise BusinessError("Touch receipt already identifies a different event", code="touch_conflict")
        return False
    conn.execute(f"INSERT INTO {table} VALUES (?,?,?)", (key, booking, moment))
    return True


def authorised(conn, row, when):
    permit = loans.head(conn, row["borrower"])
    return (loans.usable(permit, when) and permit["revision"] == row["grant_revision"]
            and permit["channel"] == row["channel"])


def expose(conn, data, role):
    key = loans.reference(data.get("event"), "event")
    reminder = delivery(conn, data.get("reminder"))
    moment = loans.time(data.get("happened"))
    date = loans.stamp(moment)
    existing = conn.execute(
        "SELECT code,happened FROM exposure_events WHERE reminder=?", (reminder["code"],),
    ).fetchone()
    if existing:
        if existing["code"] == key and existing["happened"] == date:
            return {"exposure": key, "reminder": reminder["code"], "inserted": False}
        raise BusinessError("This reminder already has a delivery receipt", code="duplicate_exposure")
    planned = loans.time(reminder["planned"])
    if not planned <= moment <= planned + DELIVERY_GRACE:
        raise BusinessError("Delivery receipt is outside its reserved window", code="wrong_delivery_time")
    if not authorised(conn, reminder, moment):
        raise BusinessError("Contact grant changed after booking", code="grant_inactive")
    grant = loans.head(conn, reminder["borrower"])
    if loans.between(loans.local_minute(moment), grant["quiet_from"], grant["quiet_to"]):
        raise BusinessError("Delayed delivery would enter quiet hours", code="quiet_delivery")
    point = loans.station(conn, reminder["station"])
    arrival = moment + timedelta(minutes=25)
    if (point["revision"] != reminder["station_revision"] or
            not loans.service_available(conn, point, arrival)):
        raise BusinessError("Return point changed after booking", code="station_inactive")
    if reminder["template"] == "credit" and not valid_credit(conn, reminder, arrival):
        raise BusinessError("Credit message would advertise an expired incentive", code="offer_inactive")
    returned = latest_return(conn, reminder["loan"])
    if returned and returned["returned"] <= date:
        raise BusinessError("Umbrella already returned before this reminder", code="loan_returned")
    recorded = append(conn, "exposure_events", key, reminder["code"], date)
    return {"exposure": key, "reminder": reminder["code"], "inserted": recorded}


def click(conn, data, role):
    key = loans.reference(data.get("event"), "event")
    reminder = delivery(conn, data.get("reminder"))
    moment = loans.time(data.get("happened"))
    if loans.reference(data.get("borrower"), "borrower") != reminder["borrower"]:
        raise BusinessError("Click identity does not match its reminder", 403, code="wrong_borrower")
    planned = loans.time(reminder["planned"])
    if not planned <= moment < planned + CLICK_WINDOW + DELIVERY_GRACE:
        raise BusinessError("Click outside possible delivery window", code="wrong_click_time")
    recorded = append(conn, "click_events", key, reminder["code"], loans.stamp(moment))
    exposed = conn.execute(
        "SELECT happened FROM exposure_events WHERE reminder=?", (reminder["code"],),
    ).fetchone()
    if not exposed:
        status = "awaiting_exposure"
    elif not loans.time(exposed["happened"]) <= moment < loans.time(exposed["happened"]) + CLICK_WINDOW:
        status = "outside_exposure_window"
    else:
        status = "eligible_touch"
    return {"click": key, "reminder": reminder["code"], "inserted": recorded, "status": status}


def touch_window(conn, row, reference_time):
    if not authorised(conn, row, reference_time):
        return None
    exposure = conn.execute(
        "SELECT * FROM exposure_events WHERE reminder=? AND happened<=?",
        (row["code"], loans.stamp(reference_time)),
    ).fetchone()
    if not exposure:
        return None
    at = loans.time(exposure["happened"])
    end = at + CLICK_WINDOW
    events = conn.execute(
        """SELECT * FROM click_events WHERE reminder=? AND happened>=? AND happened<? AND happened<=?
           ORDER BY happened,code""", (row["code"], exposure["happened"], loans.stamp(end), loans.stamp(reference_time)),
    )
    return {"exposure_at": at, "exposure_event": exposure["code"],
            "clicks": [(loans.time(event["happened"]), event["code"]) for event in events],
            "closed": end <= reference_time}


def inspect(conn, data, role):
    row = delivery(conn, data.get("reminder"))
    at = loans.clock(data)
    window = touch_window(conn, row, at)
    result = {"reminder": row["code"], "consent_current": authorised(conn, row, at), "exposure": None, "clicks": []}
    if window:
        result["exposure"] = window["exposure_event"]
        result["clicks"] = [{"happened": loans.stamp(happened), "event": key} for happened, key in window["clicks"]]
        result["mature_for_ctr"] = window["closed"]
    return result



def valid_credit(conn, reminder, arrival):
    instant = loans.stamp(arrival)
    return conn.execute(
        """SELECT 1 FROM credit_offers WHERE loan=? AND station=?
           AND valid_from<=? AND valid_until>?""",
        (reminder["loan"], reminder["station"], instant, instant),
    ).fetchone() is not None
