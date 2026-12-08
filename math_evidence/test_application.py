"""Application contracts, taxonomy binding, frozen evidence, and storage replay tests."""

import copy
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import apply_taxonomy
import runs
from dataset_model import bind_value, build_dataset, validate_dataset
from dataset_store import DatasetStore
from paper_records import evidence_profiles
from storage import EvidenceError
from taxonomy import reconcile
from test_papers import PACKET, CITE, example


def fixture(source_sha=None):
    evidence = example()
    course = evidence["variables"][0]
    course["categories"] = [{"label": name, "order": None, "aliases": aliases, "citations": [CITE]} for name, aliases in
                            [("Online", ["web course"]), ("Face-to-Face", ["F2F"])]]
    finding = evidence["findings"][0]
    finding.update(intervention="Online", comparator="F2F")
    finding["statistics"][0]["group"] = "Online"
    finding["statistics"].append({**copy.deepcopy(finding["statistics"][0]), "group": "F2F", "value": 58})
    packet = {**PACKET, "source_sha256": source_sha or PACKET["source_sha256"]}
    profiles, findings = evidence_profiles(evidence, packet)
    base = runs.read_json(Path(__file__).parent / "taxonomies/empty.json")
    taxonomy, mappings, _, _ = reconcile(base, profiles, "fixture-candidate")
    paper = {**evidence, "findings": findings, "source_id": "PTEST", "source_sha256": packet["source_sha256"],
             "extraction_method": "synthetic_test_fixture", "accepted_model": {"resolved_model": "fixture"}}
    source = {"source_id": "PTEST", "sha256": packet["source_sha256"], "title": "Synthetic evidence", "bytes": 10}
    bundle = {"run_id": "fixture-discovery", "fingerprint": "b" * 64, "papers": [paper], "mappings": {"fields": profiles, "mappings": mappings}}
    return taxonomy, bundle, source


def dataset_fixture():
    taxonomy, bundle, source = fixture()
    return build_dataset("application-fixture", taxonomy, "c" * 64, [bundle], [source], [])


