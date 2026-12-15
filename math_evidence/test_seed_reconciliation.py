"""Seed expansion, review boundaries, lineage, persistence and downstream compatibility."""

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import merge_taxonomies
import runs
import seed_discovery
import seed_domains
import seed_reconciliation as seeds
import taxonomy_store
import test_merging
from dataset_model import build_dataset, validate_dataset
from experiment_catalog import inventory
from storage import EvidenceError
from taxonomy import validate_taxonomy
from test_application import fixture
from test_merging import bundle, combine


def inputs(items=None):
    items = items or [bundle("A"), bundle("B", context={"instrument": "Different exam"})]
    taxonomy = combine(items)["taxonomy_candidate"]
    fields = [p for b, _ in items for p in b["fields"]]
    registry, catalog = seed_domains.load_registry()
    binding = {"catalog_sha256": registry["catalog"]["sha256"],
               "value_domains_sha256": runs.file_hash(seed_domains.DEFAULT_REGISTRY)[0],
               "source_taxonomy_sha256": runs.digest_bytes(seeds.document_bytes(taxonomy))}
    return taxonomy, catalog, registry, fields, binding


def discover(values, review=None, hints=None, version="seeded-test", previous=None):
    taxonomy, catalog, registry, fields, binding = values
    return seeds.build(taxonomy, catalog, registry, fields, version, binding, hints, review, previous)


def decision(member, target="concept.algebra_assessment_achievement", profile="source_score"):
    return {"member_id": member["id"], "action": "link", "target_ids": [target], "profile_id": profile,
            "relationship": "single", "context": {}, "reviewer": "Synthetic test reviewer", "rationale": "Fixture-only source definition review.",
            "evidence_refs": member["field_ids"]}


def review(values, decisions=(), extensions=()):
    return {"schema_version": 1, "inputs": copy.deepcopy(values[4]), "decisions": list(decisions), "extensions": list(extensions)}


def extension(member, kind, payload, expected=None):
    return {"kind": kind, "payload": payload, "expected_sha256": expected, "reviewer": "Synthetic test reviewer",
            "rationale": "Fixture-only extension review.", "evidence_refs": member["field_ids"]}


