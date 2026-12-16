"""Analysis preparation: measurement boundaries, design roles, coverage and lineage."""

import copy
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import analysis_dataset
import apply_taxonomy
import runs
import test_application as application_tests
from analysis_config import validate_recipe
from analysis_model import build_analysis, compare_coverage, prepare
from dataset_model import build_dataset, validate_dataset
from dataset_readers import profile_source
from experiment_catalog import scan_local
from storage import EvidenceError
from tabular_application import build_tabular
from taxonomy import reconcile


def rehash(dataset):
    checksum = runs.digest_bytes(runs.canonical({k: v for k, v in dataset.items() if k not in {"dataset_id", "fingerprint"}}))
    dataset.update(dataset_id="dataset-" + checksum[:24], fingerprint=checksum)
    return dataset


def recipe():
    return {"dataset_run": {"path": "synthetic", "fingerprint": "f" * 64},
        "question": {"id": "fixture-outcomes", "label": "Synthetic analysis", "kind": "descriptive", "exposure_variables": [], "outcome_variables": []},
        "covariates": [], "latent_variables": [], "annotations": {"roles": [], "covariates": [], "comparison_groups": []}, "aggregations": []}


def student_fixture(directory, rows=None, level="student", kind="source_row", score_type="continuous", pass_family="performance"):
    raw = directory / "synthetic_students.csv"
    raw.write_text("StudentID,SchoolID,ClassID,Pretest,Posttest,Passed\n" + (rows or
        "s1,S1,A,20,0,true\ns2,S1,A,,10,false\ns3,S1,A,40,*,true\n"
        "s4,S1,B,60,20,true\ns5,S1,B,80,30,true\ns6,S2,C,100,,false\n"))
    sha, size = runs.file_hash(raw)
    source = {"source_id": "SYNTHETIC", "sha256": sha, "title": "Synthetic students for software tests; no research evidence", "bytes": size}
    reader = {"format": "csv", "observation_level": level, "record_kind": kind, "fields": {
        **{name: {"role": "identifier", "data_type": "text"} for name in ("StudentID", "SchoolID", "ClassID")},
        "Pretest": {"role": "context", "data_type": "continuous", "unit": "points"},
        "Posttest": {"role": "measure", "data_type": score_type, "unit": "points", "outcome_family": "performance",
            "missing_values": {"*": "suppressed"}, "measurement_context": {"instrument": "Synthetic test", "statistic": "score"}},
        "Passed": {"role": "measure", "data_type": "boolean", "outcome_family": pass_family, "unit": "pass indicator",
            "measurement_context": {"instrument": "Different synthetic test", "statistic": "indicator"}}}}
    sampling = {"method": "all", "partition": None}
    fields, coverage = profile_source(raw, source, reader, sampling, 100)
    tax, paper, paper_source = application_tests.fixture()
    tax, mappings, _, _ = reconcile(tax, fields, "synthetic-analysis-fixture")
    base, _ = build_dataset("application-synthetic", tax, "c" * 64, [paper], [paper_source], [])
    tabular = {"run_id": "synthetic-discovery", "fingerprint": "d" * 64, "fields": fields,
        "mappings": {"mappings": mappings}, "coverage": [coverage], "readers": {source["source_id"]: reader}, "sampling": {source["source_id"]: sampling}}
    records, _ = build_tabular(tax, tabular, source, raw, {"time_point": None, "time_point_evidence": None})
    base["records"].extend(records)
    base.update(schema_version=2, kind="mixed_evidence", record_counts=dict(Counter(r["kind"] for r in base["records"])))
    validate_dataset(rehash(base))
    catalog = next(r for r in records if r["kind"] == "source")
    fields = {f["raw_label"]: f for f in catalog["payload"]["tabular_application"]["fields"]}
    return base, fields, catalog["id"]


