"""Tests for design boundaries, coverage denominators and reproducible qualitative review."""

import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import assess
import analysis_dataset
import runs
import synthesis
import test_analysis as analysis_tests
import test_assessment as assessment_tests
from assessment_model import build_assessment
from experiment_catalog import scan_local
from storage import EvidenceError
from synthesis_metrics import (body, build, classify, control_coverage, diversity,
                               instrument_reviews, random_effects)
from synthesis_review import METRICS, review


class MetricTests(unittest.TestCase):
    def test_mixed_distance_normalizes_fixed_ranges_and_omits_missing_pairs(self):
        dimensions = [{"id": "income", "kind": "numeric", "domain": [0, 100], "weight": 2},
                      {"id": "setting", "kind": "categorical", "domain": ["town", "rural"], "weight": 1},
                      {"id": "grade", "kind": "ordinal", "domain": [7, 8, 9], "weight": 1}]
        a = {"sample_id": "a", "values": {"income": 50, "grade": 8, "setting": "town"}}
        b = {"sample_id": "b", "values": {"income": 25, "grade": 9, "setting": "rural"}}
        c = {"sample_id": "c", "values": {}}
        result = diversity([a, b, c, a], dimensions)
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["pair_count"], 1)
        self.assertAlmostEqual(result["mean_distance"], .5)
        self.assertAlmostEqual(result["mean_shared_fraction"], 1 / 3)
        self.assertAlmostEqual(result["completeness"], 2 / 3)
        self.assertIsNone(diversity([a, c], dimensions)["mean_distance"])
        self.assertIsNone(diversity([a, a], dimensions)["mean_distance"])
        self.assertEqual(diversity([a, {**a, "sample_id": "other"}], dimensions)["mean_distance"], 0)

    def test_weighted_coverage_does_not_credit_measured_as_adjusted_or_fill_latents(self):
        rule = {"slots": [{"id": "baseline", "weight": 3, "variable_ids": ["score"]},
                          {"id": "resources", "weight": 1, "variable_ids": []}], "rationale": "Fixture"}
        profiles = [{"measured_covariate_ids": ["score"], "adjusted_variable_ids": [], "latent_hypothesis_ids": ["latent.z"]}]
        m = control_coverage(profiles, rule, True, False)
        self.assertEqual(m["purpose"], "baseline_diagnostics")
        self.assertAlmostEqual(m["documented_measurement"], .75)
        self.assertEqual(m["documented_adjustment"], 0)
        self.assertEqual(m["unknown_adjustments"], 2)
        self.assertEqual(m["latent_hypotheses"], ["latent.z"])
        self.assertIsNone(control_coverage(profiles, None, False, False)["documented_measurement"])
        profiles[0]["adjusted_variable_ids"] = ["score"]
        with self.assertRaises(EvidenceError):
            control_coverage(profiles, rule, False, True)

    def test_instrument_is_a_separate_assessment_and_never_an_estimate(self):
        design = {"candidate_instruments": [{"variable_id": "invitation", "treatment_variable_id": "attendance",
                   "assumptions": {k: {"status": v} for k, v in
                     [("relevance", "supported"), ("independence", "assumed"), ("exclusion", "contradicted")]}}]}
        iv, = instrument_reviews([design, design])
        self.assertEqual(iv["status"], "blocked")
        self.assertEqual(iv["supported"], 1)
        self.assertEqual(iv["unknown"], 2)
        self.assertIsNone(iv["estimate"])
        self.assertEqual(classify({"design": "randomized"}, {"claim_basis": "randomized_package"}, {}),
                         ("randomized", "assignment_comparison"))
        self.assertEqual(classify({"design": "randomized"}, {"claim_basis": "descriptive_comparison"}, {})[1],
                         "descriptive_arm_difference")

    def test_random_effects_uses_sampling_variance_and_retains_heterogeneity(self):
        def effects(y2):
            return [{"id": str(i), "estimate": {"value": v, "unit": "points"}, "precision": {"standard_error": 1}}
                    for i, v in enumerate((0, y2))]
        same = random_effects(effects(0))
        self.assertEqual((same["tau_squared"], same["I_squared_percent"]), (0, 0))
        different = random_effects(effects(4))
        self.assertEqual(different["value"], 2)
        self.assertEqual(different["Q"], 8)
        self.assertEqual(different["tau_squared"], 7)
        self.assertEqual(different["standard_error"], 2)
        self.assertEqual(different["I_squared_percent"], 87.5)


