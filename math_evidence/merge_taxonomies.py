#!/usr/bin/env python3
"""Reconcile completed paper/dataset discoveries into a versioned shared taxonomy."""

import argparse
import json
import sys
from pathlib import Path

import runs
from storage import EvidenceError
from taxonomy_merge import make_review_template, reconcile_sources


OUTPUTS = {"source_taxonomies", "taxonomy_candidate", "source_mappings", "merge_proposals", "merge_decisions", "review_report"}


def markdown(artifacts, run_id):
    report = artifacts["review_report"]
    lines = ["# Shared taxonomy review", "", "Run: {}. Status: candidate; review required.".format(run_id), "",
             "{} sources; {} source definitions; {} canonical variables; {} definitions combined.".format(
                 report["source_count"], report["source_variable_count"], report["canonical_variable_count"], report["merged_definition_count"]),
             "{} automatic and {} reviewed merge decisions; {} related relationships; {} pending proposals.".format(
                 report["automatic_merge_decisions"], report["reviewed_merge_decisions"], report["related_relationships"], report["pending_proposals"]),
             "", "No model was called, and no observations, statistics or source files were combined.",
             "Source definitions, citation/field evidence, category lineage and all decisions remain in the taxonomy.", "",
             "## Source taxonomies", "", "| Source | Variables |", "| --- | ---: |"]
    lines.extend("| {} | {} |".format(s["source_id"], s["variable_count"]) for s in report["sources"])
    lines.extend(["", "## Proposed pairs", "", "| Variables | Sources | Decision | Blocking issues |", "| --- | --- | --- | --- |"])
    def clean(value):
        return str(value).replace("|", "/").replace("\n", " ")
    for proposal in artifacts["merge_proposals"]["proposals"]:
        lines.append("| {} | {} | {} | {} |".format(clean(" / ".join(proposal["names"])),
                     clean(" / ".join(proposal["source_ids"])), proposal["status"], clean(", ".join(proposal["blockers"]) or "none")))
    lines.extend(["", "## Missing context", "", "Unknown dimensions prevent automatic equivalence. Source-scope identifiers are provenance, not matching criteria.",
                  "Reported qualifiers, units, grain, timing, population and category ordering still constrain merges.", "",
                  "| Source | Variable | Missing dimensions |", "| --- | --- | --- |"])
    for member in report["context_inventory"]:
        if member["unknown_dimensions"]:
            lines.append("| {} | {} | {} |".format(member["source_id"], clean(member["name"]), ", ".join(member["unknown_dimensions"])))
    lines.extend(["", "Review annotations may fill missing context, with an identified reviewer, rationale and supporting source field IDs.",
                  "Known measurement facts require a corrected source discovery rather than a contradictory annotation.",
                  "A reviewed related/different/defer decision prevents automatic merging, including through a chain of other merges.",
                  "Numeric conversions, broader concept inference and variable splitting are outside this first version.", ""])
    return "\n".join(lines)


def execute(spec_path, runs_dir=None):
    spec = runs.validate_spec(runs.read_json(spec_path))
    if spec["schema_version"] != 5 or {o["name"] for o in spec["outputs"]} != OUTPUTS or not all(o["required"] for o in spec["outputs"]):
        raise EvidenceError("Reconciliation requires a v5 recipe with all six required merge outputs.")
    created = runs.create_run(spec_path, runs_dir)
    directory = Path(created["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        if state["status"] == "completed":
            report = next(o for o in state["outputs"] if o["name"] == "review_report" and o["path"].endswith(".json"))
            return {**runs.inspect_run(directory, verify=True), "reused": True, "report": runs.read_json(directory / report["path"])}
        if state["status"] == "running":
            runs.transition(directory, "failed", "Restarting an interrupted deterministic reconciliation.")
        runs.transition(directory, "running", "Reconciling frozen source taxonomies and recorded review decisions without model calls.")
        try:
            definition = lock["definition"]
            bundles = []
            for reference in definition["reconciliation_inputs"]:
                loaded = {a["role"]: runs.read_json(directory / a["path"]) for a in reference["outputs"]}
                bundles.append({**reference, "taxonomy": loaded["taxonomy_candidate"],
                                "mappings": loaded["source_mappings"],
                                "fields": loaded.get("field_profiles", loaded["source_mappings"])["fields"]})
            review_asset = next((a for a in definition["assets"] if a["kind"] == "merge_review"), None)
            review = runs.read_json(directory / review_asset["path"]) if review_asset else None
            artifacts = reconcile_sources(bundles, definition["sources"], "reconciled-" + lock["fingerprint"][:16], review)
            work = directory / "work"
            work.mkdir(exist_ok=True)
            for name, data in sorted(artifacts.items()):
                path = work / (name + ".json")
                runs.atomic_json(path, data)
                runs.record_output(directory, name, path)
            report_path = work / "review_report.md"
            report_path.write_text(markdown(artifacts, lock["run_id"]), encoding="utf-8")
            runs.record_output(directory, "review_report", report_path)
            result = runs.transition(directory, "completed", "Shared candidate, source taxonomies, lineage, proposals and merge decisions generated.")
            return {**result, "reused": False, "report": artifacts["review_report"]}
        except BaseException:
            runs.transition(directory, "failed", "Taxonomy reconciliation failed; inspect input coverage, context and review decisions.")
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    parser.add_argument("--write-review-template", type=Path, help="Write pending pair decisions to a new editable review JSON file; never overwrite an existing file.")
    args = parser.parse_args(argv)
    try:
        result = execute(args.spec, args.runs_dir)
        report = result["report"]
        payload = {**{k: result[k] for k in ("run_id", "run_dir", "status", "reused", "outputs")},
                          "counts": {k: report[k] for k in ("source_count", "source_variable_count", "canonical_variable_count",
                              "merged_definition_count", "automatic_merge_decisions", "reviewed_merge_decisions", "related_relationships",
                              "proposal_count", "pending_proposals", "incomplete_context_members")}}
        if args.write_review_template:
            def artifact(role):
                entry = next(o for o in result["outputs"] if o["name"] == role and o["path"].endswith(".json"))
                return runs.read_json(Path(result["run_dir"]) / entry["path"])
            template = make_review_template(artifact("taxonomy_candidate"), artifact("merge_proposals"))
            try:
                with args.write_review_template.open("x", encoding="utf-8") as handle:
                    json.dump(template, handle, indent=2, sort_keys=True, ensure_ascii=False)
                    handle.write("\n")
            except FileExistsError:
                raise EvidenceError("Review file already exists; choose a new path to preserve existing decisions.") from None
            payload["review_template"] = str(args.write_review_template.resolve())
        print(json.dumps(payload, indent=2))
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Reconciliation failed; inspect the recipe, source snapshots and review file."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