def aggregation(fields, evidence, method="mean", outcome="Posttest"):
    return {"id": "classroom-" + outcome.lower(), "source_id": "SYNTHETIC", "subject_field": fields["StudentID"]["profile"]["id"],
        "group_fields": [fields[n]["profile"]["id"] for n in ("SchoolID", "ClassID")], "outcome_field": fields[outcome]["profile"]["id"],
        "method": method, "success_values": [True] if method == "proportion" else [], "time_point": "posttest",
        "covariates": [{"field_id": fields["Pretest"]["profile"]["id"], "method": "mean", "role": "baseline_covariate", "timing": "pre_exposure"}],
        "reviewer": "Synthetic fixture author", "rationale": "Explicit synthetic class membership and posttest occasion.", "evidence_refs": [evidence]}


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base, self.fields, self.evidence = student_fixture(self.root)
        self.config = recipe()

    def build(self):
        return build_analysis("analysis-" + "f" * 24, self.base, self.config)

    def test_outcomes_keep_grain_form_source_and_missingness_and_do_not_pool(self):
        data = self.build()
        analysis = data["analysis"]
        self.assertEqual(data["records"], self.base["records"])
        self.assertEqual(analysis["summary"]["outcome_cases"], 14)
        self.assertEqual(analysis["summary"]["segments"], 3)
        self.assertEqual(analysis["summary"]["value_status_counts"], {"missing": 1, "reported": 12, "suppressed": 1})
        zero = next(c for c in analysis["cases"] if c["variable_id"] == self.fields["Posttest"]["variable_id"] and c["value"] == 0)
        self.assertEqual(zero["value_status"], "reported")
        paper = [c for c in analysis["cases"] if c["source_id"] == "PTEST"]
        self.assertEqual(len({c["segment_id"] for c in paper}), 1)  # Treatment arms share the outcome segment.
        dimensions = {s["id"]: s["dimensions"] for s in analysis["segments"]}
        self.assertEqual({dimensions[c["segment_id"]]["value_form"] for c in paper}, {"group_mean"})
        self.assertEqual({s["cross_source_pooling"] for s in analysis["segments"]}, {"not_performed"})
        self.assertTrue(all(s["status"] == "unresolved" for s in analysis["segments"] if s["source_id"] == "SYNTHETIC"))
        self.assertEqual(analysis["causal_identification"], "not_assessed")

    def test_supporting_statistics_are_linked_without_becoming_y_values(self):
        tax, bundle, source = application_tests.fixture()
        statistic = copy.deepcopy(bundle["papers"][0]["findings"][0]["statistics"][0])
        statistic.update(statistic_type="standard_error", group=None, value=2)
        bundle["papers"][0]["findings"][0]["statistics"].append(statistic)
        base, _ = build_dataset("application-fixture", tax, "c" * 64, [bundle], [source], [])
        a = prepare(base, recipe())
        self.assertEqual(a["summary"]["outcome_cases"], 2)
        self.assertEqual(len(a["supporting_statistics_not_analysis_outcomes"]), 1)
        self.assertTrue(all(c["supporting_record_ids"] == a["supporting_statistics_not_analysis_outcomes"] for c in a["cases"]))

    def test_classroom_mean_denominators_missing_baseline_and_lineage(self):
        self.config["aggregations"] = [aggregation(self.fields, self.evidence)]
        data = self.build()
        a = data["analysis"]
        derived = {tuple(c["group"]): c for c in a["cases"] if c["derived"]}
        c = derived[("S1", "A")]
        self.assertEqual(c["value"], 5)
        self.assertAlmostEqual(c["uncertainty"]["descriptive_sd"], 50 ** .5)
        self.assertIsNone(c["uncertainty"]["standard_error"])
        self.assertEqual(c["sample_size"], {"outcome_n": 2, "eligible_n": 3, "cluster_count": 1})
        self.assertEqual([e["status"] for e in c["lineage"]["excluded"]], ["suppressed"])
        unit = next(u for u in a["units"] if u["id"] == c["unit_id"])
        self.assertEqual(unit["features"][0]["value"], 20)
        self.assertEqual((unit["features"][0]["observed_n"], unit["features"][0]["eligible_n"]), (1, 2))
        self.assertEqual(unit["features"][0]["excluded_status_counts"], {"missing": 1})
        self.assertEqual(derived[("S2", "C")]["value_status"], "missing")
        self.assertEqual(derived[("S2", "C")]["sample_size"]["outcome_n"], 0)
        self.assertEqual(len(c["lineage"]["parent_record_ids"]), 3)
        self.assertEqual(a["summary"]["derived_cases"], 3)
        self.assertEqual(a["aggregation_jobs"][0]["independence"], "not_assumed")
        validate_dataset(data)

    def test_proportion_has_explicit_success_and_zero_is_not_missing(self):
        self.config["aggregations"] = [aggregation(self.fields, self.evidence, "proportion", "Passed")]
        a = self.build()["analysis"]
        derived = {tuple(c["group"]): c for c in a["cases"] if c["derived"]}
        self.assertAlmostEqual(derived[("S1", "A")]["value"], 2 / 3)
        self.assertEqual(derived[("S2", "C")]["value"], 0)
        self.assertEqual(derived[("S2", "C")]["value_status"], "reported")
        segment = next(s for s in a["segments"] if s["id"] == derived[("S1", "A")]["segment_id"])
        self.assertEqual(segment["dimensions"]["reported_unit"], "proportion")
        self.config["aggregations"][0]["success_values"] = [1]
        with self.assertRaisesRegex(EvidenceError, "Boolean"):
            self.build()

    def test_invalid_aggregation_grain_duplicates_ids_and_category_means_rejected(self):
        alternatives = [
            ({"level": "school", "kind": "aggregate_statistic"}, "individual student"),
            ({"kind": "event"}, "individual student"),
            ({"rows": "s1,S1,A,20,0,true\ns1,S1,A,30,10,false\n"}, "Duplicate student"),
            ({"rows": "s1,S1,,20,0,true\n"}, "identifiers"),
            ({"score_type": "ordinal"}, "ordinal/category")]
        for settings, message in alternatives:
            with self.subTest(settings=settings):
                base, fields, evidence = student_fixture(self.root, **settings)
                config = recipe()
                config["aggregations"] = [aggregation(fields, evidence)]
                with self.assertRaisesRegex(EvidenceError, message):
                    build_analysis("analysis-fixture", base, config)

    def test_constant_covariates_cannot_silently_discard_variation(self):
        job = aggregation(self.fields, self.evidence)
        job["covariates"][0]["method"] = "constant"
        self.config["aggregations"] = [job]
        with self.assertRaisesRegex(EvidenceError, "varies"):
            self.build()

    def test_coverage_distinguishes_measured_adjusted_unreported_and_latent(self):
        pre = self.fields["Pretest"]["variable_id"]
        self.config["covariates"] = [{"id": "baseline", "label": "Pretest", "variable_ids": [pre], "required_timing": "pre_exposure"}]
        self.config["latent_variables"] = [{"id": "latent.motivation", "label": "Motivation", "rationale": "A hypothesis, without measurements."}]
        a = self.build()["analysis"]
        for profile in a["covariate_profiles"]:
            self.assertIsNone(profile["latent_hypotheses"][0]["value"])
            self.assertEqual(profile["adjustment_set_status"], "not_reported")
            self.assertEqual(profile["required_covariates"][0]["timing_status"], "unresolved")
        self.config["annotations"]["covariates"] = [{"scope": {"source_id": "PTEST", "study_id": None, "finding_id": None, "record_id": None},
            "variable_id": pre, "availability": "not_collected", "used_for_adjustment": "no", "timing": "unknown",
            "reviewer": "Fixture reviewer", "rationale": "Explicit synthetic source-level declaration.", "evidence_refs": [next(r["id"] for r in self.base["records"] if r["kind"] == "source" and r["source_id"] == "PTEST")]}]
        a = self.build()["analysis"]
        case = next(c for c in a["cases"] if c["source_id"] == "PTEST")
        profile = next(p for p in a["covariate_profiles"] if p["id"] == case["covariate_profile_id"])
        self.assertEqual(profile["required_covariates"][0]["availability"], "not_collected")
        self.assertIsNone(compare_coverage(profile, profile)["same_reported_adjustment_set"])
        self.config["annotations"]["covariates"][0]["used_for_adjustment"] = "yes"
        with self.assertRaisesRegex(EvidenceError, "measured"):
            self.build()

    def test_instrument_and_assignment_can_overlap_but_never_certify_causality(self):
        assigned = next(r for r in self.base["records"] if r["kind"] == "variable_role" and r["payload"]["role"] == "assigned_intervention")
        item = {"scope": {"source_id": "PTEST", "study_id": assigned["study_id"], "finding_id": assigned["finding_id"], "record_id": None},
            "variable_id": assigned["variable_id"], "role": "candidate_instrument", "treatment_variable_id": self.fields["Pretest"]["variable_id"],
            "assumptions": {k: {"status": "unassessed", "rationale": "Synthetic declaration, no identification claim."} for k in ("relevance", "independence", "exclusion")},
            "reviewer": "Fixture reviewer", "rationale": "Role validation only; this is not a scientifically proposed IV.", "evidence_refs": [assigned["id"]]}
        self.config["annotations"]["roles"] = [item]
        a = self.build()["analysis"]
        p = next(p for p in a["design_profiles"] if p["source_id"] == "PTEST")
        self.assertEqual({r["role"] for r in p["roles"] if r["variable_id"] == assigned["variable_id"]}, {"assigned_intervention", "candidate_instrument"})
        self.assertEqual(p["assignment_effect_basis"], "randomization_reported_review_required")
        self.assertEqual(p["candidate_instruments"][0]["validity"], "not_certified")
        self.assertEqual(p["causal_identification"], "not_assessed")
        item["assumptions"]["exclusion"]["status"] = "contradicted"
        p = next(p for p in self.build()["analysis"]["design_profiles"] if p["source_id"] == "PTEST")
        self.assertEqual(p["candidate_instruments"][0]["review_issue"], "contradicted_assumption")
        item["treatment_variable_id"] = item["variable_id"]
        with self.assertRaisesRegex(EvidenceError, "distinct"):
            self.build()

    def test_declared_baseline_timing_and_adjustment_do_not_certify_sufficient_controls(self):
        pre = self.fields["Pretest"]["variable_id"]
        self.config["covariates"] = [{"id": "baseline", "label": "Pretest", "variable_ids": [pre], "required_timing": "pre_exposure"}]
        self.config["annotations"]["covariates"] = [{"scope": {"source_id": "SYNTHETIC", "study_id": None, "finding_id": None, "record_id": None},
            "variable_id": pre, "availability": "measured", "used_for_adjustment": "yes", "timing": "pre_exposure",
            "reviewer": "Fixture reviewer", "rationale": "Synthetic timing/adjustment declaration for contract checks.", "evidence_refs": [self.evidence]}]
        a = self.build()["analysis"]
        case = next(c for c in a["cases"] if c["variable_id"] == self.fields["Posttest"]["variable_id"] and c["value"] == 0)
        p = next(p for p in a["covariate_profiles"] if p["id"] == case["covariate_profile_id"])
        self.assertEqual(p["required_covariates"][0]["timing_status"], "satisfied")
        self.assertEqual(p["declared_adjustment_variables"], [pre])
        compared = compare_coverage(p, p)
        self.assertTrue(compared["same_declared_adjustment_variables"])
        self.assertIsNone(compared["same_reported_adjustment_set"])
        self.assertEqual(compared["causal_control_sufficiency"], "not_assessed")

    def test_annotation_scope_cannot_cross_sources_and_conflicting_measurement_rejected(self):
        pre = self.fields["Pretest"]["variable_id"]
        self.config["annotations"]["covariates"] = [{"scope": {"source_id": "SYNTHETIC", "study_id": None, "finding_id": None, "record_id": None},
            "variable_id": pre, "availability": "not_collected", "used_for_adjustment": "no", "timing": "unknown", "reviewer": "Fixture reviewer",
            "rationale": "Deliberately inconsistent", "evidence_refs": [self.evidence]}]
        with self.assertRaisesRegex(EvidenceError, "contradicts"):
            self.build()
        self.config["annotations"]["covariates"][0]["scope"]["source_id"] = "PTEST"
        with self.assertRaisesRegex(EvidenceError, "crosses its source"):
            validate_recipe(self.config, self.base)

    def test_comparison_groups_preserve_measurement_differences_and_environment_review(self):
        self.config["aggregations"] = [aggregation(self.fields, self.evidence)]
        self.config["annotations"]["comparison_groups"] = [{"id": "score-family", "label": "Fixture score candidates",
            "outcome_variables": [self.fields["Posttest"]["variable_id"]], "reviewer": "Fixture reviewer", "rationale": "Compare student and class representations.", "evidence_refs": [self.evidence]}]
        comparison = self.build()["analysis"]["comparison_groups"][0]
        self.assertEqual(comparison["status"], "incompatible_measurements")
        self.assertIn("record_unit", comparison["differences"])
        self.assertIn("derivation_definition", comparison["differences"])
        self.assertEqual(comparison["environment_compatibility"], "not_assessed")
        self.assertEqual(comparison["pooling"], "not_performed")

    def test_rehashing_cannot_hide_analysis_or_aggregation_tampering(self):
        self.config["aggregations"] = [aggregation(self.fields, self.evidence)]
        data = self.build()
        for mutation in ("value", "membership", "coverage", "ancestry"):
            broken = copy.deepcopy(data)
            if mutation == "value":
                next(c for c in broken["analysis"]["cases"] if c["derived"])["value"] = 999
            elif mutation == "membership":
                next(c for c in broken["analysis"]["cases"] if c["derived"])["lineage"]["parent_record_ids"] = []
            elif mutation == "coverage":
                broken["analysis"]["covariate_profiles"][0]["adjustment_set_status"] = "certified"
            else:
                broken["analysis"]["input_dataset"]["schema_version"] = 3
            with self.subTest(mutation=mutation), self.assertRaises(EvidenceError):
                validate_dataset(rehash(broken))

    def test_known_instrument_conflicts_remain_visible_with_other_unknown_instruments(self):
        self.base, self.fields, self.evidence = student_fixture(self.root, pass_family="engagement")
        outcomes = [v["id"] for v in self.base["taxonomy"]["document"]["variables"] if v["outcome_family"]]
        self.config["annotations"]["comparison_groups"] = [{"id": "incompatible", "label": "Deliberately incompatible measurements",
            "outcome_variables": outcomes, "reviewer": "Fixture reviewer", "rationale": "Exercise outcome/instrument boundaries.", "evidence_refs": [self.evidence]}]
        comparison = self.build()["analysis"]["comparison_groups"][0]
        self.assertEqual(comparison["status"], "incompatible_measurements")
        self.assertIn("outcome_family", comparison["differences"])
        self.assertIn("instrument", comparison["differences"])

    def test_storage_round_trip_preserves_sidecar_and_is_idempotent(self):
        data = self.build()
        from test_analysis_store import memory_store
        store, _ = memory_store()
        self.assertTrue(store.publish(data)["round_trip_verified"])
        self.assertTrue(store.publish(data)["reused"])


