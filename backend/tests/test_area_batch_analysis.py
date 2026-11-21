import hashlib
import io
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from PIL import Image
from fastapi.testclient import TestClient
from pydantic import ValidationError

from main import app
from routers.area_analysis import CombinedAreaResume, CombinedAreaStart
from tests import test_street_batch_analysis as fixtures
from tests import test_analysis_session_auth as auth_fixtures
from tests.test_urban_asset_analysis import job_payload
from tests.scheduler_postgis_harness import TEST_DATABASE_ENV, EXPECTED_TEST_DATABASE, scheduler_test_connection
from services.area_batch_analysis_service import (plan_area_batch, public_plan, schedule_area_batch,
    area_batch_progress, execute_area_batch, pause_area_batch, AreaBatchError,
    plan_combined_area_batch, schedule_combined_area_batch, execute_combined_area_batch,
    prepare_combined_area_resume, plan_urban_visual_refetch,
    schedule_urban_visual_refetch, execute_urban_visual_refetch,
    plan_building_failed_refetch, schedule_building_failed_refetch)
from services.asset_identity_review_service import review_queue, confirm_asset_identity
from services.urban_asset_analysis_service import UrbanAssetBatchWorker, claim_next_analysis_job
from services.imagery_quota_service import (
    register_authorization_quota, reserve_image_request, ImageryPhysicalDuplicateError,
    get_quota_status, mark_retrieval_consumed,
)
from schemas.urban_asset_analysis import AuthorizedImage
from services.authorized_imagery_service import ImageryAuthorizationError
from services.urban_visual_analysis_service import list_urban_visual_analysis


