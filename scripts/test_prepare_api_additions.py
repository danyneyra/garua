import unittest

from compare_stations import adapt_api_station
from prepare_api_additions import prepare_additions, resolve_location


class ApiAdditionTests(unittest.TestCase):
    def setUp(self):
        self.raw = {"stationId": "001", "legacyStationId": "009", "name": "Prueba",
                    "typeId": "M2", "categoryAbbreviation": "EMA", "receptionTypeId": 3,
                    "latitude": "-12", "longitude": "-75", "altitude": 100,
                    "departmentId": "01", "provinceId": 2, "districtId": "03"}
        self.locations = {"010203": {"department": "Uno", "province": "Dos", "district": "Tres"}}

    def test_new_station_and_original_type_without_touching_published(self):
        current = {"001": adapt_api_station(self.raw)}
        candidates, review = prepare_additions({}, current, [self.raw], self.locations)
        self.assertEqual(candidates[0]["dep"], "UNO")
        self.assertEqual(candidates[0]["cod_ui"], "001")
        self.assertEqual(candidates[0]["ico"], "M")
        self.assertIsNone(candidates[0]["data_since"])
        self.assertEqual(review[0]["typeId_original"], "M2")
        original = {"001": {"data_since": "2020-12"}}
        self.assertEqual(prepare_additions(original, current, [self.raw], self.locations), ([], []))
        self.assertEqual(original["001"]["data_since"], "2020-12")

    def test_unknown_category_and_missing_location_are_reported(self):
        current = {"001": adapt_api_station({**self.raw, "categoryAbbreviation": "NEW"})}
        candidates, review = prepare_additions({}, current, [self.raw], self.locations)
        self.assertEqual(candidates, [])
        self.assertEqual(review[0]["revision"], "pendiente_metadatos")
        with self.assertRaises(ValueError):
            resolve_location(self.raw, {})


if __name__ == "__main__":
    unittest.main()
