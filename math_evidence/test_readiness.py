"""Statistical grounding, source reviews, population reuse and prior sensitivity."""

import copy
import unittest

import reference_check
import research_policy
import runs
import study_evidence as stats
import test_synthesis as synthesis_tests
from storage import EvidenceError
from synthesis_metrics import body, build, control_coverage


def packet(text):
    return {"pages": [{"text": text, "layout_text": text, "page": 1}]}


def cite(value, quote):
    return {"page": 1, "quote": quote, "value": value}


class StatisticalEvidenceTests(unittest.TestCase):
    def test_candidates_keep_count_uncertainty_and_confidence_level_unlinked(self):
        line = "N = 122, adjusted SE = .12, 95% CI [-.40, .80]"
        rows = stats.candidates(line)
        self.assertEqual([c["kind"] for c in rows], ["reported_n", "standard_error", "interval"])
        self.assertEqual([c["status"] for c in rows], ["unlinked"] * 3)
        self.assertEqual((rows[2]["level_percent"], rows[2]["lower"], rows[2]["upper"]), (95, -.4, .8))
        self.assertFalse(stats.candidates("SD = 0.4, p < .05"))
        self.assertEqual(stats.candidates("CI (0.3 to 0.7)")[0]["level_percent"], None)

    def test_flow_rejects_wrong_scope_conflicts_and_invented_numbers(self):
        source = packet("Assigned 30 students. Analyzed 21 students. Lost nine students.")
        fields = [("assigned", 30, "Assigned 30 students"), ("analyzed", 21, "Analyzed 21 students"),
                  ("lost", 9, "Lost nine students")]
        review = {"study_id": "trial", "clustering": "not_reported", "limitations": [],
                  "facts": [{"field": name, "arm": None, "evidence": cite(n, q)} for name, n, q in fields]}
        study = {"sample_size": 30, "sample_size_kind": "randomized"}
        result = stats.counts(study, review, source)
        self.assertEqual(result["flow"]["loss_fraction"], .3)
        self.assertNotIn("outcome_n", result)
        with self.assertRaisesRegex(EvidenceError, "conflicts"):
            stats.counts({**study, "sample_size": 99}, review, source)
        with self.assertRaisesRegex(EvidenceError, "absent"):
            stats.checked_value(cite(31, "Assigned 30 students"), source)
        review["facts"].append(review["facts"][0])
        with self.assertRaisesRegex(EvidenceError, "Duplicate"):
            stats.counts(study, review, source)

    def test_precision_binds_arms_unit_adjustment_and_printed_level(self):
        data, _ = synthesis_tests.example()
        result = data["contrasts"][0]
        text = "Online had 23 observed. F2F had 25 observed. SE = 2.0, 90% CI (1.7, 8.3)"
        source = packet(text)
        ci = "90% CI (1.7, 8.3)"
        record = {"contrast_id": result["id"], "arm_ids": result["arm_ids"], "unit": result["estimate"]["unit"],
                  "adjustment": result["measurement"]["adjustment"], "rationale": "Synthetic reported contrast.",
                  "outcome_ns": [cite(23, "Online had 23 observed"), cite(25, "F2F had 25 observed")],
                  "se": cite(2, "SE = 2.0"), "interval": {"lower": cite(1.7, ci), "upper": cite(8.3, ci),
                                                      "level_percent": cite(90, ci)}}
        for change in ({"arm_ids": result["arm_ids"][::-1]}, {"unit": "wrong"}, {"adjustment": "different"}):
            with self.assertRaisesRegex(EvidenceError, "Wrong contrast"):
                stats.attach_precision(copy.deepcopy(result), {**record, **change}, source)
        stats.attach_precision(result, record, source)
        self.assertEqual([a["outcome_n"] for a in result["arms"]], [23, 25])
        self.assertEqual(result["precision"]["standard_error"], 2)
        self.assertEqual(result["precision"]["confidence_interval"]["level"], .9)


