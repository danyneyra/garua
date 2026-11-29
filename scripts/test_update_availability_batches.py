import unittest
from update_availability_batches import proposal


class AvailabilityProposalTests(unittest.TestCase):
    def test_anomalous_years_require_review_without_changing_known_date(self):
        self.assertEqual(proposal("2021-06", ["0001-04", "2020-01"]),
                         ("dates_review", "2021-06"))

    def test_expansion_and_confirmation(self):
        self.assertEqual(proposal("2020-12", ["1980-01", "2026-11"]), ("expanded", "1980-01"))
        self.assertEqual(proposal("2020-12", ["2020-12"]), ("confirmed", "2020-12"))

    def test_shorter_range_uses_new_portal_and_empty_stays_pending(self):
        self.assertEqual(proposal("2020-12", ["2021-01"]), ("shortened", "2021-01"))
        self.assertEqual(proposal("2020-12", []), ("empty_review", "2020-12"))

    def test_initial_date(self):
        self.assertEqual(proposal(None, ["1980-01"]), ("initial_date", "1980-01"))
