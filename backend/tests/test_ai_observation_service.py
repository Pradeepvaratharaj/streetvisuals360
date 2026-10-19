import unittest
from contextlib import contextmanager
from unittest.mock import patch

from services.ai_observation_service import list_building_observations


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


if __name__ == "__main__":
    unittest.main()
