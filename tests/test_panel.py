import json
import unittest

from panel import snapshot


class PoolSnapshotTests(unittest.TestCase):
    def read(self, accounts, **fields):
        return snapshot(
            dict(accounts=accounts, **fields),
            {"online": False, "inFlight": None},
            20000,
        )

    def test_only_safe_fields_leave_server(self):
        row = {
            "id": "someone@example.invalid",
            "name": "private",
            "refresh_token": "secret",
            "gen_count": 5,
        }
        result = self.read([row], active_account_id=row["id"])
        public = json.dumps(result)
        for value in ("example.invalid", "private", "secret", "refresh_token"):
            self.assertNotIn(value, public)
        self.assertTrue(result["accounts"][0]["active"])
        self.assertEqual(result["accounts"][0]["count"], 5)

    def test_no_invented_quota_windows(self):
        result = self.read(
            [
                {"last_quota": {"remaining_fraction": 0.4}},
                {"last_quota": {"gemini_5h": {"fraction": 0, "reset_time": 19999}}},
                {"last_quota": {"plan": "free", "gemini_5h": {"fraction": 0}}},
            ]
        )
        legacy, expired, free = result["accounts"]
        self.assertEqual(legacy["legacy"], 40)
        self.assertIsNone(legacy["week"])
        self.assertIsNone(expired["short"])
        self.assertEqual(free["status"], "exhausted")
        self.assertTrue(free["free"])

    def test_old_event_format_and_range(self):
        result = self.read(
            [], generation_events=[5599, 6000, {"ts": 19000}, 20001, "invalid"]
        )
        self.assertEqual(result["events"], [6000, 19000])

    def test_invalid_pool_is_not_reported_as_empty(self):
        with self.assertRaises(TypeError):
            snapshot({}, {}, 20000)


if __name__ == "__main__":
    unittest.main()
