"""Paper-contract, attribution, API replay and failure tests; no live API calls."""

import copy
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch

import paper_api
import runs
from evidence_confidence import score_finding, variable_support
from paper_reader import check_citation, check_number, number_tokens
from paper_records import evidence_profiles, validate_evidence
from papers import apply_citation_patches, citation_targets, execute, grounding_issues, preflight
from storage import EvidenceError
from taxonomy import reconcile


QUOTE = "We randomized 100 students. Scores were 63 and 58; p < .05. Engagement showed no difference. The study assessed Algebra I learning."
CITE = {"page": 1, "quote": QUOTE}
PACKET = {"source_id": "PTEST", "source_sha256": "a" * 64, "page_count": 1,
          "pages": [{"page": 1, "text": QUOTE, "layout_text": QUOTE}]}


def example():
    study = {"id": "s1", "name": "Experiment", "design": "randomized", "assignment_unit": "student", "population": "US Algebra I students", "sample_size": 100, "sample_size_kind": "randomized", "citations": [CITE]}
    def variable(identifier, role, status, family=None):
        return {"id": identifier, "study_ids": ["s1"], "name": identifier, "definition": "Source-defined " + identifier, "data_type": "continuous" if role == "outcome" else "categorical", "unit": "score" if role == "outcome" else None, "outcome_family": family, "role": role, "verified_as": status, "observation_level": "student", "measurement_context": "End-of-course assessment" if role == "outcome" else "Assigned course package", "categories": [], "aliases": [], "citations": [CITE]}
    quality = {"bias_controls": {"value": "some_concerns", "reason": "Completer analysis is not fully assessed.", "citations": [CITE]}, "measurement": {"value": "direct_assessment", "reason": "Assessment scores.", "citations": [CITE]}, "uncertainty": {"value": "significance_only", "reason": "Only means and a p threshold.", "citations": [CITE]}, "analysis_status": {"value": "not_reported", "reason": "No preregistration information.", "citations": []}}
    finding = {"id": "f1", "study_id": "s1", "summary": "Package comparison", "outcome_variable_id": "score", "outcome_family": "performance", "intervention": "Package A", "comparator": "Package B", "time_point": "posttest", "direction": "favors_intervention", "statistical_conclusion": "significant", "claim_basis": "randomized_package", "relations": [{"variable_id": "course", "role": "assigned_intervention", "rationale": "Randomly assigned package", "citations": [CITE]}], "statistics": [{"label": "A score", "statistic_type": "group_mean", "value": 63, "operator": "=", "unit": "score", "group": "A", "adjustment": "not_reported", "citations": [CITE]}], "quality": quality, "limitations": ["Illustrative fixture"], "citations": [CITE]}
    return {"studies": [study], "variables": [variable("course", "intervention", "randomized"), variable("score", "outcome", "measured", "performance")], "findings": [finding], "coverage_notes": []}


