"""Raw-file to taxonomy tests, including aliases, context, sampling, and replay."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import discover
import runs
from dataset_readers import FieldProfile, florida_rows, profile_source
from taxonomy import TaxonomyError, reconcile, validate_taxonomy


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = self.root / "data.csv"
        self.raw.write_text("student_id,Delivery Mode,Score\n001,Online,42\n002,online,43\n003,Face-to-face,*\n004,Remote,0\n", encoding="utf-8")
        self.base = runs.read_json(Path(runs.__file__).parent / "taxonomies/empty.json")
        self.base_path = self.root / "base.json"
        self.source = {"source_id": "D1", "sha256": runs.file_hash(self.raw)[0]}
        self.config = {"format": "csv", "observation_level": "student", "fields": {
            "student_id": {"role": "identifier", "data_type": "text"},
            "Delivery Mode": {"role": "context", "data_type": "categorical", "definition": "Where instruction is delivered.",
                              "measurement_context": {"concept": "instructional format"}},
            "Score": {"role": "measure", "data_type": "integer", "unit": "points", "missing_values": {"*": "suppressed"},
                      "measurement_context": {"instrument": "fixture exam"}}}}
        self.sampling = {"method": "all", "partition": None}
        self.spec = copy.deepcopy(runs.read_json(Path(runs.__file__).parent / "run_specs/pilot_discovery.json"))
        self.spec.update(schema_version=2, name="fixture-discovery")
        self.spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["D1"]}
        self.spec["sampling"] = {"D1": self.sampling}
        self.spec["outputs"] = [{"name": name, "description": name, "required": True} for name in sorted(discover.OUTPUTS)]
        self.spec["discovery"] = {"base_taxonomy": {"path": "base.json", "version": self.base["version"], "sha256": ""},
                                  "readers": {"D1": self.config}, "category_limit": 16}
        self.spec_path = self.root / "spec.json"
        self.runs_dir = self.root / "runs"
        self.write_inputs()

    def write_inputs(self):
        runs.atomic_json(self.base_path, self.base)
        self.spec["discovery"]["base_taxonomy"].update(version=self.base["version"], sha256=runs.file_hash(self.base_path)[0])
        self.source["sha256"] = runs.file_hash(self.raw)[0]
        manifest = {"schema_version": 1, "sources": [{"id": "D1", "title": "Fixture raw dataset", "acquisition": {
            "origin": "local", "sha256": self.source["sha256"], "bytes": self.raw.stat().st_size,
            "local_path_relative_to_math_evidence": self.raw.name}}]}
        runs.atomic_json(self.root / "manifest.json", manifest)
        runs.atomic_json(self.spec_path, self.spec)

    def profiles(self, limit=16):
        return profile_source(self.raw, self.source, self.config, self.sampling, limit)

    def result(self, output):
        record = next(item for item in output["outputs"] if item["name"] == "taxonomy_candidate")
        return runs.read_json(Path(output["run_dir"]) / record["path"])

    def alias_base(self):
        profiles, _ = self.profiles()
        candidate, _, _, _ = reconcile(self.base, profiles, "reviewed-v1")
        variable = next(v for v in candidate["variables"] if v["name"] == "delivery_mode")
        variable["name"] = "instructional_format"
        variable["aliases"] = [{"label": "Delivery mode", "source_id": None, "evidence_refs": [], "review_status": "reviewed"}]
        category = next(c for c in variable["categories"] if c["label"] == "Face-to-face")
        category["label"] = "in_person"
        category["aliases"] = [{"label": "Face-to-face", "source_id": None, "evidence_refs": [], "review_status": "reviewed"}]
        candidate["status"] = "finalized"
        for v in candidate["variables"]:
            v["review_status"] = "reviewed"
            for alias in v["aliases"]:
                alias["review_status"] = "reviewed"
            for c in v["categories"]:
                c["review_status"] = "reviewed"
                for alias in c["aliases"]:
                    alias["review_status"] = "reviewed"
        return candidate

    def test_profiles_preserve_missing_zero_codes_and_source_locations(self):
        fields, coverage = self.profiles()
        self.assertEqual(coverage["rows_profiled"], 4)
        identifier, mode, score = fields
        self.assertEqual(identifier["data_type"], "text")
        self.assertEqual(identifier["examples"][0]["raw_value"], "001")
        self.assertEqual(identifier["examples"][0]["locator"]["row"], 2)
        self.assertEqual(mode["data_type"], "categorical")
        self.assertEqual(score["nonmissing_count"], 3)
        self.assertEqual(score["numeric_range"], {"min": 0.0, "max": 43.0})
        self.assertEqual(score["missing_values"][0]["status"], "suppressed")
        self.assertEqual(score["missing_values"][0]["raw_value"], "*")

    def test_empty_seed_produces_variables_not_header_categories(self):
        fields, _ = self.profiles()
        candidate, mappings, proposals, _ = reconcile(self.base, fields, "candidate-v1")
        self.assertEqual(candidate["status"], "candidate")
        self.assertEqual(len(candidate["variables"]), 3)
        self.assertEqual(self.base["variables"], [])
        variable = next(v for v in candidate["variables"] if v["name"] == "delivery_mode")
        self.assertEqual(len(variable["categories"]), 3)
        self.assertEqual({c["label"].lower() for c in variable["categories"]}, {"online", "face-to-face", "remote"})
        for v in candidate["variables"]:
            if v["name"] != "delivery_mode":
                self.assertEqual(v["categories"], [])
        self.assertTrue(all(m["variable_id"] for m in mappings))
        self.assertTrue(any(p["action"] == "add_category_alias" for p in proposals))

    def test_known_variable_and_value_aliases_are_reused(self):
        base = self.alias_base()
        original = copy.deepcopy(base)
        fields, _ = self.profiles()
        candidate, mappings, _, _ = reconcile(base, fields, "candidate-v2")
        self.assertEqual(base, original)
        self.assertEqual(len(candidate["variables"]), 3)
        mode = next(m for m in mappings if m["source_label"] == "Delivery Mode")
        self.assertEqual(mode["basis"], "existing_alias")
        variable = next(v for v in candidate["variables"] if v["id"] == mode["variable_id"])
        face = next(m for m in mode["values"] if m["raw_value"] == "Face-to-face")
        self.assertEqual(face["category_id"], next(c["id"] for c in variable["categories"] if c["label"] == "in_person"))

    def test_alias_scope_and_measurement_units_prevent_false_merges(self):
        base = self.alias_base()
        variable = next(v for v in base["variables"] if v["name"] == "instructional_format")
        variable["aliases"][0]["source_id"] = "OTHER"
        score = next(v for v in base["variables"] if v["name"] == "score")
        score["unit"] = "percent"
        candidate, mappings, _, issues = reconcile(base, self.profiles()[0], "candidate-v2")
        self.assertEqual(len(candidate["variables"]), 5)
        self.assertEqual(next(m for m in mappings if m["source_label"] == "Delivery Mode")["basis"], "new_variable")
        self.assertTrue(any(i["kind"] == "possible_alias_or_context_conflict" for i in issues))

    def test_ambiguous_variable_match_remains_unresolved(self):
        base = self.alias_base()
        variable = copy.deepcopy(next(v for v in base["variables"] if v["name"] == "instructional_format"))
        variable.update(id="another_variable", name="another_format", categories=[])
        base["variables"].append(variable)
        _, mappings, _, issues = reconcile(base, self.profiles()[0], "candidate-v2")
        mapping = next(m for m in mappings if m["source_label"] == "Delivery Mode")
        self.assertIsNone(mapping["variable_id"])
        self.assertTrue(any(i["kind"] == "ambiguous_variable" for i in issues))

    def test_high_cardinality_does_not_enumerate_identifier_or_partial_categories(self):
        fields, _ = self.profiles(limit=2)
        mode = next(f for f in fields if f["label"] == "Delivery Mode")
        self.assertFalse(mode["observed_values_complete"])
        self.assertIsNone(mode["distinct_count"])
        self.assertEqual(mode["observed_values"], [])
        candidate, _, _, issues = reconcile(self.base, fields, "v1")
        self.assertTrue(all(not v["categories"] for v in candidate["variables"]))
        self.assertTrue(any(i["kind"] == "category_limit_exceeded" for i in issues))

    def test_missing_asterisk_is_only_suppression_when_declared(self):
        self.config["fields"]["Score"].pop("missing_values")
        score = self.profiles()[0][2]
        self.assertEqual(score["nonmissing_count"], 4)
        self.assertIn("values_conflict_with_declared_type", score["warnings"])

    def test_event_and_aggregate_statistics_do_not_silently_merge(self):
        fields, _ = self.profiles()
        base = reconcile(self.base, fields, "candidate-v1")[0]
        changed = copy.deepcopy(fields)
        for field in changed:
            field["record_kind"] = "aggregate_statistic"
        candidate = reconcile(base, changed, "candidate-v2")[0]
        self.assertEqual(len(candidate["variables"]), 6)

    def test_invalid_dates_ranges_and_identifier_hints_are_exposed(self):
        profile = FieldProfile(self.source, "table", 1, 1, "When", "When", {"role": "context", "data_type": "datetime"}, "student", 16)
        profile.add("2026-99-99", 2)
        self.assertIn("values_conflict_with_declared_type", profile.finish()["warnings"])
        profile = FieldProfile(self.source, "table", 1, 1, "Percent", "Percent", {"role": "measure", "data_type": "continuous", "unit": "percent"}, "school", 16)
        profile.add("101", 2)
        self.assertIn("percentage_outside_0_100", profile.finish()["warnings"])
        self.spec["discovery"]["readers"]["D1"]["fields"]["student_id"]["data_type"] = "categorical"
        with self.assertRaisesRegex(TaxonomyError, "Identifier fields"):
            runs.validate_spec(self.spec)

    def test_hash_sample_selects_distinct_students_and_all_their_rows(self):
        path = self.root / "steps.zip"
        content = "student_id\tscore\n" + "".join("{}\t{}\n".format(unit, n) for unit in ["01", "02", "03", "04"] for n in [0, 1, 2])
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("train.tsv", content)
            z.writestr("test.tsv", "ignored")
        config = {"format": "zip_tsv", "observation_level": "student", "fields": {}}
        sampling = {"method": "hash_sample", "partition": "train.tsv", "unit": "student", "id_field": "student_id", "max_units": 2, "seed": 42}
        profiles, summary = profile_source(path, self.source, config, sampling, 16)
        expected = sorted(["01", "02", "03", "04"], key=lambda unit: hashlib.sha256(json.dumps([42, unit], separators=(",", ":")).encode()).hexdigest())[:2]
        self.assertEqual(summary["selected_unit_ids"], sorted(expected))
        self.assertEqual(summary["available_units"], 4)
        self.assertEqual(summary["rows_seen"], 12)
        self.assertEqual(summary["rows_profiled"], 6)
        self.assertEqual(profiles[0]["row_count"], 6)
        self.assertEqual(profile_source(path, self.source, config, sampling, 16)[1], summary)

    def test_sampling_missing_id_and_partition_are_errors(self):
        self.sampling = {"method": "hash_sample", "partition": None, "unit": "student", "id_field": "absent", "max_units": 2, "seed": 1}
        with self.assertRaises(TaxonomyError):
            self.profiles()
        self.raw.write_text("student_id,Delivery Mode,Score\n,Online,1\n", encoding="utf-8")
        self.sampling["id_field"] = "student_id"
        with self.assertRaises(TaxonomyError):
            self.profiles()

    def test_raw_table_integrity_rejects_duplicate_headers_and_ragged_rows(self):
        for content in ("a,a\n1,2\n", "a,b\n1\n", "a,\n1,2\n", ""):
            with self.subTest(content=content):
                self.raw.write_text(content, encoding="utf-8")
                with self.assertRaises(TaxonomyError):
                    self.profiles()

    def test_florida_profiles_preserve_group_headers_and_exclude_state_total(self):
        header = ["District Number", "District Name", "School Number", "School Name", "Number of Students", "Mean Scale Score", "Percentage in Level 3 or Above", 1, 2, 3, 4, 5]
        labels = header[:7] + ["Percentage in Each Achievement Level / " + str(i) for i in range(1, 6)]
        records = [(header, labels, "Alg1 Sch"), (6, ["00", "STATE", "0000", "TOTAL", 10, 400, 50, 10, 20, 20, 30, 20]),
                   (7, ["01", "DISTRICT", "0052", "SCHOOL", 10, "*", 0, 100, 0, 0, 0, 0])]
        with patch("dataset_readers.florida_rows", return_value=iter(records)):
            profiles, summary = profile_source(self.raw, self.source, {"format": "florida_xls", "observation_level": "school", "fields": {}}, self.sampling, 16)
        self.assertEqual(summary["rows_profiled"], 1)
        self.assertEqual(summary["excluded_rows"][0]["observation_level"], "state")
        self.assertEqual(profiles[2]["examples"][0]["raw_value"], "0052")
        self.assertEqual(profiles[5]["missing_values"][0]["status"], "suppressed")
        self.assertEqual(profiles[7]["label"], "Percentage in Each Achievement Level / 1")
        self.assertEqual(profiles[7]["numeric_range"]["min"], 100)

    def test_florida_reader_requires_population_qualifiers_before_assigning_them(self):
        sheet = MagicMock()
        sheet.row_values.return_value = ["District Number", "District Name", "School Number", "School Name", "Number of Students", "Mean Scale Score", "Percentage in Level 3 or Above", 1.0, 2.0, 3.0, 4.0, 5.0]
        values = {(0, 0): "B.E.S.T. Algebra 1 School Results", (1, 1): "Different or unspecified population", (3, 7): "Percentage in Each Achievement Level"}
        sheet.cell_value.side_effect = lambda row, col: values[(row, col)]
        library = MagicMock()
        library.open_workbook.return_value.__enter__.return_value.sheet_by_name.return_value = sheet
        with patch.dict(sys.modules, {"xlrd": library}), self.assertRaisesRegex(TaxonomyError, "population"):
            list(florida_rows(self.raw))

    def test_taxonomy_contract_rejects_invalid_types_ids_and_unreviewed_finalization(self):
        candidate = reconcile(self.base, self.profiles()[0], "v1")[0]
        validate_taxonomy(candidate)
        for kind in ("duplicate", "type", "finalized", "numeric_categories"):
            changed = copy.deepcopy(candidate)
            if kind == "duplicate":
                changed["variables"].append(copy.deepcopy(changed["variables"][0]))
            elif kind == "type":
                changed["variables"][0]["data_type"] = "regression"
            elif kind == "finalized":
                changed["status"] = "finalized"
            else:
                score = next(v for v in changed["variables"] if v["name"] == "score")
                score["categories"] = [{"bad": "category"}]
            with self.subTest(kind=kind), self.assertRaises(TaxonomyError):
                validate_taxonomy(changed)

    def test_full_pipeline_creates_candidate_profiles_and_review_and_reuses_completed_run(self):
        original = self.base_path.read_bytes()
        result = discover.execute(self.spec_path, self.runs_dir)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(self.result(result)["status"], "candidate")
        self.assertEqual(self.base_path.read_bytes(), original)
        self.assertEqual({o["name"] for o in result["outputs"]}, discover.OUTPUTS)
        self.assertEqual(len(result["outputs"]), 6)
        self.assertTrue(runs.inspect_run(result["run_dir"], verify=True))
        repeated = discover.execute(self.spec_path, self.runs_dir)
        self.assertTrue(repeated["reused"])
        self.assertEqual(repeated["outputs"], result["outputs"])
        self.assertEqual(repeated["attempts"], 1)
        self.assertTrue((Path(result["run_dir"]) / "work/checkpoint.json").exists())

    def test_base_taxonomy_and_raw_file_hashes_are_checked_before_execution(self):
        for target in (self.raw, self.base_path):
            original = target.read_bytes()
            target.write_bytes(original + b"\n")
            with self.subTest(target=target.name), self.assertRaises(runs.RunError):
                discover.execute(self.spec_path, self.runs_dir)
            target.write_bytes(original)
        self.assertFalse(self.runs_dir.exists())

    def test_reader_failure_is_recorded_on_the_run(self):
        self.spec["discovery"]["readers"]["D1"]["format"] = "tsv"
        self.write_inputs()
        with self.assertRaises(TaxonomyError):
            discover.execute(self.spec_path, self.runs_dir)
        state = runs.read_json(next(self.runs_dir.glob("*/state.json")))
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["attempts"], 1)

    def test_v2_execution_does_not_require_a_model_and_rejects_unsupported_readers(self):
        runs.validate_spec(self.spec)
        self.assertEqual(runs.readiness(self.spec), [])
        self.spec["discovery"]["readers"]["D1"]["format"] = "pdf"
        with self.assertRaisesRegex(TaxonomyError, "PDF extraction is not implemented"):
            runs.validate_spec(self.spec)

    def test_cli_executes_a_real_local_csv_from_another_working_directory(self):
        process = subprocess.run([sys.executable, str(Path(discover.__file__).resolve()), str(self.spec_path), "--runs-dir", str(self.runs_dir)],
                                 cwd=self.root, capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["variable_count"], 3)


if __name__ == "__main__":
    unittest.main()
