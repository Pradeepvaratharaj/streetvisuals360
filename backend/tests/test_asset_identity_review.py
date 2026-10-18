import os
import unittest
import copy
import math
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi import HTTPException

from schemas.street_batch_analysis import StreetBatchScheduleRequest
from services.asset_identity_review_service import confirm_asset_identity, review_queue, possible_duplicate_pairs
from tests import test_analysis_session_auth as auth_fixtures
from services.ai_observation_service import count_urban_asset_observations, list_urban_asset_observations
from tests import test_street_batch_analysis as fixtures
from tests.scheduler_postgis_harness import TEST_DATABASE_ENV, EXPECTED_TEST_DATABASE, scheduler_test_connection


class FourDirectionContractTests(unittest.TestCase):
    def test_browser_batch_default_is_four(self):
        self.assertEqual(StreetBatchScheduleRequest(
            street_id='example', confirm_billable_inference=True,
        ).max_views_per_panorama, 4)

    def test_geometry_hints_do_not_merge_and_require_class_and_direction(self):
        item = {'observation_id': 1, 'asset_type': 'street_light', 'panorama': {
            'panorama_id': 'one', 'heading': 0, 'pitch': 0, 'field_of_view': 90,
            'camera_location': {'coordinates': [76.98, 11.03]},
            'bounding_region': {'image_width': 100, 'pixels': {'x1': 45, 'x2': 55}},
        }}
        other = copy.deepcopy(item)
        other['observation_id'] = 2
        other['panorama']['heading'] = 5
        original = copy.deepcopy([item, other])
        self.assertEqual(possible_duplicate_pairs([item, other]), [[1, 2]])
        self.assertEqual([item, other], original)
        other['asset_type'] = 'dustbin'
        self.assertEqual(possible_duplicate_pairs([item, other]), [])
        other['asset_type'] = 'street_light'
        other['panorama']['heading'] = 180
        self.assertEqual(possible_duplicate_pairs([item, other]), [])
        other['panorama'] = None
        self.assertEqual(possible_duplicate_pairs([item, other]), [])

    def test_neighboring_panorama_hint_requires_forward_intersecting_bearings(self):
        left = {'observation_id': 1, 'asset_type': 'street_light', 'panorama': {
            'panorama_id': 'one', 'heading': 45, 'pitch': 0, 'field_of_view': 90,
            'camera_location': {'coordinates': [76.98, 11.03]},
            'bounding_region': {'image_width': 100, 'pixels': {'x1': 45, 'x2': 55}},
        }}
        right = copy.deepcopy(left)
        right['observation_id'] = 2
        right['panorama']['panorama_id'] = 'two'
        right['panorama']['heading'] = 315
        right['panorama']['camera_location']['coordinates'][0] += math.degrees(10 / (6371000 * math.cos(math.radians(11.03))))
        self.assertEqual(possible_duplicate_pairs([left, right]), [[1, 2]])
        right['panorama']['heading'] = 45
        self.assertEqual(possible_duplicate_pairs([left, right]), [])


class AssetReviewSecurityTests(unittest.TestCase):
    def test_authentication_csrf_and_owner_checks(self):
        fixture = auth_fixtures.AnalysisSessionRouteTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        url = '/intelligence/urban-assets/street-batches/71/identity-review'
        payload = {'observation_ids': [1], 'notes': 'Compared evidence'}
        with patch('routers.intelligence.confirm_asset_identity', return_value={'asset_id': 4}) as confirm:
            self.assertEqual(fixture.client.post(url, json=payload).status_code, 401)
            csrf = fixture.create_session()
            self.assertEqual(fixture.client.post(url, json=payload, headers={'Origin': 'http://localhost:5173'}).status_code, 403)
            confirm.assert_not_called()
            with patch('routers.intelligence.require_analysis_run_access', side_effect=HTTPException(status_code=403, detail='Not your run')):
                denied = fixture.client.post(url, json=payload, headers={
                    'Origin': 'http://localhost:5173', 'X-SV360-CSRF-Token': csrf,
                })
                self.assertEqual(denied.status_code, 403)
                confirm.assert_not_called()
            with patch('routers.intelligence.require_analysis_run_access') as owner_check:
                response = fixture.client.post(url, json=payload, headers={
                    'Origin': 'http://localhost:5173', 'X-SV360-CSRF-Token': csrf,
                })
                self.assertEqual(response.status_code, 200)
                owner_check.assert_called_once()
                confirm.assert_called_once()


