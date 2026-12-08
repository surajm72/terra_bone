"""Outcome grain, provisional grouping, sample-size separation and pooling boundaries."""

import copy
import tempfile
import unittest
from pathlib import Path

import discover
import runs
from dataset_model import validate_dataset
from outcome_comparability import (POLICY, describe_outcome, make_comparison, observation_level,
                                   paper_record_unit)
from storage import EvidenceError
from test_application import dataset_fixture, fixture


def profile(level="student"):
    return {"id": "field-test", "source_id": "PTEST", "source_sha256": "a" * 64,
            "role": "measure", "outcome_family": "performance", "data_type": "continuous",
            "definition": "Score on the synthetic algebra assessment.",
            "observation_level": level, "record_kind": "study_definition",
            "measurement_context": {"instrument": "Synthetic exam A", "scoring": "percent correct"}}


def statistic(**overrides):
    return {"statistic_type": "group_mean", "unit": "% correct", "adjustment": "unadjusted",
            "group": "Online", "value": 42, "label": "Reported mean", "operator": "=", **overrides}


def comparison(*, p=None, s=None, source_id="PTEST", study_id="study-test", time_point="Posttest", record_unit="study_arm_summary",
               study=None, entries=(), binding=None, mapping_status="mapped", variable_id="var-test"):
    return make_comparison(p or profile(), variable_id, s or statistic(), time_point, source_id, study_id, record_unit,
                           study=study, entries=entries, group_binding=binding, mapping_status=mapping_status)


def reidentify(data):
    body = {k: v for k, v in data.items() if k not in {"dataset_id", "fingerprint"}}
    data["fingerprint"] = runs.digest_bytes(runs.canonical(body))
    data["dataset_id"] = "dataset-" + data["fingerprint"][:24]