def pdf_fixture(path):
    stream = ("BT /F1 9 Tf 30 700 Td (" + QUOTE + ") Tj ET").encode("ascii")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1000 800] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    content = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, value in enumerate(objects, 1):
        offsets.append(len(content))
        content.extend(str(i).encode() + b" 0 obj\n" + value + b"\nendobj\n")
    xref = len(content)
    content.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        content.extend(("%010d 00000 n \n" % offset).encode())
    content.extend(("trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref).encode())
    path.write_bytes(content)


class PaperEvidenceTests(unittest.TestCase):
    def test_quotes_require_exact_page_and_text(self):
        check_citation(CITE, PACKET)
        for cite in [{"page": 2, "quote": QUOTE}, {"page": 1, "quote": "Students improved significantly"}]:
            with self.assertRaises(EvidenceError):
                check_citation(cite, PACKET)

    def test_numbers_must_be_reported_in_cited_quote(self):
        check_number(63, [CITE], PACKET)
        with self.assertRaises(EvidenceError):
            check_number(62.9, [CITE], PACKET)
        self.assertIn(64, number_tokens("Sixty-four students; 1,224 participants; p < .05"))
        self.assertIn(1224, number_tokens("1,224 participants"))

    def test_result_pages_exclude_background_evidence(self):
        with self.assertRaises(EvidenceError):
            validate_evidence(example(), PACKET, [2])

    def test_null_results_are_not_promoted_to_directional_effects(self):
        evidence = example()
        evidence["findings"][0]["statistical_conclusion"] = "not_significant"
        with self.assertRaises(EvidenceError):
            validate_evidence(evidence, PACKET, [1])
        evidence["findings"][0]["direction"] = "no_clear_difference"
        validate_evidence(evidence, PACKET, [1])
        _, findings = evidence_profiles(evidence, PACKET)
        support = variable_support("PTEST", evidence["studies"][0], evidence["findings"][0], "assigned_intervention", "randomized", findings[0]["confidence"])
        self.assertEqual(support["contribution"], "tested_no_clear_difference")
        self.assertIsNone(support["attribution_score"])

    def test_component_cannot_inherit_randomized_effect(self):
        evidence = example()
        component = copy.deepcopy(evidence["variables"][0])
        component.update(id="mentor", name="Mentor support", role="component", verified_as="described")
        evidence["variables"].append(component)
        relation = {"variable_id": "mentor", "role": "described_component", "rationale": "Bundled mentor", "citations": [CITE]}
        evidence["findings"][0]["relations"].append(relation)
        validate_evidence(evidence, PACKET, [1])
        profiles, _ = evidence_profiles(evidence, PACKET)
        support = next(p for p in profiles if p["paper_variable_id"] == "mentor")["evidence_support"][0]
        self.assertEqual(support["attribution_score"], 0)
        self.assertFalse(support["isolated_causal_effect"])
        relation["role"] = "tested_predictor"
        with self.assertRaises(EvidenceError):
            validate_evidence(evidence, PACKET, [1])

    def test_cross_experiment_references_rejected(self):
        evidence = example()
        evidence["variables"][1]["study_ids"] = ["other"]
        with self.assertRaises(EvidenceError):
            validate_evidence(evidence, PACKET, [1])

    def test_unmeasured_predictor_cannot_become_verified_evidence(self):
        evidence = example()
        relation = evidence["findings"][0]["relations"][0]
        evidence["findings"][0]["claim_basis"] = "tested_association"
        relation["role"] = "tested_predictor"
        with self.assertRaises(EvidenceError):
            validate_evidence(evidence, PACKET, [1])

    def test_unknown_quality_widens_index_without_imputation(self):
        evidence = example()
        score = score_finding(evidence["studies"][0], evidence["findings"][0], 1)
        self.assertEqual(score["evidence_index"], 67)
        self.assertEqual(score["evidence_index_upper_bound"], 77)
        self.assertEqual(score["assessed_weight"], 90)
        self.assertFalse(score["calibrated"])

    def test_schema_two_keeps_existing_taxonomy_and_adds_support(self):
        evidence = example()
        validate_evidence(evidence, PACKET, [1])
        base = runs.read_json(Path(__file__).parent / "taxonomies/empty.json")
        original = copy.deepcopy(base)
        profiles, _ = evidence_profiles(evidence, PACKET)
        profiles[0]["observed_values"] = [{"value": "Online", "order": None, "proposed_aliases": ["Internet course"]}]
        candidate, mappings, _, _ = reconcile(base, profiles, "test-v1")
        self.assertEqual(base, original)
        self.assertEqual(candidate["schema_version"], 2)
        self.assertEqual(len(candidate["variables"]), 2)
        self.assertTrue(all(v["evidence_support"] for v in candidate["variables"]))
        self.assertEqual(len(mappings), 2)

    def test_grounding_feedback_collects_multiple_errors(self):
        evidence = example()
        evidence["studies"][0]["citations"] = [{"page": 1, "quote": "Invented methods"}]
        evidence["findings"][0]["statistics"][0]["value"] = 99
        self.assertGreaterEqual(len(grounding_issues(evidence, PACKET)), 2)

    def test_citation_patches_are_limited_to_failed_quotes(self):
        evidence = example()
        evidence["studies"][0]["citations"] = [{"page": 1, "quote": "Invented methods"}]
        targets = citation_targets(grounding_issues(evidence, PACKET))
        path = "paper.studies[0].citations[0]"
        repaired = apply_citation_patches(evidence, {"patches": [{"path": path, "quote": QUOTE}]}, targets, PACKET)
        validate_evidence(repaired, PACKET, [1])
        self.assertEqual(repaired["studies"][0]["sample_size"], 100)
        self.assertEqual(evidence["studies"][0]["citations"][0]["quote"], "Invented methods")
        for patches in [{"patches": [{"path": "paper.studies[0].sample_size", "quote": QUOTE}]}, {"patches": [{"path": path, "quote": "Still invented"}]}, {"patches": []}]:
            with self.assertRaises(EvidenceError):
                apply_citation_patches(evidence, patches, targets, PACKET)

    def test_config_rejects_credentials_and_unbounded_calls(self):
        spec = runs.read_json(Path(__file__).parent / "run_specs/paper_discovery.json")
        runs.validate_spec(spec)
        spec["paper_discovery"]["max_model_calls"] = 999
        with self.assertRaises(EvidenceError):
            runs.validate_spec(spec)
        spec["paper_discovery"]["max_model_calls"] = 6
        spec["paper_discovery"]["sources"]["P007"]["max_output_tokens"] = 999999
        with self.assertRaises(EvidenceError):
            runs.validate_spec(spec)
        spec["paper_discovery"]["sources"]["P007"]["max_output_tokens"] = 32000
        spec["model"]["parameters"]["api_key"] = "secret"
        with self.assertRaises(EvidenceError):
            runs.validate_spec(spec)


class PaperApiTests(unittest.TestCase):
    def test_stream_requires_terminal_response_and_preserves_metadata(self):
        created = {"type": "response.created", "response": {"id": "resp_fixture", "status": "in_progress"}}
        delta = {"type": "response.output_text.delta", "delta": "incomplete JSON"}
        completed = {"type": "response.completed", "response": {"id": "resp_fixture", "status": "completed", "usage": {"output_tokens": 100}, "output": []}}
        wire = "".join("data: " + json.dumps(event) + "\n\n" for event in [created, delta, completed]).encode()
        progress = []
        result = paper_api.read_stream(BytesIO(wire), "request_fixture", lambda event, request_id: progress.append((event["response"]["id"], request_id)))
        self.assertEqual(result, completed["response"])
        self.assertEqual(progress, [("resp_fixture", "request_fixture")])
        partial = ("data: " + json.dumps(delta) + "\n\n").encode()
        with self.assertRaises(EvidenceError):
            paper_api.read_stream(BytesIO(partial), "request_fixture")

    def test_api_error_exposes_quota_code_without_echoing_secret(self):
        body = json.dumps({"error": {"code": "credit_balance_exhausted", "type": "insufficient_quota", "message": "Rejected fixture-private-key"}}).encode()
        error = HTTPError("https://api.openai.com/v1/responses", 429, "limit", {}, BytesIO(body))
        with patch.object(paper_api, "build_opener") as opener:
            opener.return_value.open.side_effect = error
            with self.assertRaises(EvidenceError) as caught:
                paper_api.request_json("/responses", "fixture-private-key", {"model": "fixture"})
        self.assertIn("credit_balance_exhausted", str(caught.exception))
        self.assertIn("insufficient_quota", str(caught.exception))
        self.assertNotIn("fixture-private-key", str(caught.exception))

    def test_real_pdf_execution_repairs_once_and_replays_without_api(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pdf = root / "fixture.pdf"
            pdf_fixture(pdf)
            checksum, size = runs.file_hash(pdf)
            runs.atomic_json(root / "manifest.json", {"schema_version": 1, "sources": [{"id": "PTEST", "title": "Synthetic pipeline fixture", "acquisition": {"origin": "local", "sha256": checksum, "bytes": size, "local_path_relative_to_math_evidence": pdf.name}}]})
            spec = runs.read_json(Path(__file__).parent / "run_specs/paper_discovery.json")
            spec["inputs"] = {"manifest": "manifest.json", "data_root": ".", "source_ids": ["PTEST"]}
            spec["sampling"] = {"PTEST": {"method": "all", "partition": None}}
            spec["paper_discovery"]["sources"] = {"PTEST": {"result_pages": [1], "render_pages": [1]}}
            spec["paper_discovery"]["base_taxonomy"]["path"] = str(Path(__file__).parent.resolve() / "taxonomies/empty.json")
            spec["prompts"][0]["path"] = str(Path(__file__).parent.resolve() / "prompts/paper_discovery_v1.md")
            runs.atomic_json(root / "spec.json", spec)
            invalid = example()
            invalid["findings"][0]["statistics"][0]["value"] = 99
            def response(value):
                return {"id": "fixture", "model": "fixture-model", "status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}]}
            with patch.object(paper_api, "ROOT", root), patch.object(paper_api, "load_api_key", return_value="fixture-secret"), patch.object(paper_api, "request_json", side_effect=[(response(invalid), "req1"), (response(example()), "req2")]) as request:
                ready = preflight(root / "spec.json", root / "runs")
                self.assertTrue(ready["preflight_passed"])
                self.assertEqual(ready["status"], "prepared")
                request.assert_not_called()
                result = execute(root / "spec.json", root / "runs")
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["finding_count"], 1)
                self.assertEqual(request.call_count, 2)
                replay = execute(root / "spec.json", root / "runs")
                self.assertTrue(replay["reused"])
                self.assertEqual(request.call_count, 2)
            verified = runs.inspect_run(result["run_dir"], verify=True)
            self.assertEqual(verified["attempts"], 1)
            self.assertTrue((Path(result["run_dir"]) / "work/visual_review/PTEST/page-1.png").is_file())

    def test_incomplete_and_refused_output_are_not_evidence(self):
        for response in [{"status": "incomplete", "output": []}, {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}]}]:
            with self.assertRaises(EvidenceError):
                paper_api.response_evidence(response)

    def test_cache_replay_is_integrity_checked_and_secret_free(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run_dir = root / "run"
            run_dir.mkdir()
            payload = {"model": "test-model", "store": False}
            response = {"id": "resp_test", "model": "test-resolved", "status": "completed", "usage": {"input_tokens": 10}, "output": []}
            with patch.object(paper_api, "load_api_key", return_value="test-sensitive-key"), patch.object(paper_api, "request_json", return_value=(response, "request1")) as request:
                first, receipt = paper_api.cached_response(payload, run_dir, 1, root / "cache")
                second, replay = paper_api.cached_response(payload, run_dir, 1, root / "cache")
                self.assertEqual(first, second)
                self.assertFalse(receipt["cache_reused"])
                self.assertTrue(replay["cache_reused"])
                self.assertEqual(request.call_count, 1)
                with self.assertRaises(EvidenceError):
                    paper_api.cached_response({**payload, "different": True}, run_dir, 1, root / "cache")
            for path in root.rglob("*.json"):
                self.assertNotIn("test-sensitive-key", path.read_text())
            response_file = next((root / "cache").glob("*/response.json"))
            response_file.write_text("{}")
            with self.assertRaises(EvidenceError):
                paper_api.cached_response(payload, run_dir, 1, root / "cache")

    def test_uncertain_failure_is_counted_and_not_retried_automatically(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(paper_api, "load_api_key", return_value="test-key"), patch.object(paper_api, "request_json", side_effect=EvidenceError("timeout")) as request:
                with self.assertRaises(EvidenceError):
                    paper_api.cached_response({"model": "test"}, root, 1, root / "cache")
                self.assertEqual(request.call_count, 1)
            self.assertEqual(runs.read_json(root / "model_calls.json")["calls"][0]["status"], "request_failed_or_uncertain")

    def test_environment_key_is_never_required_for_completed_replay(self):
        # A completed run is verified and returned before the executor invokes a model.
        with tempfile.TemporaryDirectory() as temp:
            with patch("papers.runs.validate_spec", return_value={"schema_version": 3, "outputs": [{"name": n, "required": True} for n in __import__("papers").OUTPUTS]}), patch("papers.runs.read_json", return_value={}), patch("papers.runs.create_run", return_value={"run_dir": temp}), patch("papers.runs.load_run", return_value=({}, {"status": "completed"})), patch("papers.runs.verify_files"), patch("papers.runs.inspect_run", return_value={"status": "completed"}), patch("papers.cached_response") as call:
                self.assertTrue(execute("unused")["reused"])
                call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
