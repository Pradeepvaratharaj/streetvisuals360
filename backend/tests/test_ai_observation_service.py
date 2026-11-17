import unittest
from contextlib import contextmanager
from unittest.mock import patch

from database import get_database_connection
from services.ai_observation_service import (
    count_urban_asset_observations,
    get_urban_asset_observation,
    list_building_observations,
    list_urban_asset_observations,
)
from services.building_footprint_comparison_service import _USE_OVERLAY_SQL


class _EmptyCursor:
    description = ()

    def __init__(self):
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, parameters):
        self.queries.append((query, parameters))

    def fetchone(self):
        return (0,)

    def fetchall(self):
        return []


class _EmptyConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor


class BuildingObservationQueryTests(unittest.TestCase):
    def test_list_excludes_retired_observations_from_count_and_results(self):
        cursor = _EmptyCursor()

        @contextmanager
        def connection():
            yield _EmptyConnection(cursor)

        with patch(
            "services.ai_observation_service.get_database_connection",
            connection,
        ):
            result = list_building_observations("street-1")

        self.assertEqual(result["total"], 0)
        self.assertEqual(result["observations"], [])
        self.assertEqual(len(cursor.queries), 2)
        for query, parameters in cursor.queries:
            self.assertIn(
                "NOT COALESCE(observation.metadata @> "
                "'{\"retired\": true}'::jsonb, FALSE)",
                query,
            )
            self.assertEqual(parameters[0], "street-1")

    def test_area_run_observations_include_reused_jobs_from_the_saved_area_scope(self):
        cursor = _EmptyCursor()

        @contextmanager
        def connection():
            yield _EmptyConnection(cursor)

        with patch(
            "services.ai_observation_service.get_database_connection",
            connection,
        ):
            result = list_building_observations(area_run_id=534)

        self.assertEqual(result["total"], 0)
        self.assertEqual(result["observations"], [])
        self.assertEqual(len(cursor.queries), 2)
        for query, parameters in cursor.queries:
            self.assertIn("area_run.target_type = 'study_area'", query)
            self.assertIn(
                "observation.metadata->>'analysis_job_id' = ANY",
                query,
            )
            self.assertEqual(parameters[:3], [534, 534, 534])

    def test_area_run_scope_cannot_be_combined_with_street_or_run_filters(self):
        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            list_building_observations("street-1", area_run_id=534)

        with self.assertRaisesRegex(ValueError, "cannot be combined"):
            list_building_observations(area_run_id=534, run_id=529)

    def test_study_area_observations_use_the_official_boundary(self):
        cursor = _EmptyCursor()

        @contextmanager
        def connection():
            yield _EmptyConnection(cursor)

        with patch(
            "services.ai_observation_service.get_database_connection",
            connection,
        ):
            result = list_building_observations(study_area=True)

        self.assertEqual(result["total"], 0)
        self.assertEqual(result["observations"], [])
        self.assertEqual(len(cursor.queries), 2)
        for query, parameters in cursor.queries:
            self.assertIn(
                "ST_Covers(area.geometry, observation.geom)",
                query,
            )
            self.assertIn("FARMWISEAI_PROVIDED", query)
            self.assertNotIn("observation.street_id = %s", query)
        self.assertEqual(cursor.queries[0][1], [])
        self.assertEqual(cursor.queries[1][1], [500, 0])

    def test_study_area_scope_cannot_be_combined_with_street_or_run_filters(self):
        with self.assertRaisesRegex(ValueError, "study_area cannot be combined"):
            list_building_observations("street-1", study_area=True)

        with self.assertRaisesRegex(ValueError, "study_area cannot be combined"):
            list_building_observations(run_id=529, study_area=True)


