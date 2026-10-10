import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from schemas.urban_asset_analysis import (
    AuthorizedImage,
    AuthorizedImageRequest,
    ImageryAuthorization,
)
from services.authorized_imagery_service import (
    GOOGLE_STATIC_PROVIDER,
    GoogleStreetViewAdapterSettings,
    GoogleStreetViewStaticApiAdapter,
    ImageryAuthorizationError,
    ImageryUnavailableError,
    SafeTestImageryAdapter,
)


def png_fixture(width=64, height=32) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (20, 80, 120)).save(buffer, format="PNG")
    return buffer.getvalue()


def authorization(provider: str, reference: str) -> ImageryAuthorization:
    return ImageryAuthorization(
        reference=reference,
        source_provider=provider,
        access_mechanism="documented test authorization",
        permits_pixel_access=True,
        permits_custom_model_processing=True,
        permits_study_area_processing=True,
        permits_derived_observation_retention=True,
        permits_output_metadata_storage=True,
        permits_batch_processing=True,
        restrictions={
            "geographical_scope": "isolated synthetic test extent",
            "maximum_images": 10,
            "processing_scope": "urban asset integration tests",
            "attribution_requirements": "none for synthetic fixture",
            "usage_restrictions": "test database only",
        },
    )


class GoogleStreetViewAdapterTests(unittest.TestCase):
    def request(self):
        return AuthorizedImageRequest(
            job_id=1,
            source_provider=GOOGLE_STATIC_PROVIDER,
            source_image_identifier="test-panorama-id",
            view_identifier="view-id",
            camera_location={"latitude": 11.03, "longitude": 76.98},
            heading=90,
            pitch=0,
            field_of_view=90,
            width=640,
            height=640,
            configuration_version="gsv-static-views-v1",
            authorization_reference="AUTH-DOC-1",
        )

    def test_disabled_by_default_and_environment_flag_is_not_authorization(self):
        with patch.dict(
            "os.environ",
            {"GOOGLE_STREETVIEW_STATIC_ADAPTER_ENABLED": "true"},
            clear=True,
        ):
            adapter = GoogleStreetViewStaticApiAdapter()
        status = adapter.preflight(self.request())
        self.assertEqual(status["status"], "blocked")
        self.assertIn("authorization evidence", status["reason"])
        self.assertFalse(status["request_made"])

    def test_authorized_configuration_builds_only_a_safe_disabled_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            path.write_text(
                json.dumps(
                    authorization(
                        GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
                    ).model_dump(mode="json")
                ),
                encoding="utf-8",
            )
            adapter = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                )
            )
            status = adapter.preflight(self.request())
            self.assertEqual(status["status"], "blocked")
            self.assertIn("Stage 11B.6A", status["reason"])
            self.assertFalse(status["request_made"])
            self.assertNotIn("private-test-key", status["request_preview"])
            self.assertIn("REDACTED", status["request_preview"])
            with self.assertRaisesRegex(ImageryUnavailableError, "Stage 11B.6A"):
                adapter.fetch(self.request(), timeout_seconds=5)

    def test_incomplete_scope_record_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "authorization.json"
            payload = authorization(
                GOOGLE_STATIC_PROVIDER, "AUTH-DOC-1"
            ).model_dump(mode="json")
            payload["restrictions"] = {"maximum_images": 10}
            path.write_text(json.dumps(payload), encoding="utf-8")
            adapter = GoogleStreetViewStaticApiAdapter(
                GoogleStreetViewAdapterSettings(
                    enabled=True,
                    api_key="private-test-key",
                    authorization_record_path=path,
                )
            )
            with self.assertRaises(ImageryAuthorizationError):
                adapter.build_request_url(self.request())


class SafeTestImageryAdapterTests(unittest.TestCase):
    provider = "synthetic_test_fixture"
    reference = "SYNTHETIC-AUTH-1"

    def request(self):
        return AuthorizedImageRequest(
            job_id=1,
            source_provider=self.provider,
            source_image_identifier="fixture-1",
            view_identifier="fixture-view-1",
            camera_location={"latitude": 11.03, "longitude": 76.98},
            heading=90,
            pitch=0,
            field_of_view=90,
            width=64,
            height=32,
            configuration_version="synthetic-v1",
            authorization_reference=self.reference,
        )

    def image(self, **changes):
        values = {
            "pixels": png_fixture(),
            "content_type": "image/png",
            "source_provider": self.provider,
            "source_image_identifier": "fixture-1",
            "view_identifier": "fixture-view-1",
            "evidence_source_type": "other",
            "camera_location": {"latitude": 11.03, "longitude": 76.98},
            "heading": 90,
            "pitch": 0,
            "field_of_view": 90,
            "width": 64,
            "height": 32,
            "authorization": authorization(self.provider, self.reference),
            "source_metadata": {
                "test_fixture": True,
                "provenance_type": "synthetic",
                "provenance_reference": "generated-in-test",
                "configuration_version": "synthetic-v1",
            },
        }
        values.update(changes)
        return AuthorizedImage(**values)

    def test_valid_fixture_is_returned_without_persistence(self):
        image = self.image()
        adapter = SafeTestImageryAdapter(
            {("fixture-1", "fixture-view-1"): image}
        )
        returned = adapter.fetch(self.request(), timeout_seconds=5)
        self.assertIs(returned, image)
        self.assertEqual(adapter.fetch_count, 1)
        self.assertNotEqual(returned.source_provider, GOOGLE_STATIC_PROVIDER)

    def test_corrupt_image_and_missing_provenance_are_rejected(self):
        corrupt = self.image(pixels=b"not-an-image")
        adapter = SafeTestImageryAdapter(
            {("fixture-1", "fixture-view-1"): corrupt}
        )
        with self.assertRaisesRegex(ImageryUnavailableError, "corrupt"):
            adapter.fetch(self.request(), timeout_seconds=5)
        incomplete = self.image(source_metadata={"test_fixture": True})
        adapter = SafeTestImageryAdapter(
            {("fixture-1", "fixture-view-1"): incomplete}
        )
        with self.assertRaises(ImageryAuthorizationError):
            adapter.fetch(self.request(), timeout_seconds=5)


if __name__ == "__main__":
    unittest.main()
