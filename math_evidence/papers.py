#!/usr/bin/env python3
"""Execute source-checked paper evidence extraction and candidate taxonomy discovery."""

import argparse
import copy
import json
import sys
from pathlib import Path

import runs
from paper_api import CITATION_PATCH_SCHEMA, cached_response, make_citation_request, make_request, response_evidence
from paper_reader import check_citation, check_number, read_pdf, render_pages
from paper_records import evidence_profiles, validate_evidence, validate_shape
from storage import EvidenceError
from taxonomy import reconcile


OUTPUTS = {"paper_packets", "paper_evidence", "model_responses", "taxonomy_candidate",
           "source_mappings", "change_proposals", "review_report"}


def preflight(spec_path, runs_dir=None):
    """Verify and render every selected PDF without loading a key or calling a model."""
    spec = runs.validate_spec(runs.read_json(spec_path))
    if spec["schema_version"] != 3:
        raise runs.RunError("Paper preflight requires a v3 specification.")
    result = runs.create_run(spec_path, runs_dir)
    directory = Path(result["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        config = spec["paper_discovery"]
        root = Path(runs.read_json(directory / "locations.json")["data_root"])
        work = directory / "work"
        work.mkdir(exist_ok=True)
        sources = []
        for source in lock["definition"]["sources"]:
            source_id = source["source_id"]
            print(json.dumps({"progress": "preflight_pdf", "source_id": source_id}), file=sys.stderr, flush=True)
            path = runs.contained_file(root, source["cache_path"])
            packet = read_pdf(path, source_id, source["sha256"], config["max_pages"], config["max_chars"])
            selection = config["sources"][source_id]
            if any(p > packet["page_count"] for p in selection["result_pages"] + selection["render_pages"]):
                raise EvidenceError("Configured review pages exceed the PDF page count.")
            runs.atomic_json(work / (source_id + "_pages.json"), packet)
            images = render_pages(path, selection["render_pages"], work / "visual_review" / source_id)
            sources.append({"source_id": source_id, "title": source["title"], "source_sha256": source["sha256"],
                            "page_count": packet["page_count"], "native_text_characters": sum(len(p["text"]) for p in packet["pages"]),
                            "result_pages": selection["result_pages"], "rendered_review_pages": images})
        report = {"run_id": lock["run_id"], "run_dir": str(directory), "status": state["status"], "preflight_passed": True,
                  "model_calls_made": 0, "sources": sources}
        runs.atomic_json(work / "preflight.json", report)
        return report


def grounding_issues(extracted, packet):
    """Return all detectable grounding errors together so a repair can fix them once."""
    errors = []

    def visit(value, path):
        if isinstance(value, dict):
            if set(value) == {"page", "quote"}:
                try:
                    check_citation(value, packet)
                except (EvidenceError, TypeError, KeyError):
                    errors.append({"path": path, "error": "Quote must occur verbatim on the physical PDF page.", "citation": value})
            for key, item in value.items():
                visit(item, path + "." + key)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, path + "[{}]".format(index))
    visit(extracted, "paper")
    for index, study in enumerate(extracted.get("studies", [])):
        if study.get("sample_size") is not None:
            try:
                check_number(study["sample_size"], study["citations"], packet)
            except (EvidenceError, TypeError, KeyError):
                errors.append({"path": "paper.studies[{}].sample_size".format(index), "error": "Sample size must appear in the study quotations; do not calculate or infer it."})
    for i, finding in enumerate(extracted.get("findings", [])):
        for j, statistic in enumerate(finding.get("statistics", [])):
            try:
                check_number(statistic["value"], statistic["citations"], packet)
            except (EvidenceError, TypeError, KeyError):
                errors.append({"path": "paper.findings[{}].statistics[{}]".format(i, j), "error": "Reported number must appear in its exact supporting quotations, without conversion or calculation."})
    return errors


def citation_targets(errors):
    return {e["path"]: e["citation"] for e in errors if "citation" in e and "path" in e}


def apply_citation_patches(extracted, patches, targets, packet):
    """Whitelist failed citation paths; a patch cannot edit any extracted claim or value."""
    validate_shape(patches, CITATION_PATCH_SCHEMA, "citation_repair")
    result = copy.deepcopy(extracted)
    citations = {}

    def visit(value, path):
        if isinstance(value, dict):
            if set(value) == {"page", "quote"}:
                citations[path] = value
            for key, item in value.items():
                visit(item, path + "." + key)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, path + "[{}]".format(index))
    visit(result, "paper")
    seen = set()
    for patch in patches["patches"]:
        path = patch["path"]
        if path not in targets or path not in citations or path in seen:
            raise EvidenceError("A citation repair attempted an unknown, duplicate, or noncitation path.")
        seen.add(path)
        if citations[path] != targets[path]:
            raise EvidenceError("The citation to repair does not match the recorded failed citation.")
        replacement = {"page": citations[path]["page"], "quote": patch["quote"]}
        check_citation(replacement, packet)
        citations[path].update(replacement)
    if seen != set(targets):
        raise EvidenceError("The citation repair omitted a failed citation.")
    return result


