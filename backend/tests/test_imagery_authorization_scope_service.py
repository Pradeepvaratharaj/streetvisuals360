import json
import tempfile
import unittest
from pathlib import Path

from schemas.urban_asset_analysis import CameraLocation, ImageryAuthorization
from services.imagery_authorization_scope_service import (
    ImageryGeographicScopeError,
    StudyAreaBoundaryError,
    load_official_study_area_geometry,
    validate_imagery_authorization_scope,
)
from services.study_area_service import STUDY_AREA_PATH


def polygon(minimum_x, minimum_y, maximum_x, maximum_y):
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [minimum_x, minimum_y],
                [maximum_x, minimum_y],
                [maximum_x, maximum_y],
                [minimum_x, maximum_y],
                [minimum_x, minimum_y],
            ]
        ],
    }


_MISSING = object()


def authorization(scope_marker=_MISSING):
    restrictions = {}
    if scope_marker is not _MISSING:
        restrictions["geographical_scope"] = scope_marker
    return ImageryAuthorization(
        reference="AUTH-SCOPE-TEST",
        source_provider="google_street_view_static_api",
        access_mechanism="synthetic unit-test authorization",
        permits_pixel_access=True,
        permits_custom_model_processing=True,
        permits_study_area_processing=True,
        permits_derived_observation_retention=True,
        permits_output_metadata_storage=True,
        permits_batch_processing=True,
        restrictions=restrictions,
    )
class ImageryAuthorizationScopeTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.study_area_path = Path(self.temporary_directory.name) / "study.geojson"
        self.study_area_path.write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "crs": {
                        "type": "name",
                        "properties": {"name": "EPSG:4326"},
                    },
                    "features": [
                        {
                            "type": "Feature",
                            "properties": {"source": "synthetic-test-only"},
                            "geometry": polygon(0, 0, 10, 10),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def validate(self, longitude, latitude, scope):
        return validate_imagery_authorization_scope(
            CameraLocation(latitude=latitude, longitude=longitude),
            authorization(scope),
            study_area_path=self.study_area_path,
        )

    def test_camera_inside_both_boundaries_is_accepted(self):
        result = self.validate(5, 5, polygon(1, 1, 9, 9))
        self.assertTrue(result.within_official_study_area)
        self.assertTrue(result.within_authorized_geography)

    def test_camera_outside_study_area_is_rejected(self):
        with self.assertRaisesRegex(
            ImageryGeographicScopeError, "outside the official"
        ):
            self.validate(11, 5, polygon(-10, -10, 20, 20))

    def test_camera_outside_authorized_geography_is_rejected(self):
        with self.assertRaisesRegex(
            ImageryGeographicScopeError, "outside the authorized"
        ):
            self.validate(8, 5, polygon(1, 1, 6, 9))

    def test_camera_on_included_polygon_boundary_is_accepted(self):
        result = self.validate(0, 5, polygon(0, 0, 10, 10))
        self.assertTrue(result.within_official_study_area)
        self.assertTrue(result.within_authorized_geography)

    def test_missing_authorization_geography_is_rejected(self):
        with self.assertRaisesRegex(
            ImageryGeographicScopeError, "missing geographical_scope"
        ):
            validate_imagery_authorization_scope(
                CameraLocation(latitude=5, longitude=5),
                authorization(_MISSING),
                study_area_path=self.study_area_path,
            )

    def test_invalid_geojson_geometry_is_rejected(self):
        bow_tie = {
            "type": "Polygon",
            "coordinates": [[[1, 1], [9, 9], [9, 1], [1, 9], [1, 1]]],
        }
        with self.assertRaisesRegex(ImageryGeographicScopeError, "invalid"):
            self.validate(2, 2, bow_tie)

    def test_unsupported_geographic_scope_format_is_rejected(self):
        with self.assertRaisesRegex(
            ImageryGeographicScopeError, "explicit GeoJSON geometry object"
        ):
            self.validate(5, 5, "Coimbatore Ward 29")

    def test_polygon_holes_are_respected(self):
        scope = {
            "type": "Polygon",
            "coordinates": [
                [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]],
                [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]],
            ],
        }
        with self.assertRaisesRegex(
            ImageryGeographicScopeError, "outside the authorized"
        ):
            self.validate(5, 5, scope)
        self.assertTrue(self.validate(3, 3, scope).within_authorized_geography)

    def test_multipolygon_geometry_is_supported(self):
        scope = {
            "type": "MultiPolygon",
            "coordinates": [
                polygon(1, 1, 3, 3)["coordinates"],
                polygon(7, 7, 9, 9)["coordinates"],
            ],
        }
        self.assertTrue(self.validate(8, 8, scope).within_authorized_geography)

    def test_missing_official_study_area_file_is_rejected(self):
        missing_path = Path(self.temporary_directory.name) / "missing.geojson"
        with self.assertRaisesRegex(StudyAreaBoundaryError, "file is missing"):
            validate_imagery_authorization_scope(
                CameraLocation(latitude=5, longitude=5),
                authorization(polygon(0, 0, 10, 10)),
                study_area_path=missing_path,
            )

    def test_project_official_boundary_is_present_and_valid(self):
        self.assertTrue(STUDY_AREA_PATH.is_file())
        geometry = load_official_study_area_geometry()
        self.assertEqual(geometry.geom_type, "MultiPolygon")
        self.assertTrue(geometry.is_valid)


if __name__ == "__main__":
    unittest.main()
