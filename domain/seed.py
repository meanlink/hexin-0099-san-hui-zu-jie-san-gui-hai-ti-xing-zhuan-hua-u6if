"""The waterfront umbrella cooperative's afternoon counter and late scan correction."""
import json
from pathlib import Path

from domain import loans, models, policy, returns, touches

FILES = Path(__file__).resolve().parents[1] / "fixtures"
AT = "2033-05-04T17:00:00+08:00"


def fixture(name):
    return json.loads((FILES / name).read_text(encoding="utf-8"))


def menu(**changes):
    return {"loan": "LOAN-WICK", "as_of": AT, "station": "PIER-PASS", **changes}


def prepare(conn, code, request, planned=None):
    if planned is None:
        choices = policy.recommend(conn, request, "operator")["choices"]
        planned = choices[0]["planned"]
    at = loans.time(request["as_of"])
    desired = loans.time(planned)
    rental = loans.get(conn, request["loan"])
    stop = loans.station(conn, request.get("station", rental["pickup_station"]))
    grant = loans.head(conn, rental["borrower"])
    data, reason = policy.candidate(conn, stop, rental, grant, models.rollup(conn, at, ignore=rental["code"]), desired)
    if not data:
        raise RuntimeError(reason)
    return policy.book(conn, {
        **request, "reminder": code, "planned": data["planned"], "grant_revision": data["grant_revision"],
        "station_revision": data["station_revision"], "dataset": data["model"]["dataset"], "template": data["template"],
    }, "operator")


def seed(conn):
    if not conn.execute("SELECT 1 FROM umbrella_loans WHERE code='LOAN-MARL'").fetchone():
        for point in fixture("racks.json"):
            loans.register_station(conn, point, "admin")
        for grant in fixture("grants.json"):
            loans.consent(conn, grant, "admin")
        for rental in fixture("checkouts.json"):
            loans.open_loan(conn, rental, "operator")
        returns.offer(conn, fixture("credit-wick.json"), "admin")
    return {"station": "BAY-DOME", "afternoon_loans": 3}


def first_delivery(conn):
    prepare(conn, "NUDGE-MARL-A", menu(loan="LOAN-MARL", station="BAY-DOME", as_of="2033-05-04T11:45:00+08:00"),
            "2033-05-04T12:00:00+08:00")
    exposure = {"event": "EXPOSURE-MARL-A", "reminder": "NUDGE-MARL-A", "happened": "2033-05-04T12:02:00+08:00"}
    click = {"event":"CLICK-MARL-A", "reminder":"NUDGE-MARL-A", "borrower":"RIDER-MARL",
             "happened":"2033-05-04T12:20:00+08:00"}
    return exposure, click


def second_delivery(conn):
    prepare(conn, "NUDGE-MARL-B", menu(loan="LOAN-MARL", station="BAY-DOME", as_of="2033-05-04T15:10:00+08:00"),
            "2033-05-04T15:30:00+08:00")
    exposure = {"event":"EXPOSURE-MARL-B", "reminder":"NUDGE-MARL-B", "happened":"2033-05-04T15:32:00+08:00"}
    click = {"event":"CLICK-MARL-B", "reminder":"NUDGE-MARL-B", "borrower":"RIDER-MARL",
             "happened":"2033-05-04T15:40:00+08:00"}
    return exposure, click


def scan(**changes):
    return {"loan":"LOAN-MARL", "station":"BAY-DOME", "receipt":"SCAN-MARL", "returned":"2033-05-04T16:14:00+08:00",
            "reason":"Return cabinet latch receipt", **changes}


def credit_trace(conn):
    return returns.trace(conn, {"loan":"LOAN-MARL", "as_of":AT}, "operator")


def demo(conn):
    ex, click = first_delivery(conn)
    pending = touches.click(conn, click, "operator")
    touches.expose(conn, ex, "operator")
    ex, click = second_delivery(conn)
    touches.expose(conn, ex, "operator")
    touches.click(conn, click, "operator")
    returns.receipt(conn, scan(), "operator")
    before = credit_trace(conn)
    returns.receipt(conn, scan(receipt="SCAN-MARL-FIX", revision=1, returned="2033-05-04T13:00:00+08:00",
                               reason="Repair duplicate scan timestamp from local cabinet queue"), "admin")
    after = credit_trace(conn)
    recommended = policy.recommend(conn, menu(), "operator")
    booked = prepare(conn, "NUDGE-WICK-A", menu())
    loans.consent(conn, {"borrower":"RIDER-WICK", "revision":1, "action":"withdraw",
                         "as_of":"2033-05-04T17:02:00+08:00", "signature":"STOP-WICK"}, "admin")
    no_more = policy.recommend(conn, menu(as_of="2033-05-04T17:05:00+08:00"), "operator")
    return {"click_waiting_for_exposure":pending["status"], "before_correction":before["credited_reminder"],
            "after_correction":after["credited_reminder"], "predictions":recommended["choices"],
            "booked":booked["reminder"], "after_optout":no_more["status"]}
