"""Borrower consent versions and staffed return stations for umbrella loans."""
from datetime import datetime, timedelta, timezone
import re

from runtime.errors import BusinessError

LOCAL = timezone(timedelta(hours=8))
CHANNELS = {"sms", "email"}
REF = re.compile(r"[A-Z][A-Z0-9-]{1,35}")


def reference(value, name):
    if not isinstance(value, str) or not REF.fullmatch(value):
        raise BusinessError(f"{name} must be a coded reference", 400, code="bad_reference")
    return value


def text(value, name):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 200:
        raise BusinessError(f"{name} must be 1–200 characters", 400, code="bad_text")
    return value.strip()


def index(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise BusinessError(f"{name} must be an integer in {low}–{high}", 400, code="bad_number")
    return value


def stamp(date):
    return date.astimezone(timezone.utc).isoformat(timespec="microseconds")


def time(value):
    try:
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("not an ISO datetime")
        observed = datetime.fromisoformat(value)
        if observed.tzinfo is None:
            raise ValueError("not aware")
        return observed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise BusinessError("Date and time must include a valid UTC offset", 400, code="invalid_time") from None


def now():
    return datetime.now(timezone.utc)


def clock(body):
    return time(body["as_of"]) if "as_of" in body else now()


def channel(value):
    if not isinstance(value, str) or value not in CHANNELS:
        raise BusinessError("Channel must be sms or email", 400, code="invalid_channel")
    return value


def local_minute(date):
    local = date.astimezone(LOCAL)
    return local.hour * 60 + local.minute


def between(point, start, end):
    return start <= point < end if start < end else point >= start or point < end


def station(conn, key):
    row = conn.execute("SELECT * FROM collection_stations WHERE code=?", (reference(key, "station"),)).fetchone()
    if not row:
        raise BusinessError("Unknown umbrella collection point", 404, code="unknown_station")
    return dict(row)


def open_station(point, date):
    return bool(point["active"]) and between(local_minute(date), point["opens"], point["closes"])


def register_station(conn, data, role):
    key = reference(data.get("station"), "station")
    title = text(data.get("title"), "title")
    opens = index(data.get("opens"), "opens", 0, 1439)
    closes = index(data.get("closes"), "closes", 0, 1439)
    if opens == closes:
        raise BusinessError("Collection point needs a defined shift", code="empty_shift")
    if conn.execute("SELECT 1 FROM collection_stations WHERE code=?", (key,)).fetchone():
        raise BusinessError("Collection point is already registered", code="station_registered")
    conn.execute("INSERT INTO collection_stations VALUES (?,?,?,?,1,1)", (key, title, opens, closes))
    return station(conn, key)


def change_station(conn, data, role):
    current = station(conn, data.get("station"))
    expected = index(data.get("revision"), "revision", 1, 1_000_000)
    if current["revision"] != expected:
        raise BusinessError("Station status changed during handover", code="station_version")
    active = data.get("active")
    if type(active) is not bool or int(active) == current["active"]:
        raise BusinessError("Supply a changed station service status", code="station_unchanged")
    conn.execute("UPDATE collection_stations SET active=?,revision=revision+1 WHERE code=?", (int(active), current["code"]))
    return station(conn, current["code"])


def get(conn, code):
    row = conn.execute("SELECT * FROM umbrella_loans WHERE code=?", (reference(code, "loan"),)).fetchone()
    if not row:
        raise BusinessError("Loan reference is absent", 404, code="unknown_loan")
    return dict(row)


def open_loan(conn, data, role):
    key = reference(data.get("loan"), "loan")
    umbrella = reference(data.get("umbrella"), "umbrella")
    borrower = reference(data.get("borrower"), "borrower")
    where = station(conn, data.get("station"))
    check = time(data.get("checkout"))
    due = time(data.get("due"))
    if not service_available(conn, where, check) or not timedelta(minutes=30) <= due - check <= timedelta(days=10):
        raise BusinessError("Checkout must be staffed and duration must be 30 minutes to 10 days", code="invalid_checkout")
    conflict = conn.execute(
        """SELECT 1 FROM umbrella_loans l
           WHERE l.umbrella=? AND l.checkout<? AND NOT EXISTS(
             SELECT 1 FROM return_receipts r WHERE r.loan=l.code AND r.returned<=?
               AND r.revision=(SELECT MAX(revision) FROM return_receipts WHERE loan=l.code)
           )""", (umbrella, stamp(due), stamp(check)),
    ).fetchone()
    if conflict or conn.execute("SELECT 1 FROM umbrella_loans WHERE code=?", (key,)).fetchone():
        raise BusinessError("Umbrella is already checked out", code="overlapping_loan")
    conn.execute("INSERT INTO umbrella_loans VALUES (?,?,?,?,?,?)", (key, borrower, umbrella, where["code"], stamp(check), stamp(due)))
    return get(conn, key)


def head(conn, borrower):
    row = conn.execute(
        "SELECT * FROM contact_grants WHERE borrower=? ORDER BY revision DESC LIMIT 1", (borrower,),
    ).fetchone()
    return dict(row) if row else None


def usable(grant, at):
    return bool(grant and grant["channel"] and grant["effective"] <= stamp(at) < grant["expires"])


def consent(conn, data, role):
    who = reference(data.get("borrower"), "borrower")
    current = head(conn, who)
    expected = index(data.get("revision"), "revision", 0, 1_000_000)
    if expected != (current["revision"] if current else 0):
        raise BusinessError("Consent changed since request was prepared", code="grant_version")
    at = clock(data)
    effective = stamp(at)
    if current and effective < current["effective"]:
        raise BusinessError("Grant history must advance in time", code="grant_rewind")
    proof = reference(data.get("signature"), "signature")
    if conn.execute("SELECT 1 FROM contact_grants WHERE signed_by=?", (proof,)).fetchone():
        raise BusinessError("This consent signature was already used", code="signature_reused")
    if data.get("action") == "withdraw":
        if not current or not current["channel"]:
            raise BusinessError("No currently recorded grant to withdraw", code="nothing_to_withdraw")
        fields = (None, None, None, None)
    elif data.get("action") == "grant":
        expiry = time(data.get("expires"))
        qstart = index(data.get("quiet_from"), "quiet_from", 0, 1439)
        qend = index(data.get("quiet_to"), "quiet_to", 0, 1439)
        if qstart == qend or not timedelta(minutes=30) <= expiry - at <= timedelta(days=366):
            raise BusinessError("Grant needs a quiet interval and limited lifetime", code="invalid_grant")
        fields = (stamp(expiry), channel(data.get("channel")), qstart, qend)
    else:
        raise BusinessError("Consent action must be grant or withdraw", 400, code="invalid_grant_action")
    conn.execute("INSERT INTO contact_grants VALUES (?,?,?,?,?,?,?,?)", (who, expected + 1, effective, *fields, proof))
    saved = head(conn, who)
    return {"borrower": who, "revision": saved["revision"], "channel": saved["channel"], "expires": saved["expires"]}


def service_available(conn, point, at):
    if not open_station(point, at):
        return False
    instant = stamp(at)
    return not conn.execute(
        "SELECT 1 FROM rack_holds WHERE station=? AND from_at<=? AND until_at>? LIMIT 1",
        (point["code"], instant, instant),
    ).fetchone()


def reserve_hold(conn, data, role):
    point = station(conn, data.get("station"))
    code = reference(data.get("reference"), "reference")
    expected = index(data.get("revision"), "revision", 1, 1_000_000)
    if point["revision"] != expected:
        raise BusinessError("Rack availability already changed", code="station_version")
    begin, end = time(data.get("from")), time(data.get("until"))
    if not timedelta(minutes=15) <= end - begin <= timedelta(days=3):
        raise BusinessError("Temporary closure must last from fifteen minutes to three days", code="invalid_hold")
    reason = text(data.get("reason"), "reason")
    if conn.execute("SELECT 1 FROM rack_holds WHERE reference=?", (code,)).fetchone():
        raise BusinessError("Rack hold already has this reference", code="hold_exists")
    conn.execute("INSERT INTO rack_holds VALUES (?,?,?,?,?)", (code, point["code"], stamp(begin), stamp(end), reason))
    conn.execute("UPDATE collection_stations SET revision=revision+1 WHERE code=?", (point["code"],))
    return {"station": point["code"], "hold": code, "revision": expected + 1, "from": stamp(begin), "until": stamp(end)}
