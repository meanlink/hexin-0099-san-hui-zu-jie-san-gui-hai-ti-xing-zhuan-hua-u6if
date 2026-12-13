from domain import loans, models, returns, seed, touches
from tests.support import CounterTest


class ModelTests(CounterTest):
    def score(self, hour=12, **changes):
        return models.query(self.conn, {"channel":"sms","template":"return","hour":hour,"as_of":seed.AT,**changes}, "viewer")

    def test_empty_cohort_uses_explicit_bayesian_prior(self):
        answer = self.score()
        self.assertEqual(answer["ctr"]["mean"], 0.2)
        self.assertEqual(answer["cvr"]["mean"], 0.125)
        self.assertEqual(answer["ctr"]["tier"], "global_prior")

    def test_sparse_slot_borrows_different_slot_same_channel(self):
        self.exposures()
        returns.receipt(self.conn, seed.scan(), "operator")
        later = self.score(hour=16)
        self.assertEqual(later["ctr"]["tier"], "channel_prior")
        self.assertEqual(later["ctr"]["comparison_observations"], 1)
        self.assertEqual(self.score(hour=16, channel="email")["ctr"]["tier"], "global_prior")

    def test_click_window_is_censored_until_it_matures(self):
        exposure, _ = seed.first_delivery(self.conn)
        touches.expose(self.conn, exposure, "operator")
        before = self.score(as_of="2033-05-04T13:00:00+08:00")
        after = self.score(as_of="2033-05-04T15:02:00+08:00")
        self.assertEqual(before["ctr"]["observations"], 0)
        self.assertEqual(after["ctr"]["observations"], 1)

    def test_open_post_click_window_is_censored_for_cvr(self):
        self.exposures()
        first = self.score()
        later = self.score(as_of="2033-05-05T01:00:00+08:00")
        self.assertEqual((first["ctr"]["observations"], first["cvr"]["observations"]), (1, 0))
        self.assertEqual(later["cvr"]["observations"], 1)

    def test_withdrawal_removes_old_contact_cohort_and_changes_digest(self):
        self.exposures()
        returns.receipt(self.conn, seed.scan(), "operator")
        old = self.score()
        loans.consent(self.conn, {"borrower":"RIDER-MARL","revision":1,"signature":"MARL-OFF",
                                 "action":"withdraw","as_of":"2033-05-04T17:10:00+08:00"}, "admin")
        current = self.score(as_of="2033-05-04T18:00:00+08:00")
        self.assertNotEqual(old["dataset"], current["dataset"])
        self.assertEqual(current["cvr"]["observations"], 0)

    def test_quantile_is_reproducible_and_contains_posterior_mean(self):
        estimator = self.score()["ctr"]
        self.assertEqual(estimator, self.score()["ctr"])
        self.assertLess(estimator["lower90"], estimator["mean"])
        self.assertGreater(estimator["upper90"], estimator["mean"])

    def test_return_correction_changes_both_slot_conversion_denominators(self):
        self.exposures()
        self.exposures(second=True)
        returns.receipt(self.conn, seed.scan(), "operator")
        self.assertEqual(self.score(hour=15)["cvr"]["successes"], 1)
        returns.receipt(self.conn, seed.scan(receipt="FALLBACK-SCAN", revision=1,
                                           returned="2033-05-04T13:03:00+08:00"), "admin")
        self.assertEqual(self.score(hour=15)["cvr"]["observations"], 0)
        self.assertEqual(self.score(hour=12)["cvr"]["successes"], 1)

    def test_model_desk_distinguishes_pending_window_from_observed_zero(self):
        exposure, _ = seed.first_delivery(self.conn)
        touches.expose(self.conn, exposure, "operator")
        body = {"channel":"sms","hours":[12,15,12],"as_of":"2033-05-04T13:00:00+08:00"}
        audit = models.compare_hours(self.conn, body, "operator")
        self.assertEqual([window["hour"] for window in audit["hours"]], [12, 15])
        midday, afternoon = audit["hours"]
        self.assertEqual((midday["pending_ctr"], midday["ctr"]["observations"]), (1, 0))
        self.assertEqual(afternoon["pending_ctr"], 0)
        self.assertFalse(midday["worker_snapshot_matches"])

    def test_recent_model_checkpoint_disagreement_is_visible_after_retraction(self):
        self.exposures()
        old = self.score()
        self.conn.execute("INSERT INTO model_checkpoints VALUES ('sms','return:12',?,?,'{}')", (seed.AT, old["dataset"]))
        self.assertTrue(models.compare_hours(
            self.conn, {"channel":"sms","hours":[12],"as_of":seed.AT}, "operator",
        )["hours"][0]["worker_snapshot_matches"])
        returns.receipt(self.conn, seed.scan(), "operator")
        after = models.compare_hours(self.conn, {"channel":"sms","hours":[12],"as_of":seed.AT}, "operator")
        self.assertFalse(after["hours"][0]["worker_snapshot_matches"])

    def test_new_consent_version_does_not_resurrect_prior_exposure_cohort(self):
        self.exposures()
        returns.receipt(self.conn, seed.scan(), "operator")
        previous = seed.fixture("grants.json")[0]
        loans.consent(self.conn, {"borrower":"RIDER-MARL","revision":1,"signature":"OFF-OLD",
                                 "action":"withdraw","as_of":"2033-05-04T17:05:00+08:00"}, "admin")
        loans.consent(self.conn, {**previous, "revision":2, "signature":"REOPT-MARL",
                                 "as_of":"2033-05-04T17:10:00+08:00"}, "admin")
        current = self.score(as_of="2033-05-04T17:15:00+08:00")
        self.assertEqual(current["ctr"]["observations"], 0)
        self.assertEqual(current["cvr"]["observations"], 0)
