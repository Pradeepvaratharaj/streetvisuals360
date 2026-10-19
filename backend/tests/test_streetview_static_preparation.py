import unittest
from unittest.mock import patch

from pydantic import ValidationError

from schemas.streetview_static_preparation import StaticViewConfiguration
from schemas.urban_asset_analysis import ImageryAuthorization
from services.streetview_static_preparation_service import (
    GoogleStreetViewStaticSettings,
    SOURCE_PROVIDER,
    StaticApiCredentialError,
    StaticViewPreparationError,
    authorized_view_to_scheduler_payload,
    build_safe_request_preview,
    build_static_api_request_url,
    build_view_identifier,
    normalize_heading,
    prepare_static_view_dry_run,
    validate_static_request_parameters,
)
from services.urban_asset_analysis_service import build_job_idempotency_key


MODEL_SHA = "35344c03e2598c5b6c10e4378931929c9db702bc7aa415e3f63f663f2bbc0b90"


def candidate(**overrides):
    values = {
        "panorama_id": "pano-001",
        "checkpoint_sample_id": 10,
        "road_id": 17,
        "camera_latitude": 11.03,
        "camera_longitude": 76.98,
        "candidate_heading": 90.0,
        "road_distance_m": 1.25,
        "checkpoint_reference_count": 3,
        "inside_study_area": True,
        "road_verified": True,
        "street_ids": ["street-17"],
    }
    values.update(overrides)
    return values


def authorization(**overrides):
    values = {
        "reference": "GOOGLE-AUTH-001",
        "source_provider": SOURCE_PROVIDER,
        "access_mechanism": "documented Street View Static API",
        "permits_pixel_access": True,
        "permits_custom_model_processing": True,
        "permits_study_area_processing": True,
        "permits_derived_observation_retention": True,
        "permits_output_metadata_storage": True,
        "permits_batch_processing": True,
    }
    values.update(overrides)
    return ImageryAuthorization(**values)


