import unittest
from uuid import uuid4

import psycopg
from pydantic import ValidationError

from database import get_database_connection
from schemas.ai_observations import (
    AIModelCreate,
    AIObservationCreate,
    AnalysisRunCreate,
    AnalysisRunModelCreate,
    AnalysisRunUpdate,
    BuildingObservationCreate,
    CanonicalObjectCreate,
    OCRObservationCreate,
    ObservationEvidenceCreate,
    ReviewStatusUpdate,
    SatelliteObservationCreate,
    UrbanObservationCreate,
)
from services.ai_observation_service import (
    attach_model_to_run,
    attach_observation_evidence,
    create_ai_observation,
    create_ai_observations_batch,
    create_analysis_run,
    create_building_observation,
    create_canonical_object,
    create_ocr_observation,
    create_satellite_observation,
    create_urban_observation,
    ensure_ai_observation_schema,
    get_ai_observation,
    register_ai_model,
    update_analysis_run,
    update_observation_review_status,
)
from services.location_resolution_service import resolve_location


class AIObservationSchemaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_ai_observation_schema()
        resolution = resolve_location("8th Street", allow_google=False)
        cls.street = resolution["street"]

    def setUp(self):
        self.token = uuid4().hex
        self.model = register_ai_model(
            AIModelCreate(
                model_name=f"TEST_STEP13_MODEL_{self.token}",
                model_version="test-only",
                provider="test-fixture",
                model_type="test",
                metadata={"test_token": self.token},
            )
        )

    def tearDown(self):
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM analysis_runs WHERE processing_metadata ->> 'test_token' = %s",
                    (self.token,),
                )
                cursor.execute(
                    "DELETE FROM canonical_objects WHERE metadata ->> 'test_token' = %s",
                    (self.token,),
                )
                cursor.execute(
                    "DELETE FROM ai_models WHERE metadata ->> 'test_token' = %s",
                    (self.token,),
                )

    def _run(self, intelligence_type: str) -> dict:
        return create_analysis_run(
            AnalysisRunCreate(
                intelligence_type=intelligence_type,
                target_type="street",
                target_street_id=self.street["street_id"],
                target_reference=self.street["display_name"],
                requested_query=f"TEST_STEP13_{self.token}",
                processing_metadata={"test_token": self.token},
            )
        )

    def _observation(
        self,
        run: dict,
        intelligence_type: str,
        object_type: str,
        **overrides,
    ) -> AIObservationCreate:
        values = {
            "run_id": run["run_id"],
            "intelligence_type": intelligence_type,
            "object_type": object_type,
            "street_id": self.street["street_id"],
            "road_id": self.street["road_ids"][0],
            "geometry": {
                "type": "Point",
                "coordinates": [
                    self.street["center"]["lng"],
                    self.street["center"]["lat"],
                ],
            },
            "confidence": 0.88,
            "model_id": self.model["model_id"],
            "metadata": {"test_token": self.token},
        }
        values.update(overrides)
        return AIObservationCreate(**values)

    def test_migration_created_unified_schema_and_spatial_indexes(self):
        expected_tables = {
            "ai_models", "analysis_runs", "analysis_run_models",
            "canonical_objects", "ai_observations", "urban_observations",
            "urban_visual_maintenance", "building_observations", "satellite_observations",
            "ocr_observations", "observation_evidence",
        }
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = ANY(%s)
                    """,
                    (list(expected_tables),),
                )
                self.assertEqual({row[0] for row in cursor.fetchall()}, expected_tables)
                cursor.execute(
                    """
                    SELECT f_table_name, type, srid
                    FROM geometry_columns
                    WHERE f_table_name IN ('ai_observations', 'canonical_objects')
                    ORDER BY f_table_name
                    """
                )
                self.assertEqual(
                    cursor.fetchall(),
                    [("ai_observations", "GEOMETRY", 4326),
                     ("canonical_objects", "GEOMETRY", 4326)],
                )
                cursor.execute(
                    """
                    SELECT indexname FROM pg_indexes
                    WHERE schemaname = 'public'
                      AND indexname IN (
                        'ai_observations_geom_gix', 'canonical_objects_geom_gix'
                      )
                    """
                )
                self.assertEqual(len(cursor.fetchall()), 2)

    def test_analysis_run_and_normalized_model_provenance(self):
        run = self._run("urban")
        link = attach_model_to_run(
            run["run_id"],
            AnalysisRunModelCreate(
                model_id=self.model["model_id"],
                model_role="detector",
                inference_metadata={"route": "test-only"},
            ),
        )
        self.assertEqual(run["target_street_id"], self.street["street_id"])
        self.assertEqual(link["model_id"], self.model["model_id"])
        self.assertEqual(link["inference_metadata"], {"route": "test-only"})
        updated = update_analysis_run(
            run["run_id"],
            AnalysisRunUpdate(
                status="running",
                processing_metadata={"status_tested": True},
            ),
        )
        self.assertEqual(updated["status"], "running")
        self.assertTrue(updated["processing_metadata"]["status_tested"])

    def test_generic_observation_geometry_canonical_object_and_review(self):
        run = self._run("urban")
        canonical = create_canonical_object(
            CanonicalObjectCreate(
                object_type="streetlight",
                geometry={
                    "type": "Point",
                    "coordinates": [
                        self.street["center"]["lng"],
                        self.street["center"]["lat"],
                    ],
                },
                metadata={"test_token": self.token},
            )
        )
        observation = create_ai_observation(
            self._observation(
                run, "urban", "streetlight",
                canonical_object_id=canonical["canonical_object_id"],
                deduplication_key=f"TEST-{self.token}",
            )
        )
        updated = update_observation_review_status(
            observation["observation_id"],
            ReviewStatusUpdate(
                review_status="human_verified",
                metadata={"review_fixture": True},
            ),
        )
        self.assertEqual(observation["geometry"]["type"], "Point")
        self.assertEqual(
            observation["canonical_object_id"], canonical["canonical_object_id"]
        )
        self.assertEqual(updated["review_status"], "human_verified")

    def test_all_three_domain_observations_persist(self):
        urban_run = self._run("urban")
        building_run = self._run("building")
        satellite_run = self._run("satellite")

        urban = create_urban_observation(
            UrbanObservationCreate(
                observation=self._observation(
                    urban_run, "urban", "electric_pole"
                ),
                asset_type="electric_pole",
                condition="normal",
                condition_confidence=0.81,
            )
        )
        building = create_building_observation(
            BuildingObservationCreate(
                observation=self._observation(
                    building_run, "building", "building"
                ),
                building_use="commercial",
                visible_floors=3,
                use_confidence=0.84,
                floor_confidence=0.79,
            )
        )
        satellite = create_satellite_observation(
            SatelliteObservationCreate(
                observation=self._observation(
                    satellite_run,
                    "satellite",
                    "rooftop",
                    geometry={
                        "type": "Polygon",
                        "coordinates": [[
                            [76.98, 11.03], [76.9801, 11.03],
                            [76.9801, 11.0301], [76.98, 11.0301],
                            [76.98, 11.03],
                        ]],
                    },
                ),
                analysis_type="solar_potential",
                class_name="candidate_rooftop",
                class_confidence=0.76,
                area_m2=120.5,
            )
        )
        self.assertEqual(urban["urban"]["asset_type"], "electric_pole")
        self.assertEqual(building["building"]["visible_floors"], 3)
        self.assertEqual(satellite["satellite"]["area_m2"], 120.5)

    def test_ocr_and_existing_streetview_evidence_association(self):
        run = self._run("building")
        result = create_building_observation(
            BuildingObservationCreate(
                observation=self._observation(run, "building", "building"),
                building_use="commercial",
                visible_floors=2,
            )
        )
        observation_id = result["observation"]["observation_id"]
        ocr = create_ocr_observation(
            OCRObservationCreate(
                observation_id=observation_id,
                text="TEST SHOP",
                normalized_text="test shop",
                language="en",
                ocr_confidence=0.91,
                bounding_region={"x": 1, "y": 2, "width": 3, "height": 4},
                model_id=self.model["model_id"],
                metadata={"test_token": self.token},
            )
        )
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, panorama_id
                    FROM streetview_samples
                    WHERE road_id = ANY(%s) AND panorama_id IS NOT NULL
                    ORDER BY id LIMIT 1
                    """,
                    (self.street["road_ids"],),
                )
                checkpoint_id, panorama_id = cursor.fetchone()
        evidence = attach_observation_evidence(
            ObservationEvidenceCreate(
                observation_id=observation_id,
                source_type="streetview",
                checkpoint_sample_id=checkpoint_id,
                panorama_id=panorama_id,
                heading=90,
                pitch=0,
                field_of_view=90,
                source_metadata={"test_token": self.token},
            )
        )
        self.assertEqual(ocr["normalized_text"], "test shop")
        self.assertEqual(evidence["checkpoint_sample_id"], checkpoint_id)
        stored = get_ai_observation(observation_id)
        self.assertEqual(stored["building"]["building_use"], "commercial")
        self.assertEqual(stored["ocr"][0]["normalized_text"], "test shop")
        self.assertEqual(stored["evidence"][0]["panorama_id"], panorama_id)

    def test_confidence_and_review_status_validation(self):
        run = self._run("urban")
        with self.assertRaises(ValidationError):
            self._observation(run, "urban", "streetlight", confidence=1.01)
        with self.assertRaises(ValidationError):
            ReviewStatusUpdate(review_status="approved")

    def test_invalid_foreign_key_is_rejected(self):
        run = self._run("urban")
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            create_ai_observation(
                self._observation(
                    run, "urban", "streetlight", model_id=9223372036854775807
                )
            )

    def test_specialized_insert_rolls_back_master_on_detail_failure(self):
        run = self._run("building")
        with self.assertRaises(psycopg.errors.NumericValueOutOfRange):
            create_building_observation(
                BuildingObservationCreate(
                    observation=self._observation(run, "building", "building"),
                    visible_floors=2**40,
                )
            )
        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COUNT(*) FROM ai_observations
                    WHERE run_id = %s AND metadata ->> 'test_token' = %s
                    """,
                    (run["run_id"], self.token),
                )
                self.assertEqual(cursor.fetchone()[0], 0)

    def test_batch_insert_uses_one_transaction(self):
        run = self._run("urban")
        observations = create_ai_observations_batch(
            [
                self._observation(run, "urban", "streetlight"),
                self._observation(run, "urban", "traffic_signal"),
            ]
        )
        self.assertEqual(len(observations), 2)
        self.assertEqual(
            {item["object_type"] for item in observations},
            {"streetlight", "traffic_signal"},
        )


if __name__ == "__main__":
    unittest.main()