class AnalysisRunTests(unittest.TestCase):
    def setUp(self):
        fixture = application_tests.ApplicationRunTests(methodName="test_real_application_freezes_evidence_and_replays_without_model")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root = fixture.root
        parent = apply_taxonomy.execute(fixture.path, self.root / "runs")
        self.parent = parent
        self.spec = runs.read_json(runs.ROOT / "run_specs/three_source_analysis.json")
        self.spec["inputs"] = fixture.spec["inputs"]
        self.spec["sampling"] = fixture.spec["sampling"]
        self.spec["analysis"] = recipe()
        self.spec["analysis"]["dataset_run"] = {"path": parent["run_dir"], "fingerprint": parent["fingerprint"]}
        self.path = self.root / "analysis.json"
        runs.atomic_json(self.path, self.spec)

    def test_frozen_analysis_replays_without_model_and_inventory_keeps_dependency(self):
        with patch("paper_api.request_json", side_effect=AssertionError("Analysis preparation must not call a model")):
            first = analysis_dataset.execute(self.path, self.root / "runs")
            second = analysis_dataset.execute(self.path, self.root / "runs")
        self.assertTrue(second["reused"])
        self.assertEqual(first["dataset_id"], second["dataset_id"])
        lock, _ = runs.load_run(first["run_dir"])
        self.assertTrue(any(a["kind"] == "analysis_input" for a in lock["definition"]["assets"]))
        catalog = scan_local(self.root / "runs")
        row = next(r for r in catalog["runs"] if r["id"] == first["run_id"])
        self.assertIn(self.parent["run_id"], row["dependencies"])
        self.assertEqual(next(d for d in catalog["datasets"] if d["id"] == first["dataset_id"])["analysis_summary"]["outcome_cases"], 2)

    def test_stale_input_fingerprint_and_missing_outputs_fail_before_execution(self):
        self.spec["analysis"]["dataset_run"]["fingerprint"] = "0" * 64
        runs.atomic_json(self.path, self.spec)
        with self.assertRaisesRegex(EvidenceError, "completed, pinned"):
            analysis_dataset.execute(self.path, self.root / "runs")
        self.spec["analysis"]["dataset_run"]["fingerprint"] = self.parent["fingerprint"]
        self.spec["outputs"].pop()
        runs.atomic_json(self.path, self.spec)
        with self.assertRaisesRegex(EvidenceError, "eight required"):
            analysis_dataset.execute(self.path, self.root / "runs")


if __name__ == "__main__":
    unittest.main()
