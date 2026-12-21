"""Assignment contrasts, precision safeguards, native associations and frozen replay."""

import unittest
from pathlib import Path

import analysis_dataset
import assess
import runs
import test_analysis as analysis_tests
import test_application as application_tests
from analysis_model import build_analysis
from assessment_metrics import association, coverage
from assessment_model import build_assessment
from dataset_model import build_dataset
from experiment_catalog import scan_local
from storage import EvidenceError


def config():
    return {"dataset_run": {"path": "fixture", "fingerprint": "a" * 64},
            "selections": [], "precision_links": [], "associations": []}


def fixture(change=None):
    taxonomy, bundle, source = application_tests.fixture()
    finding = bundle["papers"][0]["findings"][0]
    if change:
        change(finding)
    base, _ = build_dataset("application-fixture", taxonomy, "c" * 64, [bundle], [source], [])
    return build_analysis("analysis-fixture", base, analysis_tests.recipe())


def stats(data):
    return [r["id"] for r in data["records"] if r["kind"] == "statistic"]


class PaperAssessmentTests(unittest.TestCase):
    def test_assignment_minus_canonical_comparator_preserves_scale_and_missingness(self):
        dataset = fixture()
        assessment = build_assessment(dataset, config())
        pair = assessment["pairs"][0]
        result = assess.inspect_pair(assessment, pair["x_id"], pair["y_id"])
        effect, = result["contrasts"]
        self.assertEqual(effect["estimate"]["value"], 5)
        self.assertEqual(effect["arms"][1]["group"], "F2F")
        self.assertEqual(effect["arm_ids"], stats(dataset))
        self.assertIsNone(effect["arms"][0]["outcome_n"])
        self.assertIsNone(effect["precision"]["standard_error"])
        self.assertEqual(effect["causal_identification"], "not_assessed")
        self.assertIn("fewer_than_two_studies", pair["strata"][0]["blockers"])
        self.assertEqual(assess.inspect_pair(assessment, pair["y_id"], pair["x_id"])["status"], "no_indexed_evidence")

    def test_unmatched_or_incompatible_groups_not_calculated(self):
        for patch in ({"group": "Online"}, {"group": "unknown"}, {"unit": "different scale"},
                      {"operator": ">"}, {"adjustment": "adjusted"}, {"label": "different component"}):
            with self.subTest(patch=patch):
                data = fixture(lambda f: f["statistics"][1].update(patch))
                result = build_assessment(data, config())
                self.assertFalse(result["contrasts"])
                self.assertTrue(result["findings"][0]["review_issues"])

    def test_package_component_is_searchable_but_never_inherits_effect(self):
        data = fixture()
        x = next(r for r in data["records"] if r["kind"] == "variable_role" and r["payload"]["role"] == "assigned_intervention")
        component = "var_component"
        data["taxonomy"]["document"]["variables"].append({"id": component, "name": "support", "unit": None,
                                                          "definition": "Support", "data_type": "categorical"})
        data["records"].append({**x, "id": "component-role", "variable_id": component,
                                "payload": {"role": "described_component", "mapping_status": "mapped"}})
        result = build_assessment(data, config())
        query = assess.inspect_pair(result, "support", result["contrasts"][0]["y_id"])
        self.assertEqual(query["pair"]["roles"], ["described_component"])
        self.assertFalse(query["contrasts"])
        self.assertFalse(query["findings"])
        self.assertFalse(query["other_mentions"][0]["estimate_attributed"])

    def test_interval_level_not_imputed_and_no_implicit_se(self):
        def add_interval(f):
            for bound, value in [("low", 2), ("high", 10)]:
                f["statistics"].append({**f["statistics"][0], "statistic_type": "confidence_interval_" + bound,
                                        "group": None, "value": value})
        data, cfg = fixture(add_interval), config()
        cfg["precision_links"] = [{"arm_ids": stats(data)[:2], "method": "reported_interval",
                                   "support_ids": stats(data)[2:], "rationale": "Matched reported interval."}]
        result = build_assessment(data, cfg)["contrasts"][0]["precision"]
        self.assertIsNone(result["standard_error"])
        self.assertIsNone(result["confidence_interval"]["level"])
        self.assertEqual(result["confidence_interval"]["upper"], 10)

    def test_multiple_presentations_require_an_explicit_in_order_choice(self):
        def add_rounding(finding):
            for stat in list(finding["statistics"]):
                finding["statistics"].append({**stat, "value": round(stat["value"], -1), "label": "rounded"})
        data = fixture(add_rounding)
        cfg = config()
        result = build_assessment(data, cfg)
        self.assertFalse(result["contrasts"])
        self.assertIn("ambiguous_presentations", result["findings"][0]["review_issues"])
        cfg["selections"] = [{"arm_ids": stats(data)[:2], "rationale": "Prefer exact figures."}]
        selected = build_assessment(data, cfg)
        self.assertEqual(len(selected["contrasts"]), 1)
        self.assertEqual(len(selected["findings"][0]["statistics"]), 4)
        cfg["selections"][0]["arm_ids"].reverse()
        with self.assertRaisesRegex(EvidenceError, "Unused"):
            build_assessment(data, cfg)

    def test_grade_components_are_not_crossed_or_counted_as_replications(self):
        def grades(finding):
            finding["statistics"] = [{**s, "label": label, "unit": "%", "statistic_type": "group_percentage"}
                                     for label in ("A", "B") for s in finding["statistics"]]
        data = fixture(grades)
        # The outcome profile defines whether the statistic label denotes a component.
        for s in data["records"]:
            if s["kind"] == "statistic":
                s["payload"]["outcome_comparison"]["dimensions"]["reported_component"] = s["payload"]["label"]
        result = build_assessment(data, config())
        pair, = result["pairs"]
        self.assertEqual(pair["volume"]["studies_with_arm_differences"], 1)
        self.assertEqual(len(pair["strata"]), 2)
        for c in result["contrasts"]:
            self.assertEqual(c["estimate"]["unit"], "percentage points")
            self.assertEqual(c["arms"][0]["label"], c["arms"][1]["label"])

    def test_arm_sd_normalization_is_not_contrast_precision(self):
        def add_sds(f):
            f["statistics"].extend([{**s, "statistic_type": "standard_deviation", "value": n}
                                    for s, n in zip(f["statistics"], (3, 4))])
        data = fixture(add_sds)
        cfg = config()
        link = {"arm_ids": stats(data)[:2], "method": "arm_sds", "support_ids": stats(data)[2:], "rationale": "Matching SDs."}
        cfg["precision_links"].append(link)
        result = build_assessment(data, cfg)["contrasts"][0]["precision"]
        self.assertAlmostEqual(result["descriptive_smd"], 5 / (12.5 ** .5))
        self.assertIsNone(result["confidence_interval"])
        self.assertIsNone(result["hedges_g"])
        link["support_ids"].reverse()
        with self.assertRaisesRegex(EvidenceError, "SD does not match"):
            build_assessment(data, cfg)
        link["support_ids"].reverse()
        link["method"] = "independent_means"
        with self.assertRaisesRegex(EvidenceError, "outcome-specific"):
            build_assessment(data, cfg)

    def test_precision_uses_only_explicitly_linked_contrast_standard_error(self):
        for group in ("Online", None):
            def add_se(f):
                f["statistics"].append({**f["statistics"][0], "statistic_type": "standard_error", "group": group, "value": 2})
            data, cfg = fixture(add_se), config()
            self.assertIsNone(build_assessment(data, cfg)["contrasts"][0]["precision"]["confidence_interval"])
            cfg["precision_links"].append({"arm_ids": stats(data)[:2], "method": "reported_se",
                                           "support_ids": stats(data)[2:], "rationale": "Reviewed contrast SE."})
            if group:
                with self.assertRaisesRegex(EvidenceError, "single arm"):
                    build_assessment(data, cfg)
            else:
                precision = build_assessment(data, cfg)["contrasts"][0]["precision"]
                self.assertAlmostEqual(precision["confidence_interval"]["lower"], 1.08)
                self.assertEqual(precision["confidence_interval"]["level"], .95)

    def test_unadjusted_mean_precision_uses_actual_outcome_denominators(self):
        def add_support(f):
            for s in f["statistics"]:
                s["adjustment"] = "unadjusted"
            means = list(f["statistics"])
            for kind, val in [("standard_deviation", 10), ("sample_size", 25)]:
                f["statistics"].extend({**s, "statistic_type": kind, "value": val} for s in means)
        data, cfg = fixture(add_support), config()
        cfg["precision_links"] = [{"arm_ids": stats(data)[:2], "method": "independent_means",
                                   "support_ids": stats(data)[2:4], "rationale": "Synthetic independent groups."}]
        result = build_assessment(data, cfg)["contrasts"][0]["precision"]
        self.assertAlmostEqual(result["standard_error"], 8 ** .5)
        self.assertAlmostEqual(result["hedges_g"], .5 * (1 - 3/191))