def example():
    data = build_assessment(assessment_tests.fixture(), assessment_tests.config())
    data["run_id"] = "fixture"
    cfg = {"controls": [], "contexts": [], "dimensions": [], "reviewed_pools": [], "human_reviews": [], "max_model_calls": 1}
    return data, cfg


class ComparisonTests(unittest.TestCase):
    def test_approval_requires_member_identity_independence_precision_and_design(self):
        data, cfg = example()
        left, = build(data, cfg, {})["estimates"]
        right = copy.deepcopy(left)
        right.update(id="second", sample_id="other", study_id="other")
        right["context"]["sample_id"] = "other"
        right["result"]["id"] = "second"
        rows = [left, right]
        approval = {"estimate_ids": [r["id"] for r in rows]}
        with self.assertRaisesRegex(EvidenceError, "missing_contrast_se"):
            body(rows, [], approval)
        for r in rows:
            r["result"]["precision"]["standard_error"] = 2
        self.assertIsNone(body(rows, [], None)["pooled"])
        self.assertEqual(body(rows, [], approval)["pooled"]["value"], 5)
        with self.assertRaisesRegex(EvidenceError, "full exact body"):
            body(rows, [], {"estimate_ids": ["wrong"]})
        for field in ("sample_id", "study_id"):
            with self.assertRaisesRegex(EvidenceError, "shared_sample_or_study"):
                body([left, {**right, field: left[field]}], [], approval)
        with self.assertRaisesRegex(EvidenceError, "remain separate"):
            body([left, {**right, "design": "observational"}], [], approval)
        right["credibility"]["status"] = "blocked"
        with self.assertRaisesRegex(EvidenceError, "critical_design_problem"):
            body(rows, [], approval)

    def test_control_cannot_be_the_exposure_or_outcome(self):
        data, cfg = example()
        e = data["contrasts"][0]
        cfg["controls"] = [{"x_ids": [e["x_id"]], "y_ids": [], "rationale": "Fixture",
                            "slots": [{"id": "bad", "weight": 1, "variable_ids": [e["y_id"]]}]}]
        with self.assertRaisesRegex(EvidenceError, "own control"):
            build(data, cfg, {})

    def test_changed_claim_basis_prevents_grouping_even_with_identical_labels(self):
        data, cfg = example()
        extra = copy.deepcopy(data["contrasts"][0])
        finding = copy.deepcopy(data["findings"][0])
        finding.update(claim_basis="isolated_randomized_contrast", id="another")
        extra.update(id="second", finding_id="another")
        data["contrasts"].append(extra)
        data["findings"].append(finding)
        self.assertEqual(len(build(data, cfg, {})["bodies"]), 2)


