"""Rental, campaign and attribution commands exposed on CLI and HTTP."""
from domain import loans, models, policy, returns, touches

ADMIN = {"admin"}
OPS = {"operator", "admin"}
READERS = {"viewer", *OPS}

OPERATIONS = {
    "register-rack": (loans.register_station, ADMIN),
    "rack-service": (loans.change_station, ADMIN),
    "rack-hold": (loans.reserve_hold, ADMIN),
    "record-rental": (loans.open_loan, OPS),
    "contact-consent": (loans.consent, ADMIN),
    "record-return": (returns.receipt, OPS),
    "return-history": (returns.history, OPS),
    "award-offer": (returns.offer, ADMIN),
    "return-attribution": (returns.trace, OPS),
    "touch-trace": (touches.inspect, OPS),
    "record-exposure": (touches.expose, OPS),
    "record-click": (touches.click, OPS),
    "score-slot": (models.query, READERS),
    "model-desk": (models.compare_hours, OPS),
    "preview-reminders": (policy.recommend, OPS),
    "book-reminder": (policy.book, OPS),
}
NO_REPLAY = {"return-history","return-attribution","touch-trace","score-slot","preview-reminders","model-desk"}


def worker_once(conn):
    return models.checkpoint(conn)