def review_markdown(report, taxonomy, papers):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    lines = ["# Paper taxonomy discovery pilot", "", "Run: `{}`. Status: **candidate; review required**.".format(report["run_id"]), "",
             "The model read each complete PDF and its page-numbered native text. Quotations and numerical values passed deterministic source checks. "
             "These checks establish traceability; they do not prove that every interpretation is correct.", "",
             "Confidence uses the custom `paper-triage-v1` rubric. The index is not a probability, a formal WWC rating, or a completed risk-of-bias assessment. "
             "A range shows the lower score and the possible score if unknown domains were fully supported; it is not a statistical confidence interval.", "",
             "{} papers; {} studies; {} findings; {} variables; {} enumerated values.".format(len(papers), report["study_count"], report["finding_count"], report["variable_count"], report["category_count"])]
    for paper in papers:
        lines.extend(["", "## {}: {}".format(paper["source_id"], paper["title"]), "",
                      "Model: `{}`. PDF: {} pages. Source SHA-256: `{}`.".format(paper["accepted_model"]["resolved_model"], paper["page_count"], paper["source_sha256"]), ""])
        for study in paper["studies"]:
            lines.append("- **{}**: {}; reported {} sample: {}. {}".format(study["name"], study["design"], study["sample_size_kind"], study["sample_size"], study["population"]))
        lines.extend(["", "| Finding | Family | Conclusion | Comparison scope | Evidence index | PDF pages |", "| --- | --- | --- | --- | --- | --- |"])
        for finding in paper["findings"]:
            score = finding["confidence"]
            index = str(score["evidence_index"]) if score["assessment_status"] == "assessed" else "{}–{} (incomplete)".format(score["evidence_index"], score["evidence_index_upper_bound"])
            pages = ", ".join(str(p) for p in sorted({c["page"] for c in finding["citations"]}))
            lines.append("| {}: {} | {} | {} / {} | {} | {} | {} |".format(cell(finding["id"]), cell(finding["summary"]), finding["outcome_family"], finding["statistical_conclusion"], finding["direction"], finding["claim_basis"], index, pages))
        lines.extend(["", "### Findings needing interpretation review", ""])
        for finding in paper["findings"]:
            if finding["limitations"]:
                lines.append("- **{}**: {}".format(finding["id"], " ".join(finding["limitations"])))
        lines.extend(["", "### Coverage notes", ""] + ["- " + note for note in paper["coverage_notes"]])
    lines.extend(["", "## Candidate variables", "", "| Variable | Type | Family | Values | Experimental / measured status |", "| --- | --- | --- | --- | --- |"])
    for variable in taxonomy["variables"]:
        statuses = ", ".join(sorted({s["verified_as"] for s in variable["evidence_support"]}))
        labels = "; ".join(c["label"] for c in variable["categories"])
        lines.append("| {} | {} | {} | {} | {} |".format(cell(variable["name"]), variable["data_type"], variable["outcome_family"] or "—", cell(labels), statuses))
    lines.extend(["", "Variables retain support per finding. Described components receive no independent causal attribution. "
                  "Nonsignificant comparisons remain tested comparisons with no clear difference. "
                  "Aliases and cross-study measurement compatibility require review before finalizing the taxonomy.", "",
                  "The output includes structured study results, not participant-level X/Y rows. Database persistence and application of a finalized taxonomy remain separate steps.", ""])
    return "\n".join(lines)


