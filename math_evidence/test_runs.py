"""Run-contract integration tests; temporary evidence only, no network calls."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import runs


class RunTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.raw = self.root / "downloads" / "evidence.csv"
        self.raw.parent.mkdir()
        content = b"school,score\n001,42\n"
        self.raw.write_bytes(content)
        self.manifest = {
            "schema_version": 1,
            "sources": [{"id": "D1", "title": "Fixture evidence", "acquisition": {
                "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content),
                "bucket": "alg_datasets", "object_path": "raw/fixture",
                "local_path_relative_to_math_evidence": "downloads/evidence.csv"}}]
        }
        self.spec = copy.deepcopy(runs.read_json(Path(runs.__file__).parent / "run_specs/pilot_discovery.json"))
        self.spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["D1"]}
        self.spec["sampling"] = {"D1": {"method": "all", "partition": None}}
        self.spec_path = self.root / "spec.json"
        self.runs_dir = self.root / "runs"
        self.write_inputs()

    def write_inputs(self):
        runs.atomic_json(self.root / "manifest.json", self.manifest)
        runs.atomic_json(self.spec_path, self.spec)

    def configured(self):
        self.spec["model"] = {"provider": "fixture", "model_id": "fixture-2026-01-01", "parameters": {"temperature": 0}}
        (self.root / "prompt.txt").write_text("Extract explicit values with source locations.\n", encoding="utf-8")
        self.spec["prompts"] = [{"name": "extract", "version": "v1", "path": "prompt.txt"}]
        self.write_inputs()

    def create(self):
        result = runs.create_run(self.spec_path, self.runs_dir)
        return Path(result["run_dir"]), result

    def application(self):
        taxonomy = {"schema_version": 1, "version": "v1", "status": "finalized", "variables": []}
        runs.atomic_json(self.root / "taxonomy.json", taxonomy)
        self.spec["mode"] = "application"
        self.spec["taxonomy"] = {"path": "taxonomy.json", "version": "v1",
                                 "sha256": runs.file_hash(self.root / "taxonomy.json")[0]}
        self.spec["outputs"] = [{"name": "dataset", "description": "Normalized measurements", "required": True}]
        self.write_inputs()
        return taxonomy

    def test_create_freezes_inputs_and_reuses_same_run_without_resetting_state(self):
        self.configured()
        directory, first = self.create()
        self.assertTrue(first["created"])
        self.assertEqual(first["source_ids"], ["D1"])
        runs.transition(directory, "running")
        second = runs.create_run(self.spec_path, self.runs_dir)
        self.assertFalse(second["created"])
        self.assertEqual(second["run_id"], first["run_id"])
        self.assertEqual(second["status"], "running")
        self.assertEqual(second["attempts"], 1)
        self.assertEqual((directory / "snapshots/manifest.json").read_bytes(), (self.root / "manifest.json").read_bytes())
        self.assertEqual(runs.inspect_run(directory, verify=True)["integrity"], "snapshots_sources_and_outputs_verified")

    def test_input_drift_is_rejected_before_creating_a_run(self):
        self.raw.write_bytes(self.raw.read_bytes().replace(b"42", b"43"))
        with self.assertRaisesRegex(runs.RunError, "manifest hash"):
            self.create()
        self.assertFalse(self.runs_dir.exists())

    def test_missing_source_and_duplicate_selection_are_rejected(self):
        for ids in (["missing"], ["D1", "D1"]):
            with self.subTest(ids=ids):
                self.spec["inputs"]["source_ids"] = ids
                self.spec["sampling"] = {source_id: {"method": "all", "partition": None} for source_id in ids}
                self.write_inputs()
                with self.assertRaises(runs.RunError):
                    self.create()

    def test_data_cache_traversal_and_symlink_escape_are_rejected(self):
        self.manifest["sources"][0]["acquisition"]["local_path_relative_to_math_evidence"] = "../outside.csv"
        self.write_inputs()
        with self.assertRaisesRegex(runs.RunError, "relative"):
            self.create()
        with tempfile.TemporaryDirectory() as outside:
            target = Path(outside) / "raw.csv"
            target.write_bytes(self.raw.read_bytes())
            (self.root / "downloads/escape.csv").symlink_to(target)
            self.manifest["sources"][0]["acquisition"]["local_path_relative_to_math_evidence"] = "downloads/escape.csv"
            self.write_inputs()
            with self.assertRaisesRegex(runs.RunError, "escapes"):
                self.create()

    def test_unconfigured_model_and_prompts_allow_planning_but_block_start(self):
        directory, result = self.create()
        self.assertEqual(result["status"], "prepared")
        self.assertFalse(result["execution_configured"])
        self.assertEqual(len(result["configuration_needed"]), 2)
        with self.assertRaisesRegex(runs.RunError, "Cannot start"):
            runs.transition(directory, "running")
        self.assertEqual(runs.inspect_run(directory)["attempts"], 0)

    def test_prompt_and_code_bytes_change_run_identity_and_old_snapshots_survive(self):
        self.configured()
        extra_code = self.root / "extract.py"
        extra_code.write_text("VERSION = 1\n", encoding="utf-8")
        self.spec["code"]["files"] = ["extract.py"]
        self.write_inputs()
        first_dir, first = self.create()
        (self.root / "prompt.txt").write_text("Revised prompt.\n", encoding="utf-8")
        _, second = self.create()
        extra_code.write_text("VERSION = 2\n", encoding="utf-8")
        _, third = self.create()
        self.assertEqual(len({first["run_id"], second["run_id"], third["run_id"]}), 3)
        self.assertTrue(runs.inspect_run(first_dir, verify=True))
        assets = runs.read_json(first_dir / "run.lock.json")["definition"]["assets"]
        original_prompt = next(asset for asset in assets if asset["kind"] == "prompts")
        self.assertIn("explicit values", (first_dir / original_prompt["path"]).read_text())

    def test_frozen_spec_manifest_code_and_lock_tampering_are_detected(self):
        directory, _ = self.create()
        lock = runs.read_json(directory / "run.lock.json")
        for asset in lock["definition"]["assets"]:
            with self.subTest(kind=asset["kind"]):
                path = directory / asset["path"]
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.assertRaisesRegex(runs.RunError, "SHA-256"):
                    runs.inspect_run(directory, verify=True)
                path.write_bytes(original)
        lock["definition"]["spec"]["name"] = "altered"
        runs.atomic_json(directory / "run.lock.json", lock)
        with self.assertRaisesRegex(runs.RunError, "lock has changed"):
            runs.inspect_run(directory)

    def test_application_requires_finalized_taxonomy_and_exact_version_and_hash(self):
        self.spec["mode"] = "application"
        self.write_inputs()
        with self.assertRaises(runs.RunError):
            self.create()
        taxonomy = self.application()
        for change in ({"status": "candidate"}, {"version": "v2"}):
            with self.subTest(change=change):
                runs.atomic_json(self.root / "taxonomy.json", dict(taxonomy, **change))
                self.spec["taxonomy"]["sha256"] = runs.file_hash(self.root / "taxonomy.json")[0]
                self.write_inputs()
                with self.assertRaisesRegex(runs.RunError, "finalized"):
                    self.create()
        self.application()
        self.spec["taxonomy"]["sha256"] = "0" * 64
        self.write_inputs()
        with self.assertRaisesRegex(runs.RunError, "pinned SHA-256"):
            self.create()

    def test_application_freezes_taxonomy_instead_of_referencing_live_file(self):
        self.configured()
        self.application()
        directory, result = self.create()
        self.assertEqual(result["mode"], "application")
        (self.root / "taxonomy.json").write_text("changed", encoding="utf-8")
        self.assertTrue(runs.inspect_run(directory, verify=True))
        lock = runs.read_json(directory / "run.lock.json")
        taxonomy = next(asset for asset in lock["definition"]["assets"] if asset["kind"] == "taxonomy")
        self.assertEqual(runs.read_json(directory / taxonomy["path"])["status"], "finalized")

    def test_lifecycle_required_outputs_copying_deduplication_and_terminal_status(self):
        self.configured()
        directory, _ = self.create()
        artifact = self.root / "artifact.json"
        artifact.write_text('{"fixture": true}\n', encoding="utf-8")
        with self.assertRaises(runs.RunError):
            runs.record_output(directory, "taxonomy_candidate", artifact)
        with self.assertRaises(runs.RunError):
            runs.transition(directory, "completed")
        runs.transition(directory, "running")
        with self.assertRaisesRegex(runs.RunError, "missing required outputs"):
            runs.transition(directory, "completed")
        with self.assertRaisesRegex(runs.RunError, "not declared"):
            runs.record_output(directory, "surprise", artifact)
        first = runs.record_output(directory, "taxonomy_candidate", artifact)
        duplicate = runs.record_output(directory, "taxonomy_candidate", artifact)
        self.assertEqual(first["outputs"], duplicate["outputs"])
        self.assertEqual(len(duplicate["outputs"]), 1)
        runs.record_output(directory, "review_report", artifact)
        artifact.unlink()
        completed = runs.transition(directory, "completed")
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(len(completed["outputs"]), 2)
        with self.assertRaises(runs.RunError):
            runs.transition(directory, "running")
        self.assertEqual(runs.inspect_run(directory, verify=True)["status"], "completed")

    def test_missing_or_changed_output_blocks_completion(self):
        self.configured()
        directory, _ = self.create()
        runs.transition(directory, "running")
        artifact = self.root / "artifact.json"
        artifact.write_text("{}", encoding="utf-8")
        runs.record_output(directory, "taxonomy_candidate", artifact)
        result = runs.record_output(directory, "review_report", artifact)
        recorded = directory / result["outputs"][0]["path"]
        recorded.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(runs.RunError, "SHA-256"):
            runs.transition(directory, "completed")
        recorded.unlink()
        with self.assertRaises(runs.RunError):
            runs.transition(directory, "completed")

    def test_failure_can_be_recorded_despite_input_drift_and_retry_counts_attempts(self):
        self.configured()
        directory, _ = self.create()
        runs.transition(directory, "running")
        original = self.raw.read_bytes()
        self.raw.write_bytes(b"changed")
        with self.assertRaises(runs.RunError):
            runs.transition(directory, "failed")
        failed = runs.transition(directory, "failed", "Input integrity check failed.")
        self.assertEqual(failed["status"], "failed")
        with self.assertRaises(runs.RunError):
            runs.transition(directory, "running")
        self.raw.write_bytes(original)
        resumed = runs.transition(directory, "running", "Input cache restored.")
        self.assertEqual(resumed["attempts"], 2)
        self.assertEqual([event["to"] for event in resumed["events"]], ["prepared", "running", "failed", "running"])
        self.assertEqual(runs.transition(directory, "running")["attempts"], 2)

    def test_relocated_cache_is_verified_and_does_not_change_run_identity(self):
        directory, first = self.create()
        relocated = self.root / "relocated"
        (relocated / "downloads").mkdir(parents=True)
        (relocated / "downloads/evidence.csv").write_bytes(self.raw.read_bytes())
        self.raw.unlink()
        self.assertEqual(runs.inspect_run(directory, verify=True, data_root=relocated)["run_id"], first["run_id"])
        with self.assertRaises(runs.RunError):
            runs.inspect_run(directory, verify=True)

    def test_invalid_sampling_unknown_fields_and_credentials_are_rejected(self):
        baseline = copy.deepcopy(self.spec)
        variants = []
        unknown = copy.deepcopy(baseline)
        unknown["modle"] = None
        variants.append(unknown)
        sampling = copy.deepcopy(baseline)
        sampling["sampling"]["D1"] = {"method": "hash_sample", "partition": None, "unit": "student",
                                      "id_field": "student_id", "max_units": 10, "seed": True}
        variants.append(sampling)
        credentials = copy.deepcopy(baseline)
        credentials["extraction"]["settings"]["api_key"] = "do-not-store-this"
        variants.append(credentials)
        for spec in variants:
            with self.subTest(spec=spec):
                with self.assertRaises(runs.RunError):
                    runs.validate_spec(spec)
        for content in ('{"name": 1, "name": 2}', '{"number": NaN}', '{"number": Infinity}'):
            with self.assertRaises(runs.RunError):
                runs.parse_json(content)

    def test_cli_runs_from_another_directory_and_reports_validation_errors(self):
        script = str(Path(runs.__file__).resolve())
        valid = subprocess.run([sys.executable, script, "validate", str(self.spec_path)],
                               cwd=self.root / "downloads", capture_output=True, text=True)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertTrue(json.loads(valid.stdout)["valid"])
        self.raw.write_bytes(b"changed")
        invalid = subprocess.run([sys.executable, script, "create", str(self.spec_path), "--runs-dir", str(self.runs_dir)],
                                 cwd=self.root, capture_output=True, text=True)
        self.assertEqual(invalid.returncode, 1)
        self.assertIn("manifest hash", json.loads(invalid.stderr)["error"])
        self.assertFalse(self.runs_dir.exists())

    def test_concurrent_cli_creates_produce_one_run(self):
        command = [sys.executable, str(Path(runs.__file__).resolve()), "create", str(self.spec_path),
                   "--runs-dir", str(self.runs_dir)]
        processes = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        results = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=15)
            self.assertEqual(process.returncode, 0, stderr)
            results.append(json.loads(stdout))
        self.assertEqual(results[0]["run_id"], results[1]["run_id"])
        self.assertEqual(sorted(result["created"] for result in results), [False, True])
        self.assertEqual(len(list(self.runs_dir.glob("discovery-*"))), 1)


if __name__ == "__main__":
    unittest.main()
