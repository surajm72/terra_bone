#!/usr/bin/env python3
"""Execute raw-dataset profiling and candidate taxonomy discovery from a v2 run spec."""

import argparse
import json
import sys
from pathlib import Path

import runs
from dataset_readers import profile_source
from storage import EvidenceError
from taxonomy import reconcile
from outcome_comparability import describe_outcome


OUTPUTS = {"field_profiles", "taxonomy_candidate", "source_mappings", "change_proposals", "review_report"}


def review_markdown(report, taxonomy):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    lines = ["# Dataset taxonomy discovery results", "", "Run: `{}`. Taxonomy status: **candidate**.".format(report["run_id"]), "",
             "The resolver uses matching labels and known aliases within compatible measurement contexts. "
             "New definitions and possible semantic aliases require review.", "", "## Source coverage", "",
             "| Source | Rows read | Rows profiled | Selected units |", "| --- | ---: | ---: | ---: |"]
    for source in report["sources"]:
        lines.append("| {} | {} | {} | {} |".format(source["source_id"], source["rows_seen"], source["rows_profiled"], source.get("selected_units", "all")))
    lines.extend(["", "## Candidate variables", "", "| Variable | Type | Unit | Categories | Review status |", "| --- | --- | --- | ---: | --- |"])
    for variable in taxonomy["variables"]:
        lines.append("| {} | {} | {} | {} | {} |".format(cell(variable["name"]), variable["data_type"],
                     cell(variable["unit"] or variable["unit_status"]), len(variable["categories"]), variable["review_status"]))
    counts = report["issue_counts"]
    lines.extend(["", "## Review items", ""])
    for kind, count in sorted(counts.items()):
        lines.append("- {}: {}".format(kind, count))
    if not counts:
        lines.append("No new review items. The candidate still requires final review before application.")
    lines.extend(["", "The JSON artifacts retain field IDs, exact source references, value mappings, and proposal evidence. "
                  "Original data rows remain in the hash-verified source files. No normalized X/Y dataset is generated.", ""])
    return "\n".join(lines)


def execute(spec_path, runs_dir=None):
    spec = runs.read_json(spec_path)
    runs.validate_spec(spec)
    if spec["schema_version"] != 2:
        raise runs.RunError("Execution requires a v2 dataset discovery specification; v1 records remain usable for tracking.")
    if {output["name"] for output in spec["outputs"]} != OUTPUTS or not all(output["required"] for output in spec["outputs"]):
        raise runs.RunError("Dataset discovery requires these five required output names: " + ", ".join(sorted(OUTPUTS)) + ".")
    result = runs.create_run(spec_path, runs_dir)
    directory = Path(result["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        if state["status"] == "completed":
            result = runs.inspect_run(directory, verify=True)
            result["reused"] = True
            return result
        if state["status"] == "running":
            runs.transition(directory, "failed", "Restarting an interrupted discovery execution.")
        runs.transition(directory, "running", "Executing deterministic dataset profiling and taxonomy discovery.")
        try:
            definition = lock["definition"]
            spec = definition["spec"]
            config = spec["discovery"]
            root = Path(runs.read_json(directory / "locations.json")["data_root"])
            base_asset = next(a for a in definition["assets"] if a["kind"] == "base_taxonomy")
            base = runs.read_json(directory / base_asset["path"])
            fields, sources = [], []
            work = directory / "work"
            work.mkdir(exist_ok=True)
            version = "candidate-" + lock["fingerprint"][:16]
            for source in definition["sources"]:
                path = runs.contained_file(root, source["cache_path"])
                profiles, coverage = profile_source(path, source, config["readers"][source["source_id"]],
                                                    spec["sampling"][source["source_id"]], config["category_limit"])
                for profile in profiles:
                    descriptor = describe_outcome(profile)
                    if descriptor is not None:
                        profile["outcome_measurement"] = descriptor
                fields.extend(profiles)
                sources.append(coverage)
                candidate, mappings, proposals, issues = reconcile(base, fields, version)
                runs.atomic_json(work / "checkpoint.json", {"run_id": lock["run_id"], "processed_sources": [s["source_id"] for s in sources],
                                 "taxonomy": candidate, "mappings": mappings, "proposals": proposals})
            issue_counts = {}
            for issue in issues:
                issue_counts[issue["kind"]] = issue_counts.get(issue["kind"], 0) + 1
            report = {"schema_version": 1, "run_id": lock["run_id"], "resolver": "conservative-v1",
                      "taxonomy_status": "candidate", "review_required": True, "sources": sources,
                      "field_count": len(fields), "variable_count": len(candidate["variables"]),
                      "category_count": sum(len(v["categories"]) for v in candidate["variables"]),
                      "issue_counts": issue_counts, "issues": issues}
            artifacts = {"field_profiles": {"schema_version": 1, "sources": sources, "fields": fields},
                         "taxonomy_candidate": candidate, "source_mappings": {"schema_version": 1, "mappings": mappings},
                         "change_proposals": {"schema_version": 1, "proposals": proposals}, "review_report": report}
            for name, content in artifacts.items():
                path = work / (name + ".json")
                runs.atomic_json(path, content)
                runs.record_output(directory, name, path)
            review_path = work / "review_report.md"
            review_path.write_text(review_markdown(report, candidate), encoding="utf-8")
            runs.record_output(directory, "review_report", review_path)
            result = runs.transition(directory, "completed", "Candidate taxonomy and review artifacts generated; semantic review is pending.")
            result.update(reused=False, field_count=len(fields), variable_count=len(candidate["variables"]),
                          category_count=report["category_count"], review_required=True)
            return result
        except BaseException:
            # A damaged raw input must not prevent recording the failure itself.
            runs.transition(directory, "failed", "Discovery execution failed; inspect the CLI error and restore inputs before retrying.")
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(execute(args.spec, args.runs_dir), indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Could not process the dataset; check its format and reader configuration."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