class OutcomeComparisonTests(unittest.TestCase):
    def test_levels_and_grain_are_explicit_and_counts_do_not_infer_a_school(self):
        for raw, level, grain in (("Student", "student", "student"), ("class", "classroom", "classroom"),
                                  ("school", "school", "school"), ("Student-semester", "student", "student_semester"),
                                  ("student_problem_step", "student", "student_problem_step")):
            with self.subTest(raw=raw):
                actual = observation_level(raw)
                self.assertEqual((actual["level"], actual["grain"]), (level, grain))
        unknown = comparison(p=profile("cohort of 1000 learners"))
        self.assertEqual(unknown["status"], "unresolved")
        self.assertIsNone(unknown["bucket_id"])
        result = comparison(study={"sample_size": 1000, "sample_size_kind": "randomized"})
        self.assertEqual(result["dimensions"]["observation_level"], "student")
        self.assertEqual(result["dimensions"]["record_unit"], "study_arm_summary")
        self.assertEqual(result["sample_sizes"]["reported_study_n"], 1000)
        self.assertIsNone(result["sample_sizes"]["outcome_group_n"])

    def test_student_classroom_and_school_records_get_different_buckets(self):
        ids = []
        for level, unit in (("student", "student"), ("classroom", "classroom_summary"), ("school", "school_summary")):
            ids.append(comparison(p=profile(level), record_unit=unit)["bucket_id"])
        self.assertEqual(len(set(ids)), 3)
        a = comparison(p=profile("classroom"), record_unit="classroom_summary",
                       study={"sample_size": 10, "sample_size_kind": "analyzed"})
        b = comparison(p=profile("classroom"), record_unit="classroom_summary",
                       study={"sample_size": 30, "sample_size_kind": "analyzed"})
        self.assertEqual(a["bucket_id"], b["bucket_id"])
        self.assertNotEqual(a["sample_sizes"], b["sample_sizes"])

    def test_units_measurement_occasion_form_and_adjustment_partition_buckets(self):
        initial = comparison()["bucket_id"]
        cases = [{"s": statistic(unit="proportion")}, {"time_point": "Pretest"},
                 {"s": statistic(statistic_type="group_percentage")}, {"s": statistic(adjustment="adjusted")},
                 {"p": {**profile(), "definition": "A different outcome definition."}},
                 {"p": {**profile(), "measurement_context": {"instrument": "Other exam", "scoring": "percent correct"}}}]
        for change in cases:
            with self.subTest(change=change):
                self.assertNotEqual(comparison(**change)["bucket_id"], initial)
        self.assertNotEqual(comparison(s=statistic(unit="s"))["bucket_id"], comparison(s=statistic(unit="S"))["bucket_id"])

    def test_same_canonical_variable_does_not_pool_sources_or_studies(self):
        a, b = comparison(), comparison(source_id="OTHER")
        c = comparison(study_id="another-study")
        self.assertEqual(a["dimensions"], b["dimensions"])
        self.assertEqual(len({a["bucket_id"], b["bucket_id"], c["bucket_id"]}), 3)
        self.assertEqual(a["cross_source_pooling"], "not_assessed")
        self.assertEqual(POLICY["environment_compatibility"], "not_assessed")
        self.assertEqual(POLICY["control_set_compatibility"], "not_assessed")

    def test_missing_instrument_is_provisional_but_unknown_units_or_type_prevent_assignment(self):
        result = comparison(p={**profile(), "measurement_context": {"description": "Source prose only."}})
        self.assertEqual(result["status"], "provisional")
        self.assertIn("missing_instrument", result["review_issues"])
        self.assertTrue(result["bucket_id"])
        for change in ({"s": statistic(unit=None)}, {"p": {**profile(), "data_type": "unresolved"}},
                       {"variable_id": None, "mapping_status": "unmapped"}, {"time_point": ""}):
            with self.subTest(change=change):
                self.assertEqual(comparison(**change)["status"], "unresolved")
                self.assertIsNone(comparison(**change)["bucket_id"])

    def test_supporting_statistics_are_not_outcome_estimates(self):
        for kind in ("p_value", "test_statistic", "standard_deviation", "standard_error", "sample_size", "confidence_interval_low"):
            with self.subTest(kind=kind):
                result = comparison(s=statistic(statistic_type=kind))
                self.assertEqual(result["status"], "not_applicable")
                self.assertIsNone(result["bucket_id"])
        self.assertEqual(paper_record_unit(statistic(), {"status": "mapped_set"}), "study_arm_set_summary")
        self.assertEqual(paper_record_unit(statistic(statistic_type="effect_size"), None), "reported_effect")

    def test_category_components_and_effect_definitions_stay_distinct(self):
        p = {**profile(), "data_type": "ordinal"}
        a = comparison(p=p, s=statistic(statistic_type="group_percentage", label="Grade A"))
        b = comparison(p=p, s=statistic(statistic_type="group_percentage", label="Grade B"))
        self.assertNotEqual(a["bucket_id"], b["bucket_id"])
        self.assertIn("reported_component_definition_requires_review", a["review_issues"])
        a = comparison(s=statistic(statistic_type="effect_size", label="Cohen d", unit="standardized mean difference"))
        b = comparison(s=statistic(statistic_type="effect_size", label="Hedges g", unit="standardized mean difference"))
        self.assertNotEqual(a["bucket_id"], b["bucket_id"])
        missing = comparison(s=statistic(statistic_type="effect_size", label="Partial eta squared", unit=None))
        self.assertIsNone(missing["bucket_id"])

    def test_outcome_n_uses_group_binding_and_never_replaces_missingness_with_study_n(self):
        binding = {"status": "mapped", "variable_id": "course", "category_ids": ["online"]}
        entry = {"statistic": statistic(statistic_type="sample_size", group="Web course", value=25, unit="students"),
                 "group_binding": binding}
        a = comparison(binding=binding, entries=[entry], study={"sample_size": 1000, "sample_size_kind": "randomized"})
        self.assertEqual(a["sample_sizes"]["outcome_group_n"], 25)
        b = comparison(binding=binding, entries=[{**entry, "statistic": {**entry["statistic"], "value": 30}}])
        self.assertEqual(a["bucket_id"], b["bucket_id"])
        self.assertEqual(b["sample_sizes"]["outcome_group_n"], 30)
        ambiguous = comparison(binding=binding, entries=[entry, entry])
        self.assertEqual(ambiguous["sample_sizes"]["outcome_group_n_status"], "unresolved")
        other = {**entry, "group_binding": {**binding, "category_ids": ["face"]}}
        missing = comparison(binding=binding, entries=[other], study={"sample_size": 1000, "sample_size_kind": "randomized"})
        self.assertEqual(missing["sample_sizes"]["outcome_group_n_status"], "not_reported")
        self.assertIsNone(missing["sample_sizes"]["outcome_group_n"])

    def test_application_adds_metadata_and_keeps_reported_values_and_covariates(self):
        data, report = dataset_fixture()
        validate_dataset(data)
        self.assertEqual(data["outcome_comparability"], POLICY)
        statistics = [r for r in data["records"] if r["kind"] == "statistic"]
        self.assertEqual(sorted(r["payload"]["value"] for r in statistics), [58, 63])
        self.assertTrue(all(r["payload"]["outcome_comparison"] for r in statistics))
        self.assertEqual(report["outcome_comparability"]["bucket_count"], 1)
        finding = next(r for r in data["records"] if r["kind"] == "finding")
        self.assertEqual(finding["payload"]["outcome_measurement"]["observation_level"]["level"], "student")
        _, bundle, _ = fixture()
        profiles = bundle["mappings"]["fields"]
        self.assertTrue(all("outcome_measurement" in p for p in profiles if p["outcome_family"]))

    def test_semantic_tampering_fails_even_with_recomputed_content_fingerprint(self):
        data, _ = dataset_fixture()
        for kind in ("scope", "bucket", "n", "grain", "profile", "pooling", "missing_metadata"):
            changed = copy.deepcopy(data)
            row = next(r for r in changed["records"] if r["kind"] == "statistic")
            metadata = row["payload"]["outcome_comparison"]
            if kind == "scope":
                metadata["scope"]["source_id"] = "OTHER"
            elif kind == "bucket":
                metadata["bucket_id"] = "invented"
            elif kind == "n":
                metadata["sample_sizes"]["outcome_group_n"] = 1000
            elif kind == "grain":
                metadata["dimensions"]["observation_level"] = "school"
            elif kind == "profile":
                finding = next(r for r in changed["records"] if r["kind"] == "finding")
                finding["payload"]["outcome_profile"]["source_sha256"] = "0" * 64
            elif kind == "pooling":
                changed["outcome_comparability"]["cross_source_pooling"] = "approved"
            else:
                row["payload"].pop("outcome_comparison")
            reidentify(changed)
            with self.subTest(kind=kind), self.assertRaises(EvidenceError):
                validate_dataset(changed)

    def test_older_dataset_without_bucket_metadata_remains_readable(self):
        data, _ = dataset_fixture()
        data.pop("outcome_comparability")
        for row in data["records"]:
            for key in ("outcome_comparison", "outcome_profile", "outcome_measurement"):
                row["payload"].pop(key, None)
        reidentify(data)
        validate_dataset(data)

    def test_dataset_discovery_emits_and_snapshots_outcome_level_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = root / "scores.csv"
            raw.write_text("Score\n42\n43\n", encoding="utf-8")
            runs.atomic_json(root / "manifest.json", {"schema_version": 1, "sources": [{"id": "DTEST", "title": "Synthetic",
                "acquisition": {"origin": "local", "sha256": runs.file_hash(raw)[0], "bytes": raw.stat().st_size,
                                "local_path_relative_to_math_evidence": raw.name}}]})
            spec = runs.read_json(runs.ROOT / "run_specs/dataset_discovery.json")
            spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["DTEST"]}
            spec["sampling"] = {"DTEST": {"method": "all", "partition": None}}
            seed = runs.ROOT / "taxonomies/empty.json"
            spec["discovery"] = {"base_taxonomy": {"path": str(seed), "version": "seed-v1", "sha256": runs.file_hash(seed)[0]},
                "category_limit": 16, "readers": {"DTEST": {"format": "csv", "observation_level": "school",
                    "record_kind": "aggregate_statistic", "fields": {"Score": {"role": "measure", "unit": "points",
                    "outcome_family": "performance"}}}}}
            runs.atomic_json(root / "spec.json", spec)
            result = discover.execute(root / "spec.json", root / "runs")
            artifact = next(o for o in result["outputs"] if o["name"] == "field_profiles")
            fields = runs.read_json(Path(result["run_dir"]) / artifact["path"])["fields"]
            self.assertEqual(fields[0]["outcome_measurement"]["observation_level"]["level"], "school")
            lock, _ = runs.load_run(result["run_dir"])
            self.assertTrue(any(a["name"] == "outcome_comparability.py" for a in lock["definition"]["assets"]))


if __name__ == "__main__":
    unittest.main()