class ObservationSetIntegrationTests(unittest.TestCase):
    def test_old_observations_are_hidden_and_can_be_restored(self):
        # Temporary tables isolate the test from the configured database's records.
        with get_database_connection() as connection:
            for table in (
                "ai_observations", "urban_observations", "building_observations",
                "ai_models", "analysis_runs", "canonical_objects",
                "observation_evidence", "open_building_footprints",
            ):
                connection.execute(
                    f"CREATE TEMP TABLE {table} ON COMMIT DROP AS "
                    f"SELECT * FROM public.{table} WITH NO DATA"
                )
            connection.execute(
                """INSERT INTO ai_models (model_id, model_name, model_version, provider, model_type)
                   VALUES (1, 'test-model', '1', 'test', 'test'),
                          (2, 'test-yolo', '1', 'ultralytics', 'object_detection'),
                          (3, 'test-nova', '1', 'amazon-bedrock', 'object_detection')"""
            )
            connection.execute(
                """INSERT INTO analysis_runs (run_id, status, target_type)
                   VALUES (1, 'completed', 'street')"""
            )
            connection.execute(
                """
                INSERT INTO ai_observations
                    (observation_id, run_id, intelligence_type, object_type,
                     object_subtype, street_id, geom, confidence, model_id,
                     review_status, metadata)
                VALUES
                    (1, 1, 'urban', 'tree', 'tree', 'test-street',
                     ST_SetSRID(ST_MakePoint(77, 11), 4326), 0.9, 2, 'pending',
                     '{"observation_set":"old"}'),
                    (2, 1, 'urban', 'tree', 'tree', 'test-street',
                     ST_SetSRID(ST_MakePoint(77, 11), 4326), 0.9, 1, 'pending', '{}'),
                    (3, 1, 'building', 'building', 'residential', 'test-street',
                     ST_SetSRID(ST_MakePoint(77, 11), 4326), 0.9, 1, 'pending',
                     '{"observation_set":"old"}'),
                    (4, 1, 'building', 'building', 'commercial', 'test-street',
                     ST_SetSRID(ST_MakePoint(77, 11), 4326), 0.9, 1, 'pending', '{}'),
                    (5, 1, 'urban', 'ac_condenser', 'ac_condenser', 'test-street',
                     ST_SetSRID(ST_MakePoint(77, 11), 4326), 0.9, 1, 'pending', '{}'),
                    (6, 1, 'urban', 'tree', 'tree', 'test-street',
                     ST_SetSRID(ST_MakePoint(77, 11), 4326), 0.9, 3, 'pending',
                     '{"observation_set":"old"}')
                """
            )
            connection.execute(
                """INSERT INTO urban_observations (observation_id, asset_type)
                   VALUES (1, 'tree'), (2, 'tree'), (5, 'ac_condenser'), (6, 'tree')"""
            )
            connection.execute(
                """
                INSERT INTO building_observations (observation_id, building_use, attributes)
                VALUES (3, 'residential', '{"bbox_normalized":{"x1":0.4,"x2":0.6}}'),
                       (4, 'commercial', '{"bbox_normalized":{"x1":0.4,"x2":0.6},
                                           "air_conditioners":[{"confidence":0.9}]}')
                """
            )
            connection.execute(
                """INSERT INTO observation_evidence
                       (evidence_id, observation_id, source_type, heading, field_of_view)
                   VALUES (3, 3, 'streetview', 90, 90), (4, 4, 'streetview', 90, 90)"""
            )
            connection.execute(
                """
                INSERT INTO open_building_footprints (id, geom, area_in_meters, confidence)
                VALUES (1, ST_GeomFromText(
                    'POLYGON((77.0001 10.9999,77.0002 10.9999,77.0002 11.0001,77.0001 11.0001,77.0001 10.9999))',
                    4326), 1, 1)
                """
            )

            @contextmanager
            def same_connection():
                yield connection

            with patch(
                "services.ai_observation_service.get_database_connection",
                same_connection,
            ):
                inventory = list_urban_asset_observations(street_id="test-street")
                counts = count_urban_asset_observations(street_id="test-street")
                buildings = list_building_observations("test-street")
                self.assertEqual([x["observation_id"] for x in inventory["observations"]], [2])
                self.assertEqual(counts["counts"]["tree"], 1)
                self.assertNotIn("ac_condenser", counts["counts"])
                self.assertIsNone(get_urban_asset_observation(1))
                archived_inventory = list_urban_asset_observations(
                    street_id="test-street",
                    include_archived_yolo=True,
                )
                archived_counts = count_urban_asset_observations(
                    street_id="test-street",
                    include_archived_yolo=True,
                )
                self.assertEqual(
                    [item["observation_id"] for item in archived_inventory["observations"]],
                    [1, 2],
                )
                self.assertEqual(archived_counts["counts"]["tree"], 2)
                self.assertIsNotNone(
                    get_urban_asset_observation(1, include_archived_yolo=True)
                )
                self.assertIsNone(
                    get_urban_asset_observation(6, include_archived_yolo=True)
                )
                self.assertIsNone(get_urban_asset_observation(5))
                self.assertEqual([x["observation_id"] for x in buildings["observations"]], [4])
                self.assertEqual(len(buildings["observations"][0]["attributes"]["air_conditioners"]), 1)
                overlay = connection.execute(_USE_OVERLAY_SQL, {"reach": 40}).fetchone()
                self.assertEqual((float(overlay[4]), float(overlay[5]), overlay[7]), (0, 1, 1))

                connection.execute(
                    """UPDATE ai_observations SET metadata=metadata-'observation_set'
                       WHERE metadata->>'observation_set'='old'"""
                )
                self.assertEqual(count_urban_asset_observations(street_id="test-street")["counts"]["tree"], 3)
                self.assertEqual(list_building_observations("test-street")["total"], 2)
                overlay = connection.execute(_USE_OVERLAY_SQL, {"reach": 40}).fetchone()
                self.assertEqual((float(overlay[4]), float(overlay[5]), overlay[7]), (1, 1, 2))


if __name__ == "__main__":
    unittest.main()