class SeedReconciliationTests(unittest.TestCase):
    def test_seed_proposals_preserve_inputs_and_distinct_operational_measurements(self):
        values = inputs()
        before = copy.deepcopy(values)
        result = discover(values)
        self.assertEqual(values, before)
        self.assertEqual(result["taxonomy_candidate"]["variables"], values[0]["variables"])
        self.assertEqual(result["taxonomy_candidate"]["reconciliation"], values[0]["reconciliation"])
        self.assertEqual(len(result["taxonomy_candidate"]["variables"]), 2)
        self.assertTrue(all(m["status"] != "reviewed" for m in result["concept_mappings"]["mappings"]))
        self.assertEqual(result["review_report"]["concepts"], 80)
        self.assertEqual(discover(values), result)

    def test_review_is_required_bound_to_inputs_and_uses_only_member_evidence(self):
        values = inputs()
        member = values[0]["reconciliation"]["members"][0]
        accepted = decision(member)
        result = discover(values, review(values, [accepted]))
        mapping = next(m for m in result["concept_mappings"]["mappings"] if m["member_id"] == member["id"])
        self.assertEqual(mapping["status"], "reviewed")
        self.assertEqual(mapping["domain_assessment"]["status"], "needs_review")
        for broken in ("reviewer", "evidence_refs", "inputs"):
            document = review(values, [copy.deepcopy(accepted)])
            if broken == "reviewer":
                document["decisions"][0]["reviewer"] = "unreviewed"
            elif broken == "evidence_refs":
                document["decisions"][0]["evidence_refs"] = ["another-source-field"]
            else:
                document["inputs"]["catalog_sha256"] = "0" * 64
            with self.assertRaises(EvidenceError):
                discover(values, document)

    def test_known_unit_conflicts_and_context_replacement_cannot_be_approved(self):
        values = inputs()
        member = values[0]["reconciliation"]["members"][0]
        for target, profile in (("concept.attendance_rate", "percent"), ("concept.class_size", "class_students")):
            with self.assertRaisesRegex(EvidenceError, "source type/unit"):
                discover(values, review(values, [decision(member, target, profile)]))
        selected = decision(member)
        selected["context"] = {"instrument": "Different inferred instrument"}
        with self.assertRaisesRegex(EvidenceError, "replace a known"):
            discover(values, review(values, [selected]))

    def test_exact_units_select_percent_without_using_observed_magnitude(self):
        values = inputs([bundle("A", name="Attendance rate", data_type="continuous", unit="percent")])
        values[3][0]["numeric_range"] = {"min": 0, "max": 101}
        member = values[0]["reconciliation"]["members"][0]
        hints = {"links": [{"variable_id": member["source_variable_id"], "target_ids": ["concept.attendance_rate"]}]}
        result = discover(values, hints=hints)
        mapping = result["concept_mappings"]["mappings"][0]
        self.assertEqual(mapping["profile_id"], "percent")
        assessment = mapping["domain_assessment"]
        self.assertEqual(assessment["status"], "violates_domain")
        self.assertEqual([c["result"]["raw_value"] for c in assessment["checks"]], [0, 101])
        self.assertIn("coverage", assessment)
        self.assertEqual(result["value_domains"]["profiles"], values[2]["profiles"])

    def test_composites_cannot_produce_scalar_component_values(self):
        values = inputs([bundle("A")])
        member = values[0]["reconciliation"]["members"][0]
        hint = {"links": [{"variable_id": member["source_variable_id"], "target_ids": ["concept.conceptual_understanding", "concept.procedural_fluency"]}]}
        result = discover(values, hints=hint)
        mapping = result["concept_mappings"]["mappings"][0]
        self.assertEqual(mapping["relationship"], "composite")
        self.assertIsNone(mapping["profile_id"])
        self.assertIsNone(mapping["domain_assessment"])
        selected = decision(member)
        selected.update(target_ids=hint["links"][0]["target_ids"], relationship="composite")
        with self.assertRaisesRegex(EvidenceError, "scalar profile"):
            discover(values, review(values, [selected]))

    def test_review_can_add_a_concept_profile_and_assignment_as_a_new_version(self):
        values = inputs([bundle("A", name="Unfamiliar fixture measurement")])
        member = values[0]["reconciliation"]["members"][0]
        target = seeds.new_target_suggestion(member)["payload"]
        target["domain"] = "performance"
        profile = copy.deepcopy(next(p for p in values[2]["profiles"] if p["id"] == "item_count"))
        profile.update(id="fixture_points", label="Synthetic source points", unit="points")
        assignment = {"target_id": target["id"], "profile_ids": [profile["id"]], "required_context": [], "note": "Fixture instrument only."}
        changes = [extension(member, "add_concept", target), extension(member, "add_profile", profile), extension(member, "set_assignment", assignment)]
        result = discover(values, review(values, [decision(member, target["id"], profile["id"])], changes))
        self.assertEqual(result["review_report"]["concepts"], 81)
        self.assertEqual(result["review_report"]["domain_profiles"], 27)
        self.assertEqual(result["concept_catalog"]["base_version"], values[1]["version"])
        self.assertEqual(result["value_domains"]["base_sha256"], values[4]["value_domains_sha256"])
        self.assertEqual(result["value_domains"]["catalog"]["sha256"], runs.digest_bytes(seeds.document_bytes(result["concept_catalog"])))
        self.assertEqual(len(values[1]["concepts"]), 80)
        validate_taxonomy(result["taxonomy_candidate"])

    def test_domain_edits_require_expected_hash_and_cannot_overwrite_additions(self):
        values = inputs([bundle("A")])
        member = values[0]["reconciliation"]["members"][0]
        profile = copy.deepcopy(next(p for p in values[2]["profiles"] if p["id"] == "source_score"))
        change = extension(member, "revise_profile", profile, "0" * 64)
        with self.assertRaisesRegex(EvidenceError, "expected hash"):
            discover(values, review(values, extensions=[change]))
        change["expected_sha256"] = seeds.object_hash(profile)
        profile["rationale"] = "Updated fixture review note without a scale conversion."
        change["payload"] = profile
        result = discover(values, review(values, extensions=[change]))
        self.assertEqual(next(p for p in result["value_domains"]["profiles"] if p["id"] == profile["id"])["rationale"], profile["rationale"])
        change["kind"] = "add_profile"
        with self.assertRaises(EvidenceError):
            discover(values, review(values, extensions=[change]))

    def test_reviewed_mapping_carries_forward_and_rechecks_domains(self):
        values = inputs([bundle("A")])
        values[3][0]["numeric_range"] = {"min": 0, "max": 42}
        member = values[0]["reconciliation"]["members"][0]
        selected = decision(member)
        selected["context"] = {"source_bounds": {"minimum": 0, "maximum": 50}, "scoring_rule": "number correct", "measurement_window": "posttest"}
        first = discover(values, review(values, [selected]))
        next_values = (values[0], first["concept_catalog"], first["value_domains"], values[3], {
            "catalog_sha256": runs.digest_bytes(seeds.document_bytes(first["concept_catalog"])),
            "value_domains_sha256": runs.digest_bytes(seeds.document_bytes(first["value_domains"])),
            "source_taxonomy_sha256": values[4]["source_taxonomy_sha256"]})
        second = discover(next_values, version="seeded-next", previous=first["taxonomy_candidate"])
        mapping = second["concept_mappings"]["mappings"][0]
        self.assertEqual(mapping["status"], "reviewed")
        self.assertEqual(mapping["basis"], "previous_reviewed_mapping")
        self.assertEqual([c["result"]["raw_value"] for c in mapping["domain_assessment"]["checks"]], [0, 42])
        self.assertTrue(all(c["result"]["registry_version"] == "seeded-next" for c in mapping["domain_assessment"]["checks"]))
        deferred = seeds.make_review_template(first)["decisions"][0]
        deferred.update(action="defer", target_ids=[], profile_id=None, context={}, reviewer="unreviewed")
        third = discover(next_values, review(next_values, [deferred]), version="seeded-deferred", previous=first["taxonomy_candidate"])
        self.assertEqual(third["concept_mappings"]["mappings"][0]["status"], "proposed")

    def test_tampered_mapping_or_domain_checks_fail_validation(self):
        values = inputs([bundle("A", name="Attendance rate", data_type="continuous", unit="percent")])
        values[3][0]["numeric_range"] = {"min": 0, "max": 101}
        member = values[0]["reconciliation"]["members"][0]
        result = discover(values, hints={"links": [{"variable_id": member["source_variable_id"], "target_ids": ["concept.attendance_rate"]}]})
        candidate = copy.deepcopy(result["taxonomy_candidate"])
        candidate["concept_seed"]["mappings"][0]["domain_assessment"]["status"] = "compatible"
        with self.assertRaisesRegex(EvidenceError, "assessment"):
            validate_taxonomy(candidate)
        candidate = copy.deepcopy(result["taxonomy_candidate"])
        candidate["concept_seed"]["mappings"][0]["canonical_variable_id"] = "invented"
        with self.assertRaises(EvidenceError):
            validate_taxonomy(candidate)

    def test_paper_application_preserves_records_and_embeds_seed_layer(self):
        tax, upstream, source = fixture()
        b = {"run_id": upstream["run_id"], "fingerprint": upstream["fingerprint"], "source_ids": [source["source_id"]],
             "taxonomy": tax, "fields": upstream["mappings"]["fields"], "mappings": upstream["mappings"]}
        values = inputs([(b, source)])
        seeded = discover(values)["taxonomy_candidate"]
        before, _ = build_dataset("application-test", values[0], "a" * 64, [upstream], [source], [])
        after, _ = build_dataset("application-test", seeded, "b" * 64, [upstream], [source], [])
        self.assertEqual(before["records"], after["records"])
        self.assertEqual(after["taxonomy"]["document"]["concept_seed"], seeded["concept_seed"])
        validate_dataset(after)

    def test_standalone_taxonomy_storage_roundtrip_is_idempotent_and_verified(self):
        candidate = discover(inputs())["taxonomy_candidate"]
        class Store:
            client = SimpleNamespace(base="https://fixture.supabase.co")
            def restore_taxonomy(self, row):
                self.row = copy.deepcopy(row)
            def taxonomy_backup(self, sha):
                return {**copy.deepcopy(self.row), "created_at": "fixture"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "taxonomy.json"
            runs.atomic_json(path, candidate)
            store = Store()
            first = taxonomy_store.publish(path, store)
            second = taxonomy_store.publish(path, store)
            self.assertEqual(first, second)
            self.assertTrue(first["round_trip_verified"])
            with patch.object(store, "taxonomy_backup", return_value={**store.row, "document": {}}):
                with self.assertRaisesRegex(EvidenceError, "round-trip"):
                    taxonomy_store.publish(path, store)


class SeedRunTests(unittest.TestCase):
    def setUp(self):
        test_merging.MergeRunTests.setUp(self)
        upstream = merge_taxonomies.execute(self.path, self.root / "runs")
        registry, catalog = seed_domains.load_registry()
        self.seed_spec = copy.deepcopy(self.spec)
        self.seed_spec.pop("reconciliation")
        self.seed_spec.update(schema_version=7, name="fixture-seed", outputs=[{"name": k, "description": k, "required": True} for k in sorted(seeds.OUTPUTS)],
            seed_reconciliation={"source_run": {"path": upstream["run_dir"], "fingerprint": upstream["fingerprint"]},
                "catalog": {"path": str(runs.ROOT / registry["catalog"]["path"]), "version": catalog["version"], "sha256": registry["catalog"]["sha256"]},
                "value_domains": {"path": str(seed_domains.DEFAULT_REGISTRY), "version": registry["version"], "sha256": runs.file_hash(seed_domains.DEFAULT_REGISTRY)[0]},
                "review": None, "link_hints": None, "previous_taxonomy": None})
        self.seed_path = self.root / "seed.json"
        runs.atomic_json(self.seed_path, self.seed_spec)

    def test_full_run_freezes_replays_exports_review_and_preserves_dependencies(self):
        with patch("paper_api.request_json", side_effect=AssertionError("No model calls")):
            result = seed_discovery.execute(self.seed_path, self.root / "runs")
            replay = seed_discovery.execute(self.seed_path, self.root / "runs")
        self.assertTrue(replay["reused"])
        self.assertEqual(result["outputs"], replay["outputs"])
        artifacts = seed_discovery.artifacts_for(result)
        template = seeds.make_review_template(artifacts)
        self.assertTrue(all(d["action"] == "defer" for d in template["decisions"]))
        domains_output = next(o for o in result["outputs"] if o["name"] == "value_domains")
        seed_domains.load_registry(Path(result["run_dir"]) / domains_output["path"])
        catalog = inventory(self.root / "runs", "local")
        row = next(r for r in catalog["runs"] if r["id"] == result["run_id"])
        self.assertIn(Path(self.seed_spec["seed_reconciliation"]["source_run"]["path"]).name, row["dependencies"])
        self.assertTrue(any(t.get("concept_count") == 80 for t in catalog["taxonomies"]))
        command = [sys.executable, str(runs.ROOT / "seed_discovery.py"), str(self.seed_path), "--runs-dir", str(self.root / "runs")]
        target = self.root / "review.json"
        child = subprocess.run(command + ["--write-review-template", str(target)], cwd=self.root, capture_output=True, text=True, check=True)
        self.assertTrue(json.loads(child.stdout)["reused"])
        original = target.read_bytes()
        child = subprocess.run(command + ["--write-review-template", str(target)], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(child.returncode, 1)
        self.assertEqual(target.read_bytes(), original)

    def test_stale_seed_hash_fails_before_creating_a_run(self):
        self.seed_spec["seed_reconciliation"]["catalog"]["sha256"] = "0" * 64
        runs.atomic_json(self.seed_path, self.seed_spec)
        with self.assertRaisesRegex(EvidenceError, "hash mismatch"):
            seed_discovery.execute(self.seed_path, self.root / "runs")

    def test_reviewed_rerun_creates_a_new_candidate_and_keeps_old_output(self):
        first = seed_discovery.execute(self.seed_path, self.root / "runs")
        artifacts = seed_discovery.artifacts_for(first)
        review_doc = seeds.make_review_template(artifacts)
        mid = artifacts["taxonomy_candidate"]["reconciliation"]["members"][0]
        review_doc["decisions"] = [decision(mid)]
        review_path = self.root / "accepted-review.json"
        runs.atomic_json(review_path, review_doc)
        self.seed_spec["seed_reconciliation"]["review"] = {"path": str(review_path), "sha256": runs.file_hash(review_path)[0]}
        runs.atomic_json(self.seed_path, self.seed_spec)
        second = seed_discovery.execute(self.seed_path, self.root / "runs")
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual(second["report"]["mapping_status_counts"]["reviewed"], 1)
        self.assertTrue(runs.inspect_run(first["run_dir"], verify=True))
        review_path.write_text(review_path.read_text() + "\n")
        with self.assertRaisesRegex(EvidenceError, "hash mismatch"):
            seed_discovery.execute(self.seed_path, self.root / "runs")

    def test_hosted_outage_returns_completed_local_paths_without_claiming_a_save(self):
        output = io.StringIO()
        with patch("taxonomy_store.publish", side_effect=EvidenceError("Fixture service unavailable (HTTP 526).")), redirect_stdout(output):
            status = seed_discovery.main([str(self.seed_path), "--runs-dir", str(self.root / "runs"), "--publish"])
        result = json.loads(output.getvalue())
        self.assertEqual(status, 2)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["storage"]["round_trip_verified"])
        self.assertEqual(result["storage"]["status"], "unconfirmed")
        self.assertTrue(runs.inspect_run(result["run_dir"], verify=True))


if __name__ == "__main__":
    unittest.main()
