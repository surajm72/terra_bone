"""Bounded analysis imports, invisible partial uploads, resume and exact hydration."""

import copy
import unittest
from unittest.mock import patch

import analysis_store
import runs
import test_application as application_tests
from analysis_model import build_analysis
from storage import EvidenceError


def memory_store():
    store, state = application_tests.StoreTests().memory_store()
    original = store.request
    state.update(pending=None, chunks={}, staged_calls=0)

    def request(resource, payload=None, parameters=None):
        if resource == "rpc/math_begin_analysis_dataset":
            if "dataset" in state:
                if state["dataset"]["fingerprint"] != payload["p_header"]["fingerprint"]:
                    raise EvidenceError("Immutable dataset conflict")
                return {"reused": True}
            if state["pending"] is not None and state["pending"] != payload:
                raise EvidenceError("Immutable pending import conflict")
            state["pending"] = copy.deepcopy(payload)
            return {"reused": False, "uploaded": [{"collection": c["collection"], "index": c["chunk_index"], "sha256": c["sha256"]} for c in state["chunks"].values()]}
        if resource == "rpc/math_stage_analysis_chunk":
            state["staged_calls"] += 1
            name, index = payload["p_collection"], payload["p_index"]
            expected = state["pending"]["p_manifest"][name][index]
            raw = payload["p_text"].encode()
            if runs.digest_bytes(raw) != expected["sha256"] or payload["p_sha256"] != expected["sha256"]:
                raise EvidenceError("Bad chunk hash")
            value = runs.parse_json(raw)
            if len(value) != expected["items"]:
                raise EvidenceError("Bad chunk count")
            state["chunks"][(name, index)] = {"collection": name, "chunk_index": index, "sha256": expected["sha256"], "item_count": len(value), "payload": value}
            return {"verified": True}
        if resource == "rpc/math_finish_analysis_dataset":
            pending = state["pending"]
            manifest = pending["p_manifest"]
            if any((name, index) not in state["chunks"] for name, entries in manifest.items() for index, _ in enumerate(entries)):
                raise EvidenceError("Analysis upload is incomplete")
            data = copy.deepcopy(pending["p_header"])
            for name, entries in manifest.items():
                values = [v for i, _ in enumerate(entries) for v in state["chunks"][(name, i)]["payload"]]
                if name == "records":
                    data[name] = copy.deepcopy(values)
                else:
                    data["analysis"][name] = copy.deepcopy(values)
            state["dataset"] = data
            return {"dataset_id": data["dataset_id"], "reused": False, "record_count": len(data["records"])}
        if resource == "math_datasets" and "dataset" in state:
            data = copy.deepcopy(state["pending"]["p_header"])
            data["taxonomy"].pop("document")
            data["analysis_storage"] = {"version": 1, "manifest": {k:v for k,v in state["pending"]["p_manifest"].items() if k != "records"}}
            return [{"metadata": data}]
        if resource == "math_analysis_chunks":
            rows = [copy.deepcopy(c) for key,c in sorted(state["chunks"].items()) if key[0] != "records"]
            offset, limit = int(parameters["offset"]), int(parameters["limit"])
            return rows[offset:offset + limit]
        return original(resource, payload, parameters)

    store.request = request
    return store, state


def dataset():
    from test_analysis import recipe
    base, _ = application_tests.dataset_fixture()
    return build_analysis("analysis-software-fixture", base, recipe())


class ChunkStorageTests(unittest.TestCase):
    def test_complete_round_trip_and_idempotent_repeat(self):
        data = dataset()
        store, state = memory_store()
        receipt = store.publish(data)
        self.assertTrue(receipt["round_trip_verified"])
        self.assertEqual(receipt["storage_format"], "analysis_chunks_v1")
        self.assertEqual(store.load(data["dataset_id"]), data)
        staged = state["staged_calls"]
        self.assertTrue(store.publish(data)["reused"])
        self.assertEqual(state["staged_calls"], staged)

    def test_interrupted_upload_is_not_published_and_retry_skips_verified_chunks(self):
        data = dataset()
        store, state = memory_store()
        request = store.request

        def interrupted(resource, payload=None, parameters=None):
            if resource == "rpc/math_stage_analysis_chunk" and state["staged_calls"] == 1:
                raise EvidenceError("Synthetic network interruption")
            return request(resource, payload, parameters)

        store.request = interrupted
        with self.assertRaisesRegex(EvidenceError, "network interruption"):
            store.publish(data)
        self.assertNotIn("dataset", state)
        self.assertEqual(len(state["chunks"]), 1)
        store.request = request
        receipt = store.publish(data)
        self.assertTrue(receipt["round_trip_verified"])
        self.assertEqual(state["staged_calls"], receipt["uploaded_chunks"])

    def test_missing_and_corrupted_chunks_cannot_be_read_as_valid_datasets(self):
        for change in ("missing", "hash", "contents"):
            with self.subTest(change=change):
                data = dataset()
                store, state = memory_store()
                store.publish(data)
                key = next(k for k in state["chunks"] if k[0] == "cases")
                if change == "missing":
                    del state["chunks"][key]
                elif change == "hash":
                    state["chunks"][key]["sha256"] = "0" * 64
                else:
                    state["chunks"][key]["payload"][0]["value"] = 999
                with self.assertRaises(EvidenceError):
                    store.load(data["dataset_id"])

    def test_chunk_bounds_preserve_order_and_oversized_items_are_rejected(self):
        data = {"records": [{"v": str(i) + "x" * 1000} for i in range(7)], "analysis": {k: [] for k in analysis_store.COLLECTIONS}}
        with patch.object(analysis_store, "CHUNK_BYTES", 2048):
            header, manifest, chunks = analysis_store.upload_parts(data)
            self.assertNotIn("records", header)
            self.assertEqual(sum(e["items"] for e in manifest["records"]), 7)
            self.assertTrue(all(len(c["text"].encode()) <= 2048 for c in chunks))
            restored = [v for c in chunks for v in runs.parse_json(c["text"].encode())]
            self.assertEqual(restored, data["records"])
            data["records"][0]["v"] = "x" * 3000
            with self.assertRaisesRegex(EvidenceError, "chunk bound"):
                analysis_store.upload_parts(data)

    def test_incomplete_upload_cannot_finalize(self):
        data = dataset()
        store, _ = memory_store()
        header, manifest, _ = analysis_store.upload_parts(data)
        store.request("rpc/math_begin_analysis_dataset", {"p_header": header, "p_manifest": manifest})
        with self.assertRaisesRegex(EvidenceError, "incomplete"):
            store.request("rpc/math_finish_analysis_dataset", {"p_dataset_id": data["dataset_id"]})


if __name__ == "__main__":
    unittest.main()