class CombinedBatchLimitTests(unittest.TestCase):
    def test_start_and_resume_accept_up_to_1000(self):
        start = {"plan_id": "0" * 64, "confirm_billable_requests": True}
        resume = {
            "confirm_billable_requests": True,
            "continue_after_inference_failures": True,
        }
        self.assertEqual(CombinedAreaStart(**start, image_count=1000).image_count, 1000)
        self.assertEqual(
            CombinedAreaResume(**resume, approved_remaining_images=1000)
            .approved_remaining_images,
            1000,
        )
        with self.assertRaises(ValidationError):
            CombinedAreaStart(**start, image_count=1001)
        with self.assertRaises(ValidationError):
            CombinedAreaResume(**resume, approved_remaining_images=1001)

    def test_preview_1000_remains_unschedulable_without_fresh_views(self):
        connection = MagicMock()
        cursor = Mock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchall.return_value = []
        context = MagicMock()
        context.__enter__.return_value = connection
        authorization = SimpleNamespace(reference="test-authorization")
        base = {
            "_payloads": [],
            "unresolved_street_panoramas": 0,
            "coverage_basis": "saved_verified_panoramas_not_all_google_coverage",
        }
        with (
            patch("services.area_batch_analysis_service.plan_area_batch", return_value=base),
            patch("services.area_batch_analysis_service._remaining_quota", return_value=1000),
        ):
            preview = plan_combined_area_batch(
                authorization, Mock(), 1000, connection_factory=lambda: context,
            )
        self.assertEqual(preview["fresh_viewpoints_available"], 0)
        self.assertEqual(preview["new_image_requests"], 0)
        self.assertFalse(preview["can_schedule"])
        with self.assertRaisesRegex(ValueError, "between 1 and 1000"):
            plan_combined_area_batch(authorization, Mock(), 1001)

    def test_alternate_views_are_fresh_rotated_and_spread_across_panoramas(self):
        payloads = [
            job_payload(
                source_image_identifier=panorama, heading=heading,
                source_metadata={
                    "requested_size": {"width": 640, "height": 640},
                    "view_configuration_version": "gsv-static-views-v1",
                },
            )
            for panorama in ("pano-a", "pano-b")
            for heading in (0, 90, 180, 270)
        ]
        base = {
            "_payloads": payloads,
            "unresolved_street_panoramas": 0,
            "coverage_basis": "saved_verified_panoramas_not_all_google_coverage",
        }
        connection = MagicMock()
        cursor = Mock()
        connection.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchall.side_effect = [
            [("pano-a", 45, 0, 90, "640", "640")], [],
        ]
        cursor.fetchone.return_value = (90,)
        context = MagicMock()
        context.__enter__.return_value = connection
        with (
            patch("services.area_batch_analysis_service.plan_area_batch", return_value=base),
            patch("services.area_batch_analysis_service._remaining_quota", return_value=1000),
        ):
            preview = plan_combined_area_batch(
                SimpleNamespace(reference="test-authorization"), Mock(), 2,
                view_mode="alternate", connection_factory=lambda: context,
            )
        self.assertTrue(preview["can_schedule"])
        self.assertEqual(preview["fresh_viewpoints_available"], 7)
        selected = preview["_payloads"]
        self.assertEqual(
            [(p.source_image_identifier, p.heading) for p in selected],
            [("pano-b", 135), ("pano-a", 135)],
        )
        self.assertTrue(all(p.source_metadata["view_mode"] == "alternate" for p in selected))
        self.assertEqual(len({p.view_identifier for p in selected}), 2)

    def test_combined_start_rejects_unknown_view_mode(self):
        with self.assertRaises(ValidationError):
            CombinedAreaStart(
                plan_id="0" * 64, image_count=1,
                confirm_billable_requests=True, view_mode="unknown",
            )

    def test_refreshed_skipped_plan_excludes_entire_known_panoramas(self):
        payloads = [
            job_payload(source_image_identifier=pano, heading=90)
            for pano in ("fresh-pano", "known-pano")
        ]
        base = {
            "_payloads": payloads,
            "unresolved_street_panoramas": 0,
            "coverage_basis": "saved_verified_panoramas_not_all_google_coverage",
        }
        cursor = Mock()
        cursor.fetchall.side_effect = [[], [], [("known-pano",)]]
        cursor.fetchone.side_effect = [
            ("old-a", 90, 17, True), ("old-b", 90, 17, True), (90,),
        ]
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        context = MagicMock()
        context.__enter__.return_value = connection
        with (
            patch("services.area_batch_analysis_service.plan_area_batch", return_value=base),
            patch("services.area_batch_analysis_service._remaining_quota", return_value=10),
        ):
            preview = plan_combined_area_batch(
                SimpleNamespace(reference="auth"), Mock(), 2,
                refreshed_skipped_views={"fresh-pano": (90, 1), "known-pano": (90, 2)},
                connection_factory=lambda: context,
            )
        self.assertFalse(preview["can_schedule"])
        self.assertEqual(preview["new_image_requests"], 1)
        selected = preview["_payloads"][0]
        self.assertEqual(selected.source_image_identifier, "fresh-pano")
        self.assertTrue(selected.source_metadata["require_fresh_panorama"])
        self.assertEqual(selected.source_metadata["refreshed_from_skipped_job_id"], 1)

    def test_refreshed_skipped_plan_rejects_mismatched_source(self):
        payload = job_payload(source_image_identifier="fresh-pano", heading=90)
        base = {
            "_payloads": [payload], "unresolved_street_panoramas": 0,
            "coverage_basis": "saved_verified_panoramas_not_all_google_coverage",
        }
        cursor = Mock()
        cursor.fetchall.side_effect = [[], [], []]
        cursor.fetchone.return_value = ("fresh-pano", 90, 17, True)
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        context = MagicMock()
        context.__enter__.return_value = connection
        with (
            patch("services.area_batch_analysis_service.plan_area_batch", return_value=base),
            patch("services.area_batch_analysis_service._remaining_quota", return_value=10),
        ):
            with self.assertRaisesRegex(AreaBatchError, "does not match|no longer matches"):
                plan_combined_area_batch(
                    SimpleNamespace(reference="auth"), Mock(), 1,
                    refreshed_skipped_views={"fresh-pano": (90, 1)},
                    connection_factory=lambda: context,
                )

    def test_failed_retry_preview_is_explicit_and_enforces_exact_count(self):
        cursor = MagicMock()
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        context = MagicMock()
        context.__enter__.return_value = connection
        candidate = {
            "source_job_id": 123, "latitude": 10.0, "longitude": 77.0,
        }
        with (
            patch("services.area_batch_analysis_service.validate_imagery_authorization"),
            patch("services.area_batch_analysis_service._rows", return_value=[candidate]),
            patch("services.area_batch_analysis_service._remaining_quota", return_value=3),
        ):
            preview = plan_building_failed_refetch(
                1, SimpleNamespace(reference="auth"), retry_failed_attempts=True,
                connection_factory=lambda: context, scope_validator=lambda *_: None,
            )
            self.assertEqual(preview["selection_policy"], "one_failed_retry_per_panorama")
            self.assertEqual(preview["new_image_requests"], 1)
            self.assertTrue(preview["can_schedule"])
            self.assertEqual(cursor.execute.call_args.args[1], [
                None, None, True, True, True, False, True, True, False, "auth", True,
            ])
            with self.assertRaisesRegex(AreaBatchError, "Only 1 eligible"):
                plan_building_failed_refetch(
                    2, SimpleNamespace(reference="auth"), retry_failed_attempts=True,
                    connection_factory=lambda: context, scope_validator=lambda *_: None,
                )

    def test_snapshot_retry_requires_both_valid_run_ids(self):
        authorization = SimpleNamespace(reference="auth")
        for kwargs in (
            {"snapshot_run_id": 723},
            {"source_area_run_id": 534},
            {"source_area_run_id": 534, "snapshot_run_id": 533},
            {"source_area_run_id": 534, "snapshot_run_id": 723, "retry_failed_attempts": True},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan_building_failed_refetch(1, authorization, **kwargs)

    def test_snapshot_retry_plans_only_snapshot_selection(self):
        cursor = MagicMock()
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        context = MagicMock()
        context.__enter__.return_value = connection
        with (
            patch("services.area_batch_analysis_service.validate_imagery_authorization"),
            patch("services.area_batch_analysis_service._rows", return_value=[
                {"source_job_id": 123, "latitude": 10.0, "longitude": 77.0},
            ]),
            patch("services.area_batch_analysis_service._remaining_quota", return_value=3),
        ):
            preview = plan_building_failed_refetch(
                1, SimpleNamespace(reference="auth"),
                source_area_run_id=534, snapshot_run_id=723,
                connection_factory=lambda: context, scope_validator=lambda *_: None,
            )
        self.assertEqual(preview["selection_policy"], "one_failed_snapshot_view_per_panorama")
        self.assertEqual((preview["source_area_run_id"], preview["snapshot_run_id"]), (534, 723))
        self.assertEqual(cursor.execute.call_args.args[1], [
            534, 534, 723, True, True, False, True, True, "auth", True,
        ])

    def test_snapshot_schedule_rechecks_same_snapshot_before_mutating(self):
        cursor = MagicMock()
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        context = MagicMock()
        context.__enter__.return_value = connection
        with patch(
            "services.area_batch_analysis_service.plan_building_failed_refetch",
            return_value={"plan_id": "changed"},
        ) as plan:
            with self.assertRaisesRegex(AreaBatchError, "eligibility changed"):
                schedule_building_failed_refetch(
                    SimpleNamespace(reference="auth"), Mock(), "owner", "old", 1,
                    source_area_run_id=534, snapshot_run_id=723,
                    connection_factory=lambda: context,
                )
        self.assertEqual(plan.call_args.kwargs["source_area_run_id"], 534)
        self.assertEqual(plan.call_args.kwargs["snapshot_run_id"], 723)


@unittest.skipUnless(os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE, 'Isolated test DB required')
class AreaBatchIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.StreetBatchAnalysisIntegrationTests.setUpClass()

    def setUp(self):
        self.fixture = fixtures.StreetBatchAnalysisIntegrationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.authorization = self.fixture.authorization(maximum_images=40)

    def plan(self):
        return plan_area_batch(self.authorization, self.fixture.model, connection_factory=scheduler_test_connection, scope_validator=lambda *_: None)

    def schedule(self, plan=None, budget=40):
        plan = plan or self.plan()
        return schedule_area_batch(self.authorization,self.fixture.model,'test-owner',plan['plan_id'],budget,
            connection_factory=scheduler_test_connection,scope_validator=lambda *_: None)

    def combined_plan(self, count=2):
        return plan_combined_area_batch(
            self.authorization, self.fixture.model, count,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )

    def schedule_combined(self, plan):
        return schedule_combined_area_batch(
            self.authorization, self.fixture.model, 'test-owner',
            plan['plan_id'], plan['requested_image_count'],
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )

    def combined_worker_setup(self):
        from services.nova_lite_inference_service import NovaLiteInferenceService, NovaLiteSettings
        from tests.test_nova_lite_inference_service import combined_visual_response
        buffer = io.BytesIO()
        Image.new('RGB', (640, 640)).save(buffer, format='PNG')
        pixels = buffer.getvalue()
        adapter = Mock()
        def fetch(request, **_):
            return AuthorizedImage(
                pixels=pixels, content_type='image/png', source_provider=request.source_provider,
                source_image_identifier=request.source_image_identifier,
                view_identifier=request.view_identifier, evidence_source_type='streetview',
                panorama_id=request.source_image_identifier, camera_location=request.camera_location,
                heading=request.heading, pitch=request.pitch, field_of_view=request.field_of_view,
                width=640, height=640, authorization=self.authorization,
            )
        adapter.fetch.side_effect = fetch
        client = Mock()
        client.converse.return_value = combined_visual_response()
        service = NovaLiteInferenceService(
            NovaLiteSettings.from_environment(), client_factory=lambda *_: client,
        )
        def worker_factory(*args, **kwargs):
            return UrbanAssetBatchWorker(
                *args, **kwargs, nova_lite_service_factory=lambda: service,
            )
        return adapter, client, worker_factory

    def test_combined_batch_saves_both_domains_and_ac_with_one_call_per_image(self):
        plan = self.combined_plan()
        run = self.schedule_combined(plan)
        adapter, client, worker_factory = self.combined_worker_setup()
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'completed': 2})
        self.assertFalse(result['paused'])
        self.assertEqual(adapter.fetch.call_count, 2)
        self.assertEqual(client.converse.call_count, 2)
        self.assertTrue(all(call.args[0].require_fresh_physical_view for call in adapter.fetch.call_args_list))
        urban = area_batch_progress(run['urban_run_id'], connection_factory=scheduler_test_connection)
        building = area_batch_progress(
            run['building_run_id'], intelligence_type='building',
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(urban['raw_counts'], {'road_sign': 2})
        self.assertEqual(building['raw_counts'], {'commercial': 2})
        with scheduler_test_connection() as connection:
            ac_count = connection.execute(
                "SELECT COUNT(*) FROM building_observations WHERE jsonb_array_length(attributes->'air_conditioners')=1"
            ).fetchone()[0]
            self.assertEqual(ac_count, 2)

    def test_batch_progress_reports_domain_scoped_rejected_observations(self):
        from tests.test_nova_lite_inference_service import (
            building_response, combined_visual_response,
        )

        valid_building = building_response()["output"]["message"]["content"][0][
            "toolUse"
        ]["input"]["buildings"][0]
        invalid_building = {
            **valid_building,
            "bbox_1000": {"x1": 700, "y1": 100, "x2": 300, "y2": 800},
        }
        response_data = combined_visual_response(
            detections=[
                {
                    "asset_type": "tree", "confidence": 0.9,
                    "bbox_1000": {"x1": 100, "y1": 100, "x2": 200, "y2": 400},
                    "evidence_text": "tree canopy",
                },
                {
                    "asset_type": "road_sign", "confidence": 0.9,
                    "bbox_1000": {"x1": 300, "y1": 100, "x2": 100, "y2": 400},
                    "evidence_text": "sign face",
                },
            ],
            buildings=[valid_building, invalid_building],
            road={"status": "good", "material": "asphalt", "evidence": ""},
        )
        plan = self.combined_plan()
        run = self.schedule_combined(plan)
        adapter, client, worker_factory = self.combined_worker_setup()
        client.converse.return_value = response_data

        execute_combined_area_batch(
            run["urban_run_id"], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )

        urban = area_batch_progress(
            run["urban_run_id"], connection_factory=scheduler_test_connection,
        )
        building = area_batch_progress(
            run["building_run_id"], intelligence_type="building",
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(
            urban["rejected_detection_reasons"],
            {
                "nova-lite-urban-assets:invalid_bounding_box": 2,
                "visual:road_assessment:missing_road_evidence": 2,
            },
        )
        self.assertEqual(
            building["rejected_detection_reasons"],
            {"nova-lite-building-intelligence:invalid_building_box": 2},
        )

    def test_new_combined_batch_saves_three_domains_and_only_one_forward_view(self):
        from tests.test_nova_lite_inference_service import combined_visual_response
        plan = self.combined_plan(count=4)
        self.assertEqual(plan['forward_road_views'], 1)
        directions = {p.heading: p.source_metadata['road_forward'] for p in plan['_payloads']}
        self.assertEqual(directions, {0: False, 90: True, 180: False, 270: False})
        run = self.schedule_combined(plan)
        adapter, client, worker_factory = self.combined_worker_setup()
        client.converse.return_value = combined_visual_response(
            road={'status': 'damaged', 'material': 'asphalt', 'evidence': 'pothole'},
            findings=[
                {'category': 'road_condition', 'feature': 'road_surface',
                 'status': 'damaged', 'description': 'pothole', 'recommendation': '',
                 'confidence': .8, 'bbox_1000': [100, 500, 300, 900]},
                {'category': 'accessibility', 'feature': 'footpath',
                 'status': 'visible', 'description': 'footpath', 'recommendation': '',
                 'confidence': .8, 'bbox_1000': [100, 500, 300, 900]},
            ],
        )
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'completed': 4})
        self.assertEqual(adapter.fetch.call_count, 4)
        self.assertEqual(client.converse.call_count, 4)
        visual = list_urban_visual_analysis(connection_factory=scheduler_test_connection)
        self.assertEqual(visual['run_id'], run['urban_run_id'])
        self.assertEqual(len(visual['views']), 4)
        self.assertTrue(all(v['road_id'] == self.fixture.road_id for v in visual['views']))
        self.assertEqual({v['heading']: v['road']['status'] for v in visual['views']},
                         {0: 'unknown', 90: 'damaged', 180: 'unknown', 270: 'unknown'})
        self.assertEqual(sum(len(v['findings']) for v in visual['views']), 5)
        with scheduler_test_connection() as connection:
            counts = dict(connection.execute(
                "SELECT object_type, count(*) FROM ai_observations GROUP BY object_type"
            ).fetchall())
            metadata = connection.execute(
                "SELECT result_metadata FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s",
                (run['urban_run_id'],),
            ).fetchall()
        self.assertEqual(counts, {'road_sign': 4, 'building': 4, 'urban_visual_analysis': 5})
        self.assertTrue(all(len(item[0]['persisted_observation_ids']) == 2 for item in metadata))
        self.assertEqual(sum(len(item[0]['visual_observation_ids']) for item in metadata), 5)
        queue = review_queue(run['urban_run_id'], connection_factory=scheduler_test_connection)
        self.assertEqual(len(queue['observations']), 4)
        finding_id = next(f['observation_id'] for v in visual['views'] for f in v['findings'])
        with self.assertRaises(ValueError):
            confirm_asset_identity(
                run['urban_run_id'], [finding_id], 'reviewer', 'not an asset identity',
                connection_factory=scheduler_test_connection,
            )
        self.assertEqual(
            area_batch_progress(run['urban_run_id'], connection_factory=scheduler_test_connection)['raw_counts'],
            {'road_sign': 4},
        )

    def test_new_combined_visual_insert_failure_rolls_back_all_domains(self):
        from tests.test_nova_lite_inference_service import combined_visual_response
        run = self.schedule_combined(self.combined_plan(count=1))
        adapter, client, worker_factory = self.combined_worker_setup()
        client.converse.return_value = combined_visual_response(findings=[{
            'category': 'accessibility', 'feature': 'footpath', 'status': 'visible',
            'description': 'footpath', 'recommendation': '', 'confidence': .8,
            'bbox_1000': [100, 500, 300, 900],
        }])
        with scheduler_test_connection() as connection:
            connection.execute("""
                ALTER TABLE urban_observations ADD CONSTRAINT reject_combined_visual_fixture
                CHECK (asset_type <> 'urban_visual_analysis')
            """)
        try:
            result = execute_combined_area_batch(
                run['urban_run_id'], connection_factory=scheduler_test_connection,
                adapter_factory=lambda: adapter, worker_factory=worker_factory,
            )
            self.assertNotEqual(result['statuses'], {'completed': 1})
            self.assertEqual(client.converse.call_count, 1)
            with scheduler_test_connection() as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM ai_observations").fetchone()[0], 0)
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM observation_evidence").fetchone()[0], 0)
        finally:
            with scheduler_test_connection() as connection:
                connection.execute("ALTER TABLE urban_observations DROP CONSTRAINT reject_combined_visual_fixture")

    def test_new_combined_rejects_modified_forward_flag_before_fetch(self):
        run = self.schedule_combined(self.combined_plan(count=1))
        adapter, client, worker_factory = self.combined_worker_setup()
        with scheduler_test_connection() as connection:
            connection.execute("""
                UPDATE urban_asset_analysis_jobs
                SET source_metadata=jsonb_set(source_metadata,'{road_forward}','true'::jsonb)
                WHERE analysis_run_id=%s
            """, (run['urban_run_id'],))
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'failed': 1})
        adapter.fetch.assert_not_called()
        client.converse.assert_not_called()

    def test_new_combined_fences_lease_lost_during_inference(self):
        from tests.test_nova_lite_inference_service import combined_visual_response
        run = self.schedule_combined(self.combined_plan(count=1))
        adapter, client, worker_factory = self.combined_worker_setup()
        def lose_lease(**_):
            with scheduler_test_connection() as connection:
                connection.execute("""
                    UPDATE urban_asset_analysis_jobs SET lease_generation=lease_generation+1
                    WHERE analysis_run_id=%s
                """, (run['urban_run_id'],))
            return combined_visual_response()
        client.converse.side_effect = lose_lease
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'running': 1})
        self.assertTrue(result['paused'])
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM ai_observations").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM observation_evidence").fetchone()[0], 0)

    def test_new_combined_rejects_protocol_downgrade_before_fetch(self):
        from services.nova_lite_inference_service import NOVA_LITE_COMBINED_CONFIG_VERSION
        run = self.schedule_combined(self.combined_plan(count=1))
        adapter, client, worker_factory = self.combined_worker_setup()
        with scheduler_test_connection() as connection:
            connection.execute("""
                UPDATE urban_asset_analysis_jobs SET inference_config_version=%s
                WHERE analysis_run_id=%s
            """, ('gsv-static-views-v1:' + NOVA_LITE_COMBINED_CONFIG_VERSION, run['urban_run_id']))
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'failed': 1})
        adapter.fetch.assert_not_called()
        client.converse.assert_not_called()

    def test_new_combined_with_no_road_tangent_selects_no_forward_view(self):
        with scheduler_test_connection() as connection:
            connection.execute("""
                UPDATE roads SET geometry=ST_GeomFromText(
                    'MULTILINESTRING((76.983 11.03, 76.983 11.03))',4326
                ) WHERE id=%s
            """, (self.fixture.road_id,))
        plan = self.combined_plan(count=4)
        self.assertEqual(plan['forward_road_views'], 0)
        self.assertFalse(any(p.source_metadata['road_forward'] for p in plan['_payloads']))

    def test_legacy_combined_job_keeps_two_domain_protocol(self):
        from services.nova_lite_inference_service import NOVA_LITE_COMBINED_CONFIG_VERSION
        from tests.test_nova_lite_inference_service import combined_response
        run = self.schedule_combined(self.combined_plan(count=1))
        with scheduler_test_connection() as connection:
            connection.execute("""
                UPDATE urban_asset_analysis_jobs SET inference_config_version=%s
                WHERE analysis_run_id=%s
            """, ('gsv-static-views-v1:' + NOVA_LITE_COMBINED_CONFIG_VERSION, run['urban_run_id']))
            connection.execute("""
                UPDATE analysis_runs SET processing_metadata=processing_metadata - 'combined_visual_version'
                WHERE run_id=ANY(%s)
            """, ([run['urban_run_id'], run['building_run_id']],))
        adapter, client, worker_factory = self.combined_worker_setup()
        client.converse.return_value = combined_response()
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'completed': 1})
        self.assertEqual(client.converse.call_count, 1)
        self.assertEqual(list_urban_visual_analysis(connection_factory=scheduler_test_connection)['views'], [])

    def test_visual_refetch_preserves_pilot_results_and_attempts_each_view_once(self):
        run = self.schedule_combined(self.combined_plan())
        adapter, client, worker_factory = self.combined_worker_setup()
        execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        plan = plan_urban_visual_refetch(
            run['urban_run_id'], self.authorization,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        self.assertEqual(plan['new_image_requests'], 2)
        self.assertLessEqual(plan['forward_road_views'], 1)
        visual = schedule_urban_visual_refetch(
            run['urban_run_id'], self.authorization, 'test-owner', plan['plan_id'], 2,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        client.converse.return_value = {
            'stopReason': 'tool_use', 'output': {'message': {'content': [{'toolUse': {
                'name': 'report_urban_visual_analysis',
                'input': {
                    'road': {'status': 'unknown', 'material': 'unknown', 'evidence': ''},
                    'findings': [{
                        'category': 'accessibility', 'feature': 'footpath',
                        'status': 'visible', 'description': 'Visible footpath',
                        'recommendation': '', 'confidence': .8,
                        'bbox_1000': [100, 500, 300, 900],
                    }, {
                        'category': 'accessibility', 'feature': 'footpath',
                        'status': 'visible', 'description': 'Invalid box',
                        'recommendation': '', 'confidence': .8,
                        'bbox_1000': [300, 500, 100, 900],
                    }],
                },
            }}]}},
        }
        adapter.reset_mock()
        client.reset_mock()
        for _ in range(2):
            execute_urban_visual_refetch(
                visual['run_id'], connection_factory=scheduler_test_connection,
                adapter_factory=lambda: adapter, worker_factory=worker_factory,
            )
        self.assertEqual(adapter.fetch.call_count, 2)
        self.assertEqual(client.converse.call_count, 2)
        with scheduler_test_connection() as connection:
            rows = connection.execute(
                """SELECT object_type,count(*) FROM ai_observations
                   GROUP BY object_type ORDER BY object_type"""
            ).fetchall()
            self.assertEqual(dict(rows), {
                'building': 2, 'road_sign': 2, 'urban_visual_analysis': 2,
            })
            results = connection.execute(
                """SELECT status,result_metadata->'analysis'->'road'->>'status',
                          source_metadata->>'visual_refetch_of_job_id'
                   FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s""",
                (visual['run_id'],),
            ).fetchall()
            self.assertTrue(all(status == 'completed' and road == 'unknown' and source
                                for status, road, source in results))
            roads_by_job = dict(connection.execute(
                "SELECT job_id, road_id FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s",
                (visual['run_id'],),
            ).fetchall())
            self.assertTrue(all(road_id is not None for road_id in roads_by_job.values()))
            connection.execute(
                """UPDATE ai_observations SET metadata=metadata || '{"observation_set":"old"}'::jsonb
                   WHERE observation_id=(SELECT MIN(observation_id) FROM ai_observations
                                         WHERE object_type='urban_visual_analysis')"""
            )
        result = list_urban_visual_analysis(connection_factory=scheduler_test_connection)
        self.assertEqual(result['run_id'], visual['run_id'])
        self.assertEqual(len(result['views']), 4)
        self.assertEqual(
            {view['job_id']: view['road_id'] for view in result['views']
             if view['job_id'] in roads_by_job},
            roads_by_job,
        )
        self.assertEqual(sum(len(view['findings']) for view in result['views']), 1)
        self.assertEqual(sum(view['rejected_findings_count'] for view in result['views']), 2)
        self.schedule_combined(self.combined_plan(count=1))
        self.assertEqual(
            list_urban_visual_analysis(connection_factory=scheduler_test_connection)['run_id'],
            visual['run_id'],
        )

    def test_visual_refetch_stops_after_consecutive_inference_failures(self):
        run = self.schedule_combined(self.combined_plan(count=4))
        adapter, _, worker_factory = self.combined_worker_setup()
        execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        plan = plan_urban_visual_refetch(
            run['urban_run_id'], self.authorization,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        visual = schedule_urban_visual_refetch(
            run['urban_run_id'], self.authorization, 'test-owner', plan['plan_id'], 4,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        failing_worker = Mock()
        failing_worker.run_one.return_value = SimpleNamespace(
            status='failed', reason_code='inference_failure',
        )
        execute_urban_visual_refetch(
            visual['run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=lambda *args, **kwargs: failing_worker,
        )
        self.assertEqual(failing_worker.run_one.call_count, 3)
        failing_worker.reset_mock()
        execute_urban_visual_refetch(
            visual['run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=lambda *args, **kwargs: failing_worker,
            max_new_attempts=1,
        )
        self.assertEqual(failing_worker.run_one.call_count, 1)

    def test_visual_refetch_rejects_changed_view_before_fetch(self):
        run = self.schedule_combined(self.combined_plan())
        adapter, _, worker_factory = self.combined_worker_setup()
        execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        plan = plan_urban_visual_refetch(
            run['urban_run_id'], self.authorization,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        with self.assertRaises(AreaBatchError):
            schedule_urban_visual_refetch(
                run['urban_run_id'], self.authorization, 'test-owner', plan['plan_id'], 1,
                connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
            )
        visual = schedule_urban_visual_refetch(
            run['urban_run_id'], self.authorization, 'test-owner', plan['plan_id'], 2,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        with scheduler_test_connection() as connection:
            connection.execute(
                """UPDATE urban_asset_analysis_jobs SET heading=(heading+10)::int %% 360
                   WHERE job_id=(SELECT MIN(job_id) FROM urban_asset_analysis_jobs
                                 WHERE analysis_run_id=%s)""", (visual['run_id'],),
            )
        adapter.reset_mock()
        execute_urban_visual_refetch(
            visual['run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        adapter.fetch.assert_not_called()
        with scheduler_test_connection() as connection:
            statuses = dict(connection.execute(
                "SELECT status,COUNT(*) FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s GROUP BY status",
                (visual['run_id'],),
            ).fetchall())
        self.assertEqual(statuses, {'failed': 1, 'pending': 1})

    def test_visual_refetch_reserves_a_new_ledger_entry_without_retrying_it(self):
        run = self.schedule_combined(self.combined_plan(count=1))
        adapter, _, worker_factory = self.combined_worker_setup()
        execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        register_authorization_quota(
            self.authorization.source_provider, self.authorization.reference, 40,
            self.authorization.expires_at, connection_factory=scheduler_test_connection,
        )
        with scheduler_test_connection() as connection:
            original = connection.execute(
                """SELECT job_id,source_image_identifier,view_identifier
                   FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s""",
                (run['urban_run_id'],),
            ).fetchone()
        retrieval, created = reserve_image_request(
            self.authorization.source_provider, self.authorization.reference,
            original[1], original[2], analysis_job_id=original[0],
            connection_factory=scheduler_test_connection,
        )
        self.assertTrue(created)
        mark_retrieval_consumed(retrieval.retrieval_id, connection_factory=scheduler_test_connection)
        plan = plan_urban_visual_refetch(
            run['urban_run_id'], self.authorization,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        visual = schedule_urban_visual_refetch(
            run['urban_run_id'], self.authorization, 'test-owner', plan['plan_id'], 1,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        with scheduler_test_connection() as connection:
            refetch = connection.execute(
                """SELECT job_id,source_image_identifier,view_identifier
                   FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s""",
                (visual['run_id'],),
            ).fetchone()
        with self.assertRaises(ImageryPhysicalDuplicateError):
            reserve_image_request(
                self.authorization.source_provider, self.authorization.reference,
                refetch[1], refetch[2], analysis_job_id=refetch[0],
                require_fresh_physical_view=True, connection_factory=scheduler_test_connection,
            )
        reservation, created = reserve_image_request(
            self.authorization.source_provider, self.authorization.reference,
            refetch[1], refetch[2], analysis_job_id=refetch[0],
            connection_factory=scheduler_test_connection,
        )
        self.assertTrue(created)
        mark_retrieval_consumed(reservation.retrieval_id, connection_factory=scheduler_test_connection)
        repeated, created = reserve_image_request(
            self.authorization.source_provider, self.authorization.reference,
            refetch[1], refetch[2], analysis_job_id=refetch[0],
            connection_factory=scheduler_test_connection,
        )
        self.assertFalse(created)
        self.assertEqual(repeated.retrieval_id, reservation.retrieval_id)
        quota = get_quota_status(
            self.authorization.source_provider, self.authorization.reference,
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual((quota.consumed_requests, quota.reserved_requests), (2, 0))

    def test_visual_refetch_rolls_back_findings_if_persistence_fails(self):
        run = self.schedule_combined(self.combined_plan(count=1))
        adapter, client, worker_factory = self.combined_worker_setup()
        execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        plan = plan_urban_visual_refetch(
            run['urban_run_id'], self.authorization,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        visual = schedule_urban_visual_refetch(
            run['urban_run_id'], self.authorization, 'test-owner', plan['plan_id'], 1,
            connection_factory=scheduler_test_connection, scope_validator=lambda *_: None,
        )
        client.converse.return_value = {
            'stopReason': 'tool_use', 'output': {'message': {'content': [{'toolUse': {
                'name': 'report_urban_visual_analysis',
                'input': {
                    'road': {'status': 'unknown', 'material': 'unknown', 'evidence': ''},
                    'findings': [{
                        'category': 'accessibility', 'feature': 'footpath',
                        'status': 'visible', 'description': 'Visible footpath',
                        'recommendation': '', 'confidence': .8,
                        'bbox_1000': [100, 500, 300, 900],
                    }],
                },
            }}]}},
        }
        with scheduler_test_connection() as connection:
            connection.execute("""
                ALTER TABLE urban_observations ADD CONSTRAINT reject_visual_fixture
                CHECK (asset_type <> 'urban_visual_analysis')
            """)
        try:
            execute_urban_visual_refetch(
                visual['run_id'], connection_factory=scheduler_test_connection,
                adapter_factory=lambda: adapter, worker_factory=worker_factory,
            )
            with scheduler_test_connection() as connection:
                count = connection.execute(
                    "SELECT COUNT(*) FROM ai_observations WHERE run_id=%s", (visual['run_id'],),
                ).fetchone()[0]
                status = connection.execute(
                    "SELECT status FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s",
                    (visual['run_id'],),
                ).fetchone()[0]
            self.assertEqual((count, status), (0, 'failed'))
        finally:
            with scheduler_test_connection() as connection:
                connection.execute("ALTER TABLE urban_observations DROP CONSTRAINT reject_visual_fixture")

    def test_combined_rolls_back_both_domains_and_stops_after_first_failure(self):
        run = self.schedule_combined(self.combined_plan())
        adapter, client, worker_factory = self.combined_worker_setup()
        with scheduler_test_connection() as connection:
            connection.execute("""
                ALTER TABLE building_observations ADD CONSTRAINT reject_combined_fixture
                CHECK (building_use <> 'commercial')
            """)
        try:
            result = execute_combined_area_batch(
                run['urban_run_id'], connection_factory=scheduler_test_connection,
                adapter_factory=lambda: adapter, worker_factory=worker_factory,
            )
            self.assertTrue(result['paused'])
            self.assertEqual(adapter.fetch.call_count, 1)
            self.assertEqual(client.converse.call_count, 1)
            with scheduler_test_connection() as connection:
                count = connection.execute("SELECT COUNT(*) FROM ai_observations").fetchone()[0]
            self.assertEqual(count, 0)
        finally:
            with scheduler_test_connection() as connection:
                connection.execute(
                    "ALTER TABLE building_observations DROP CONSTRAINT reject_combined_fixture"
                )

    def test_combined_pause_blocks_standard_resume_and_stops_before_fetch(self):
        run = self.schedule_combined(self.combined_plan())
        pause_area_batch(
            run['building_run_id'], True, intelligence_type='building',
            connection_factory=scheduler_test_connection,
        )
        with self.assertRaises(AreaBatchError):
            pause_area_batch(run['urban_run_id'], False, connection_factory=scheduler_test_connection)
        with self.assertRaises(AreaBatchError):
            execute_area_batch(
                run['urban_run_id'], connection_factory=scheduler_test_connection,
                adapter_factory=Mock, worker_factory=Mock,
            )
        adapter = Mock()
        worker = Mock()
        result = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=lambda *_args, **_kwargs: worker,
        )
        self.assertTrue(result['paused'])
        self.assertEqual(result['statuses'], {'pending': 2})
        worker.run_one.assert_not_called()
        adapter.fetch.assert_not_called()

    def test_explicit_resume_only_processes_pending_jobs_and_keeps_failures(self):
        from tests.test_nova_lite_inference_service import combined_visual_response as combined_response
        run = self.schedule_combined(self.combined_plan(count=3))
        adapter, client, worker_factory = self.combined_worker_setup()
        invalid = combined_response()
        invalid['output']['message']['content'][0]['toolUse']['input']['buildings'][0]['air_conditioners'] = None
        client.converse.side_effect = [combined_response(), invalid, combined_response()]
        initial = execute_combined_area_batch(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(initial['statuses'], {'completed': 1, 'failed': 1, 'pending': 1})
        with self.assertRaises(AreaBatchError):
            prepare_combined_area_resume(
                run['urban_run_id'], self.authorization, 2,
                connection_factory=scheduler_test_connection,
            )
        pending = prepare_combined_area_resume(
            run['urban_run_id'], self.authorization, 1,
            connection_factory=scheduler_test_connection,
        )
        result = execute_combined_area_batch(
            run['urban_run_id'], pending_job_ids=pending,
            continue_on_inference_failure=True,
            connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'completed': 2, 'failed': 1})
        self.assertFalse(result['paused'])
        self.assertEqual(area_batch_progress(
            run['urban_run_id'], connection_factory=scheduler_test_connection,
        )['status'], 'partial')
        requested_jobs = [call.args[0].job_id for call in adapter.fetch.call_args_list]
        self.assertEqual(len(requested_jobs), 3)
        self.assertEqual(len(set(requested_jobs)), 3)
        with scheduler_test_connection() as connection:
            category = connection.execute("""
                SELECT result_metadata->'failure_diagnostic'->>'category'
                FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s AND status='failed'
            """, (run['urban_run_id'],)).fetchone()[0]
        self.assertEqual(category, 'invalid_air_conditioner_list_type')

    def test_explicit_resume_continues_after_inference_failures_but_stops_on_authorization(self):
        from tests.test_nova_lite_inference_service import combined_visual_response as combined_response
        run = self.schedule_combined(self.combined_plan(count=4))
        adapter, client, worker_factory = self.combined_worker_setup()
        invalid = combined_response()
        invalid['output']['message']['content'][0]['toolUse']['input']['buildings'][0]['air_conditioners'] = None
        client.converse.side_effect = [invalid, combined_response()]
        pending = prepare_combined_area_resume(
            run['urban_run_id'], self.authorization, 4,
            connection_factory=scheduler_test_connection,
        )
        original_fetch = adapter.fetch.side_effect
        def fetch(request, **kwargs):
            if adapter.fetch.call_count == 3:
                raise ImageryAuthorizationError('Synthetic authorization failure')
            return original_fetch(request, **kwargs)
        adapter.fetch.side_effect = fetch
        result = execute_combined_area_batch(
            run['urban_run_id'], pending_job_ids=pending,
            continue_on_inference_failure=True,
            connection_factory=scheduler_test_connection,
            adapter_factory=lambda: adapter, worker_factory=worker_factory,
        )
        self.assertEqual(result['statuses'], {'completed': 1, 'failed': 1, 'skipped': 1, 'pending': 1})
        self.assertTrue(result['paused'])
        self.assertEqual(adapter.fetch.call_count, 3)
        self.assertEqual(client.converse.call_count, 2)

    def test_fresh_guard_blocks_same_physical_view_under_another_identifier(self):
        from services.urban_asset_analysis_service import create_or_get_analysis_job
        plan = self.plan()
        run = self.schedule(plan)
        first_payload = plan['_payloads'][0]
        with scheduler_test_connection() as connection:
            model_id = connection.execute(
                "SELECT model_id FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s ORDER BY job_id LIMIT 1",
                (run['run_id'],),
            ).fetchone()[0]
            first_job = connection.execute(
                "SELECT job_id FROM urban_asset_analysis_jobs WHERE analysis_run_id=%s ORDER BY job_id LIMIT 1",
                (run['run_id'],),
            ).fetchone()[0]
        alternate, created = create_or_get_analysis_job(
            first_payload.model_copy(update={
                'analysis_run_id': run['run_id'], 'model_id': model_id,
                'view_identifier': 'alternate-view-id',
            }), connection_factory=scheduler_test_connection,
        )
        self.assertTrue(created)
        register_authorization_quota(
            first_payload.source_provider, self.authorization.reference, 40,
            self.authorization.expires_at, connection_factory=scheduler_test_connection,
        )
        reserve_image_request(
            first_payload.source_provider, self.authorization.reference,
            first_payload.source_image_identifier, first_payload.view_identifier,
            analysis_job_id=first_job, connection_factory=scheduler_test_connection,
        )
        with self.assertRaises(ImageryPhysicalDuplicateError):
            reserve_image_request(
                first_payload.source_provider, self.authorization.reference,
                first_payload.source_image_identifier, 'alternate-view-id',
                analysis_job_id=alternate['job_id'], require_fresh_physical_view=True,
                connection_factory=scheduler_test_connection,
            )

    def test_building_area_uses_separate_views_and_only_nova_as_primary_model(self):
        from services.street_batch_analysis_service import StreetBatchModel

        model = StreetBatchModel(
            name='nova-lite-building',
            version='amazon.nova-lite-v1:0',
            artifact_sha256=hashlib.sha256(b'nova-lite-building-test-identity').hexdigest(),
            provider='amazon-bedrock',
            model_type='vision_language',
        )
        plan = plan_area_batch(
            self.authorization,
            model,
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
            scope_validator=lambda *_: None,
        )
        self.assertEqual(plan['intelligence_type'], 'building')
        self.assertEqual(plan['new_image_requests'], 8)
        self.assertEqual({view.heading for view in plan['_payloads']}, {0, 90, 180, 270})
        self.assertTrue(all(
            view.inference_config_version.startswith('gsv-building-cardinal-v1:')
            for view in plan['_payloads']
        ))

        building_run = schedule_area_batch(
            self.authorization,
            model,
            'test-owner',
            plan['plan_id'],
            40,
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
            scope_validator=lambda *_: None,
        )
        urban_run = self.schedule()
        self.assertNotEqual(building_run['run_id'], urban_run['run_id'])
        with scheduler_test_connection() as connection:
            run_type = connection.execute(
                'SELECT intelligence_type FROM analysis_runs WHERE run_id=%s',
                (building_run['run_id'],),
            ).fetchone()[0]
            roles = connection.execute(
                """SELECT model.model_name, run_model.model_role
                   FROM analysis_run_models run_model
                   JOIN ai_models model USING(model_id)
                   WHERE run_model.run_id=%s""",
                (building_run['run_id'],),
            ).fetchall()
        self.assertEqual(run_type, 'building')
        self.assertEqual(len(roles), 1)
        self.assertEqual(roles[0][0], 'nova-lite-building')
        self.assertEqual(roles[0][1], 'primary')
        self.assertEqual(
            area_batch_progress(
                building_run['run_id'],
                intelligence_type='building',
                connection_factory=scheduler_test_connection,
            )['total_viewpoints'],
            8,
        )

    def test_preview_is_read_only_and_four_directions_and_idempotent(self):
        plan = self.plan()
        self.assertEqual(plan['known_eligible_panoramas'], 2)
        self.assertEqual(plan['new_image_requests'], 8)
        self.assertEqual({view.heading for view in plan['_payloads']}, {0,90,180,270})
        self.assertNotIn('_payloads', public_plan(plan))
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM analysis_runs').fetchone()[0], 0)
        run = self.schedule(plan)
        self.assertEqual(self.schedule(plan)['run_id'],run['run_id'])
        self.assertEqual(self.plan()['new_image_requests'],0)
        self.assertEqual(self.plan()['reused_viewpoints'],8)
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM imagery_retrieval_ledger').fetchone()[0],0)

    def test_budget_and_changed_preview_reject_without_jobs(self):
        with self.assertRaises(AreaBatchError): self.schedule(budget=1)
        with self.assertRaises(AreaBatchError): self.schedule({**self.plan(),'plan_id':'0'*64})
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM urban_asset_analysis_jobs').fetchone()[0],0)

    def test_quota_exhaustion_blocks_scheduling(self):
        self.authorization = self.fixture.authorization(maximum_images=1)
        self.assertFalse(self.plan()['can_schedule'])
        with self.assertRaises(AreaBatchError): self.schedule()

    def test_preview_uses_updated_authorization_limit_without_mutating_quota(self):
        register_authorization_quota(
            'google_street_view_static_api',
            self.authorization.reference,
            40,
            self.authorization.expires_at,
            connection_factory=scheduler_test_connection,
        )
        with scheduler_test_connection() as connection:
            connection.execute(
                """UPDATE imagery_authorization_quotas
                   SET maximum_image_count=1
                   WHERE source_provider=%s AND authorization_reference=%s""",
                ('google_street_view_static_api', self.authorization.reference),
            )

        plan = self.plan()
        self.assertEqual(plan['remaining_quota'], 40)
        self.assertTrue(plan['can_schedule'])
        with scheduler_test_connection() as connection:
            self.assertEqual(
                connection.execute(
                    """SELECT maximum_image_count FROM imagery_authorization_quotas
                       WHERE source_provider=%s AND authorization_reference=%s""",
                    ('google_street_view_static_api', self.authorization.reference),
                ).fetchone()[0],
                1,
            )

        run = self.schedule(plan)
        self.assertTrue(run['created'])
        with scheduler_test_connection() as connection:
            self.assertEqual(
                connection.execute(
                    """SELECT maximum_image_count FROM imagery_authorization_quotas
                       WHERE source_provider=%s AND authorization_reference=%s""",
                    ('google_street_view_static_api', self.authorization.reference),
                ).fetchone()[0],
                8,
            )

    def test_permission_failure_pauses_without_consuming_remaining_views(self):
        run = self.schedule()
        adapter = Mock()
        adapter.fetch.side_effect = ImageryAuthorizationError('Synthetic rejection')
        execute_area_batch(run['run_id'],connection_factory=scheduler_test_connection,adapter_factory=lambda:adapter)
        self.assertEqual(adapter.fetch.call_count,1)
        progress = area_batch_progress(run['run_id'],connection_factory=scheduler_test_connection)
        self.assertEqual(progress['status'],'paused')
        self.assertEqual(progress['pending_viewpoints'],7)

    def test_overall_unique_count_is_not_sum_of_street_counts(self):
        run = self.schedule()
        with scheduler_test_connection() as connection:
            jobs=connection.execute('SELECT job_id,model_id FROM urban_asset_analysis_jobs ORDER BY job_id LIMIT 2').fetchall()
            asset=connection.execute("INSERT INTO canonical_objects(object_type) VALUES('street_light') RETURNING canonical_object_id").fetchone()[0]
            connection.execute('UPDATE urban_asset_analysis_jobs SET street_id=NULL WHERE job_id=%s',(jobs[1][0],))
            for index,(job,model) in enumerate(jobs):
                connection.execute("""
                    INSERT INTO ai_observations(run_id,intelligence_type,object_type,street_id,road_id,geom,
                        confidence,model_id,canonical_object_id,review_status,metadata)
                    VALUES(%s,'urban','street_light',%s,%s,ST_SetSRID(ST_MakePoint(76.983,11.03),4326),
                        .95,%s,%s,'human_verified',jsonb_build_object('analysis_job_id',%s::bigint))
                """,(run['run_id'], self.fixture.street_id if index==0 else None,self.fixture.road_id,model,asset,job))
        progress=area_batch_progress(run['run_id'],connection_factory=scheduler_test_connection)
        self.assertEqual(progress['verified_unique_counts'],{'street_light':1})
        self.assertEqual(sum(street['verified_unique_counts'].get('street_light',0) for street in progress['streets']),2)

    def test_cache_only_panorama_and_unresolved_road_are_included(self):
        with scheduler_test_connection() as connection:
            road = connection.execute("INSERT INTO roads(source_id,name,highway,geometry) VALUES(88002,'Cache Test Road','residential',ST_GeomFromText('MULTILINESTRING((76.98 11.031,76.99 11.031))',4326)) RETURNING id").fetchone()[0]
            for pano, lng, lat in [('cache-only',76.985,11.031),('outside',0,0)]:
                connection.execute("INSERT INTO streetview_location_cache(road_id,clicked_geometry,panorama_id,panorama_geometry,availability,status_detail) VALUES(%s,ST_SetSRID(ST_MakePoint(%s,%s),4326),%s,ST_SetSRID(ST_MakePoint(%s,%s),4326),'available','OK')",(road,lng,lat,pano,lng,lat))
        plan = self.plan()
        self.assertEqual(plan['known_eligible_panoramas'],3)
        self.assertEqual(plan['unresolved_street_panoramas'],1)
        run = self.schedule(plan)
        progress = area_batch_progress(run['run_id'],connection_factory=scheduler_test_connection)
        self.assertEqual(len(progress['streets']),2)

    def test_worker_only_claims_requested_jobs_and_pause_preserves_pending(self):
        run = self.schedule()
        self.assertIsNone(claim_next_analysis_job('empty-scope',job_ids=[],connection_factory=scheduler_test_connection))
        pause_area_batch(run['run_id'],True,connection_factory=scheduler_test_connection)
        self.assertIsNone(claim_next_analysis_job('global-worker',connection_factory=scheduler_test_connection))
        worker_factory = Mock()
        execute_area_batch(run['run_id'],connection_factory=scheduler_test_connection,adapter_factory=Mock,worker_factory=worker_factory)
        worker_factory.return_value.run_one.assert_not_called()
        progress = area_batch_progress(run['run_id'],connection_factory=scheduler_test_connection)
        self.assertEqual(progress['status'],'paused')
        self.assertEqual(progress['pending_viewpoints'],8)

    def test_building_area_execution_runs_two_workers_concurrently(self):
        from services.street_batch_analysis_service import StreetBatchModel

        model = StreetBatchModel(
            name='nova-lite-building',
            version='amazon.nova-lite-v1:0',
            artifact_sha256=hashlib.sha256(b'nova-lite-building-concurrency-test').hexdigest(),
            provider='amazon-bedrock',
            model_type='vision_language',
        )
        plan = plan_area_batch(
            self.authorization,
            model,
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
            scope_validator=lambda *_: None,
        )
        run = schedule_area_batch(
            self.authorization,
            model,
            'test-owner',
            plan['plan_id'],
            40,
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
            scope_validator=lambda *_: None,
        )
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        peak = 0
        worker_calls = {}

        class Worker:
            def __init__(self, worker_id):
                self.worker_id = worker_id
                worker_calls[worker_id] = 0

            def run_one(self, *, job_ids):
                nonlocal active, peak
                self.assert_scope(job_ids)
                if worker_calls[self.worker_id]:
                    return SimpleNamespace(status='idle', reason_code=None)
                worker_calls[self.worker_id] += 1
                with lock:
                    active += 1
                    peak = max(peak, active)
                barrier.wait(timeout=5)
                with lock:
                    active -= 1
                return SimpleNamespace(status='completed', reason_code=None)

            @staticmethod
            def assert_scope(job_ids):
                if len(job_ids) != 8:
                    raise AssertionError('Worker received jobs outside its area batch')

        execute_area_batch(
            run['run_id'],
            intelligence_type='building',
            concurrency=2,
            connection_factory=scheduler_test_connection,
            adapter_factory=Mock,
            worker_factory=lambda worker_id, *_args, **_kwargs: Worker(worker_id),
        )

        self.assertEqual(peak, 2)
        self.assertEqual(len(worker_calls), 2)

    def test_building_run_can_continue_after_inference_failure_when_explicitly_enabled(self):
        from services.street_batch_analysis_service import StreetBatchModel

        model = StreetBatchModel(
            name='nova-lite-building',
            version='amazon.nova-lite-v1:0',
            artifact_sha256=hashlib.sha256(b'nova-lite-building-failure-continuation').hexdigest(),
            provider='amazon-bedrock',
            model_type='vision_language',
        )
        plan = plan_area_batch(
            self.authorization,
            model,
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
            scope_validator=lambda *_: None,
        )
        run = schedule_area_batch(
            self.authorization,
            model,
            'test-owner',
            plan['plan_id'],
            40,
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
            scope_validator=lambda *_: None,
        )

        class Worker:
            def __init__(self):
                self.calls = 0

            def run_one(self, *, job_ids):
                self.calls += 1
                if self.calls == 1:
                    return SimpleNamespace(status='failed', reason_code='inference_failure')
                return SimpleNamespace(status='idle', reason_code=None)

        worker = Worker()
        execute_area_batch(
            run['run_id'],
            intelligence_type='building',
            concurrency=1,
            continue_on_inference_failure=True,
            connection_factory=scheduler_test_connection,
            adapter_factory=Mock,
            worker_factory=lambda *_args, **_kwargs: worker,
        )

        progress = area_batch_progress(
            run['run_id'],
            intelligence_type='building',
            connection_factory=scheduler_test_connection,
        )
        self.assertEqual(worker.calls, 2)
        self.assertEqual(progress['status'], 'pending')
        self.assertEqual(progress['pending_viewpoints'], 8)

    def test_mocked_execution_street_and_overall_counts_and_review(self):
        run = self.schedule()
        buffer = io.BytesIO()
        Image.new('RGB',(640,640)).save(buffer,format='PNG')
        pixels = buffer.getvalue()
        adapter = Mock()
        def fetch(request, **_):
            return AuthorizedImage(pixels=pixels,content_type='image/png',source_provider=request.source_provider,
                source_image_identifier=request.source_image_identifier,view_identifier=request.view_identifier,
                evidence_source_type='streetview',panorama_id=request.source_image_identifier,
                camera_location=request.camera_location,heading=request.heading,pitch=request.pitch,
                field_of_view=request.field_of_view,width=640,height=640,authorization=self.authorization)
        adapter.fetch.side_effect=fetch
        class Inference(fixtures.MockInference):
            def infer(self,*args):
                result=super().infer(*args)
                result['image'].update(width=640,height=640,sha256=hashlib.sha256(pixels).hexdigest())
                result['detections'][0]['bbox_normalized']={'x1':8/640,'y1':4/640,'x2':28/640,'y2':20/640}
                return result
        def worker_factory(*args,**kwargs):
            return UrbanAssetBatchWorker(
                *args, **kwargs,
                inference_service_factory=Inference,
                nova_lite_service_factory=fixtures.MockNovaLiteInference,
            )
        execute_area_batch(run['run_id'],connection_factory=scheduler_test_connection,adapter_factory=lambda:adapter,worker_factory=worker_factory)
        progress=area_batch_progress(run['run_id'],connection_factory=scheduler_test_connection)
        self.assertEqual(progress['status'],'completed')
        self.assertEqual(adapter.fetch.call_count,8)
        self.assertEqual(progress['raw_counts'],{'street_light':8})
        self.assertEqual(
            progress['model_raw_counts']['yolo11m-urban-assets'],
            {'street_light':8},
        )
        self.assertEqual(progress['streets'][0]['raw_counts'],{'street_light':8})
        self.assertEqual(progress['verified_unique_counts'],{})
        queue=review_queue(run['run_id'],connection_factory=scheduler_test_connection)
        ids=[item['observation_id'] for item in queue['observations']]
        confirm_asset_identity(run['run_id'],ids,'reviewer','Synthetic repeated asset',connection_factory=scheduler_test_connection)
        progress=area_batch_progress(run['run_id'],connection_factory=scheduler_test_connection)
        self.assertEqual(progress['verified_unique_counts'],{'street_light':1})
        execute_area_batch(run['run_id'],connection_factory=scheduler_test_connection,adapter_factory=lambda:adapter,worker_factory=worker_factory)
        self.assertEqual(adapter.fetch.call_count,8)


class AreaRouteSecurityTests(unittest.TestCase):
    def test_combined_resume_requires_explicit_budget_and_confirmation(self):
        fixture = auth_fixtures.AnalysisSessionRouteTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        url = '/intelligence/urban-assets/area-batches/combined/9/resume'
        payload = {'approved_remaining_images': 3, 'confirm_billable_requests': True,
                   'continue_after_inference_failures': True}
        self.assertEqual(fixture.client.post(url, json=payload).status_code, 401)
        csrf = fixture.create_session()
        headers = {'Origin': 'http://localhost:5173'}
        self.assertEqual(fixture.client.post(url, json=payload, headers=headers).status_code, 403)
        headers['X-SV360-CSRF-Token'] = csrf
        self.assertEqual(fixture.client.post(url, json={
            **payload, 'continue_after_inference_failures': False,
        }, headers=headers).status_code, 422)
        with (
            patch('routers.area_analysis.require_analysis_run_access'),
            patch('routers.area_analysis.GoogleStreetViewAdapterSettings.from_environment',
                  return_value=Mock(enabled=True, allow_image_retrieval=True, api_key='test-only')),
            patch('routers.area_analysis.NovaLiteInferenceService'),
            patch('routers.area_analysis.load_configured_google_authorization'),
            patch('routers.area_analysis.prepare_combined_area_resume', return_value=[101, 102, 103]),
            patch('routers.area_analysis.execute_combined_area_batch') as execute,
            patch('routers.area_analysis.audit_analysis_event'),
        ):
            response = fixture.client.post(url, json=payload, headers=headers)
        self.assertEqual(response.status_code, 200)
        execute.assert_called_once_with(9, pending_job_ids=[101, 102, 103], continue_on_inference_failure=True)

    def test_combined_start_requires_session_csrf_and_explicit_confirmation(self):
        fixture = auth_fixtures.AnalysisSessionRouteTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        url = '/intelligence/urban-assets/area-batches/combined'
        payload = {'plan_id': '0' * 64, 'image_count': 2, 'confirm_billable_requests': True}
        self.assertEqual(fixture.client.post(url, json=payload).status_code, 401)
        csrf = fixture.create_session()
        headers = {'Origin': 'http://localhost:5173'}
        self.assertEqual(fixture.client.post(url, json=payload, headers=headers).status_code, 403)
        headers['X-SV360-CSRF-Token'] = csrf
        self.assertEqual(
            fixture.client.post(url, json={**payload, 'confirm_billable_requests': False}, headers=headers).status_code,
            422,
        )
        with (
            patch('routers.area_analysis.GoogleStreetViewAdapterSettings.from_environment',
                  return_value=Mock(enabled=True, allow_image_retrieval=True, api_key='test-only')),
            patch('routers.area_analysis.NovaLiteInferenceService'),
            patch('routers.area_analysis.load_configured_google_authorization'),
            patch('routers.area_analysis.StreetBatchModel.from_environment'),
            patch('routers.area_analysis.schedule_combined_area_batch',
                  return_value={'urban_run_id': 9, 'building_run_id': 10}),
            patch('routers.area_analysis.execute_combined_area_batch') as execute,
            patch('routers.area_analysis.audit_analysis_event'),
        ):
            response = fixture.client.post(url, json=payload, headers=headers)
        self.assertEqual(response.status_code, 200)
        execute.assert_called_once_with(9)

    def test_alternate_start_requires_explicit_mode_and_continues_on_inference_errors(self):
        fixture = auth_fixtures.AnalysisSessionRouteTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        csrf = fixture.create_session()
        headers = {
            'Origin': 'http://localhost:5173',
            'X-SV360-CSRF-Token': csrf,
        }
        payload = {
            'plan_id': '0' * 64, 'image_count': 2,
            'confirm_billable_requests': True, 'view_mode': 'alternate',
            'continue_after_inference_failures': True,
        }
        with (
            patch('routers.area_analysis.GoogleStreetViewAdapterSettings.from_environment',
                  return_value=Mock(enabled=True, allow_image_retrieval=True, api_key='test-only')),
            patch('routers.area_analysis.NovaLiteInferenceService'),
            patch('routers.area_analysis.load_configured_google_authorization'),
            patch('routers.area_analysis.StreetBatchModel.from_environment'),
            patch('routers.area_analysis.schedule_combined_area_batch',
                  return_value={'urban_run_id': 9, 'building_run_id': 10}) as schedule,
            patch('routers.area_analysis.execute_combined_area_batch') as execute,
            patch('routers.area_analysis.audit_analysis_event'),
        ):
            response = fixture.client.post(
                '/intelligence/urban-assets/area-batches/combined',
                json=payload, headers=headers,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(schedule.call_args.kwargs['view_mode'], 'alternate')
        execute.assert_called_once_with(9, continue_on_inference_failure=True)

    def test_missing_model_is_rejected_before_scheduling(self):
        from routers.area_analysis import require_live_configuration
        from services.urban_asset_inference_service import ModelArtifactError
        from fastapi import HTTPException
        with patch('routers.area_analysis.GoogleStreetViewAdapterSettings.from_environment', return_value=Mock(enabled=True,allow_image_retrieval=True,api_key='test-only')), patch('routers.area_analysis.inference_is_enabled',return_value=True), patch('routers.area_analysis.get_urban_asset_inference_service') as service:
            service.return_value.get_model.side_effect=ModelArtifactError('Synthetic missing model')
            with self.assertRaises(HTTPException) as error:
                require_live_configuration()
            self.assertEqual(error.exception.status_code,503)

    def test_requires_auth_csrf_and_explicit_budget_then_mocked_background(self):
        fixture=auth_fixtures.AnalysisSessionRouteTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        url='/intelligence/urban-assets/area-batches'
        payload={'plan_id':'0'*64,'approved_image_budget':8,'confirm_billable_requests':True}
        self.assertEqual(fixture.client.post(url,json=payload).status_code,401)
        csrf=fixture.create_session()
        self.assertEqual(fixture.client.post(url,json=payload,headers={'Origin':'http://localhost:5173'}).status_code,403)
        with patch('routers.area_analysis.require_live_configuration'), patch('routers.area_analysis.load_configured_google_authorization'), patch('routers.area_analysis.StreetBatchModel.from_environment'), patch('routers.area_analysis.schedule_area_batch',return_value={'run_id':9,'created':True}), patch('routers.area_analysis.execute_area_batch') as execute:
            response=fixture.client.post(url,json=payload,headers={'Origin':'http://localhost:5173','X-SV360-CSRF-Token':csrf})
            self.assertEqual(response.status_code,200)
            execute.assert_called_once_with(9)

    def test_building_area_route_requires_auth_and_csrf_and_uses_building_worker(self):
        fixture=auth_fixtures.AnalysisSessionRouteTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        url='/intelligence/buildings/area-batches'
        payload={'plan_id':'0'*64,'approved_image_budget':8,'confirm_billable_requests':True}
        self.assertEqual(fixture.client.post(url,json=payload).status_code,401)
        csrf=fixture.create_session()
        headers={'Origin':'http://localhost:5173'}
        self.assertEqual(fixture.client.post(url,json=payload,headers=headers).status_code,403)
        headers['X-SV360-CSRF-Token']=csrf
        with patch('routers.area_analysis.require_building_live_configuration'), \
             patch('routers.area_analysis.load_configured_google_authorization'), \
             patch('routers.area_analysis.StreetBatchModel.building_from_environment'), \
             patch('routers.area_analysis.schedule_area_batch',return_value={'run_id':19,'created':True}) as schedule, \
             patch('routers.area_analysis.claim_analysis_run_access'), \
             patch('routers.area_analysis.execute_area_batch') as execute, \
             patch('routers.area_analysis.audit_analysis_event'):
            response=fixture.client.post(url,json=payload,headers=headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(schedule.call_args.kwargs['intelligence_type'],'building')
        execute.assert_called_once_with(19,intelligence_type='building')
