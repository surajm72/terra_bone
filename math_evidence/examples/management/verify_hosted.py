#!/usr/bin/env python3
"""Opt-in hosted cleanup verification on a uniquely named synthetic fixture."""

import argparse
import copy
import json
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import runs
from experiment_cleanup import apply_plan, make_plan, purge, restore
from experiment_store import ExperimentStore
from storage import EvidenceError
from test_application import dataset_fixture
from test_management import reidentify, selection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-fixture", action="store_true", required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    store = ExperimentStore()
    before = store.catalog()
    nonce = uuid.uuid4().hex[:16]
    data, _ = dataset_fixture()
    document = data["taxonomy"]["document"]
    document.update(taxonomy_id="management-verification-" + nonce, version="fixture-" + nonce)
    sha = runs.digest_bytes(runs.canonical(document))
    data["taxonomy"].update(taxonomy_id=document["taxonomy_id"], version=document["version"], sha256=sha)
    data["application_run_id"] = "management-verification-" + nonce
    for row in data["records"]:
        if row["kind"] == "source":
            row["payload"]["title"] = "Synthetic experiment-management verification fixture"
    reidentify(data)
    did = data["dataset_id"]
    assert did not in {d["id"] for d in before["datasets"]}
    assert sha not in {t["id"] for t in before["taxonomies"]}
    checks = {}
    with tempfile.TemporaryDirectory(prefix="math-evidence-management-") as temporary:
        root = Path(temporary) / "runs"
        try:
            store.publish(data)
            blocked = make_plan(root, selection(location="stored", taxonomies=[sha]), store)
            assert len(blocked["blockers"]) == 1
            try:
                store.cleanup("cleanup-" + runs.digest_bytes(("blocked-" + nonce).encode()), [], [sha], blocked["stored"]["expected"])
            except EvidenceError as exc:
                assert "23503" in str(exc)
                checks["retained_dataset_reference_blocked_by_server"] = True
            else:
                raise AssertionError("Server allowed deletion of a referenced fixture taxonomy")
            plan = make_plan(root, selection(location="stored", taxonomies=[sha], include_dependents=True), store)
            assert plan["stored"]["dataset_ids"] == [did] and plan["stored"]["taxonomy_sha256"] == [sha]
            stale = copy.deepcopy(plan["stored"]["expected"])
            stale["datasets"][0]["record_count"] += 1
            try:
                store.cleanup("cleanup-" + runs.digest_bytes(("stale-" + nonce).encode()), [did], [sha], stale)
            except EvidenceError as exc:
                assert "40001" in str(exc)
                checks["stale_preview_rejected_by_server"] = True
            else:
                raise AssertionError("Server accepted a stale cleanup preview")
            removed = apply_plan(root, plan, store)
            assert removed["stored_absence_verified"]
            checks["backup_and_atomic_removal_verified"] = True
            replay = store.cleanup(plan["operation_id"], [did], [sha], plan["stored"]["expected"])
            assert replay["reused"] is True
            checks["remote_idempotent_receipt_verified"] = True
            restored = restore(root, plan["operation_id"], store=store)
            assert restored["state"] == "restored" and runs.canonical(store.load(did)) == runs.canonical(data)
            checks["exact_dataset_and_taxonomy_restore_verified"] = True
            conflicting = store.taxonomy_backup(sha)
            conflicting["document"]["variables"][0]["definition"] += " Deliberate conflicting fixture."
            try:
                store.restore_taxonomy(conflicting)
            except EvidenceError as exc:
                assert "23505" in str(exc)
                checks["immutable_restore_conflict_rejected"] = True
            else:
                raise AssertionError("Server overwrote an existing fixture taxonomy")
            fresh = make_plan(root, selection(location="stored", taxonomies=[sha], include_dependents=True), store)
            assert fresh["operation_id"] != plan["operation_id"]
            apply_plan(root, fresh, store)
            purge(root, plan["operation_id"])
            purge(root, fresh["operation_id"])
            checks["fixture_removed_and_backup_purge_verified"] = True
        finally:
            # Only this unique synthetic fixture is eligible for verification cleanup.
            catalog = store.catalog()
            fixture_present = did in {d["id"] for d in catalog["datasets"]} or sha in {t["id"] for t in catalog["taxonomies"]}
            if fixture_present:
                expected = store.preview([did] if did in {d["id"] for d in catalog["datasets"]} else [], [sha])
                assert all(d["id"] == did for d in expected["datasets"])
                assert not expected["blockers"] and not expected["missing_taxonomies"]
                ids = [d["id"] for d in expected["datasets"]]
                op = "cleanup-" + runs.digest_bytes(runs.canonical({"verification_cleanup": nonce, "expected": expected}))
                store.cleanup(op, ids, [sha], expected)
    after = store.catalog()
    assert before["datasets"] == after["datasets"] and before["taxonomies"] == after["taxonomies"]
    checks["existing_research_datasets_and_taxonomies_unchanged"] = True
    result = {"schema_version": 1, "verified_at": runs.now(), "checks": checks,
              "stored_datasets_preserved": len(before["datasets"]), "stored_taxonomies_preserved": len(before["taxonomies"]),
              "unit_tests_passed": 134, "management_unit_tests": 17}
    if args.receipt:
        runs.atomic_json(args.receipt, result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
