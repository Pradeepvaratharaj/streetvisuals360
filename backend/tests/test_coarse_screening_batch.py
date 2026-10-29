import copy
import json
import unittest
from pathlib import Path

from services import coarse_screening_batch_service as service

SESSION_MANIFEST = Path(
    r"C:\Users\prade\.copilot\session-state\b4ef34ec-77fc-4c8f-b21d-b3d5a9ce6115"
    r"\files\rooftop-inference-manifest-25.json"
)


def make_manifest():
    entries = [
        {
            "canonical_building_id": f"open_buildings:{index}",
            "source": "open_buildings",
            "original_source_id": str(index),
        }
        for index in range(25)
    ]
    return {"manifest_id": service.compute_manifest_id(entries), "entries": entries}


class FakeLedger:
    def __init__(self, prior_nova=()):
        self.logs = {}
        self.results = {}
        self.prior = set(prior_nova)
        self.next_id = 1

    def register_manifest(self, manifest_id, entries):
        self.registered = len(entries)

    def has_nova_attempt(self, building_id):
        return building_id in self.prior

    def start(self, building_id, step, metadata):
        log_id, self.next_id = self.next_id, self.next_id + 1
        self.logs[log_id] = {"building": building_id, "step": step, "status": "PENDING", "meta": metadata}
        return log_id

    def fail(self, log_id, error, metadata=None):
        self.logs[log_id].update(status="FAILED", error=error)

    def succeed_extraction(self, log_id, metadata):
        self.logs[log_id].update(status="SUCCESS")

    def record_inference_success(self, log_id, building_id, material, suitability, raw, metadata):
        self.results[building_id] = (material, suitability)
        self.logs[log_id].update(status="SUCCESS")


class FakeClient:
    def __init__(self, text='{"material_guess": "concrete", "structural_suitability": "high"}', fail_at=None):
        self.calls = []
        self.text = text
        self.fail_at = fail_at

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail_at == len(self.calls):
            raise TimeoutError("read timeout")
        return {"output": {"message": {"content": [{"text": self.text}]}}, "usage": {"inputTokens": 10}}


def executor(ledger, client, mosaic_calls=None):
    def mosaic(geometries):
        if mosaic_calls is not None:
            mosaic_calls.append(len(geometries))
        return object(), {"scene_system_ids": ["COPERNICUS/S2_SR_HARMONIZED/x"]}

    entries = make_manifest()["entries"]
    geoms = {e["canonical_building_id"]: {"type": "Polygon", "coordinates": []} for e in entries}
    return service.BatchExecutor(
        ledger,
        bedrock_client=client,
        model_id="apac.amazon.nova-lite-v1:0",
        max_tokens=300,
        geometry_loader=lambda todo: geoms,
        mosaic_builder=mosaic,
        crop_fetcher=lambda image, geometry: b"png",
    )


class CoarseScreeningTests(unittest.TestCase):
    def test_requires_billable_confirmation(self):
        with self.assertRaises(service.BatchExecutionError):
            executor(FakeLedger(), FakeClient()).run(make_manifest())

    def test_rejects_tampered_or_out_of_bounds_manifest(self):
        tampered = copy.deepcopy(make_manifest())
        tampered["entries"][0]["source"] = "osm"
        with self.assertRaises(service.BatchExecutionError):
            service.load_manifest(tampered)
        short = make_manifest()
        short["entries"] = short["entries"][:1]
        short["manifest_id"] = service.compute_manifest_id(short["entries"])
        with self.assertRaises(service.BatchExecutionError):
            service.load_manifest(short)
        long_entries = [
            {
                "canonical_building_id": f"open_buildings:{index}",
                "source": "open_buildings",
                "original_source_id": str(index),
            }
            for index in range(101)
        ]
        with self.assertRaises(service.BatchExecutionError):
            service.load_manifest({
                "manifest_id": service.compute_manifest_id(long_entries),
                "entries": long_entries,
            })

    def test_success_processes_all_25_with_pending_before_call(self):
        ledger, client = FakeLedger(), FakeClient()
        report = executor(ledger, client).run(make_manifest(), confirm_billable=True)
        self.assertEqual(len(report["succeeded"]), 25)
        self.assertEqual(len(client.calls), 25)
        self.assertEqual(set(v[1] for v in ledger.results.values()), {"HIGH"})
        self.assertEqual(sum(l["step"] == "NOVA_INFERENCE" for l in ledger.logs.values()), 25)
        content = client.calls[0]["messages"][0]["content"]
        self.assertEqual(content[0]["image"]["source"]["bytes"], b"png")
        self.assertIn("text", content[1])

    def test_failure_is_not_retried_and_stops(self):
        ledger, client = FakeLedger(), FakeClient(fail_at=3)
        report = executor(ledger, client).run(make_manifest(), confirm_billable=True)
        self.assertEqual(len(client.calls), 3)
        self.assertTrue(report["stopped_early"])
        self.assertEqual(len(report["succeeded"]), 2)
        failed = [l for l in ledger.logs.values() if l["step"] == "NOVA_INFERENCE" and l["status"] == "FAILED"]
        self.assertEqual(len(failed), 1)
        self.assertIn("TimeoutError", failed[0]["error"])

    def test_invalid_model_output_is_failed_without_result(self):
        ledger = FakeLedger()
        report = executor(ledger, FakeClient(text="no json")).run(make_manifest(), confirm_billable=True)
        self.assertEqual(ledger.results, {})
        self.assertEqual(report["failed"][0]["step"], "NOVA_INFERENCE")

    def test_restart_skips_buildings_with_prior_attempts(self):
        prior = {f"CBE-ROOF-{i:03d}" for i in range(1, 26)}
        client, mosaics = FakeClient(), []
        report = executor(FakeLedger(prior), client, mosaics).run(make_manifest(), confirm_billable=True)
        self.assertEqual(report["skipped_existing_attempt"], 25)
        self.assertEqual((len(client.calls), mosaics), (0, []))

    def test_stable_ids_are_sequential_and_deterministic(self):
        ids = service.stable_building_ids(make_manifest()["entries"])
        self.assertEqual(len(set(ids.values())), 25)
        self.assertEqual(min(ids.values()), "CBE-ROOF-001")
        self.assertEqual(max(ids.values()), "CBE-ROOF-025")

    def test_manifest_assigned_ids_continue_an_existing_batch(self):
        manifest = make_manifest()
        for index, entry in enumerate(manifest["entries"], 26):
            entry["building_id"] = f"CBE-ROOF-{index:03d}"
        manifest["manifest_id"] = service.compute_manifest_id(manifest["entries"])
        loaded = service.load_manifest(manifest)
        ids = service.stable_building_ids(loaded["entries"])
        self.assertEqual(min(ids.values()), "CBE-ROOF-026")
        self.assertEqual(max(ids.values()), "CBE-ROOF-050")

    def test_migration_declares_isolated_tables_and_immutable_ledger(self):
        sql = service.MIGRATION_PATH.read_text(encoding="utf-8").upper()
        for fragment in (
            "COARSE_SCREENING_RESULTS",
            "GEE_NOVA_REQUEST_LOGS",
            "'SENTINEL_2_COARSE'",
            "BEFORE UPDATE OR DELETE",
        ):
            self.assertIn(fragment, sql)

    @unittest.skipUnless(SESSION_MANIFEST.is_file(), "approved manifest not present")
    def test_approved_session_manifest_verifies(self):
        manifest = service.load_manifest(SESSION_MANIFEST)
        self.assertEqual(len(manifest["entries"]), 25)


if __name__ == "__main__":
    unittest.main()