class StreetViewStaticViewPreparationTests(unittest.TestCase):
    def dry_run(self, candidates, **configuration):
        return prepare_static_view_dry_run(
            candidates=candidates,
            configuration=StaticViewConfiguration(**configuration),
            settings=GoogleStreetViewStaticSettings(api_key=None),
        )

    def test_boundary_and_verified_road_filtering(self):
        report = self.dry_run([
            candidate(panorama_id="inside"),
            candidate(panorama_id="outside", inside_study_area=False),
            candidate(panorama_id="unverified", road_verified=False),
        ])
        self.assertEqual(report.unique_panorama_candidates, 1)
        self.assertEqual(
            {item.reason for item in report.excluded_candidates},
            {"outside_official_study_area", "road_association_not_verified"},
        )

    def test_duplicate_panorama_rows_prepare_one_logical_candidate(self):
        report = self.dry_run([
            candidate(checkpoint_sample_id=11, road_distance_m=5),
            candidate(checkpoint_sample_id=10, road_distance_m=1),
        ], max_views_per_panorama=1)
        self.assertEqual(report.unique_panorama_candidates, 1)
        self.assertEqual(report.proposed_view_specifications, 1)
        self.assertEqual(report.views[0].checkpoint_sample_id, 10)

    def test_view_identity_is_stable_after_numeric_normalization(self):
        first = build_view_identifier(
            panorama_id="pano", heading=360, pitch=0.0, field_of_view=90.0,
            width=640, height=640, configuration_version="v1",
        )
        second = build_view_identifier(
            panorama_id="pano", heading=0, pitch=-0.0, field_of_view=90,
            width=640, height=640, configuration_version="v1",
        )
        self.assertEqual(first, second)
        self.assertNotEqual(
            first,
            build_view_identifier(
                panorama_id="pano", heading=180, pitch=0, field_of_view=90,
                width=640, height=640, configuration_version="v1",
            ),
        )

    def test_heading_normalization(self):
        self.assertEqual(normalize_heading(360), 0)
        self.assertEqual(normalize_heading(-90), 270)
        self.assertEqual(normalize_heading(450), 90)

    def test_pitch_fov_and_dimensions_are_validated(self):
        with self.assertRaises(StaticViewPreparationError):
            validate_static_request_parameters(
                panorama_id="p", heading=0, pitch=91, field_of_view=90,
                width=640, height=640,
            )
        with self.assertRaises(StaticViewPreparationError):
            validate_static_request_parameters(
                panorama_id="p", heading=0, pitch=0, field_of_view=121,
                width=640, height=640,
            )
        with self.assertRaises(StaticViewPreparationError):
            validate_static_request_parameters(
                panorama_id="p", heading=0, pitch=0, field_of_view=90,
                width=641, height=640,
            )
        with self.assertRaises(ValidationError):
            StaticViewConfiguration(max_views_per_panorama=5)

    def test_two_opposite_road_aligned_views_are_deterministic(self):
        report = self.dry_run([candidate()], max_views_per_panorama=2)
        self.assertEqual([view.heading for view in report.views], [90, 270])
        self.assertEqual(len({view.view_identifier for view in report.views}), 2)

    def test_cardinal_mode_uses_four_unique_absolute_headings(self):
        report = self.dry_run(
            [candidate(candidate_heading=37)],
            configuration_version="gsv-building-cardinal-v1",
            heading_mode="cardinal",
            max_views_per_panorama=4,
        )
        self.assertEqual(
            [view.heading for view in report.views],
            [0, 90, 180, 270],
        )
        self.assertEqual(len({view.view_identifier for view in report.views}), 4)

    def test_stable_road_and_street_association_is_preserved(self):
        view = self.dry_run([candidate()]).views[0]
        self.assertEqual(view.road_id, 17)
        self.assertEqual(view.street_id, "street-17")
        self.assertEqual(view.street_association, "stable")

    def test_ambiguous_street_is_not_selected_arbitrarily(self):
        report = self.dry_run([
            candidate(street_ids=["street-a", "street-b"])
        ])
        self.assertEqual(report.ambiguous_street_candidates, 1)
        self.assertIsNone(report.views[0].street_id)
        self.assertEqual(report.views[0].street_association, "ambiguous")

    def test_missing_authorization_blocks_execution(self):
        report = self.dry_run([candidate()])
        self.assertEqual(report.authorization_status, "not_verified")
        self.assertFalse(report.views[0].execution_eligible)
        self.assertIn(
            "custom_inference_authorization_not_verified",
            report.views[0].blocking_reasons,
        )

    def test_safe_request_preview_uses_official_parameters(self):
        view = self.dry_run([candidate()], max_views_per_panorama=1).views[0]
        preview = build_safe_request_preview(view)
        self.assertIn("pano=pano-001", preview)
        self.assertIn("size=640x640", preview)
        self.assertIn("return_error_code=true", preview)
        self.assertIn("key=REDACTED", preview)

    def test_api_key_is_never_leaked_by_preview(self):
        secret = "super-secret-backend-key"
        report = prepare_static_view_dry_run(
            candidates=[candidate()],
            settings=GoogleStreetViewStaticSettings(api_key=secret),
        )
        serialized = report.model_dump_json()
        self.assertNotIn(secret, serialized)
        self.assertIn("REDACTED", serialized)

    def test_actual_request_builder_requires_dedicated_backend_key(self):
        view = self.dry_run([candidate()], max_views_per_panorama=1).views[0]
        with self.assertRaises(StaticApiCredentialError):
            build_static_api_request_url(
                view, GoogleStreetViewStaticSettings(api_key=None)
            )
        url = build_static_api_request_url(
            view, GoogleStreetViewStaticSettings(api_key="private-key")
        )
        self.assertIn("key=private-key", url)

    def test_dry_run_does_not_query_database_when_candidates_are_supplied(self):
        with patch(
            "services.streetview_static_preparation_service."
            "list_verified_panorama_candidates",
            side_effect=AssertionError("database access is forbidden"),
        ):
            report = self.dry_run([candidate()])
        self.assertEqual(report.database_writes, 0)
        self.assertEqual(report.api_requests_made, 0)
        self.assertEqual(report.inference_runs, 0)
        self.assertEqual(report.scheduler_jobs_created, 0)

    def test_authorized_view_maps_to_existing_scheduler_contract(self):
        report = prepare_static_view_dry_run(
            candidates=[candidate()],
            authorization=authorization(),
            settings=GoogleStreetViewStaticSettings(api_key="configured"),
            configuration=StaticViewConfiguration(max_views_per_panorama=1),
        )
        view = report.views[0]
        self.assertTrue(view.execution_eligible)
        payload, key = authorized_view_to_scheduler_payload(
            view,
            authorization(),
            analysis_run_id=1,
            model_id=2,
            model_version="yolo11m_v1",
            model_sha256=MODEL_SHA,
            inference_config_version="urban-assets-v1",
            confidence_threshold=0.25,
        )
        self.assertEqual(payload.road_id, 17)
        self.assertEqual(payload.street_id, "street-17")
        self.assertEqual(key, build_job_idempotency_key(payload))

    def test_repeated_authorized_conversion_keeps_same_scheduler_key(self):
        report = prepare_static_view_dry_run(
            candidates=[candidate()], authorization=authorization(),
            settings=GoogleStreetViewStaticSettings(api_key="configured"),
            configuration=StaticViewConfiguration(max_views_per_panorama=1),
        )
        arguments = {
            "analysis_run_id": 1,
            "model_id": 2,
            "model_version": "yolo11m_v1",
            "model_sha256": MODEL_SHA,
            "inference_config_version": "urban-assets-v1",
            "confidence_threshold": 0.25,
        }
        _, first = authorized_view_to_scheduler_payload(
            report.views[0], authorization(), **arguments
        )
        _, second = authorized_view_to_scheduler_payload(
            report.views[0], authorization(), **arguments
        )
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