def execute(spec_path, runs_dir=None):
    spec = runs.validate_spec(runs.read_json(spec_path))
    if spec["schema_version"] != 3:
        raise runs.RunError("Paper execution requires a v3 paper discovery specification.")
    if {o["name"] for o in spec["outputs"]} != OUTPUTS or not all(o["required"] for o in spec["outputs"]):
        raise runs.RunError("Paper discovery requires these seven output roles: " + ", ".join(sorted(OUTPUTS)))
    result = runs.create_run(spec_path, runs_dir)
    directory = Path(result["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        if state["status"] == "completed":
            return {**runs.inspect_run(directory, verify=True), "reused": True}
        if state["status"] == "running":
            runs.transition(directory, "failed", "Restarting an interrupted paper extraction; cached responses will be reused.")
        runs.transition(directory, "running", "Extracting paper results with bounded OpenAI calls and source grounding checks.")
        work = directory / "work"
        work.mkdir(exist_ok=True)

        def save(name, filename, content):
            path = work / filename
            runs.atomic_json(path, content)
            runs.record_output(directory, name, path)
            return path

        try:
            definition = lock["definition"]
            spec = definition["spec"]
            config = spec["paper_discovery"]
            root = Path(runs.read_json(directory / "locations.json")["data_root"])
            base_asset = next(a for a in definition["assets"] if a["kind"] == "base_taxonomy")
            prompt_asset = next(a for a in definition["assets"] if a["kind"] == "prompts")
            base = runs.read_json(directory / base_asset["path"])
            prompt = (directory / prompt_asset["path"]).read_text(encoding="utf-8")
            fields, papers = [], []
            for source in definition["sources"]:
                source_id = source["source_id"]
                print(json.dumps({"progress": "reading_pdf", "source_id": source_id}), file=sys.stderr, flush=True)
                path = runs.contained_file(root, source["cache_path"])
                packet = read_pdf(path, source_id, source["sha256"], config["max_pages"], config["max_chars"])
                selection = config["sources"][source_id]
                if any(p > packet["page_count"] for p in selection["result_pages"] + selection["render_pages"]):
                    raise EvidenceError("Configured review pages exceed the PDF page count.")
                save("paper_packets", source_id + "_pages.json", packet)
                rendered = render_pages(path, selection["render_pages"], work / "visual_review" / source_id)
                feedback, receipts, citation_repairs = None, [], []
                model = {**spec["model"], "parameters": dict(spec["model"]["parameters"])}
                if "max_output_tokens" in selection:
                    model["parameters"]["max_output_tokens"] = selection["max_output_tokens"]
                for attempt in range(config["max_repairs"] + 1):
                    payload = make_request(path, packet, prompt, model, config["max_findings"], feedback,
                                           scope=spec["scope"], result_pages=selection["result_pages"])
                    print(json.dumps({"progress": "model_extraction", "source_id": source_id, "attempt": attempt + 1}), file=sys.stderr, flush=True)
                    response, receipt = cached_response(payload, directory, config["max_model_calls"])
                    receipts.append(receipt)
                    save("model_responses", "{}_response_{}.json".format(source_id, attempt + 1), {"receipt": receipt, "response": response})
                    extracted = response_evidence(response)
                    errors = grounding_issues(extracted, packet)
                    if not errors:
                        try:
                            validate_evidence(extracted, packet, selection["result_pages"], config["max_findings"])
                        except EvidenceError as exc:
                            errors = [{"error": str(exc)}]
                    if not errors:
                        break
                    runs.atomic_json(work / (source_id + "_validation_errors_{}.json".format(attempt + 1)), {"errors": errors})
                    if attempt == config["max_repairs"]:
                        break
                    print(json.dumps({"progress": "repair_required", "source_id": source_id, "error_count": len(errors)}), file=sys.stderr, flush=True)
                    feedback = {"prior_extraction": extracted, "validation_errors": errors}
                if errors:
                    targets = citation_targets(errors)
                    if not targets:
                        raise EvidenceError("{} failed evidence validation after bounded repairs; see its saved validation errors.".format(source_id))
                    print(json.dumps({"progress": "citation_format_repair", "source_id": source_id, "citation_count": len(targets)}), file=sys.stderr, flush=True)
                    payload = make_citation_request(packet, prompt, model, targets)
                    response, receipt = cached_response(payload, directory, config["max_model_calls"])
                    save("model_responses", source_id + "_citation_response.json", {"receipt": receipt, "response": response, "purpose": "citation_format_repair_v1"})
                    patches = response_evidence(response)
                    extracted = apply_citation_patches(extracted, patches, targets, packet)
                    validate_evidence(extracted, packet, selection["result_pages"], config["max_findings"])
                    citation_repairs.append({"prompt_version": "citation-format-v1", "receipt": receipt, "patches": patches["patches"]})
                profiles, findings = evidence_profiles(extracted, packet)
                fields.extend(profiles)
                paper = {"source_id": source_id, "title": source["title"], "source_sha256": source["sha256"], "page_count": packet["page_count"],
                         "extraction_method": "openai_responses_native_pdf_and_page_text", "accepted_model": receipts[-1], "model_attempts": receipts,
                         "citation_repairs": citation_repairs,
                         "studies": extracted["studies"], "variables": extracted["variables"], "findings": findings,
                         "coverage_notes": extracted["coverage_notes"], "rendered_review_pages": rendered}
                papers.append(paper)
                save("paper_evidence", source_id + "_evidence.json", paper)
                candidate, mappings, proposals, issues = reconcile(base, fields, "candidate-" + lock["fingerprint"][:16])
                runs.atomic_json(work / "checkpoint.json", {"processed_sources": [p["source_id"] for p in papers], "taxonomy": candidate})
                print(json.dumps({"progress": "source_validated", "source_id": source_id, "studies": len(extracted["studies"]), "findings": len(findings), "variables": len(profiles)}), file=sys.stderr, flush=True)
            report = {"schema_version": 1, "run_id": lock["run_id"], "taxonomy_status": "candidate", "review_required": True,
                      "confidence_rubric": config["confidence_rubric"], "confidence_calibrated": False,
                      "source_ids": [p["source_id"] for p in papers], "study_count": sum(len(p["studies"]) for p in papers),
                      "finding_count": sum(len(p["findings"]) for p in papers), "variable_count": len(candidate["variables"]),
                      "category_count": sum(len(v["categories"]) for v in candidate["variables"]), "issues": issues}
            artifacts = {"taxonomy_candidate": candidate, "source_mappings": {"schema_version": 1, "fields": fields, "mappings": mappings},
                         "change_proposals": {"schema_version": 1, "proposals": proposals}, "review_report": report}
            for name, content in artifacts.items():
                save(name, name + ".json", content)
            review_path = work / "review_report.md"
            review_path.write_text(review_markdown(report, candidate, papers), encoding="utf-8")
            runs.record_output(directory, "review_report", review_path)
            result = runs.transition(directory, "completed", "Source-checked evidence and candidate taxonomy generated; interpretation review remains required.")
            return {**result, "reused": False, "study_count": report["study_count"], "finding_count": report["finding_count"],
                    "variable_count": report["variable_count"], "category_count": report["category_count"]}
        except BaseException:
            runs.transition(directory, "failed", "Paper execution failed; accepted evidence and raw API responses are retained for inspection and retry.")
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    parser.add_argument("--preflight", action="store_true", help="Verify and render the selected PDFs without model calls.")
    args = parser.parse_args(argv)
    try:
        result = preflight(args.spec, args.runs_dir) if args.preflight else execute(args.spec, args.runs_dir)
        keys = ("run_id", "run_dir", "status", "reused", "outputs", "study_count", "finding_count", "variable_count", "category_count")
        print(json.dumps(result if args.preflight else {k: result[k] for k in keys if k in result}, indent=2))
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Paper processing failed; inspect the saved work artifacts and Python configuration."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
