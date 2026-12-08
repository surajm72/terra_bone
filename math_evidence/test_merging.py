"""Cross-source equivalence, review decisions, immutable runs and application lineage."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import discover
import merge_taxonomies
import runs
from dataset_model import bind_value, build_dataset, resolve_variable
from storage import EvidenceError
from taxonomy import reconcile, stable_id, validate_taxonomy
from taxonomy_merge import local_members, make_review_template, reconcile_sources, validate_review


CONTEXT = {"construct": "algebra posttest score", "instrument": "Synthetic exam A",
           "scoring": "number correct", "population": "grade 9 students",
           "timing": "immediate posttest", "aggregation": "student"}


def bundle(sid, *, context=None, name="Posttest Score", definition="Number of correct answers on the synthetic algebra posttest.",
           data_type="integer", unit="points", role="measure", categories=(), complete=True,
           observation_level="student", record_kind="source_row", outcome_family="performance"):
    context = {**copy.deepcopy(CONTEXT if context is None else context), "source_scope": sid}
    source = {"source_id": sid, "sha256": runs.digest_bytes(sid.encode()), "title": "Synthetic " + sid, "bytes": 10}
    profile = {"id": stable_id("field_", [sid, name]), "source_id": sid, "source_sha256": source["sha256"], "label": name,
               "definition": definition, "data_type": data_type, "role": role, "unit": unit,
               "unit_status": "known" if unit else "not_applicable", "measurement_context": context,
               "observation_level": observation_level, "record_kind": record_kind, "outcome_family": outcome_family,
               "observed_values_complete": complete,
               "observed_values": [{"value": label, "order": order, "proposed_aliases": aliases} for label, order, aliases in categories],
               "warnings": []}
    seed = runs.read_json(runs.ROOT / "taxonomies/empty.json")
    tax, mappings, _, _ = reconcile(seed, [profile], "source-" + sid)
    return {"run_id": "discovery-" + sid, "fingerprint": runs.digest_bytes(("run-" + sid).encode()),
            "source_ids": [sid], "taxonomy": tax, "fields": [profile], "mappings": {"mappings": mappings}}, source


def combine(inputs, review=None):
    return reconcile_sources([b for b, _ in inputs], [s for _, s in inputs], "reconciled-test", review)


def members(inputs):
    return local_members([b for b, _ in inputs], [s for _, s in inputs])[0]


def review_decision(a, b, action="merge", category_pairs=()):
    return {"members": [a["id"], b["id"]], "action": action, "reviewer": "Synthetic test reviewer",
            "rationale": "Synthetic fixture definitions and context have been compared.",
            "evidence_refs": a["field_ids"] + b["field_ids"], "category_pairs": list(category_pairs)}


def review(decisions=(), annotations=()):
    return {"schema_version": 1, "context_annotations": list(annotations), "decisions": list(decisions)}


class ReconciliationTests(unittest.TestCase):
    def test_complete_equivalence_merges_across_source_ids_and_preserves_lineage(self):
        inputs = [bundle("A"), bundle("B", name="Algebra Posttest")]
        before = copy.deepcopy(inputs)
        result = combine(inputs)
        tax = result["taxonomy_candidate"]
        validate_taxonomy(tax)
        self.assertEqual(len(tax["variables"]), 1)
        self.assertEqual(result["review_report"]["automatic_merge_decisions"], 1)
        self.assertEqual(result["review_report"]["merged_definition_count"], 1)
        self.assertEqual({m["source_id"] for m in tax["reconciliation"]["members"]}, {"A", "B"})
        self.assertEqual(len(result["source_mappings"]["mappings"]), 2)
        self.assertEqual(inputs, before)
        self.assertEqual(combine(list(reversed(inputs))), result)
        self.assertEqual(len(result["source_taxonomies"]["sources"]), 2)
        self.assertTrue(all(s["contexts"] for s in result["source_taxonomies"]["sources"]))
        self.assertNotIn("source_scope", tax["variables"][0]["measurement_context"])

    def test_missing_context_prevents_merge_even_for_identical_labels(self):
        result = combine([bundle("A", context={}), bundle("B", context={})])
        self.assertEqual(result["review_report"]["canonical_variable_count"], 2)
        proposal = result["merge_proposals"]["proposals"][0]
        self.assertEqual(proposal["status"], "needs_review")
        self.assertIn("unknown_context:instrument", proposal["blockers"])
        self.assertEqual(result["review_report"]["incomplete_context_members"], 2)

    def test_known_context_type_units_and_grain_conflicts_remain_separate(self):
        changes = [{"context": {**CONTEXT, field: "different"}} for field in CONTEXT]
        changes += [{"context": {**CONTEXT, "denominator": "enrolled students"}},
                    {"unit": "percent"}, {"unit": "POINTS"}, {"data_type": "continuous"}, {"role": "context"},
                    {"observation_level": "school"}, {"record_kind": "aggregate_statistic"},
                    {"outcome_family": "engagement"}]
        for change in changes:
            with self.subTest(change=change):
                self.assertEqual(combine([bundle("A"), bundle("B", **change)])["review_report"]["merged_definition_count"], 0)

    def test_similar_names_are_proposals_and_do_not_prove_definition_equivalence(self):
        inputs = [bundle("A"), bundle("B", definition="A distinct score whose meaning has not been resolved.")]
        result = combine(inputs)
        self.assertEqual(result["review_report"]["canonical_variable_count"], 2)
        self.assertFalse(result["merge_proposals"]["proposals"][0]["exact_definition"])
        a, b = members(inputs)
        accepted = combine(inputs, review([review_decision(a, b)]))
        self.assertEqual(accepted["review_report"]["reviewed_merge_decisions"], 1)
        self.assertEqual(accepted["review_report"]["canonical_variable_count"], 1)
        self.assertEqual(accepted["taxonomy_candidate"]["status"], "candidate")
        dissimilar = combine([bundle("A", name="Achievement metric"), bundle("B", name="End assessment value", definition="A paraphrased definition.")])
        self.assertEqual(dissimilar["merge_proposals"]["proposals"][0]["basis"], "matching_construct_review_only")
        self.assertIn("definition_requires_semantic_review", dissimilar["merge_proposals"]["proposals"][0]["blockers"])

    def test_evidence_backed_annotations_fill_missing_context(self):
        inputs = [bundle("A", context={}), bundle("B", context={})]
        annotations = [{"member_id": m["id"], "context": {k: {"status": "known", "value": v} for k, v in CONTEXT.items()},
                        "reviewer": "Synthetic reviewer", "rationale": "Context supplied by fixture documentation.",
                        "evidence_refs": m["field_ids"]} for m in members(inputs)]
        result = combine(inputs, review(annotations=annotations))
        self.assertEqual(result["review_report"]["complete_context_members"], 2)
        self.assertEqual(result["review_report"]["merged_definition_count"], 1)
        self.assertTrue(result["taxonomy_candidate"]["reconciliation"]["context_annotations"])
        annotations[0]["context"]["instrument"]["value"] = "Other exam"
        self.assertEqual(combine(inputs, review(annotations=annotations))["review_report"]["merged_definition_count"], 0)

    def test_annotations_and_decisions_require_valid_source_evidence(self):
        inputs = [bundle("A"), bundle("B")]
        a, b = members(inputs)
        annotation = {"member_id": a["id"], "context": {"instrument": {"status": "known", "value": "Contradictory exam"}},
                      "reviewer": "Synthetic reviewer", "rationale": "Cannot erase a reported fact.", "evidence_refs": a["field_ids"]}
        with self.assertRaisesRegex(EvidenceError, "overwrite"):
            combine(inputs, review(annotations=[annotation]))
        d = review_decision(a, b)
        d["evidence_refs"] = a["field_ids"]
        with self.assertRaises(EvidenceError):
            combine(inputs, review([d]))
        d = review_decision(a, b)
        d["members"][1] = "missing"
        with self.assertRaises(EvidenceError):
            combine(inputs, review([d]))
        d = review_decision(a, b)
        d["reviewer"] = "unreviewed"
        with self.assertRaises(EvidenceError):
            combine(inputs, review([d]))

    def test_reviewed_merge_cannot_bypass_unknown_or_conflicting_context(self):
        for context in ({}, {**CONTEXT, "instrument": "Other exam"}):
            inputs = [bundle("A"), bundle("B", context=context)]
            a, b = members(inputs)
            with self.subTest(context=context), self.assertRaises(EvidenceError):
                combine(inputs, review([review_decision(a, b)]))

    def test_category_aliases_merge_without_duplicate_semantic_values(self):
        inputs = [bundle("A", data_type="categorical", role="context", unit=None,
                         categories=[("Online", None, []), ("Face-to-Face", None, ["F2F"])]),
                  bundle("B", data_type="categorical", role="context", unit=None,
                         categories=[("Online", None, []), ("F2F", None, ["Face-to-Face"])])]
        tax = combine(inputs)["taxonomy_candidate"]
        self.assertEqual(len(tax["variables"]), 1)
        var = tax["variables"][0]
        self.assertEqual(len(var["categories"]), 2)
        for sid in ("A", "B"):
            face = bind_value(var, sid, "course", "F2F", [])
            self.assertEqual(face["status"], "mapped")
            self.assertEqual(len(face["category_ids"]), 1)
        self.assertEqual(bind_value(var, "A", "course", "F2F", [])["category_ids"],
                         bind_value(var, "B", "course", "Face-to-Face", [])["category_ids"])

    def test_review_can_map_different_category_labels_with_explicit_bijection(self):
        inputs = [bundle("A", data_type="categorical", unit=None, categories=[("Yes", None, []), ("No", None, [])]),
                  bundle("B", data_type="categorical", unit=None, categories=[("Present", None, []), ("Absent", None, [])])]
        a, b = members(inputs)
        pairs = [{"left": x["id"], "right": y["id"]} for x, y in zip(a["variable"]["categories"], b["variable"]["categories"])]
        accepted = combine(inputs, review([review_decision(a, b, category_pairs=pairs)]))
        self.assertEqual(accepted["review_report"]["canonical_variable_count"], 1)
        validate_taxonomy(accepted["taxonomy_candidate"])
        self.assertEqual(len(accepted["taxonomy_candidate"]["variables"][0]["categories"]), 2)
        self.assertFalse(accepted["merge_proposals"]["proposals"][0]["blockers"])

    def test_inherited_canonical_definition_does_not_replace_source_meaning(self):
        a, sa = bundle("A")
        b, sb = bundle("B", definition="A different outcome reported by this source.")
        b["taxonomy"]["variables"][0]["definition"] = a["taxonomy"]["variables"][0]["definition"]
        result = combine([(a, sa), (b, sb)])
        self.assertEqual(result["review_report"]["merged_definition_count"], 0)
        member = next(m for m in result["taxonomy_candidate"]["reconciliation"]["members"] if m["source_id"] == "B")
        self.assertEqual(member["variable"]["definition"], b["fields"][0]["definition"])

    def test_partial_ambiguous_or_unordered_categories_block_merges(self):
        cases = [
            ({"complete": False}, "categorical"),
            ({"categories": [("Yes", None, ["shared"]), ("No", None, ["shared"])]}, "categorical"),
            ({"categories": [("Yes", 2, []), ("No", 1, [])]}, "ordinal"),
            ({"categories": [("Yes", None, []), ("No", None, [])]}, "ordinal"),
        ]
        for change, dtype in cases:
            ca = [("Yes", 1 if dtype == "ordinal" else None, ["shared"]),
                  ("No", 2 if dtype == "ordinal" else None, [])]
            args = {"data_type": dtype, "unit": None, "categories": ca}
            inputs = [bundle("A", **args), bundle("B", **{**args, **change})]
            with self.subTest(change=change):
                self.assertEqual(combine(inputs)["review_report"]["merged_definition_count"], 0)

    def test_explicit_separation_and_related_decisions_override_automatic_matching(self):
        inputs = [bundle("A"), bundle("B")]
        a, b = members(inputs)
        for action in ("different", "defer", "related"):
            with self.subTest(action=action):
                result = combine(inputs, review([review_decision(a, b, action)]))
                self.assertEqual(result["review_report"]["canonical_variable_count"], 2)
                self.assertEqual(result["review_report"]["related_relationships"], int(action == "related"))
                self.assertEqual(result["merge_proposals"]["proposals"][0]["status"], action)

    def test_review_template_preserves_manual_work_and_defers_pending_pairs(self):
        inputs = [bundle("A", context={}), bundle("B", context={}), bundle("C", context={})]
        a, b, c = members(inputs)
        result = combine(inputs, review([review_decision(a, b, "related")]))
        template = make_review_template(result["taxonomy_candidate"], result["merge_proposals"])
        validate_review(template)
        self.assertEqual(sum(d["action"] == "related" for d in template["decisions"]), 1)
        self.assertEqual(sum(d["action"] == "defer" and d["reviewer"] == "unreviewed" for d in template["decisions"]), 2)
        replay = combine(inputs, template)
        self.assertEqual(replay["review_report"]["merged_definition_count"], 0)
        self.assertEqual(replay["review_report"]["related_relationships"], 1)

    def test_transitive_merges_respect_reviewed_separation(self):
        inputs = [bundle("A"), bundle("B"), bundle("C")]
        a, b, c = members(inputs)
        with self.assertRaisesRegex(EvidenceError, "transitively"):
            combine(inputs, review([review_decision(a, b), review_decision(b, c), review_decision(a, c, "different")]))
        result = combine(inputs, review([review_decision(a, c, "defer")]))
        self.assertEqual(result["review_report"]["canonical_variable_count"], 2)
        tax = result["taxonomy_candidate"]
        lookup = {m["id"]: m["canonical_variable_id"] for m in tax["reconciliation"]["members"]}
        self.assertNotEqual(lookup[a["id"]], lookup[c["id"]])

    def test_transitive_category_mapping_cannot_collapse_distinct_values(self):
        inputs = [bundle(sid, data_type="categorical", unit=None, categories=[("Yes", None, []), ("No", None, [])])
                  for sid in ("A", "B", "C")]
        a, b, c = members(inputs)
        flipped = [{"left": x["id"], "right": y["id"]} for x, y in zip(a["variable"]["categories"], reversed(c["variable"]["categories"]))]
        with self.assertRaisesRegex(EvidenceError, "collapse"):
            combine(inputs, review([review_decision(a, b), review_decision(b, c), review_decision(a, c, category_pairs=flipped)]))

    def test_validator_rejects_unrecorded_context_assignment_and_measurement_drift(self):
        tax = combine([bundle("A"), bundle("B")])["taxonomy_candidate"]
        for change in ("context", "unit", "decision", "hash", "assignment"):
            changed = copy.deepcopy(tax)
            ms = changed["reconciliation"]["members"]
            if change == "context":
                ms[0]["identity_context"]["dimensions"]["instrument"]["value"] = "Invented"
            elif change == "unit":
                changed["variables"][0]["unit"] = "Invented"
            elif change == "decision":
                changed["reconciliation"]["decisions"] = []
            elif change == "hash":
                ms[0]["input_fingerprint"] = "0" * 64
            else:
                ms[0]["canonical_variable_id"] = "missing"
            with self.subTest(change=change), self.assertRaises(EvidenceError):
                validate_taxonomy(changed)

    def test_application_follows_source_lineage_and_rejects_hash_drift(self):
        inputs = [bundle("A"), bundle("B", name="Another label")]
        tax = combine(inputs)["taxonomy_candidate"]
        for b, _ in inputs:
            profile, mapping = b["fields"][0], b["mappings"]["mappings"][0]
            variable, status = resolve_variable(profile, mapping, tax)
            self.assertEqual(status, "mapped")
            self.assertEqual(variable["id"], tax["variables"][0]["id"])
            changed = {**profile, "source_sha256": "0" * 64}
            self.assertEqual(resolve_variable(changed, mapping, tax), (None, "incompatible"))
            changed = {**profile, "id": "unseen"}
            self.assertEqual(resolve_variable(changed, mapping, tax), (None, "unmapped"))

    def test_duplicate_original_ids_without_supported_context_get_distinct_ids(self):
        a, sa = bundle("A", context={})
        b, sb = bundle("B", context={})
        old_a = a["taxonomy"]["variables"][0]["id"]
        b["taxonomy"]["variables"][0]["id"] = old_a
        b["mappings"]["mappings"][0]["variable_id"] = old_a
        tax = combine([(a, sa), (b, sb)])["taxonomy_candidate"]
        self.assertEqual(len({v["id"] for v in tax["variables"]}), 2)
        validate_taxonomy(tax)

    def test_merged_paper_dataset_preserves_x_y_roles_groups_and_numeric_values(self):
        from test_application import fixture
        originals = []
        merge_inputs = []
        for sid in ("PTEST", "POTHER"):
            tax, original, source = fixture()
            if sid != "PTEST":
                new_hash = runs.digest_bytes(sid.encode())
                original = json.loads(json.dumps(original).replace("PTEST", sid).replace(source["sha256"], new_hash))
                source = {**source, "source_id": sid, "sha256": new_hash}
                original["run_id"] = "fixture-discovery-" + sid
                original["fingerprint"] = runs.digest_bytes(sid.encode())
                for i, stat in enumerate(original["papers"][0]["findings"][0]["statistics"]):
                    stat["value"] += 3
            fields = original["mappings"]["fields"]
            for p in fields:
                p["id"] = stable_id("paper_field_", [p["source_sha256"], p["paper_variable_id"]])
                p["measurement_context"] = {**CONTEXT, "source_scope": sid,
                    "construct": "assigned course" if p["data_type"] == "categorical" else "algebra posttest score"}
            base = runs.read_json(runs.ROOT / "taxonomies/empty.json")
            tax, maps, _, _ = reconcile(base, fields, "fixture-" + sid)
            original["mappings"]["mappings"] = maps
            merge_inputs.append(({"run_id": original["run_id"], "fingerprint": original["fingerprint"], "source_ids": [sid],
                                  "taxonomy": tax, "fields": fields, "mappings": original["mappings"]}, source))
            originals.append(original)
        merged = combine(merge_inputs)["taxonomy_candidate"]
        self.assertEqual(len(merged["variables"]), 2)
        data, report = build_dataset("application-merged", merged, "c" * 64, originals, [s for _, s in merge_inputs], [])
        self.assertEqual(data["record_counts"]["source"], 2)
        self.assertEqual(sorted(r["payload"]["value"] for r in data["records"] if r["kind"] == "statistic"), [58, 61, 63, 66])
        self.assertTrue(all(r["variable_id"] for r in data["records"] if r["kind"] == "variable_role"))
        self.assertNotIn("variable_mappings_require_review", report["flag_counts"])
        xs = [r for r in data["records"] if r["kind"] == "variable_role" and r["payload"]["role"] == "assigned_intervention"]
        self.assertEqual(len({r["variable_id"] for r in xs}), 1)
        self.assertEqual(xs[0]["payload"]["comparator"]["category_ids"], xs[1]["payload"]["comparator"]["category_ids"])


class MergeRunTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        seed = runs.ROOT / "taxonomies/empty.json"
        manifest = {"schema_version": 1, "sources": []}
        for sid in ("A", "B"):
            path = self.root / (sid + ".csv")
            path.write_text("Score\n42\n21\n" if sid == "A" else "Score\n43\n22\n", encoding="utf-8")
            manifest["sources"].append({"id": sid, "title": "Synthetic test " + sid, "acquisition": {
                "origin": "local", "sha256": runs.file_hash(path)[0], "bytes": path.stat().st_size,
                "local_path_relative_to_math_evidence": path.name}})
        runs.atomic_json(self.root / "manifest.json", manifest)
        original = runs.read_json(runs.ROOT / "run_specs/dataset_discovery.json")
        refs = []
        for sid in ("A", "B"):
            spec = {**copy.deepcopy(original), "name": "fixture-" + sid, "model": None, "prompts": [],
                    "inputs": {"manifest": "manifest.json", "data_root": ".", "source_ids": [sid]},
                    "sampling": {sid: {"method": "all", "partition": None}}, "code": {"version": "test", "files": []},
                    "discovery": {"base_taxonomy": {"path": str(seed), "version": "seed-v1", "sha256": runs.file_hash(seed)[0]},
                        "readers": {sid: {"format": "csv", "observation_level": "student", "fields": {"Score": {
                            "role": "measure", "data_type": "integer", "unit": "points", "outcome_family": "performance",
                            "definition": "Score on the synthetic exam.", "measurement_context": {**CONTEXT, "source_scope": sid}}}}}, "category_limit": 16}}
            path = self.root / ("discover-" + sid + ".json")
            runs.atomic_json(path, spec)
            result = discover.execute(path, self.root / "runs")
            refs.append({"path": result["run_dir"], "fingerprint": result["fingerprint"]})
        self.spec = {k: v for k, v in spec.items() if k != "discovery"}
        self.spec.update(schema_version=5, name="fixture-merge", mode="reconciliation",
            inputs={"manifest": "manifest.json", "data_root": ".", "source_ids": ["A", "B"]},
            sampling={sid: {"method": "all", "partition": None} for sid in ("A", "B")},
            outputs=[{"name": name, "description": name, "required": True} for name in sorted(merge_taxonomies.OUTPUTS)],
            reconciliation={"discovery_runs": refs, "review": None})
        self.path = self.root / "merge.json"
        runs.atomic_json(self.path, self.spec)

    def test_real_discovery_snapshots_replay_and_cli_from_another_directory(self):
        with patch("paper_api.request_json", side_effect=AssertionError("No model calls")):
            result = merge_taxonomies.execute(self.path, self.root / "runs")
            repeated = merge_taxonomies.execute(self.path, self.root / "runs")
        self.assertEqual(result["report"]["merged_definition_count"], 1)
        self.assertEqual(result["status"], "completed")
        self.assertTrue(repeated["reused"])
        self.assertEqual(repeated["outputs"], result["outputs"])
        self.assertTrue(runs.inspect_run(result["run_dir"], verify=True))
        lock = runs.read_json(Path(result["run_dir"]) / "run.lock.json")
        self.assertEqual(len(lock["definition"]["reconciliation_inputs"]), 2)
        command = [sys.executable, str(runs.ROOT / "merge_taxonomies.py"), str(self.path), "--runs-dir", str(self.root / "runs")]
        child = subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=True)
        self.assertTrue(json.loads(child.stdout)["reused"])
        target = self.root / "editable-review.json"
        child = subprocess.run(command + ["--write-review-template", str(target)], cwd=self.root, capture_output=True, text=True, check=True)
        validate_review(runs.read_json(target))
        before = target.read_bytes()
        rejected = subprocess.run(command + ["--write-review-template", str(target)], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(rejected.returncode, 1)
        self.assertEqual(target.read_bytes(), before)

    def test_stale_run_fingerprint_and_duplicate_sources_fail(self):
        self.spec["reconciliation"]["discovery_runs"][0]["fingerprint"] = "0" * 64
        runs.atomic_json(self.path, self.spec)
        with self.assertRaises(EvidenceError):
            merge_taxonomies.execute(self.path, self.root / "runs")
        self.spec["reconciliation"]["discovery_runs"][0] = copy.deepcopy(self.spec["reconciliation"]["discovery_runs"][1])
        runs.atomic_json(self.path, self.spec)
        with self.assertRaises(EvidenceError):
            merge_taxonomies.execute(self.path, self.root / "runs")

    def test_review_is_hash_pinned_and_changes_run_identity(self):
        initial = merge_taxonomies.execute(self.path, self.root / "runs")
        review_path = self.root / "review.json"
        runs.atomic_json(review_path, review())
        self.spec["reconciliation"]["review"] = {"path": str(review_path), "sha256": runs.file_hash(review_path)[0]}
        runs.atomic_json(self.path, self.spec)
        updated = merge_taxonomies.execute(self.path, self.root / "runs")
        self.assertNotEqual(initial["run_id"], updated["run_id"])
        review_path.write_text(review_path.read_text() + "\n", encoding="utf-8")
        with self.assertRaises(EvidenceError):
            merge_taxonomies.execute(self.path, self.root / "runs")

    def test_corrupt_upstream_artifact_fails_before_merge_execution(self):
        ref = self.spec["reconciliation"]["discovery_runs"][0]
        directory = Path(ref["path"])
        state = runs.read_json(directory / "state.json")
        artifact = next(o for o in state["outputs"] if o["name"] == "taxonomy_candidate")
        path = directory / artifact["path"]
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaises(EvidenceError):
            merge_taxonomies.execute(self.path, self.root / "runs")


if __name__ == "__main__":
    unittest.main()