class RowAndCoverageTests(unittest.TestCase):
    def test_exclusions_zero_variance_and_slope_are_per_unit(self):
        cases, units = [], {}
        for i, (x, y) in enumerate([(1, 0), (2, 2), (3, 4), (4, None), (None, 6)]):
            cases.append({"unit_id": i, "value": y, "value_status": "suppressed" if y is None else "reported"})
            units[i] = {"features": [{"variable_id": "x", "value": x, "status": "reported" if x else "missing", "role": "context"}]}
        result = association(cases, units, "x", 10)
        self.assertEqual(result["complete_rows"], 3)
        self.assertEqual(result["exclusions"], {"y_suppressed": 1, "x_missing": 1})
        self.assertAlmostEqual(result["pearson_r"], 1)
        self.assertAlmostEqual(result["slope_per_increment"], 20)
        with self.assertRaisesRegex(EvidenceError, "Multiple outcomes"):
            association(cases + [cases[0]], units, "x", 10)
        for u in units.values():
            u["features"][0]["value"] = 2
        self.assertIsNone(association(cases, units, "x", 10)["pearson_r"])

    def test_covariate_seen_does_not_imply_timing_or_adjustment(self):
        profile = {"features": [], "required_covariates": [], "declared_adjustment_variables": [],
                   "reported_adjustment": "not_reported", "adjustment_set_status": "not_reported",
                   "latent_hypotheses": [{"id": "latent.confidence"}]}
        self.assertIsNone(coverage(profile)["timely_fraction"])
        profile["required_covariates"] = [{"matched_variable_ids": ["p"], "availability": "available", "timing_status": "unresolved"}]
        result = coverage(profile)
        self.assertEqual(result["measured"], 1)
        self.assertEqual(result["timely_fraction"], 0)
        self.assertEqual(result["control_sufficiency"], "not_assessed")
        profile["required_covariates"][0]["timing_status"] = "satisfied"
        self.assertEqual(coverage(profile)["timely_fraction"], 1)
        self.assertEqual(coverage(profile)["documented_adjustments"], 0)