class DatasetTests(unittest.TestCase):
    def test_x_y_aliases_and_original_values_are_retained(self):
        dataset, report = dataset_fixture()
        validate_dataset(dataset)
        self.assertEqual(dataset["record_counts"], {"source": 1, "study": 1, "finding": 1, "variable_role": 2, "statistic": 2})
        x = next(r for r in dataset["records"] if r["kind"] == "variable_role" and r["payload"]["role"] == "assigned_intervention")
        variable = next(v for v in dataset["taxonomy"]["document"]["variables"] if v["id"] == x["variable_id"])
        face = next(c for c in variable["categories"] if c["label"] == "Face-to-Face")
        self.assertEqual(x["payload"]["comparator"]["category_ids"], [face["id"]])
        self.assertEqual(x["payload"]["comparator"]["raw_label"], "F2F")
        self.assertEqual(sorted(r["payload"]["value"] for r in dataset["records"] if r["kind"] == "statistic"), [58, 63])
        self.assertEqual(report["flag_counts"]["contrast_precision_not_reported"], 1)
        self.assertEqual(report["finding_checks"][0]["statistical_eligibility"], "not_assessed")

    def test_mapping_does_not_infer_pooled_membership(self):
        tax, _, _ = fixture()
        variable = next(v for v in tax["variables"] if v["data_type"] == "categorical")
        bound = bind_value(variable, "PTEST", "course", "Both courses pooled", [])
        self.assertEqual(bound["status"], "unresolved")
        explicit = [{"source_id": "PTEST", "paper_variable_id": "course", "raw_label": "Both courses pooled", "category_labels": ["Online", "F2F"], "review_status": "provisional", "rationale": "Fixture grouping"}]
        bound = bind_value(variable, "PTEST", "course", "Both courses pooled", explicit)
        self.assertEqual(bound["status"], "mapped_set")
        self.assertEqual(len(bound["category_ids"]), 2)
        explicit[0]["category_labels"] = ["Face-to-Face", "F2F"]
        with self.assertRaises(EvidenceError):
            bind_value(variable, "PTEST", "course", "Both courses pooled", explicit)

    def test_missing_taxonomy_variable_stays_unmapped(self):
        tax, bundle, source = fixture()
        tax["variables"] = [v for v in tax["variables"] if v["data_type"] == "categorical"]
        data, report = build_dataset("app", tax, "c" * 64, [bundle], [source], [])
        finding = next(r for r in data["records"] if r["kind"] == "finding")
        self.assertIsNone(finding["variable_id"])
        self.assertIn("outcome_mapping_unmapped", report["flag_counts"])

    def test_unresolved_outcome_is_preserved_and_flagged(self):
        tax, bundle, source = fixture()
        target = next(v for v in tax["variables"] if v["role"] == "measure")
        target.update(data_type="unresolved", unit=None, unit_status="not_applicable")
        profile = next(p for p in bundle["mappings"]["fields"] if p["role"] == "measure")
        profile.update(data_type="unresolved", unit=None, unit_status="not_applicable")
        data, report = build_dataset("app", tax, "c" * 64, [bundle], [source], [])
        self.assertEqual(data["record_counts"]["finding"], 1)
        self.assertIn("outcome_mapping_unresolved_type", report["flag_counts"])

    def test_variable_type_or_unit_changes_require_explicit_review(self):
        tax, bundle, source = fixture()
        next(v for v in tax["variables"] if v["role"] == "measure")["unit"] = "different scale"
        _, report = build_dataset("app", tax, "c" * 64, [bundle], [source], [])
        self.assertIn("outcome_mapping_incompatible", report["flag_counts"])

    def test_group_standard_error_is_not_contrast_precision(self):
        tax, bundle, source = fixture()
        bundle["papers"][0]["findings"][0]["statistics"].append({"label": "Arm SE", "statistic_type": "standard_error", "value": 2, "operator": "=", "unit": "score", "group": "Online", "adjustment": "not_reported", "citations": [CITE]})
        _, report = build_dataset("app", tax, "c" * 64, [bundle], [source], [])
        self.assertFalse(report["finding_checks"][0]["has_reported_precision"])

    def test_duplicate_sources_and_unused_bindings_are_rejected(self):
        tax, bundle, source = fixture()
        with self.assertRaises(EvidenceError):
            build_dataset("app", tax, "c" * 64, [bundle, bundle], [source], [])
        with self.assertRaises(EvidenceError):
            build_dataset("app", tax, "c" * 64, [bundle], [source], [{"source_id": "PTEST", "paper_variable_id": "course", "raw_label": "unused", "category_labels": ["Online"], "review_status": "provisional", "rationale": "unused"}])

    def test_stale_field_provenance_or_unverified_findings_are_rejected(self):
        tax, bundle, source = fixture()
        bundle["mappings"]["fields"][0]["source_sha256"] = "0" * 64
        with self.assertRaises(EvidenceError):
            build_dataset("app", tax, "c" * 64, [bundle], [source], [])
        tax, bundle, source = fixture()
        bundle["papers"][0]["findings"][0]["source_verified"] = False
        with self.assertRaises(EvidenceError):
            build_dataset("app", tax, "c" * 64, [bundle], [source], [])

    def test_integrity_cross_study_and_foreign_categories(self):
        data, _ = dataset_fixture()
        changed = copy.deepcopy(data)
        changed["records"][-1]["payload"]["value"] = 99
        with self.assertRaises(EvidenceError):
            validate_dataset(changed)
        changed = copy.deepcopy(data)
        changed["records"][-1]["study_id"] = "missing"
        with self.assertRaises(EvidenceError):
            validate_dataset(changed)
        changed = copy.deepcopy(data)
        changed["records"][-1]["payload"]["group_binding"]["category_ids"] = ["foreign-category"]
        with self.assertRaises(EvidenceError):
            validate_dataset(changed)


class ApplicationRunTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        raw = self.root / "source.pdf"
        raw.write_bytes(b"Synthetic precompiled evidence fixture")
        sha, size = runs.file_hash(raw)
        tax, bundle, source = fixture(sha)
        packet = {**PACKET, "source_sha256": sha}
        # Source identities in this precompiled fixture follow the actual temporary raw file.
        paper = bundle["papers"][0]
        paper["source_sha256"] = sha
        runs.atomic_json(self.root / "manifest.json", {"schema_version": 1, "sources": [{"id": "PTEST", "title": "Synthetic", "acquisition": {"origin": "local", "sha256": sha, "bytes": size, "local_path_relative_to_math_evidence": raw.name}}]})
        runs.atomic_json(self.root / "tax.json", tax)
        spec = runs.read_json(Path(__file__).parent / "run_specs/paper_discovery.json")
        spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["PTEST"]}
        spec["sampling"] = {"PTEST": {"method": "all", "partition": None}}
        spec["paper_discovery"]["sources"] = {"PTEST": {"result_pages": [1], "render_pages": []}}
        spec["paper_discovery"]["base_taxonomy"]["path"] = str(Path(__file__).parent.resolve() / "taxonomies/empty.json")
        spec["prompts"][0]["path"] = str(Path(__file__).parent.resolve() / "prompts/paper_discovery_v1.md")
        runs.atomic_json(self.root / "discovery.json", spec)
        upstream = runs.create_run(self.root / "discovery.json", self.root / "runs")
        self.upstream = Path(upstream["run_dir"])
        runs.transition(self.upstream, "running")
        artifacts = {"paper_packets": packet, "paper_evidence": paper, "model_responses": {"synthetic_fixture": True}, "taxonomy_candidate": tax,
                     "source_mappings": bundle["mappings"], "change_proposals": {"proposals": []}, "review_report": {"synthetic_fixture": True}}
        for role, content in artifacts.items():
            path = self.root / (role + ".json")
            runs.atomic_json(path, content)
            runs.record_output(self.upstream, role, path)
        runs.transition(self.upstream, "completed")
        self.spec = copy.deepcopy(spec)
        self.spec.update(schema_version=4, mode="application", model=None, prompts=[], code={"version": "application-fixture", "files": []})
        self.spec.pop("paper_discovery")
        self.spec["taxonomy"] = {"path": "tax.json", "version": tax["version"], "sha256": runs.file_hash(self.root / "tax.json")[0]}
        self.spec["outputs"] = [{"name": name, "description": name, "required": True} for name in sorted(apply_taxonomy.OUTPUTS)]
        self.spec["application"] = {"evidence_runs": [{"path": str(self.upstream), "fingerprint": upstream["fingerprint"]}], "taxonomy_policy": "allow_provisional", "value_bindings": []}
        self.path = self.root / "application.json"
        runs.atomic_json(self.path, self.spec)

    def test_real_application_freezes_evidence_and_replays_without_model(self):
        with patch("paper_api.request_json", side_effect=AssertionError("Application must not call a model")):
            first = apply_taxonomy.execute(self.path, self.root / "applications")
            second = apply_taxonomy.execute(self.path, self.root / "applications")
        self.assertEqual(first["status"], "completed")
        self.assertTrue(second["reused"])
        self.assertEqual(first["dataset_id"], second["dataset_id"])
        self.assertEqual(first["record_counts"]["finding"], 1)
        verified = runs.inspect_run(first["run_dir"], verify=True)
        self.assertEqual(verified["attempts"], 1)
        lock, _ = runs.load_run(first["run_dir"])
        self.assertTrue(any(a["kind"] == "evidence" for a in lock["definition"]["assets"]))

    def test_candidate_needs_explicit_provisional_policy(self):
        self.spec["application"]["taxonomy_policy"] = "require_finalized"
        runs.atomic_json(self.path, self.spec)
        with self.assertRaisesRegex(EvidenceError, "finalized"):
            runs.prepare(self.path)

    def test_changed_taxonomy_or_upstream_fingerprint_fails(self):
        self.spec["taxonomy"]["sha256"] = "0" * 64
        runs.atomic_json(self.path, self.spec)
        with self.assertRaises(EvidenceError):
            runs.prepare(self.path)
        self.spec["taxonomy"]["sha256"] = runs.file_hash(self.root / "tax.json")[0]
        self.spec["application"]["evidence_runs"][0]["fingerprint"] = "0" * 64
        runs.atomic_json(self.path, self.spec)
        with self.assertRaises(EvidenceError):
            runs.prepare(self.path)


