import unittest

from services.street_range_analysis_service import (
    StreetRangeNoRouteError,
    _find_coverage_route,
    _find_street_range_route,
)


def coverage_feature(coordinates):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": coordinates},
        "properties": {"availability": "available"},
    }


class StreetRangeRoutingTests(unittest.TestCase):
    def test_route_follows_connected_coverage_road_geometry(self):
        features = [
            coverage_feature([
                (76.0, 11.0),
                (76.001, 11.0),
                (76.002, 11.0),
            ]),
            coverage_feature([
                (76.001, 11.0),
                (76.001, 11.001),
            ]),
        ]

        route, snapped_start, snapped_end, route_length_m = _find_coverage_route(
            features,
            {"latitude": 11.00002, "longitude": 76.0},
            {"latitude": 11.001, "longitude": 76.001},
        )

        self.assertEqual(route.coords[0], (76.0, 11.0))
        self.assertEqual(route.coords[-1], (76.001, 11.001))
        self.assertIn((76.001, 11.0), route.coords)
        self.assertEqual(snapped_start.coords[0], (76.0, 11.0))
        self.assertEqual(snapped_end.coords[0], (76.001, 11.001))
        self.assertGreater(route_length_m, 200)

    def test_route_rejects_disconnected_coverage_networks(self):
        features = [
            coverage_feature([(76.0, 11.0), (76.0005, 11.0)]),
            coverage_feature([(76.001, 11.001), (76.0015, 11.001)]),
        ]

        with self.assertRaises(StreetRangeNoRouteError):
            _find_coverage_route(
                features,
                {"latitude": 11.0, "longitude": 76.0},
                {"latitude": 11.001, "longitude": 76.0015},
            )

    def test_disconnected_coverage_falls_back_to_turning_road_geometry(self):
        coverage = [
            coverage_feature([(76.0, 11.0), (76.0002, 11.0)]),
            coverage_feature([(76.001, 11.001), (76.0012, 11.001)]),
        ]
        roads = [
            coverage_feature([(76.0, 11.0), (76.001, 11.0)]),
            coverage_feature([(76.001, 11.0), (76.001, 11.001)]),
            coverage_feature([(76.001, 11.001), (76.0012, 11.001)]),
        ]

        route, _, _, _, route_source = _find_street_range_route(
            coverage,
            {"latitude": 11.0, "longitude": 76.0},
            {"latitude": 11.001, "longitude": 76.0012},
            road_features=roads,
        )

        self.assertEqual(route_source, "road_network_fallback")
        self.assertIn((76.001, 11.0), route.coords)
        self.assertIn((76.001, 11.001), route.coords)


if __name__ == "__main__":
    unittest.main()
