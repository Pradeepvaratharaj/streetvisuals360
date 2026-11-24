import unittest
from uuid import uuid4
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from database import get_database_connection
from routers.intelligence import router
from schemas.ai_observations import (
    AIModelCreate,
    AIObservationCreate,
    AnalysisRunCreate,
    CanonicalObjectCreate,
    OCRObservationCreate,
    ObservationEvidenceCreate,
    UrbanObservationCreate,
)
from services.ai_observation_service import (
    attach_observation_evidence,
    count_urban_asset_observations,
    create_analysis_run,
    create_canonical_object,
    create_ocr_observation,
    create_urban_observation,
    ensure_ai_observation_schema,
    get_urban_asset_observation,
    list_urban_asset_observations,
    register_ai_model,
)
from services.location_resolution_service import resolve_location


ASSET_TYPES = (
    "road_sign",
    "electric_pole",
    "street_light",
    "dustbin",
    "street_board",
)


class UrbanAssetInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_ai_observation_schema()
        cls.street = resolve_location("8th Street", allow_google=False)["street"]
        app = FastAPI()
        app.include_router(router)
        cls.client = TestClient(app)

    def setUp(self):
        self.token = uuid4().hex
        alternate_street_id = f"alternate-{self.token}"
        self.street_counts_before = count_urban_asset_observations(
            street_id=self.street["street_id"]
        )
        self.road_street_lights_before = list_urban_asset_observations(
            road_id=self.street["road_ids"][0], asset_type="street_light"
        )["total"]
        self.resolved_street_before = count_urban_asset_observations(
            street_id=alternate_street_id,
            road_ids=self.street["road_ids"],
        )["total"]
        self.model = register_ai_model(
            AIModelCreate(
                model_name=f"TEST_INVENTORY_{self.token}",
                model_version="test-v1",
                provider="test-fixture",
                model_type="object_detection",
                metadata={"test_token": self.token},
            )
        )
        self.run = create_analysis_run(
            AnalysisRunCreate(
                intelligence_type="urban",
                target_type="street",
                target_street_id=self.street["street_id"],
                target_reference=self.street["display_name"],
                status="completed",
                started_at="2026-01-01T00:00:00Z",
                completed_at="2026-01-01T00:01:00Z",
                processing_metadata={"test_token": self.token},
            )
        )
        center = self.street["center"]
        self.camera_coordinates = [center["lng"] + 0.001, center["lat"] + 0.001]
        self.asset_coordinates = [center["lng"] + 0.002, center["lat"] + 0.002]
        canonical = create_canonical_object(
            CanonicalObjectCreate(
                object_type="road_sign",
                geometry={"type": "Point", "coordinates": self.asset_coordinates},
                metadata={"test_token": self.token, "location_verified": True},
            )
        )
        self.observation_ids = []
        for index, asset_type in enumerate(ASSET_TYPES):
            coordinates = [center["lng"] + index * 0.0001, center["lat"]]
            result = create_urban_observation(
                UrbanObservationCreate(
                    observation=AIObservationCreate(
                        run_id=self.run["run_id"],
                        intelligence_type="urban",
                        object_type="urban_asset",
                        object_subtype=asset_type,
                        street_id=self.street["street_id"],
                        road_id=self.street["road_ids"][0],
                        geometry={"type": "Point", "coordinates": coordinates},
                        confidence=0.95 if asset_type == "dustbin" else 0.9 - index * 0.05,
                        model_id=self.model["model_id"],
                        canonical_object_id=(
                            canonical["canonical_object_id"] if index == 0 else None
                        ),
                        review_status="human_verified" if index == 0 else "pending",
                        observed_at="2026-01-01T00:00:30Z",
                        metadata={"test_token": self.token},
                    ),
                    asset_type=asset_type,
                    attributes={"test_token": self.token},
                )
            )
            self.observation_ids.append(result["observation"]["observation_id"])

        with get_database_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO streetview_location_cache (
                        road_id, clicked_geometry, panorama_id, panorama_geometry,
                        imagery_date, availability, status_detail,
                        panorama_road_distance_m, panorama_click_distance_m, checked_at
                    ) VALUES (
                        %s,
                        ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                        %s,
                        ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                        '2025-01', 'available', 'TEST_INVENTORY', 1, 1, NOW()
                    ) RETURNING id
                    """,
                    (
                        self.street["road_ids"][0],
                        self.camera_coordinates[0], self.camera_coordinates[1],
                        f"test-pano-{self.token}",
                        self.camera_coordinates[0], self.camera_coordinates[1],
                    ),
                )
                self.location_cache_id = cursor.fetchone()[0]

        attach_observation_evidence(
            ObservationEvidenceCreate(
                observation_id=self.observation_ids[0],
                source_type="streetview",
                streetview_location_cache_id=self.location_cache_id,
                panorama_id=f"test-pano-{self.token}",
                heading=45,
                pitch=-2,
                field_of_view=90,
                bounding_region={
                    "pixels": {"x1": 10, "y1": 20, "x2": 30, "y2": 40},
                    "normalized": {"x1": 0.1, "y1": 0.2, "x2": 0.3, "y2": 0.4},
                },
                source_metadata={"test_token": self.token},
            )
        )
        create_ocr_observation(
            OCRObservationCreate(
                observation_id=self.observation_ids[0],
                text=f"Speed limit {self.token}",
                normalized_text=f"speed limit {self.token}",
                language="en",
                ocr_confidence=0.98,
                model_id=self.model["model_id"],
                metadata={"test_token": self.token},
            )
        )
        attach_observation_evidence(
            ObservationEvidenceCreate(
                observation_id=self.observation_ids[0],
                source_type="other",
                bounding_region={"note": "second evidence"},
                source_metadata={"test_token": self.token},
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
                cursor.execute(
                    "DELETE FROM streetview_location_cache WHERE id = %s",
                    (self.location_cache_id,),
                )

    def test_list_filters_pagination_and_total(self):
        result = list_urban_asset_observations(
            street_id=self.street["street_id"], limit=2, offset=1
        )
        self.assertEqual(result["total"], self.street_counts_before["total"] + 5)
        self.assertEqual(len(result["observations"]), 2)
        self.assertFalse(result["is_mock"])
        self.assertFalse(result["inference_triggered"])

        road_result = list_urban_asset_observations(
            road_id=self.street["road_ids"][0], asset_type="street_light"
        )
        self.assertEqual(road_result["total"], self.road_street_lights_before + 1)
        self.assertEqual(road_result["observations"][0]["asset_type"], "street_light")

        resolved_street_result = list_urban_asset_observations(
            street_id=f"alternate-{self.token}",
            road_ids=self.street["road_ids"],
            limit=1000,
        )
        result_ids = {
            item["observation_id"] for item in resolved_street_result["observations"]
        }
        self.assertTrue(set(self.observation_ids).issubset(result_ids))
        self.assertEqual(
            resolved_street_result["total"],
            self.resolved_street_before + 5,
        )

        empty = list_urban_asset_observations(street_id=f"missing-{self.token}")
        self.assertEqual(empty["total"], 0)
        self.assertEqual(empty["observations"], [])

    def test_counts_always_include_all_five_categories(self):
        result = count_urban_asset_observations(street_id=self.street["street_id"])
        self.assertEqual(result["total"], self.street_counts_before["total"] + 5)
        for asset_type in ASSET_TYPES:
            self.assertEqual(
                result["counts"][asset_type],
                self.street_counts_before["counts"][asset_type] + 1,
            )

    def test_inventory_can_be_scoped_to_one_saved_analysis_run(self):
        listing = list_urban_asset_observations(
            run_id=self.run["run_id"], asset_type="dustbin", limit=1000
        )
        counts = count_urban_asset_observations(run_id=self.run["run_id"])

        self.assertEqual(listing["total"], 1)
        self.assertEqual(
            listing["observations"][0]["observation_id"],
            self.observation_ids[3],
        )
        self.assertEqual(counts["total"], len(ASSET_TYPES))
        self.assertEqual(counts["counts"]["dustbin"], 1)

    def test_search_terms_match_saved_ocr_for_street_observations(self):
        result = list_urban_asset_observations(
            street_id=self.street["street_id"],
            road_ids=self.street["road_ids"],
            asset_type="road_sign",
            search_terms=["speed limit"],
            limit=1000,
        )
        observation_ids = {item["observation_id"] for item in result["observations"]}
        self.assertIn(self.observation_ids[0], observation_ids)

    def test_bounds_filtering_and_validation(self):
        center = self.street["center"]
        result = list_urban_asset_observations(
            west=center["lng"] - 0.00001,
            south=center["lat"] - 0.00001,
            east=center["lng"] + 0.00005,
            north=center["lat"] + 0.00001,
        )
        self.assertEqual(result["total"], 1)
        with self.assertRaises(ValueError):
            list_urban_asset_observations(west=76.0)
        with self.assertRaises(ValueError):
            list_urban_asset_observations(
                west=77.0, south=11.0, east=76.0, north=12.0
            )

    def test_detail_distinguishes_observation_and_asset_coordinates(self):
        detail = get_urban_asset_observation(self.observation_ids[0])
        self.assertEqual(detail["location_role"], "camera_observation")
        for actual, expected in zip(
            detail["observation_location"]["coordinates"],
            self.camera_coordinates,
            strict=True,
        ):
            self.assertAlmostEqual(actual, expected, places=8)
        for actual, expected in zip(
            detail["asset_location"]["coordinates"],
            self.asset_coordinates,
            strict=True,
        ):
            self.assertAlmostEqual(actual, expected, places=8)
        self.assertEqual(len(detail["evidence"]), 2)
        self.assertEqual(detail["panorama"]["heading"], 45)
        self.assertEqual(detail["model"]["model_version"], "test-v1")

        unverified = get_urban_asset_observation(self.observation_ids[1])
        self.assertIsNone(unverified["asset_location"])
        self.assertEqual(unverified["location_role"], "observation")

    def test_endpoint_validation_unknown_id_and_no_external_calls(self):
        with patch(
            "routers.intelligence.get_urban_asset_inference_service",
            side_effect=AssertionError("inference must not run"),
        ), patch(
            "services.streetview_service.check_streetview_metadata",
            side_effect=AssertionError("Google metadata must not run"),
        ):
            invalid_category = self.client.get(
                "/intelligence/urban-assets/observations?asset_type=bench"
            )
            partial_bounds = self.client.get(
                "/intelligence/urban-assets/observations?west=76"
            )
            unknown = self.client.get(
                "/intelligence/urban-assets/observations/9223372036854775807"
            )
            valid = self.client.get(
                "/intelligence/urban-assets/counts",
                params=[
                    ("street_id", f"alternate-{self.token}"),
                    *[("road_ids", str(road_id)) for road_id in self.street["road_ids"]],
                ],
            )
        self.assertEqual(invalid_category.status_code, 422)
        self.assertEqual(partial_bounds.status_code, 422)
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(
            valid.json()["total"],
            self.resolved_street_before + 5,
        )

    def test_inventory_reads_do_not_write_database_rows(self):
        def counts():
            with get_database_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT
                            (SELECT COUNT(*) FROM ai_observations
                             WHERE metadata ->> 'test_token' = %s),
                            (SELECT COUNT(*) FROM observation_evidence
                             WHERE source_metadata ->> 'test_token' = %s)
                        """,
                        (self.token, self.token),
                    )
                    return cursor.fetchone()

        before = counts()
        list_urban_asset_observations(street_id=self.street["street_id"])
        count_urban_asset_observations(street_id=self.street["street_id"])
        get_urban_asset_observation(self.observation_ids[0])
        self.assertEqual(counts(), before)


if __name__ == "__main__":
    unittest.main()
