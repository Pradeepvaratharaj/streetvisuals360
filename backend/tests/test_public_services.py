import unittest

from routers.public_services import (
    COIMBATORE_CITY_BBOX,
    build_city_overpass_query,
    build_overpass_query,
    element_coordinates,
    service_type,
)


class PublicServicesTest(unittest.TestCase):
    def test_query_includes_only_requested_public_service_categories(self):
        query = build_overpass_query("11.0,76.9,11.1,77.0")
        self.assertIn('["highway"="bus_stop"]', query)
        self.assertIn("post_office", query)
        self.assertIn("hospital", query)
        self.assertIn("fire_station", query)
        self.assertIn("police", query)
        self.assertNotIn("school", query)
        self.assertNotIn("pharmacy", query)
        self.assertNotIn('["office"="government"]', query)

    def test_city_query_uses_coimbatore_city_extent(self):
        query = build_city_overpass_query()
        self.assertIn(COIMBATORE_CITY_BBOX, query)
        self.assertIn('["healthcare"="hospital"]', query)

    def test_specific_service_wins_over_generic_government_building(self):
        self.assertEqual(
            service_type({"amenity": "police", "building": "government"}),
            "police_station",
        )
        self.assertEqual(service_type({"office": "government"}), "government_building")
        self.assertEqual(service_type({"highway": "bus_stop"}), "bus_stop")
        self.assertEqual(service_type({"healthcare": "hospital"}), "healthcare")

    def test_coordinates_support_nodes_and_area_centres(self):
        self.assertEqual(element_coordinates({"lat": 11.03, "lon": 76.98}), (76.98, 11.03))
        self.assertEqual(
            element_coordinates({"center": {"lat": 11.04, "lon": 76.97}}),
            (76.97, 11.04),
        )
        self.assertIsNone(element_coordinates({"center": {}}))


if __name__ == "__main__":
    unittest.main()
