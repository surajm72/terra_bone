"""Inventory and destructive-operation boundaries, using isolated experiment trees."""

import copy
import fcntl
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import discover
import merge_taxonomies
import runs
from dataset_model import validate_dataset
from dataset_store import DatasetStore
from experiment_catalog import checked_root, inventory, scan_local
from experiment_cleanup import (apply_plan, list_trash, make_plan, plan_identity, purge, restore,
                                save_plan, trash_directory)
from storage import EvidenceError
from test_application import dataset_fixture


def selection(**overrides):
    return {"location": "local", "run_ids": [], "dataset_ids": [], "taxonomies": [],
            "failed": False, "all": False, "include_dependents": False, **overrides}


def reidentify(data):
    body = {k: v for k, v in data.items() if k not in {"dataset_id", "fingerprint"}}
    data["fingerprint"] = runs.digest_bytes(runs.canonical(body))
    data["dataset_id"] = "dataset-" + data["fingerprint"][:24]


class MemoryStore:
    """Semantic fake of atomic preview, reference guards and idempotent receipts."""
    def __init__(self):
        self.client = SimpleNamespace(base="https://abcdefghijklmnopqrst.supabase.co")
        self.datasets, self.taxonomies, self.receipts = {}, {}, {}
        self.created, self.clock = {}, 0
        self.fail_after_commit = False
        self.loads = 0
        data, _ = dataset_fixture()
        self.publish(data)

    def publish(self, data):
        validate_dataset(data)
        did = data["dataset_id"]
        if did in self.datasets and self.datasets[did] != data:
            raise EvidenceError("Immutable dataset conflict")
        sha = data["taxonomy"]["sha256"]
        self.restore_taxonomy({**{k: data["taxonomy"][k] for k in ("taxonomy_id", "version", "status", "document")}, "sha256": sha})
        if did not in self.datasets:
            self.clock += 1
            self.created[did] = str(self.clock)
        self.datasets[did] = copy.deepcopy(data)
        return {"dataset_id": did, "round_trip_verified": True}

    def restore_taxonomy(self, row):
        sha = row["sha256"]
        if sha in self.taxonomies and self.taxonomies[sha]["document"] != row["document"]:
            raise EvidenceError("Immutable taxonomy conflict")
        if sha not in self.taxonomies:
            self.clock += 1
            self.created[sha] = str(self.clock)
        self.taxonomies[sha] = {k: copy.deepcopy(row[k]) for k in ("sha256", "taxonomy_id", "version", "status", "document")}

    def load(self, did):
        self.loads += 1
        if did not in self.datasets:
            raise EvidenceError("Missing dataset")
        return copy.deepcopy(self.datasets[did])

    def taxonomy_backup(self, sha):
        return {**copy.deepcopy(self.taxonomies[sha]), "created_at": self.created[sha]}

    def catalog(self):
        datasets = [{"id": did, "fingerprint": d["fingerprint"], "taxonomy_sha256": d["taxonomy"]["sha256"],
                     "application_run_id": d["application_run_id"], "status": d["review_status"],
                     "created_at": self.created[did], "record_counts": d["record_counts"],
                     "source_ids": ["PTEST"], "bucket_count": 1}
                    for did, d in sorted(self.datasets.items())]
        taxonomies = [{"id": sha, "taxonomy_id": t["taxonomy_id"], "version": t["version"], "status": t["status"],
                       "created_at": self.created[sha], "variable_count": len(t["document"]["variables"]),
                       "source_ids": ["PTEST"], "dataset_ids": sorted(d["id"] for d in datasets if d["taxonomy_sha256"] == sha)}
                      for sha, t in sorted(self.taxonomies.items())]
        return {"schema_version": 1, "datasets": datasets, "taxonomies": taxonomies, "cleanup_history": []}

    def preview(self, ids, shas):
        data = self.catalog()
        ds = [{"id": d["id"], "fingerprint": d["fingerprint"], "taxonomy_sha256": d["taxonomy_sha256"],
               "created_at": d["created_at"], "record_count": sum(d["record_counts"].values())}
              for d in data["datasets"] if d["id"] in ids]
        ts = [{k: t[k] for k in ("id", "taxonomy_id", "version", "created_at", "dataset_ids")}
              for t in data["taxonomies"] if t["id"] in shas]
        return {"schema_version": 1, "datasets": ds, "taxonomies": ts,
                "missing_datasets": sorted(set(ids) - {d["id"] for d in ds}),
                "missing_taxonomies": sorted(set(shas) - {t["id"] for t in ts}),
                "blockers": [{"taxonomy_sha256": t["id"], "dataset_id": did} for t in ts for did in t["dataset_ids"] if did not in ids]}

    def cleanup(self, op, ids, shas, expected):
        request = {"ids": sorted(ids), "shas": sorted(shas), "expected": expected}
        if op in self.receipts:
            previous, receipt = self.receipts[op]
            if previous != request:
                raise EvidenceError("Operation identity conflict")
            return {**receipt, "reused": True}
        now = self.preview(ids, shas)
        if now != expected or now["blockers"] or now["missing_datasets"] or now["missing_taxonomies"]:
            raise EvidenceError("Stale or blocked stored preview")
        count = sum(len(self.datasets[did]["records"]) for did in ids)
        for did in ids:
            del self.datasets[did]
        for sha in shas:
            del self.taxonomies[sha]
        receipt = {"operation_id": op, "executed": True, "reused": False, "dataset_ids": sorted(ids),
                   "taxonomy_sha256": sorted(shas), "dataset_count": len(ids), "taxonomy_count": len(shas), "record_count": count}
        self.receipts[op] = (request, receipt)
        if self.fail_after_commit:
            self.fail_after_commit = False
            raise EvidenceError("Simulated lost response after commit")
        return receipt


