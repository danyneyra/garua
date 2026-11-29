import unittest
from unittest.mock import Mock

import requests
from station_periods_api import enrich_periods, parse_periods


class PeriodApiTests(unittest.TestCase):
    def test_orders_and_deduplicates_sparse_periods(self):
        self.assertEqual(parse_periods({"status": True, "data": [
            {"id": "202611"}, {"id": "202001"}, {"id": "202611"}]}),
            ["2020-01", "2026-11"])

    def test_rejects_failed_or_malformed_payloads(self):
        for payload in ({"status": False, "data": []}, {"status": True},
                        {"status": True, "data": [{"id": "202613"}]},
                        {"status": True, "data": [{"id": 202001}]},
                        {"status": True, "data": [{"id": "000001"}]}):
            with self.assertRaises(ValueError):
                parse_periods(payload)

    def test_success_empty_and_network_failure(self):
        for periods, expected in (([{"id": "202001"}], "2020-01"), ([], None)):
            session = Mock()
            response = session.get.return_value
            response.status_code = 200
            response.text = "raw evidence"
            response.json.return_value = {"status": True, "data": periods}
            candidate = {"cod": "001", "data_since": None}
            evidence = enrich_periods(candidate, session)
            self.assertEqual(candidate["data_since"], expected)
            self.assertIn("respuesta", evidence)
            self.assertNotIn("error", evidence)
        session = Mock()
        session.get.side_effect = requests.Timeout("timeout")
        candidate = {"cod": "001", "data_since": "2020-12"}
        evidence = enrich_periods(candidate, session)
        self.assertEqual(candidate["data_since"], "2020-12")
        self.assertEqual(evidence["revision"], "pendiente_consulta_periodos")


if __name__ == "__main__":
    unittest.main()
