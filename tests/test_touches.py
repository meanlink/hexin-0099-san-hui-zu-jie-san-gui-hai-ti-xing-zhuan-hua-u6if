from domain import loans, seed, touches
from tests.support import CounterTest


class TouchTests(CounterTest):
    def test_click_can_arrive_before_exposure_but_requires_observed_timestamp(self):
        exposure, click = seed.first_delivery(self.conn)
        self.assertEqual(touches.click(self.conn, click, "operator")["status"], "awaiting_exposure")
        touches.expose(self.conn, exposure, "operator")
        trace = touches.inspect(self.conn, {"reminder": click["reminder"], "as_of": seed.AT}, "operator")
        self.assertEqual(trace["clicks"][0]["event"], click["event"])

    def test_delivery_cannot_be_recorded_after_consent_withdrawal(self):
        exposure, _ = seed.first_delivery(self.conn)
        loans.consent(self.conn, {"borrower":"RIDER-MARL", "revision":1, "signature":"REVOKE-MARL",
                                 "action":"withdraw", "as_of":"2033-05-04T11:55:00+08:00"}, "admin")
        self.reject("grant_inactive", touches.expose, exposure)

    def test_click_earlier_than_exposure_is_excluded_after_exposure_arrives(self):
        exposure, click = seed.first_delivery(self.conn)
        touches.click(self.conn, {**click, "happened":"2033-05-04T12:01:00+08:00"}, "operator")
        touches.expose(self.conn, exposure, "operator")
        trace = touches.inspect(self.conn, {"reminder": click["reminder"], "as_of": seed.AT}, "operator")
        self.assertEqual(trace["clicks"], [])

    def test_unrelated_renter_cannot_add_click_to_reminder(self):
        _, click = seed.first_delivery(self.conn)
        self.reject("wrong_borrower", touches.click, {**click, "borrower":"RIDER-WICK"})

    def test_touch_idempotence_preserves_correct_timestamp(self):
        exposure, click = self.exposures()
        self.assertFalse(touches.click(self.conn, click, "operator")["inserted"])
        self.assertFalse(touches.expose(self.conn, exposure, "operator")["inserted"])
        self.reject("touch_conflict", touches.click, {**click, "happened":"2033-05-04T12:21:00+08:00"})

    def test_shutdown_between_booking_and_delivery_blocks_exposure(self):
        exposure, _ = seed.first_delivery(self.conn)
        loans.change_station(self.conn, {"station":"BAY-DOME","revision":1,"active":False}, "admin")
        self.reject("station_inactive", touches.expose, exposure)

    def test_exact_click_window_end_is_not_counted(self):
        exposure, click = seed.first_delivery(self.conn)
        touches.expose(self.conn, exposure, "operator")
        late = {**click, "happened":"2033-05-04T15:02:00+08:00"}
        self.assertEqual(touches.click(self.conn, late, "operator")["status"], "outside_exposure_window")

    def test_queued_delivery_crossing_a_quiet_boundary_is_refused(self):
        old = seed.fixture("grants.json")[0]
        loans.consent(self.conn, {**old, "revision":1, "signature":"LATEST-GRANT", "quiet_from":725}, "admin")
        exposure, _ = seed.first_delivery(self.conn)
        delayed = {**exposure, "happened":"2033-05-04T12:07:00+08:00"}
        self.reject("quiet_delivery", touches.expose, delayed)

    def test_offer_cannot_be_advertised_if_delayed_arrival_hits_expiry(self):
        station = "PIER-PASS"
        row = {"loan":"LOAN-WICK", "station":station, "planned":"2033-05-04T12:00:00+08:00"}
        self.assertTrue(touches.valid_credit(self.conn, row, loans.time("2033-05-04T20:59:59+08:00")))
        self.assertFalse(touches.valid_credit(self.conn, row, loans.time("2033-05-04T21:00:00+08:00")))
        self.assertFalse(touches.valid_credit(
            self.conn, {**row, "station":"BAY-DOME"}, loans.time("2033-05-04T20:50:00+08:00"),
        ))
