from domain import loans, returns, seed
from tests.support import CounterTest


class LoanTests(CounterTest):
    def test_return_station_open_interval_excludes_its_upper_limit(self):
        rack = loans.station(self.conn, "UPPER-RACK")
        self.assertTrue(loans.open_station(rack, loans.time("2033-05-04T15:59:59+08:00")))
        self.assertFalse(loans.open_station(rack, loans.time("2033-05-04T16:00:00+08:00")))

    def test_checkout_requires_open_station_even_with_valid_reference(self):
        original = seed.fixture("checkouts.json")[2]
        self.reject("invalid_checkout", loans.open_loan, {**original, "checkout": "2033-05-04T17:00:00+08:00"})

    def test_overlapping_umbrella_rental_rejected_even_if_previous_due_has_passed(self):
        original = seed.fixture("checkouts.json")[0]
        later = {**original, "loan": "LOAN-OOPS", "checkout": "2033-05-04T20:10:00+08:00",
                 "due": "2033-05-05T10:00:00+08:00"}
        self.reject("overlapping_loan", loans.open_loan, later)

    def test_return_receipt_releases_umbrella_for_new_loan(self):
        original = seed.fixture("checkouts.json")[0]
        returns.receipt(self.conn, seed.scan(), "operator")
        later = {**original, "loan": "LOAN-NEW", "checkout": "2033-05-04T16:30:00+08:00",
                 "due": "2033-05-05T12:00:00+08:00"}
        self.assertEqual(loans.open_loan(self.conn, later, "operator")["umbrella"], original["umbrella"])

    def test_consent_rejects_concurrent_stale_revision(self):
        data = {"borrower":"RIDER-WICK", "revision":0, "signature":"STOP-OLD", "action":"withdraw", "as_of":seed.AT}
        self.reject("grant_version", loans.consent, data, "admin")

    def test_optout_cannot_be_hidden_by_backdating_optin(self):
        withdrawal = {"borrower":"RIDER-WICK", "revision":1, "signature":"STOP-NOW", "action":"withdraw", "as_of":seed.AT}
        loans.consent(self.conn, withdrawal, "admin")
        old = seed.fixture("grants.json")[1]
        self.reject("grant_rewind", loans.consent, {**old, "revision":2, "signature":"BACK-GRANT"}, "admin")

    def test_grant_end_uses_declared_offset(self):
        at = loans.time("2033-05-08T00:00:00Z")
        self.assertFalse(loans.usable(loans.head(self.conn, "RIDER-WICK"), at))