class ResearchPolicyTests(unittest.TestCase):
    def test_same_people_two_publications_share_one_sample_and_overlap_blocks_pool(self):
        registry = {"schema_version": 1, "areas": {"classroom": "Teaching"},
            "samples": [{"id": "a", "scopes": ["report_1", "report_2"], "population": "One cohort", "period": None,
                         "regions": [], "areas": ["classroom"], "evidence": "Same recruitment."}],
            "relationships": []}
        contexts = [{"sample_id": "a", "scope_id": scope} for scope in ("report_1", "report_2")]
        samples, links = research_policy.register(registry, contexts)
        self.assertEqual(len(samples), 1)
        contexts[1]["sample_id"] = "b"
        with self.assertRaisesRegex(EvidenceError, "cohort register"):
            research_policy.register(registry, contexts)
        data, cfg = synthesis_tests.example()
        left = build(data, cfg, {})["estimates"][0]
        left["sample_id"] = left["context"]["sample_id"] = "a"
        left["result"]["precision"]["standard_error"] = 1
        right = copy.deepcopy(left)
        right["study_id"] = "different_publication"
        right["id"] = right["result"]["id"] = "second"
        members = [left, right]
        approval = {"estimate_ids": [r["id"] for r in members]}
        self.assertEqual(body(members, [], None, links)["environment"]["samples"], 1)
        self.assertEqual(len(research_policy.repeat_inventory(members)["repeated_arms"]), 2)
        with self.assertRaisesRegex(EvidenceError, "shared_sample"):
            body(members, [], approval, links)
        right["sample_id"] = right["context"]["sample_id"] = "b"
        for relations in ({}, {("a", "b"): "possible_overlap"}, {("a", "b"): "overlapping"}):
            with self.assertRaisesRegex(EvidenceError, "sample_overlap"):
                body(members, [], approval, relations)
        self.assertIsNotNone(body(members, [], approval, {("a", "b"): "disjoint"})["pooled"])

    def test_prior_prevents_conditioning_on_mediators_and_separates_weights(self):
        prior = runs.read_json(runs.ROOT / "taxonomies/algebra_question_prior_v2.json")
        graph = runs.read_json(runs.ROOT / "taxonomies/algebra_causal_prior_v1.json")
        research_policy.validate_prior(prior, graph)
        example = {"x_id": "x", "measurement": {"outcome_family": "performance"}}
        names = {"x": {"name": "experiment_1_tutor_condition"}}
        rule = {"slots": [{"id": "baseline_achievement", "variable_ids": ["pretest"]}]}
        q, weighted = research_policy.policy_for(prior, example, "randomized", names, rule)
        self.assertEqual(q["purpose"], "baseline_diagnostics")
        coverage = control_coverage([{"measured_covariate_ids": ["pretest"], "adjusted_variable_ids": [],
                                      "latent_hypothesis_ids": []}], weighted, True, False)
        self.assertEqual(coverage["documented_measurement"], .5)
        self.assertAlmostEqual(research_policy.sensitivity(coverage)["equal_weight_measurement"], 1/3)
        prior["questions"][0]["priorities"]["examples"] = 1
        with self.assertRaisesRegex(EvidenceError, "downstream"):
            research_policy.validate_prior(prior, graph)
        prior["hypotheses"].append(["posttest", "assignment"])
        with self.assertRaisesRegex(EvidenceError, "cycle"):
            research_policy.validate_prior(prior, graph)

    def test_human_checks_report_disagreement_and_reject_duplicates(self):
        cases = {"schema_version": 1, "checks": []}
        study = {"s": {"flow": {"analyzed": 20}, "arms": {}}}
        self.assertEqual(reference_check.human_comparison(cases, study, [])["total"], 0)
        case = {"id": "s", "field": "analyzed", "expected": 19, "reviewer": "Synthetic reader", "evidence": "Fixture."}
        cases["checks"].append(case)
        self.assertEqual(reference_check.human_comparison(cases, study, [])["passed"], 0)
        cases["checks"].append(case)
        with self.assertRaisesRegex(EvidenceError, "Duplicate"):
            reference_check.human_comparison(cases, study, [])

    def test_missing_finding_counts_as_failure_and_hash_mismatch_stops(self):
        cases = {"checks": [{"id": "credit_recovery_engagement_null", "source_id": "P005",
                            "expected": {"online_mean": 1.64}, "pdf_pages": [8]}], "source_hashes": {"P005": "abc"}}
        empty = {"studies": {}, "findings": []}
        self.assertEqual(reference_check.evaluate(empty, cases, {}, cases["source_hashes"])["passed"], 0)
        with self.assertRaisesRegex(EvidenceError, "different sources"):
            reference_check.evaluate(empty, cases, {}, {"P005": "def"})


if __name__ == "__main__":
    unittest.main()
