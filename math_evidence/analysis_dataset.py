#!/usr/bin/env python3
"""Build comparison segments, covariate coverage and explicit classroom summaries."""

import argparse
import json
import sys
from pathlib import Path

import runs
from analysis_config import OUTPUTS
from analysis_model import build_analysis
from storage import EvidenceError


def markdown(dataset):
    analysis = dataset["analysis"]
    summary = analysis["summary"]
    lines = ["# Analysis dataset review", "", "Dataset: " + dataset["dataset_id"], "",
        "{} outcome cases in {} source/study comparison segments; {} derived classroom cases.".format(summary["outcome_cases"], summary["segments"], summary["derived_cases"]),
        "{} original evidence records retained. {} covariate profiles and {} study-design profiles.".format(summary["original_record_count"], summary["covariate_profiles"], summary["design_profiles"]),
        "", "Segments are descriptive candidates. Statistical eligibility, causal identification and cross-source pooling remain unassessed.",
        "Outcome-case counts are not independent sample sizes. Group summaries and reported effects retain their original meaning.",
        "", "| Source | Unit | Outcome form | Unit/scale | Time | Cases | Reported | Review issues |", "| --- | --- | --- | --- | --- | ---: | ---: | --- |"]
    def clean(value):
        return str(value).replace("|", "/").replace("\n", " ")
    for segment in analysis["segments"]:
        d = segment["dimensions"]
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} |".format(segment["source_id"], d["record_unit"], d["value_form"],
            clean(d["reported_unit"]), clean(d["time_point"]), segment["case_count"], segment["reported_count"], clean(", ".join(segment["review_issues"])) ))
    lines.extend(["", "## Causal roles", "",
        "Assigned intervention and received exposure are separate roles. Randomization supports analysis of assignment when the design assumptions hold.",
        "Candidate instrumental variables require explicit relevance, independence and exclusion assessments; this builder never certifies an instrument or estimates an effect.",
        "", "## Missingness and aggregation", "",
        "Missing cells, variables not collected/reported, and hypothesized latent constructs retain separate statuses. No latent values are imputed.",
        "Classroom jobs require student rows and explicit subject/group identifiers. Counts, means, descriptive SDs, exclusions and covariate coverage retain membership lineage.",
        "Mean standard errors are not invented from an independence assumption. Derived classroom summaries and their source student outcomes remain dependent.", ""])
    return "\n".join(lines)


def execute(spec_path, runs_dir=None):
    spec = runs.validate_spec(runs.read_json(spec_path))
    if spec["schema_version"] != 8 or {o["name"] for o in spec["outputs"]} != OUTPUTS or not all(o["required"] for o in spec["outputs"]):
        raise EvidenceError("Analysis preparation needs a v8 recipe and all eight required outputs.")
    created = runs.create_run(spec_path, runs_dir)
    directory = Path(created["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        if state["status"] == "completed":
            result = runs.inspect_run(directory, verify=True)
            output = next(o for o in state["outputs"] if o["name"] == "dataset" and o["path"].endswith(".json"))
            data = runs.read_json(directory / output["path"])
            return {**result, "reused": True, "dataset_id": data["dataset_id"], "analysis_summary": data["analysis"]["summary"]}
        if state["status"] == "running":
            runs.transition(directory, "failed", "Restarting interrupted deterministic analysis preparation.")
        runs.transition(directory, "running", "Building outcome segments, coverage and design profiles and explicit aggregation jobs.")
        try:
            definition = lock["definition"]
            asset = next(a for a in definition["assets"] if a["kind"] == "analysis_input")
            base = runs.read_json(directory / asset["path"])
            dataset = build_analysis(lock["run_id"], base, definition["spec"]["analysis"])
            analysis = dataset["analysis"]
            artifacts = {"dataset": dataset, "analysis_cases": analysis["cases"], "analysis_units": analysis["units"],
                "comparison_segments": {"segments": analysis["segments"], "comparison_groups": analysis["comparison_groups"]},
                "covariate_profiles": analysis["covariate_profiles"], "design_profiles": analysis["design_profiles"],
                "aggregation_lineage": analysis["aggregation_jobs"], "review_report": analysis["summary"]}
            work = directory / "work"
            work.mkdir(exist_ok=True)
            for name, value in artifacts.items():
                path = work / (name + ".json")
                runs.atomic_json(path, value)
                runs.record_output(directory, name, path)
            report = work / "review_report.md"
            report.write_text(markdown(dataset), encoding="utf-8")
            runs.record_output(directory, "review_report", report)
            result = runs.transition(directory, "completed", "Analysis views and lineage saved; causal identification and statistical eligibility are not certified.")
            return {**result, "reused": False, "dataset_id": dataset["dataset_id"], "analysis_summary": analysis["summary"]}
        except BaseException:
            runs.transition(directory, "failed", "Analysis preparation failed; inspect the saved recipe and source/grouping requirements.")
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    parser.add_argument("--store", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = execute(args.spec, args.runs_dir)
        payload = {k:result[k] for k in ("run_id", "run_dir", "status", "reused", "fingerprint", "dataset_id", "analysis_summary", "outputs")}
        failed = False
        if args.store:
            from dataset_store import publish
            output = next(o for o in result["outputs"] if o["name"] == "dataset")
            try:
                payload["storage"] = publish(Path(result["run_dir"]) / output["path"])
            except EvidenceError as exc:
                payload["storage"] = {"status": "unconfirmed", "error": str(exc)}
                failed = True
        print(json.dumps(payload, indent=2))
        return 2 if failed else 0
    except (EvidenceError, ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
