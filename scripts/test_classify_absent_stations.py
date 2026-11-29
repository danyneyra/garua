import unittest

from datetime import datetime, timezone
from classify_absent_stations import DISABLED, classify, prepare_candidate
from garua.models.station import StationCatalogTracking


class ClassificationTests(unittest.TestCase):
    def test_explicit_deactivation(self):
        self.assertEqual(classify({"status": False, "message": DISABLED, "data": None}),
                         ("deactivated", None))

    def test_other_failures_do_not_confirm_deactivation(self):
        for payload in ({"status": False, "message": "Error", "data": None},
                        {"status": False, "message": DISABLED, "data": []}):
            with self.assertRaises(ValueError):
                classify(payload)

    def test_periods_and_empty_response(self):
        self.assertEqual(classify({"status": True, "data": [{"id": "202001"}]}),
                         ("historical", ["2020-01"]))
        self.assertEqual(classify({"status": True, "data": []}), ("absent", []))

    def test_model_supports_legacy_and_new_statuses(self):
        for value in ("listed", "absent", "unknown", "historical", "deactivated"):
            self.assertEqual(StationCatalogTracking(catalog_status=value).catalog_status, value)

    def test_deactivation_preserves_historical_metadata(self):
        original = {"cod": "001", "nom": "Uno", "cate": "CO", "ico": "M",
                    "estado": "REAL", "lat": -12, "lon": -75, "data_since": "2020-12",
                    "availability_status": "periods_announced"}
        result = prepare_candidate(original, {"status": False, "message": DISABLED, "data": None},
                                   datetime(2026, 11, 27, 12, tzinfo=timezone.utc))
        self.assertEqual(result["candidata"]["data_since"], "2020-12")
        self.assertEqual(result["candidata"]["catalog_status"], "deactivated")
        self.assertNotIn("catalog_status", original)


if __name__ == "__main__":
    unittest.main()
