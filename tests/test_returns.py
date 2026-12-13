from domain import loans, returns, seed, touches
from tests.support import CounterTest


class ReturnTests(CounterTest):
    def test_last_eligible_click_wins_single_conversion(self):
        self.exposures()
        self.exposures(second=True)
        returns.receipt(self.conn, seed.scan(), "operator")
        trace = seed.credit_trace(self.conn)
        self.assertEqual(trace["credited_reminder"], "NUDGE-MARL-B")
        self.assertEqual(sum(row["conversion"] for row in trace["contacts"]), 1)

    def test_correcting_scan_time_reassigns_credit_to_earlier_touch(self):
        self.exposures()
        self.exposures(second=True)
        returns.receipt(self.conn, seed.scan(), "operator")
        returns.receipt(self.conn, seed.scan(revision=1, receipt="EARLY-MARL", returned="2033-05-04T13:00:00+08:00"), "admin")
        trace = seed.credit_trace(self.conn)
        self.assertEqual(trace["credited_reminder"], "NUDGE-MARL-A")
        self.assertFalse(trace["contacts"][1]["eligible_for_ctr"])
        ledger = returns.history(self.conn, {"loan":"LOAN-MARL"}, "operator")
        self.assertEqual([row["revision"] for row in ledger["receipts"]], [1, 2])

    def test_preclick_return_never_attributes_credit(self):
        self.exposures()
        returns.receipt(self.conn, seed.scan(returned="2033-05-04T12:19:59+08:00"), "operator")
        self.assertIsNone(seed.credit_trace(self.conn)["credited_reminder"])

    def test_ordinary_operator_cannot_correct_settled_scan(self):
        returns.receipt(self.conn, seed.scan(), "operator")
        self.reject("correction_forbidden", returns.receipt, seed.scan(revision=1, receipt="MOVED-SCAN",
                                                                       returned="2033-05-04T13:00:00+08:00"))

    def test_return_before_exposure_does_not_create_ctr_negative(self):
        self.exposures()
        returns.receipt(self.conn, seed.scan(returned="2033-05-04T12:01:00+08:00"), "operator")
        trace = seed.credit_trace(self.conn)
        self.assertFalse(trace["contacts"][0]["eligible_for_ctr"])

    def test_late_valid_click_can_update_previously_unattributed_receipt(self):
        exposure, click = seed.first_delivery(self.conn)
        touches.expose(self.conn, exposure, "operator")
        returns.receipt(self.conn, seed.scan(), "operator")
        self.assertIsNone(seed.credit_trace(self.conn)["credited_reminder"])
        touches.click(self.conn, click, "operator")
        self.assertEqual(seed.credit_trace(self.conn)["credited_reminder"], "NUDGE-MARL-A")

    def test_offer_only_applies_at_nominated_station_and_interval(self):
        clock = loans.time("2033-05-04T18:05:00+08:00")
        self.assertIsNone(returns.available_offer(self.conn, "LOAN-WICK", "BAY-DOME", clock))
        self.assertEqual(returns.available_offer(self.conn, "LOAN-WICK", "PIER-PASS", clock)["ticket"], "CREDIT-PASS")

    def test_consent_preserves_postreturn_click_for_ctr_only(self):
        self.exposures()
        returns.receipt(self.conn, seed.scan(returned="2033-05-04T12:15:00+08:00"), "operator")
        trace = seed.credit_trace(self.conn)["contacts"][0]
        self.assertTrue(trace["eligible_for_ctr"])
        self.assertTrue(trace["clicked"])
        self.assertFalse(trace["eligible_for_cvr"])

    def test_correction_cannot_overlap_rental_after_first_receipt(self):
        returns.receipt(self.conn, seed.scan(), "operator")
        record = seed.fixture("checkouts.json")[0]
        pickup = {**record, "loan":"LOAN-NEXT", "checkout":"2033-05-04T16:30:00+08:00"}
        loans.open_loan(self.conn, pickup, "operator")
        corrected = seed.scan(revision=1, receipt="OVERLAP-FIX", returned="2033-05-04T16:31:00+08:00")
        self.reject("return_overlap", returns.receipt, corrected, "admin")
