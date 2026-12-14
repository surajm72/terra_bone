"""Seed-domain guardrails: representations, source scales, review and revision lineage."""

import copy
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import seed_domains as domains


class SeedDomainTests(unittest.TestCase):
    def setUp(self):
        self.registry, self.catalog = domains.load_registry()
        self.context = {"source_id": "P005", "observation_level": "student", "measurement_time": "posttest",
                        "measurement_definition": "Fixture source definition", "measurement_window": "target course"}

    def assess(self, key, profile, value, unit=None, **context):
        target = key if key.startswith("metadata.") else "concept." + key
        return domains.assess_value(self.registry, target, profile, value, unit, {**self.context, **context})

    def codes(self, result):
        return {issue["code"] for issue in result["issues"]}

    def proportion_context(self):
        return {"numerator_definition": "Attended lessons", "denominator_definition": "Eligible lessons"}

    def test_catalog_is_pinned_and_completely_covered(self):
        summary = domains.summary(self.registry, self.catalog)
        self.assertEqual((summary["concepts"], summary["metadata_fields"], summary["assigned_targets"]), (80, 16, 96))
        changed = copy.deepcopy(self.registry)
        changed["catalog"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(domains.DomainError, "SHA-256 mismatch"):
            domains.validate_registry(changed, self.catalog, (domains.ROOT / changed["catalog"]["path"]).read_bytes())
        changed = copy.deepcopy(self.registry)
        changed["assignments"].pop()
        with self.assertRaisesRegex(domains.DomainError, "Every concept"):
            domains.validate_registry(changed, self.catalog)

    def test_percent_endpoints_and_outliers_are_not_clipped(self):
        before = copy.deepcopy(self.registry)
        for value in (0, 100):
            result = self.assess("attendance_rate", "percent", value, "percent", **self.proportion_context())
            self.assertEqual(result["status"], "compatible")
            self.assertFalse(result["approved"])
        for value in (-0.1, 100.1):
            result = self.assess("attendance_rate", "percent", value, "percent", **self.proportion_context())
            self.assertEqual(result["status"], "violates_domain")
            self.assertEqual(result["raw_value"], value)
            self.assertEqual(result["context"]["source_id"], self.context["source_id"])
            self.assertEqual(result["catalog"]["sha256"], self.registry["catalog"]["sha256"])
            self.assertIn("outside_bounds", self.codes(result))
        self.assertEqual(self.registry, before)

    def test_percent_and_fraction_require_explicit_matching_units(self):
        result = self.assess("attendance_rate", "proportion", 95, "percent", **self.proportion_context())
        self.assertEqual(result["status"], "violates_domain")
        self.assertTrue({"unit_mismatch", "outside_bounds"} <= self.codes(result))
        self.assertEqual(result["raw_value"], 95)
        result = self.assess("attendance_rate", "proportion", 0.95, "proportion", **self.proportion_context())
        self.assertEqual(result["status"], "compatible")

    def test_clock_boundary_is_exclusive_and_sleep_is_a_distinct_duration(self):
        context = {"local_date_or_term": "Fall 2026", "time_zone": "America/New_York", "schedule_definition": "School bell"}
        for value, status in ((0, "compatible"), (1439.5, "compatible"), (1440, "violates_domain")):
            result = self.assess("school_start_time", "clock_minutes", value, "minutes_after_local_midnight", **context)
            self.assertEqual(result["status"], status)
        result = self.assess("school_night_sleep_duration", "sleep_hours", 25, "hours_per_night", reporter="student", sleep_definition="Total per night")
        self.assertEqual(result["status"], "violates_domain")

    def test_no_arbitrary_upper_limit_for_experience(self):
        result = self.assess("teacher_total_experience_years", "nonnegative_years", 65, "years", reference_date="2026-09-01")
        self.assertEqual(result["status"], "compatible")
        result = self.assess("teacher_total_experience_years", "nonnegative_years", -1, "years", reference_date="2026-09-01")
        self.assertEqual(result["status"], "violates_domain")

    def test_types_do_not_coerce_boolean_strings_or_fractional_counts(self):
        for value in (True, "5", 2.5):
            result = self.assess("class_size", "class_students", value, "students", class_definition="Actual class", reference_date="2026-09-01")
            self.assertIn("type_mismatch", self.codes(result))
        result = self.assess("class_size", "class_students", 0, "students", class_definition="Actual class", reference_date="2026-09-01")
        self.assertIn("outside_bounds", self.codes(result))
        for value in (0, "No"):
            self.assertIn("type_mismatch", self.codes(self.assess("metadata.pretest_available", "boolean", value)))
        self.assertEqual(self.assess("metadata.pretest_available", "boolean", False)["status"], "compatible")

    def test_instrument_bounds_are_supplied_not_guessed_from_observed_data(self):
        context = {"instrument_id": "fixture-z-score", "scoring_rule": "Standardized score"}
        result = self.assess("math_interest", "source_score", -1.2, "z_score", numeric_range={"min": -1.2, "max": 2}, **context)
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("source_bounds_required", self.codes(result))
        context["source_bounds"] = {"minimum": -3, "maximum": 3}
        result = self.assess("math_interest", "source_score", -1.2, "z_score", **context)
        self.assertEqual(result["status"], "compatible")
        result = self.assess("math_interest", "source_score", 4, "z_score", **context)
        self.assertEqual(result["status"], "violates_domain")
        context["source_bounds"] = {"minimum": None, "maximum": None}
        self.assertIn("source_bounds_unresolved", self.codes(self.assess("math_interest", "source_score", 4, "z_score", **context)))

    def test_new_categories_and_provisional_aliases_stay_review_items(self):
        before = copy.deepcopy(self.registry)
        for value, code in (("other arrangement", "new_category"), ("Face-to-face", "alias_requires_review")):
            result = self.assess("instructional_delivery_mode", "delivery_mode", value, delivery_definition="Source condition")
            self.assertEqual(result["status"], "needs_review")
            self.assertIn(code, self.codes(result))
            self.assertIsNone(result["canonical_value"])
            self.assertEqual(result["raw_value"], value)
        self.assertEqual(self.registry, before)

    def test_reviewed_aliases_remain_source_scoped(self):
        profile = next(p for p in self.registry["profiles"] if p["id"] == "delivery_mode")
        profile["categories"][0]["aliases"][0]["review_status"] = "reviewed"
        domains.validate_registry(self.registry, self.catalog)
        result = self.assess("instructional_delivery_mode", "delivery_mode", "Face-to-face", delivery_definition="Source condition")
        self.assertEqual(result["canonical_value"], "in_person")
        self.assertEqual(result["status"], "compatible")
        result = self.assess("instructional_delivery_mode", "delivery_mode", "Face-to-face", source_id="OTHER", delivery_definition="Source condition")
        self.assertIn("new_category", self.codes(result))
        self.assertIsNone(result["canonical_value"])

    def test_demographic_categories_are_source_defined_and_can_be_multiple(self):
        result = self.assess("race_as_recorded", "source_categories", "Source category A", category_scheme_id="fixture-scheme")
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("source_categories_required", self.codes(result))
        result = self.assess("race_as_recorded", "source_categories", ["Source category A", "Source category B"],
                             category_scheme_id="fixture-scheme", value_cardinality="multiple", source_categories=["Source category A", "Source category B"])
        self.assertEqual(result["status"], "compatible")
        self.assertIsNone(result["canonical_value"])

    def test_source_ordinal_order_must_be_explicit(self):
        context = {"category_scheme_id": "fixture-level", "source_categories": ["beginning", "advanced"]}
        result = self.assess("grade_level", "source_ordinal", "beginning", **context)
        self.assertIn("source_order_required", self.codes(result))
        context["source_category_order"] = ["beginning", "advanced"]
        self.assertEqual(self.assess("grade_level", "source_ordinal", "beginning", **context)["status"], "compatible")

    def test_missing_suppressed_and_zero_remain_distinct(self):
        self.assertIn("missing_status_required", self.codes(self.assess("attendance_rate", "percent", None)))
        result = domains.assess_value(self.registry, "concept.attendance_rate", "percent", None, value_status="suppressed")
        self.assertEqual(result["status"], "missing")
        self.assertIsNone(result["raw_value"])
        result = domains.assess_value(self.registry, "concept.attendance_rate", "percent", 0, value_status="suppressed")
        self.assertIn("missing_status_with_value", self.codes(result))
        self.assertEqual(self.assess("attendance_rate", "percent", 0, "percent", **self.proportion_context())["status"], "compatible")

    def test_source_context_and_profile_selection_cannot_be_skipped(self):
        result = domains.assess_value(self.registry, "concept.attendance_rate", "percent", 50, "percent")
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("missing_measurement_context", self.codes(result))
        with self.assertRaisesRegex(domains.DomainError, "not assigned"):
            domains.assess_value(self.registry, "concept.attendance_rate", "source_score", 50)

    def test_invalid_intervals_and_conflicting_aliases_fail_definition_validation(self):
        for bounds in ({"minimum": 10, "maximum": 2}, {"minimum": 1, "maximum": 1, "maximum_inclusive": False},
                       {"minimum": 0, "maximum": float("inf")}):
            with self.assertRaises(domains.DomainError):
                domains.validate_bounds(bounds)
        profile = copy.deepcopy(next(p for p in self.registry["profiles"] if p["id"] == "delivery_mode"))
        profile["categories"][0]["aliases"].append({"label": "online", "source_id": None, "evidence_refs": [], "review_status": "provisional"})
        with self.assertRaisesRegex(domains.DomainError, "conflicts"):
            domains.validate_profile(profile)

    def test_revision_preserves_original_and_hash_lineage_and_refuses_overwrite(self):
        before = domains.DEFAULT_REGISTRY.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "revision.json"
            domains.revise(domains.DEFAULT_REGISTRY, path, "draft-v2", "Review source categories")
            revised, _ = domains.load_registry(path)
            self.assertEqual(revised["base_version"], self.registry["version"])
            self.assertEqual(revised["base_sha256"], hashlib.sha256(before).hexdigest())
            self.assertEqual(revised["review_status"], "provisional")
            with self.assertRaises(FileExistsError):
                domains.revise(domains.DEFAULT_REGISTRY, path, "draft-v2", "Try overwrite")
            with self.assertRaises(domains.DomainError):
                domains.revise(domains.DEFAULT_REGISTRY, Path(directory) / "same-version.json", self.registry["version"], "Same version")
        self.assertEqual(domains.DEFAULT_REGISTRY.read_bytes(), before)

    def test_cli_exit_status_distinguishes_review_items(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = domains.main(["check", "concept.instructional_delivery_mode", "--profile", "delivery_mode", "--value", json.dumps("new mode")])
        self.assertEqual(code, 2)
        result = json.loads(stream.getvalue())
        self.assertIn("new_category", self.codes(result))


if __name__ == "__main__":
    unittest.main()