class StoreTests(unittest.TestCase):
    def memory_store(self):
        store = object.__new__(DatasetStore)
        store.client = SimpleNamespace(base="https://fixture.supabase.co")
        state = {}
        def request(resource, payload=None, parameters=None):
            if resource == "rpc/math_store_dataset":
                reused = "dataset" in state
                if reused and state["dataset"] != payload["p_dataset"]:
                    raise EvidenceError("Immutable fixture conflict")
                state["dataset"] = copy.deepcopy(payload["p_dataset"])
                return {"dataset_id": state["dataset"]["dataset_id"], "reused": reused, "record_count": len(state["dataset"]["records"])}
            dataset = copy.deepcopy(state["dataset"])
            if resource == "math_datasets":
                dataset.pop("records")
                dataset["taxonomy"].pop("document")
                return [{"metadata": dataset}]
            if resource == "math_taxonomy_versions":
                return [{"document": dataset["taxonomy"]["document"]}]
            start = int(parameters["offset"])
            return dataset["records"][start:start + 500]
        store.request = request
        return store, state

    def test_publish_readback_and_idempotent_repeat(self):
        data, _ = dataset_fixture()
        store, _ = self.memory_store()
        first = store.publish(data)
        second = store.publish(data)
        self.assertTrue(first["round_trip_verified"])
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])

    def test_pagination_and_corruption_detection(self):
        data, _ = dataset_fixture()
        template = next(r for r in data["records"] if r["kind"] == "statistic")
        for i in range(510):
            row = copy.deepcopy(template);row["id"] = "stat_fixture_" + str(i)
            data["records"].append(row)
        data["record_counts"]["statistic"] += 510
        body = {k:v for k,v in data.items() if k not in {"dataset_id","fingerprint"}}
        data["fingerprint"] = runs.digest_bytes(runs.canonical(body));data["dataset_id"] = "dataset-" + data["fingerprint"][:24]
        store, state = self.memory_store()
        self.assertTrue(store.publish(data)["round_trip_verified"])
        state["dataset"]["records"][-1]["payload"]["value"] = 99
        with self.assertRaises(EvidenceError):
            store.load(data["dataset_id"])

    def test_storage_errors_do_not_echo_credentials(self):
        secret = "sb_secret_fixture_private"
        config = {"SUPABASE_URL": "https://abcdefghijklmnopqrst.supabase.co", "SUPABASE_SECRET_KEY": secret, "SUPABASE_DATASETS_BUCKET": "datasets", "SUPABASE_RESEARCH_BUCKET": "research"}
        store = DatasetStore(config)
        error = HTTPError(config["SUPABASE_URL"], 403, "denied", {}, BytesIO(json.dumps({"code": "42501", "message": secret}).encode()))
        with patch.object(store.client.opener, "open", side_effect=error):
            with self.assertRaises(EvidenceError) as caught:
                store.load("dataset-" + "a" * 24)
        self.assertIn("42501", str(caught.exception))
        self.assertNotIn(secret, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