class AssessmentRunTests(unittest.TestCase):
    def test_pinned_replay_dependency_and_integrity(self):
        source = analysis_tests.AnalysisRunTests(methodName="test_frozen_analysis_replays_without_model_and_inventory_keeps_dependency")
        source.setUp()
        self.addCleanup(source.doCleanups)
        root = source.root
        parent = analysis_dataset.execute(source.path, root / "runs")
        spec = runs.read_json(runs.ROOT / "run_specs/three_source_assessment.json")
        spec.update(inputs=source.spec["inputs"], sampling=source.spec["sampling"], assessment=config())
        spec["assessment"]["dataset_run"] = {"path": parent["run_dir"], "fingerprint": parent["fingerprint"]}
        path = root / "assessment.json"
        runs.atomic_json(path, spec)
        first = assess.execute(path, root / "runs")
        directory = Path(first["run_dir"])
        self.assertTrue(assess.execute(path, root / "runs")["reused"])
        catalog = scan_local(root / "runs")
        row = next(r for r in catalog["runs"] if r["id"] == first["run_id"])
        self.assertIn(parent["run_id"], row["dependencies"])
        self.assertEqual(assess.read_assessment(directory)["input"]["dataset_id"], parent["dataset_id"])
        spec["assessment"]["dataset_run"]["fingerprint"] = "0" * 64
        runs.atomic_json(path, spec)
        with self.assertRaisesRegex(EvidenceError, "completed, pinned analysis"):
            assess.execute(path, root / "runs")
        Path(first["assessment"]).write_text("{}")
        with self.assertRaisesRegex(EvidenceError, "SHA-256"):
            assess.read_assessment(directory)


if __name__ == "__main__":
    unittest.main()