@unittest.skipUnless(os.getenv(TEST_DATABASE_ENV) == EXPECTED_TEST_DATABASE, 'Isolated PostGIS database required')
class AssetIdentityIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.StreetBatchAnalysisIntegrationTests.setUpClass()

    def setUp(self):
        self.fixture = fixtures.StreetBatchAnalysisIntegrationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.batch = self.fixture.schedule(configuration=self.fixture.configuration(max_views_per_panorama=4))
        self.run_id = self.batch['run_id']
        self.ids = []
        with scheduler_test_connection() as connection:
            model_id = connection.execute('SELECT model_id FROM ai_models LIMIT 1').fetchone()[0]
            for category, confidence in [('street_light', .95), ('street_light', .92), ('dustbin', .9), ('dustbin', .95)]:
                observation_id = connection.execute('''
                    INSERT INTO ai_observations
                    (run_id, intelligence_type, object_type, street_id, road_id, geom, confidence, model_id)
                    VALUES (%s, 'urban', %s, %s, %s, ST_SetSRID(ST_MakePoint(76.983,11.03),4326),%s,%s)
                    RETURNING observation_id
                ''', (self.run_id, category, self.fixture.street_id, self.fixture.road_id, confidence, model_id)).fetchone()[0]
                connection.execute('INSERT INTO urban_observations(observation_id,asset_type) VALUES (%s,%s)', (observation_id, category))
                self.ids.append(observation_id)

    def confirm(self, ids, **kwargs):
        return confirm_asset_identity(self.run_id, ids, 'test-reviewer', 'Compared saved evidence', connection_factory=scheduler_test_connection, **kwargs)

    def test_four_views_and_duplicate_request_prevention(self):
        self.assertEqual(self.batch['scheduled_viewpoints'], 8)
        again = self.fixture.schedule(configuration=self.fixture.configuration(max_views_per_panorama=4))
        self.assertFalse(again['created'])
        self.assertEqual(again['run_id'], self.run_id)

    def test_review_preserves_raw_and_shows_one_unique_marker(self):
        with patch('services.ai_observation_service.get_database_connection', scheduler_test_connection):
            self.assertEqual(count_urban_asset_observations(verified_unique=True)['total'], 0)
            result = self.confirm(self.ids[:2])
            self.assertEqual(self.confirm(self.ids[:2])['asset_id'], result['asset_id'])
            self.assertEqual(count_urban_asset_observations(verified_unique=True)['total'], 1)
            listing = list_urban_asset_observations(verified_unique=True)
            self.assertEqual(listing['total'], 1)
            self.assertEqual(len(listing['observations']), 1)
            self.assertEqual(listing['observations'][0]['observation_id'], self.ids[0])
            self.assertEqual(list_urban_asset_observations()['total'], 3)
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM ai_observations').fetchone()[0], 4)

    def test_reject_mixed_classes_and_low_dustbin_and_foreign_ids(self):
        for ids in ([self.ids[0], self.ids[3]], [self.ids[2]], [999999]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.confirm(ids)

    def test_concurrent_reviews_reuse_identity(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.confirm(self.ids[:2]), range(2)))
        self.assertEqual(results[0]['asset_id'], results[1]['asset_id'])
        with scheduler_test_connection() as connection:
            self.assertEqual(connection.execute('SELECT COUNT(*) FROM canonical_objects').fetchone()[0], 1)

    def test_queue_and_existing_asset_reuse(self):
        queue = review_queue(self.run_id, connection_factory=scheduler_test_connection)
        self.assertEqual(len(queue['observations']), 3)
        result = self.confirm([self.ids[0]])
        self.assertEqual(self.confirm([self.ids[1]], existing_asset_id=result['asset_id'])['asset_id'], result['asset_id'])
        with self.assertRaises(ValueError):
            self.confirm([self.ids[3]], existing_asset_id=result['asset_id'])

    def test_incorrect_identity_link_can_be_returned_to_review(self):
        self.confirm(self.ids[:2])
        self.confirm([self.ids[1]], return_to_review=True)
        with scheduler_test_connection() as connection:
            row = connection.execute('SELECT canonical_object_id,review_status,metadata FROM ai_observations WHERE observation_id=%s', (self.ids[1],)).fetchone()
        self.assertIsNone(row[0])
        self.assertEqual(row[1], 'needs_review')
        self.assertEqual(len(row[2]['identity_review_history']), 2)