class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.root = self.base / "runs"
        sources = []
        for sid, text in (("A", "Score\n42\n43\n"), ("B", "Score\n44\n45\n")):
            raw = self.base / (sid + ".csv")
            raw.write_text(text)
            sources.append({"id": sid, "title": "Synthetic management fixture", "acquisition": {
                "origin": "local", "sha256": runs.file_hash(raw)[0], "bytes": raw.stat().st_size,
                "local_path_relative_to_math_evidence": raw.name}})
        runs.atomic_json(self.base / "manifest.json", {"schema_version": 1, "sources": sources})
        self.a = self.discovery("A")
        self.aid = self.a["run_id"]
        self.raw_before = (self.base / "A.csv").read_bytes()

    def discovery(self, sid):
        spec = runs.read_json(runs.ROOT / "run_specs/dataset_discovery.json")
        spec["name"] = "management-fixture-" + sid
        spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": [sid]}
        spec["sampling"] = {sid: {"method": "all", "partition": None}}
        seed = runs.ROOT / "taxonomies/empty.json"
        spec["discovery"] = {"base_taxonomy": {"path": str(seed), "version": "seed-v1", "sha256": runs.file_hash(seed)[0]},
            "category_limit": 16, "readers": {sid: {"format": "csv", "observation_level": "student", "fields": {
                "Score": {"role": "measure", "unit": "points", "outcome_family": "performance"}}}}}
        path = self.base / ("discovery-" + sid + ".json")
        runs.atomic_json(path, spec)
        return discover.execute(path, self.root)

    def dependent(self):
        b = self.discovery("B")
        spec = runs.read_json(runs.ROOT / "run_specs/taxonomy_merge.json")
        spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["A", "B"]}
        spec["sampling"] = {sid: {"method": "all", "partition": None} for sid in ("A", "B")}
        spec["reconciliation"] = {"discovery_runs": [{"path": r["run_dir"], "fingerprint": r["fingerprint"]} for r in (self.a, b)], "review": None}
        path = self.base / "merge.json"
        runs.atomic_json(path, spec)
        return b, merge_taxonomies.execute(path, self.root)

    def plan(self, **options):
        return make_plan(self.root, selection(run_ids=[self.aid], **options))

    def test_preview_is_read_only_and_local_inventory_needs_no_credentials(self):
        before = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        data = inventory(self.root, "local")
        self.assertEqual(data["summary"]["local_runs"], 1)
        self.assertFalse(data["storage"]["requested"])
        p = self.plan()
        self.assertFalse(p["blockers"])
        self.assertEqual(sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*")), before)
        self.assertFalse((self.root / ".trash").exists())

    def test_local_quarantine_restore_purge_preserves_raw_files(self):
        plan = self.plan()
        result = apply_plan(self.root, plan)
        self.assertEqual(result["state"], "completed")
        self.assertFalse((self.root / self.aid).exists())
        self.assertEqual((self.base / "A.csv").read_bytes(), self.raw_before)
        self.assertEqual(list_trash(self.root)[0]["state"], "completed")
        self.assertEqual(apply_plan(self.root, plan)["state"], "completed")
        restored = restore(self.root, plan["operation_id"])
        self.assertEqual(restored["state"], "restored")
        self.assertTrue(runs.inspect_run(self.root / self.aid, verify=True))
        purge(self.root, plan["operation_id"])
        self.assertTrue((self.root / self.aid).exists())
        self.assertEqual((self.base / "A.csv").read_bytes(), self.raw_before)
        with self.assertRaises(EvidenceError):
            restore(self.root, plan["operation_id"])

    def test_stale_or_edited_plan_does_not_move_any_runs(self):
        plan = self.plan()
        (self.root / self.aid / "new-result.txt").write_text("new evidence")
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan)
        self.assertTrue((self.root / self.aid).exists())
        plan = self.plan()
        plan["local"]["runs"][0]["status"] = "failed"
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan)
        self.assertFalse((self.root / ".trash").exists())

    def test_dependencies_block_until_explicitly_included(self):
        b, child = self.dependent()
        blocked = self.plan()
        self.assertTrue(any(v["kind"] == "retained_run_dependency" for v in blocked["blockers"]))
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, blocked)
        included = self.plan(include_dependents=True)
        self.assertEqual({r["id"] for r in included["local"]["runs"]}, {self.aid, child["run_id"]})
        self.assertFalse(included["blockers"])
        apply_plan(self.root, included)
        self.assertTrue((self.root / b["run_id"]).exists())
        restore(self.root, included["operation_id"])
        self.assertTrue(runs.inspect_run(child["run_dir"], verify=True))

    def test_active_execution_lock_prevents_cleanup(self):
        plan = self.plan()
        with (self.root / self.aid / ".execution.lock").open("a") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(EvidenceError, "busy"):
                apply_plan(self.root, plan)
        self.assertTrue((self.root / self.aid).exists())

    def test_running_status_is_blocked_even_without_a_live_process(self):
        state_path = self.root / self.aid / "state.json"
        state = runs.read_json(state_path)
        state["status"] = "running"
        runs.atomic_json(state_path, state)
        plan = self.plan()
        self.assertTrue(any(b["kind"] == "running_run" for b in plan["blockers"]))
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan)

    def test_generated_pointers_move_but_review_files_stay_and_restore_never_overwrites(self):
        pointer = self.root / "fixture_result.json"
        runs.atomic_json(pointer, self.a)
        review = self.root / "review.json"
        runs.atomic_json(review, {"context_annotations": []})
        plan = self.plan()
        self.assertEqual([p["name"] for p in plan["local"]["pointers"]], [pointer.name])
        apply_plan(self.root, plan)
        self.assertFalse(pointer.exists())
        self.assertTrue(review.exists())
        pointer.write_text("new unrelated result")
        with self.assertRaises(EvidenceError):
            restore(self.root, plan["operation_id"])
        self.assertEqual(pointer.read_text(), "new unrelated result")
        pointer.unlink()
        restore(self.root, plan["operation_id"])
        self.assertEqual(runs.read_json(pointer)["run_id"], self.aid)

    def test_symlinks_and_resigned_traversal_targets_are_rejected(self):
        link = self.base / "linked-runs"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(EvidenceError):
            checked_root(link)
        plan = self.plan()
        plan["local"]["runs"][0]["id"] = "../../A.csv"
        plan["operation_id"] = plan_identity(plan)
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan)
        self.assertEqual((self.base / "A.csv").read_bytes(), self.raw_before)
        real = self.plan()
        apply_plan(self.root, real)
        operation = trash_directory(self.root, real["operation_id"])
        (operation / "local").rename(operation / "saved-local")
        (operation / "local").symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(EvidenceError):
            restore(self.root, real["operation_id"])
        with self.assertRaises(EvidenceError):
            purge(self.root, real["operation_id"])

    def test_raw_source_reuse_blocks_run_cleanup_and_trash_purge(self):
        plan = self.plan()
        apply_plan(self.root, plan)
        operation = trash_directory(self.root, plan["operation_id"])
        original = operation / "local" / self.aid
        artifact = next(o for o in self.a["outputs"] if o["name"] == "taxonomy_candidate")
        raw = original / artifact["path"]
        # A generated artifact deliberately becomes a new source. It is then
        # protected as raw evidence even though it is located in old trash.
        manifest = {"schema_version": 1, "sources": [{"id": "REUSED", "title": "Reused generated source",
            "acquisition": {"origin": "local", "sha256": runs.file_hash(raw)[0], "bytes": raw.stat().st_size,
                            "local_path_relative_to_math_evidence": artifact["path"]}}]}
        runs.atomic_json(self.base / "reuse-manifest.json", manifest)
        spec = runs.read_json(self.base / "discovery-A.json")
        spec["inputs"] = {"manifest": "reuse-manifest.json", "data_root": str(original), "source_ids": ["REUSED"]}
        spec["sampling"] = {"REUSED": {"method": "all", "partition": None}}
        spec["discovery"]["readers"] = {"REUSED": {"format": "csv", "observation_level": "student", "fields": {}}}
        runs.atomic_json(self.base / "reuse.json", spec)
        runs.create_run(self.base / "reuse.json", self.root)
        with self.assertRaisesRegex(EvidenceError, "raw source"):
            purge(self.root, plan["operation_id"])
        self.assertTrue(raw.exists())

    def test_normal_dataset_client_has_no_maintenance_endpoint(self):
        store = object.__new__(DatasetStore)
        for endpoint in ("rpc/math_cleanup_evidence", "rpc/math_restore_taxonomy", "rpc/math_evidence_catalog"):
            with self.subTest(endpoint=endpoint), self.assertRaises(EvidenceError):
                store.request(endpoint, {})

    def test_plan_files_do_not_overwrite_another_review(self):
        path = self.base / "cleanup.json"
        first = self.plan()
        save_plan(path, first)
        save_plan(path, self.plan())
        (self.root / self.aid / "extra").write_text("changed")
        with self.assertRaises(EvidenceError):
            save_plan(path, self.plan())
        self.assertEqual(runs.read_json(path), first)

    def test_stored_taxonomy_references_block_or_include_all_dependent_datasets(self):
        store = MemoryStore()
        other = copy.deepcopy(next(iter(store.datasets.values())))
        other["application_run_id"] = "another-fixture-application"
        reidentify(other)
        store.publish(other)
        sha = next(iter(store.taxonomies))
        blocked = make_plan(self.root, selection(location="stored", taxonomies=[sha]), store)
        self.assertEqual(len(blocked["blockers"]), 2)
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, blocked, store)
        plan = make_plan(self.root, selection(location="stored", taxonomies=[sha], include_dependents=True), store)
        self.assertEqual(len(plan["stored"]["dataset_ids"]), 2)
        result = apply_plan(self.root, plan, store)
        self.assertTrue(result["stored_absence_verified"])
        self.assertFalse(store.datasets)
        self.assertFalse(store.taxonomies)
        restore(self.root, plan["operation_id"], store=store)
        self.assertEqual(len(store.datasets), 2)
        self.assertEqual(len(store.taxonomies), 1)

    def test_remote_backup_and_lost_response_resume_are_idempotent(self):
        store = MemoryStore()
        original = copy.deepcopy(store.datasets)
        did = next(iter(store.datasets))
        plan = make_plan(self.root, selection(location="all", run_ids=[self.aid], dataset_ids=[did]), store)
        store.fail_after_commit = True
        with self.assertRaisesRegex(EvidenceError, "retained"):
            apply_plan(self.root, plan, store)
        self.assertFalse(store.datasets)
        self.assertFalse((self.root / self.aid).exists())
        self.assertEqual(list_trash(self.root)[0]["state"], "remote_pending")
        loads = store.loads
        resumed = apply_plan(self.root, plan, store)
        self.assertTrue(resumed["remote_receipt"]["reused"])
        self.assertEqual(store.loads, loads)
        restore(self.root, plan["operation_id"], store=store)
        self.assertEqual(store.datasets, original)
        self.assertTrue((self.root / self.aid).exists())
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan, store)
        fresh = make_plan(self.root, selection(location="stored", dataset_ids=[did]), store)
        self.assertNotEqual(fresh["operation_id"], plan["operation_id"])

    def test_corrupt_backup_prevents_remote_restore(self):
        store = MemoryStore()
        did = next(iter(store.datasets))
        plan = make_plan(self.root, selection(location="stored", dataset_ids=[did]), store)
        result = apply_plan(self.root, plan, store)
        path = trash_directory(self.root, plan["operation_id"]) / result["backups"][0]["path"]
        path.write_text("{}")
        with self.assertRaises(EvidenceError):
            restore(self.root, plan["operation_id"], store=store)
        self.assertFalse(store.datasets)

    def test_project_change_and_remote_drift_fail_before_local_quarantine(self):
        store = MemoryStore()
        did = next(iter(store.datasets))
        plan = make_plan(self.root, selection(location="all", run_ids=[self.aid], dataset_ids=[did]), store)
        store.client.base = "https://differentprojectxxxx.supabase.co"
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan, store)
        store.client.base = plan["stored"]["project_url"]
        store.created[did] = "new creation"
        with self.assertRaises(EvidenceError):
            apply_plan(self.root, plan, store)
        self.assertTrue((self.root / self.aid).exists())

    def test_remote_unavailable_is_distinct_from_not_stored(self):
        class Offline:
            def catalog(self):
                raise EvidenceError("Fixture offline")
        data = inventory(self.root, "all", Offline())
        self.assertFalse(data["storage"]["available"])
        self.assertEqual(data["summary"]["stored_datasets"], None)
        self.assertTrue(all(t["storage_state"] == "unknown" for t in data["taxonomies"]))
        with self.assertRaises(EvidenceError):
            make_plan(self.root, selection(location="all", run_ids=[self.aid]), Offline())

    def test_cli_listing_preview_apply_and_restore_from_another_directory(self):
        command = [sys.executable, str(runs.ROOT / "manage.py"), "--runs-dir", str(self.root)]
        out = subprocess.run(command + ["list", "--location", "local", "--json"], cwd=self.base, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(out.stdout)["summary"]["local_runs"], 1)
        path = self.base / "cleanup.json"
        subprocess.run(command + ["cleanup", "--run", self.aid, "--out", str(path)], cwd=self.base, capture_output=True, text=True, check=True)
        rejected = subprocess.run(command + ["apply", str(path)], cwd=self.base, capture_output=True, text=True)
        self.assertEqual(rejected.returncode, 1)
        self.assertTrue((self.root / self.aid).exists())
        subprocess.run(command + ["apply", str(path), "--yes"], cwd=self.base, capture_output=True, text=True, check=True)
        op = runs.read_json(path)["operation_id"]
        subprocess.run(command + ["restore", op, "--yes"], cwd=self.base, capture_output=True, text=True, check=True)
        self.assertTrue((self.root / self.aid).exists())


if __name__ == "__main__":
    unittest.main()
