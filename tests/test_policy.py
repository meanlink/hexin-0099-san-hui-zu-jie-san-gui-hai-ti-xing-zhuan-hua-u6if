from domain import loans, policy, seed, touches
from tests.support import CounterTest


class PolicyTests(CounterTest):
    def preview(self, **changes):
        return policy.recommend(self.conn, seed.menu(**changes), "operator")

    def payload(self):
        chosen = self.preview()["choices"][0]
        return {**seed.menu(), "reminder":"WICK-SEND", **chosen, "dataset":chosen["model"]["dataset"]}

    def test_station_must_be_open_at_expected_return_not_just_send_time(self):
        result = self.preview(station="UPPER-RACK", as_of="2033-05-04T15:30:00+08:00")
        self.assertGreater(result["excluded_slots"]["station_closed"], 0)
        self.assertTrue(all(loans.local_minute(loans.time(item["planned"])) < 960 - 25 for item in result["choices"]))

    def test_quiet_interval_blocks_late_evening_at_open_pier(self):
        result = self.preview(as_of="2033-05-04T20:55:00+08:00")
        self.assertGreater(result["excluded_slots"]["quiet_or_expired"], 0)
        self.assertTrue(all(loans.local_minute(loans.time(item["planned"])) < 1260 for item in result["choices"]))

    def test_rebooking_with_stale_consent_preview_is_rejected(self):
        body = self.payload()
        loans.consent(self.conn, {"borrower":"RIDER-WICK","revision":1,"signature":"WICK-OFF",
                                 "action":"withdraw","as_of":"2033-05-04T17:01:00+08:00"}, "admin")
        self.reject("grant_inactive", policy.book, body)
        self.assertEqual(self.preview()["status"], "no_contact_grant")

    def test_stale_model_digest_cannot_book_current_window(self):
        payload = self.payload()
        self.reject("model_changed", policy.book, {**payload, "dataset":"replaced-snapshot"})

    def test_book_records_grant_station_and_model_versions(self):
        payload = self.payload()
        result = policy.book(self.conn, payload, "operator")
        row = touches.delivery(self.conn, result["reminder"])
        self.assertEqual(row["grant_revision"], 1)
        self.assertEqual(row["station_revision"], 1)
        self.assertEqual(row["model_digest"], result["model"]["dataset"])
        self.assertEqual(policy.quota(self.conn, row["station"], loans.time(row["planned"])), 1)

    def test_quota_ceiling_blocks_remaining_evening_slots(self):
        self.conn.execute("INSERT INTO station_quotas VALUES ('PIER-PASS','2033-05-04',?)", (policy.STATION_QUOTA,))
        result = self.preview()
        self.assertGreater(result["excluded_slots"]["station_quota"], 0)
        self.assertTrue(all(
            policy.day_slot(loans.time(item["planned"])) != "2033-05-04" for item in result["choices"]
        ))

    def test_booking_tracks_contact_spacing(self):
        booked = policy.book(self.conn, self.payload(), "operator")
        reference = loans.time(booked["planned"])
        regenerated = self.preview()
        self.assertGreater(regenerated["excluded_slots"]["contact_spacing"], 0)
        for item in regenerated["choices"]:
            self.assertGreaterEqual(abs(loans.time(item["planned"]) - reference), policy.CONTACT_SPACING)

    def test_short_loan_never_queues_before_checkout_plus_half_hour(self):
        rental = {**seed.fixture("checkouts.json")[0], "loan":"LOAN-TINY", "umbrella":"TINY-ONE",
                  "checkout":"2033-05-04T12:00:00+08:00", "due":"2033-05-04T13:00:00+08:00"}
        loans.open_loan(self.conn, rental, "operator")
        answer = self.preview(loan=rental["loan"], station="BAY-DOME", as_of="2033-05-04T09:00:00+08:00")
        self.assertGreater(len(answer["choices"]), 0)
        self.assertTrue(all(item["planned"] >= "2033-05-04T04:30:00.000000+00:00" for item in answer["choices"]))

    def test_temporary_hold_filters_arrivals_at_that_rack_only(self):
        loans.reserve_hold(self.conn, {"station":"PIER-PASS", "reference":"PIER-STALL",
            "revision":1, "from":"2033-05-04T17:55:00+08:00", "until":"2033-05-04T18:55:00+08:00",
            "reason":"Concession handover blocks counter"}, "admin")
        result = self.preview()
        shifted = [loans.local_minute(loans.time(item["planned"])) for item in result["choices"]]
        self.assertNotIn(1050, shifted)
        self.assertNotIn(1080, shifted)
        self.assertIn(1110, shifted)

    def test_temporary_hold_invalidates_older_rack_preview(self):
        payload = self.payload()
        prepare = {"station":"PIER-PASS", "reference":"PIER-STALL", "revision":1,
                   "from":"2033-05-04T17:55:00+08:00", "until":"2033-05-04T18:55:00+08:00",
                   "reason":"Concession handover blocks counter"}
        loans.reserve_hold(self.conn, prepare, "admin")
        self.reject("station_inactive", policy.book, payload)