class ReviewTests(unittest.TestCase):
    @patch("synthesis_review.cached_response")
    def test_model_keys_grounding_and_human_override(self, cached):
        data, cfg = example()
        result = build(data, cfg, {})
        spec = {"model": {"model_id": "fixture", "parameters": {"max_output_tokens": 1200, "reasoning_effort": "low"}},
                "synthesis": cfg}
        notes = {k: "Draft evidence." for k in METRICS}
        content = {"type": "output_text", "text": json.dumps({"r1": notes})}
        response = {"status": "completed", "output": [{"type": "message", "content": [content]}]}
        receipt = {"resolved_model": "fixture", "request_sha256": "a", "response_sha256": "b", "response_id": "fixture"}
        cached.return_value = response, receipt
        output = review(result, spec, "instruction", None)
        packet_id, = output["reviews"]
        request = cached.call_args.args[0]
        self.assertFalse(request["store"])
        self.assertNotIn("arms", json.loads(request["input"][1]["content"])["r1"])
        self.assertTrue(output["reviews"][packet_id]["review_required"])
        cfg["human_reviews"] = [{"review_id": packet_id, "reviewer": "Reviewer", "rationale": "Checked page.",
                                 "notes": {k: "Verified note." for k in METRICS}}]
        checked = review(result, spec, "instruction", None)["reviews"][packet_id]
        self.assertFalse(checked["review_required"])
        self.assertEqual(checked["draft"], notes)
        self.assertEqual(checked["human"]["reviewer"], "Reviewer")
        content["text"] = json.dumps({"other": notes})
        with self.assertRaises(EvidenceError):
            review(result, spec, "instruction", None)
        result["estimates"][0]["limitations"].append("Additional evidence.")
        with self.assertRaisesRegex(EvidenceError, "Stale"):
            review(result, spec, "instruction", None)
        self.assertEqual(cached.call_count, 3)

    @patch("synthesis_review.cached_response")
    def test_budget_is_checked_before_any_call(self, cached):
        data, cfg = example()
        result = build(data, cfg, {})
        cfg["max_model_calls"] = 0
        with self.assertRaisesRegex(EvidenceError, "call budget"):
            review(result, {"model": {"model_id": "fixture"}, "synthesis": cfg}, "instruction", None)
        cached.assert_not_called()


class SynthesisRunTests(unittest.TestCase):
    def test_offline_preflight_replay_query_inventory_and_tamper(self):
        source = analysis_tests.AnalysisRunTests(methodName="test_frozen_analysis_replays_without_model_and_inventory_keeps_dependency")
        source.setUp()
        self.addCleanup(source.doCleanups)
        root = source.root
        parent = analysis_dataset.execute(source.path, root / "runs")
        spec = runs.read_json(runs.ROOT / "run_specs/three_source_assessment.json")
        spec.update(inputs=source.spec["inputs"], sampling=source.spec["sampling"], assessment=assessment_tests.config())
        spec["assessment"]["dataset_run"] = {"path": parent["run_dir"], "fingerprint": parent["fingerprint"]}
        upstream = root / "assessment.json"
        runs.atomic_json(upstream, spec)
        up = assess.execute(upstream, root / "runs")
        lock, _ = runs.load_run(Path(up["run_dir"]))
        spec = runs.read_json(runs.ROOT / "run_specs/three_source_synthesis.json")
        spec.update(inputs=source.spec["inputs"], sampling=source.spec["sampling"], model=None, prompts=[])
        cfg = spec["synthesis"]
        cfg.update(max_model_calls=0, contexts=[], controls=[], assessment_run={
            "path": up["run_dir"], "fingerprint": lock["fingerprint"], "sha256": runs.file_hash(Path(up["assessment"]))[0]})
        path = root / "synthesis.json"
        runs.atomic_json(path, spec)
        preview = synthesis.preflight(path)
        self.assertEqual(preview["model_batches_before_cache"], 0)
        with patch("synthesis_review.cached_response", side_effect=AssertionError("Offline run made a model call")):
            result = synthesis.execute(path, root / "runs")
            self.assertEqual(result["run_id"], preview["run_id"])
            self.assertTrue(synthesis.execute(path, root / "runs")["reused"])
        directory = Path(result["run_dir"])
        catalog = scan_local(root / "runs")
        row = next(r for r in catalog["runs"] if r["id"] == result["run_id"])
        self.assertIn(up["run_id"], row["dependencies"])
        artifact = Path(result["artifacts"]["synthesis"])
        pair = runs.read_json(artifact)["pairs"][0]
        found = synthesis.lookup(directory, pair["x_id"], pair["y_id"])
        self.assertEqual(len(found["estimates"]), 1)
        self.assertEqual(next(iter(found["reviews"].values()))["draft_origin"], "rules")
        cfg["assessment_run"]["sha256"] = "0" * 64
        runs.atomic_json(path, spec)
        with self.assertRaisesRegex(EvidenceError, "fingerprint mismatch"):
            synthesis.preflight(path)
        artifact.write_text("{}")
        with self.assertRaisesRegex(EvidenceError, "SHA-256"):
            synthesis.lookup(directory, pair["x_id"], pair["y_id"])


if __name__ == "__main__":
    unittest.main()
