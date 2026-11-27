import unittest

from routers.public_services import (
    build_overpass_query,
    element_coordinates,
    service_type,
)


class PublicServicesTest(unittest.TestCase):
    def test_query_includes_government_transport_and_people_services(self):
        query = build_overpass_query("11.0,76.9,11.1,77.0")
        self.assertIn('["office"="government"]', query)
        self.assertIn('["building"="government"]', query)
        self.assertIn('["highway"="bus_stop"]', query)
        self.assertIn("post_office", query)
        self.assertIn("hospital", query)

    def test_specific_service_wins_over_generic_government_building(self):
        self.assertEqual(
            service_type({"amenity": "police", "building": "government"}),
            "police_station",
        )
        self.assertEqual(service_type({"office": "government"}), "government_building")
        self.assertEqual(service_type({"highway": "bus_stop"}), "bus_stop")

    def test_coordinates_support_nodes_and_area_centres(self):
        self.assertEqual(element_coordinates({"lat": 11.03, "lon": 76.98}), (76.98, 11.03))
        self.assertEqual(
            element_coordinates({"center": {"lat": 11.04, "lon": 76.97}}),
            (76.97, 11.04),
        )
        self.assertIsNone(element_coordinates({"center": {}}))


if __name__ == "__main__":
    unittest.main()
