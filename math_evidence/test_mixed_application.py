"""Mixed-source application: frozen inputs, canonical rows and legacy compatibility."""

import copy
import unittest
from pathlib import Path
from unittest.mock import patch

import apply_taxonomy
import discover
import merge_taxonomies
import runs
import test_application as application_tests
from dataset_model import validate_dataset
from dataset_readers import florida_exclusion, observation_rows, profile_source
from outcome_comparability import bucket_ids
from storage import EvidenceError
from tabular_application import field_comparison


def rehash(data):
    body = {k: v for k, v in data.items() if k not in {"dataset_id", "fingerprint"}}
    data["fingerprint"] = runs.digest_bytes(runs.canonical(body))
    data["dataset_id"] = "dataset-" + data["fingerprint"][:24]
    return data


class MixedRunTests(application_tests.ApplicationRunTests):
    def setUp(self):
        super().setUp()
        self.raw = self.root / "schools.csv"
        self.raw.write_text("school_id,Format,Score\n001,Online,42\n002,online,*\n003,Face-to-face,0\n004,Online,\n")
        manifest = runs.read_json(self.root / "manifest.json")
        sha, size = runs.file_hash(self.raw)
        manifest["sources"].append({"id": "DTEST", "title": "Synthetic schools", "acquisition": {
            "origin": "local", "sha256": sha, "bytes": size, "local_path_relative_to_math_evidence": self.raw.name}})
        runs.atomic_json(self.root / "manifest.json", manifest)
        tabular_spec = runs.read_json(runs.ROOT / "run_specs/dataset_discovery.json")
        tabular_spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["DTEST"]}
        tabular_spec["sampling"] = {"DTEST": {"method": "all", "partition": None}}
        tabular_spec["discovery"]["base_taxonomy"]["path"] = str(runs.ROOT / "taxonomies/empty.json")
        tabular_spec["discovery"]["readers"] = {"DTEST": {"format": "csv", "observation_level": "school",
            "record_kind": "aggregate_statistic", "fields": {
                "school_id": {"role": "identifier", "data_type": "text"},
                "Format": {"role": "context", "data_type": "categorical"},
                "Score": {"role": "measure", "data_type": "continuous", "unit": "points", "outcome_family": "performance",
                          "missing_values": {"*": "suppressed"}, "measurement_context": {"instrument": "fixture",
                          "statistic": "mean", "aggregation": "school"}}}}}
        runs.atomic_json(self.root / "tabular.json", tabular_spec)
        self.tabular = discover.execute(self.root / "tabular.json", self.root / "discoveries")
        paper_lock, _ = runs.load_run(self.upstream)
        merge_spec = runs.read_json(runs.ROOT / "run_specs/taxonomy_merge.json")
        merge_spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["PTEST", "DTEST"]}
        merge_spec["sampling"] = {sid: {"method": "all", "partition": None} for sid in ("PTEST", "DTEST")}
        merge_spec["reconciliation"]["discovery_runs"] = [
            {"path": str(self.upstream), "fingerprint": paper_lock["fingerprint"]},
            {"path": self.tabular["run_dir"], "fingerprint": self.tabular["fingerprint"]}]
        runs.atomic_json(self.root / "merge.json", merge_spec)
        merged = merge_taxonomies.execute(self.root / "merge.json", self.root / "merges")
        tax = next(o for o in merged["outputs"] if o["name"] == "taxonomy_candidate")
        self.spec.update(schema_version=6)
        self.spec["inputs"]["source_ids"].append("DTEST")
        self.spec["sampling"]["DTEST"] = {"method": "all", "partition": None}
        self.spec["taxonomy"] = {"path": str(Path(merged["run_dir"]) / tax["path"]),
                                "version": runs.read_json(Path(merged["run_dir"]) / tax["path"])["version"], "sha256": tax["sha256"]}
        self.spec["application"]["evidence_runs"].append({"path": self.tabular["run_dir"], "fingerprint": self.tabular["fingerprint"]})
        self.spec["application"]["tabular_sources"] = {"DTEST": {"time_point": None, "time_point_evidence": None}}
        runs.atomic_json(self.path, self.spec)

    def build(self):
        result = apply_taxonomy.execute(self.path, self.root / "applications")
        output = next(o for o in result["outputs"] if o["name"] == "dataset")
        return runs.read_json(Path(result["run_dir"]) / output["path"]), result

    def test_canonical_rows_missing_suppressed_zero_and_paper_results_round_trip(self):
        with patch("paper_api.request_json", side_effect=AssertionError("No model calls during application")):
            data, result = self.build()
            replay = apply_taxonomy.execute(self.path, self.root / "applications")
        self.assertTrue(replay["reused"])
        self.assertEqual(data["kind"], "mixed_evidence")
        self.assertEqual(data["record_counts"]["observation"], 4)
        self.assertEqual(data["record_counts"]["source"], 2)
        rows = [r for r in data["records"] if r["kind"] == "observation"]
        self.assertEqual([r["payload"]["locator"]["row"] for r in rows], [2, 3, 4, 5])
        self.assertEqual(rows[0]["payload"]["values"][0]["value"], "001")
        self.assertEqual(rows[0]["payload"]["values"][1]["value"], rows[1]["payload"]["values"][1]["value"])
        scores = [r["payload"]["values"][2] for r in rows]
        self.assertEqual([c["status"] for c in scores], ["reported", "suppressed", "reported", "missing"])
        self.assertEqual(scores[2]["value"], 0)
        self.assertEqual([c["outcome_bucket_id"] for c in scores], [None] * 4)
        self.assertEqual(sorted(r["payload"]["value"] for r in data["records"] if r["kind"] == "statistic"), [58, 63])
        store, _ = application_tests.StoreTests().memory_store()
        self.assertTrue(store.publish(data)["round_trip_verified"])
        lock, _ = runs.load_run(result["run_dir"])
        self.assertTrue(any(b["kind"] == "tabular" and b["readers"]["DTEST"]["format"] == "csv"
                            for b in lock["definition"]["application_inputs"]))

    def test_falsified_canonical_values_status_and_row_identity_are_rejected(self):
        data, _ = self.build()
        index = next(i for i, r in enumerate(data["records"]) if r["kind"] == "observation")
        for mutation in ("canonical", "bucket", "source", "locator", "role"):
            broken = copy.deepcopy(data)
            row = broken["records"][index]
            if mutation == "canonical":
                row["payload"]["values"][2]["value"] = 99
            elif mutation == "bucket":
                row["payload"]["values"][2]["outcome_bucket_id"] = "invented"
            elif mutation == "source":
                row["source_id"] = "PTEST"
            elif mutation == "locator":
                row["payload"]["locator"]["row"] = 999
            else:
                source = next(r for r in broken["records"] if r["kind"] == "source" and r["source_id"] == "DTEST")
                source["payload"]["tabular_application"]["fields"][2]["analysis_role"] = "identifier"
            with self.subTest(mutation=mutation), self.assertRaises(EvidenceError):
                validate_dataset(rehash(broken))

    def test_changed_raw_source_or_sampling_fails_before_build(self):
        changed = copy.deepcopy(self.spec)
        changed["sampling"]["DTEST"] = {"method": "hash_sample", "partition": None, "unit": "school",
            "id_field": "school_id", "max_units": 1, "seed": 42}
        runs.atomic_json(self.path, changed)
        with self.assertRaisesRegex(EvidenceError, "sampling"):
            runs.prepare(self.path)
        runs.atomic_json(self.path, self.spec)
        self.raw.write_text(self.raw.read_text().replace(",42", ",99"))
        with self.assertRaisesRegex(EvidenceError, "manifest hash"):
            runs.prepare(self.path)

    def test_school_bucket_is_scoped_and_does_not_depend_on_sample_size(self):
        data, _ = self.build()
        source = next(r for r in data["records"] if r["kind"] == "source" and r["source_id"] == "DTEST")
        field = source["payload"]["tabular_application"]["fields"][2]
        comparison = field_comparison(field, "DTEST", data["taxonomy"]["document"], "Spring 2025")
        self.assertEqual(comparison["status"], "provisional")
        self.assertEqual(comparison["dimensions"]["record_unit"], "school_summary")
        self.assertEqual(comparison["scope"]["source_id"], "DTEST")
        self.assertIsNone(comparison["scope"]["study_id"])
        self.assertNotIn(comparison["bucket_id"], bucket_ids(data["records"]))

    def test_application_replays_frozen_sample_membership(self):
        policy = {"method": "hash_sample", "partition": None, "unit": "school", "id_field": "school_id", "max_units": 2, "seed": 42}
        reader = {"format": "csv", "observation_level": "school", "fields": {}}
        fields, coverage = profile_source(self.raw, {"source_id": "DTEST", "sha256": runs.file_hash(self.raw)[0]}, reader, policy, 16)
        iterator = observation_rows(self.raw, reader, policy, coverage)
        next(iterator)
        rows = list(iterator)
        self.assertEqual({r[0] for _, r in rows}, set(coverage["selected_unit_ids"]))
        self.assertEqual(len(rows), coverage["rows_profiled"])
        self.assertEqual(len(rows), 2)


class RowEligibilityTests(unittest.TestCase):
    def test_florida_state_totals_and_non_school_rows_share_discovery_filter(self):
        self.assertEqual(florida_exclusion(["00", "", "0000"]), "state_total")
        self.assertEqual(florida_exclusion(["", "", ""]), "non_school_row")
        self.assertIsNone(florida_exclusion(["01", "ALACHUA", "0052"]))


if __name__ == "__main__":
    unittest.main()
