import hashlib
import io
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image
from fastapi.testclient import TestClient

from main import app
from tests import test_street_batch_analysis as fixtures
from tests import test_analysis_session_auth as auth_fixtures
from tests.scheduler_postgis_harness import TEST_DATABASE_ENV, EXPECTED_TEST_DATABASE, scheduler_test_connection
from services.area_batch_analysis_service import (plan_area_batch, public_plan, schedule_area_batch,
    area_batch_progress, execute_area_batch, pause_area_batch, AreaBatchError)
from services.asset_identity_review_service import review_queue, confirm_asset_identity
from services.urban_asset_analysis_service import UrbanAssetBatchWorker, claim_next_analysis_job
from services.imagery_quota_service import register_authorization_quota
from schemas.urban_asset_analysis import AuthorizedImage
from services.authorized_imagery_service import ImageryAuthorizationError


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
