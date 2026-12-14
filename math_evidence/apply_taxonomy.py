#!/usr/bin/env python3
"""Build a versioned study-evidence dataset from discovery outputs and a pinned taxonomy."""

import argparse
import json
import sys
from pathlib import Path

import runs
from dataset_model import build_dataset
from storage import EvidenceError


OUTPUTS = {"dataset", "dataset_records", "application_report"}


def report_markdown(dataset, report):
    lines = ["# Taxonomy application dataset", "", "Dataset: `{}`. Review status: **provisional**.".format(dataset["dataset_id"]), "",
             "Taxonomy: `{}` (`{}`).".format(dataset["taxonomy"]["version"], dataset["taxonomy"]["status"]), "",
             "This dataset retains study/comparison records, X/Y roles and reported statistics. No participant rows, effect estimates, "
             "standard errors, or causal conclusions are manufactured. Repeated outcomes retain their shared study ID.", "", "## Records", ""]
    lines.extend("- {}: {}".format(kind, count) for kind, count in dataset["record_counts"].items())
    lines.extend(["", "## Review and analysis inputs", ""])
    lines.extend("- {}: {} findings".format(kind, count) for kind, count in report["flag_counts"].items())
    if "outcome_comparability" in report:
        comparison = report["outcome_comparability"]
        lines.extend(["", "## Provisional outcome buckets", "",
                      "{} buckets, kept within source and study. Sample size is separate from bucket identity.".format(comparison["bucket_count"]),
                      "Cross-source pooling, environmental compatibility, control-set compatibility and statistical eligibility remain not assessed.",
                      "", "| Outcome | Record unit | Value form | Unit | Paper statistics | Tabular values |", "| --- | --- | --- | --- | ---: | ---: |"])
        for bucket in comparison["buckets"]:
            d = bucket["dimensions"]
            lines.append("| {} | {} | {} | {} | {} | {} |".format(d["outcome_variable_id"], d["record_unit"], d["value_form"],
                str(d["reported_unit"]).replace("|", "/"), bucket["statistic_count"], bucket.get("value_count", 0)))
        lines.extend(["", "Statistic status counts: " + ", ".join("{}={}".format(k, v) for k, v in comparison["statistic_status_counts"].items()), ""])
    if "tabular_coverage" in report:
        lines.extend(["", "## Tabular source rows", ""])
        for source in report["tabular_coverage"]:
            lines.append("- {}: {} observations, {} fields, {} cells ({}).".format(source["source_id"],
                source["observation_count"], source["field_count"], source["value_count"],
                ", ".join("{}={}".format(k, v) for k, v in source["value_status_counts"].items())))
        lines.extend(["", "Tabular observations retain their original row grain, identifiers, source locations and raw values. "
                      "The source field catalog assigns canonical variables and X/Y/context roles; it does not pool sources.", ""])
    lines.extend(["", "Canonical IDs reference the pinned taxonomy. Raw condition/group labels, original units, reported values, "
                  "source citations and finding-level confidence remain available. Explicit category-set mappings have their own rationale "
                  "and review status. Unmapped and unresolved items remain visible.", "",
                  "Statistical eligibility and causal identification are not assessed by this builder. Evidence confidence is not a sampling variance.", ""])
    return "\n".join(lines)


def execute(spec_path, runs_dir=None):
    spec = runs.validate_spec(runs.read_json(spec_path))
    if spec["schema_version"] not in (4, 6) or {o["name"] for o in spec["outputs"]} != OUTPUTS or not all(o["required"] for o in spec["outputs"]):
        raise EvidenceError("Application requires a v4/v6 spec with required dataset, dataset_records and application_report outputs.")
    created = runs.create_run(spec_path, runs_dir)
    directory = Path(created["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        if state["status"] == "completed":
            artifact = next(o for o in state["outputs"] if o["name"] == "dataset")
            dataset = runs.read_json(directory / artifact["path"])
            return {**runs.inspect_run(directory, verify=True), "reused": True,
                    "dataset_id": dataset["dataset_id"], "record_counts": dataset["record_counts"]}
        if state["status"] == "running":
            runs.transition(directory, "failed", "Restarting an interrupted deterministic application.")
        runs.transition(directory, "running", "Applying the pinned taxonomy to frozen discovery evidence without model calls.")
        try:
            definition = lock["definition"]
            spec = definition["spec"]
            taxonomy_asset = next(a for a in definition["assets"] if a["kind"] == "taxonomy")
            taxonomy = runs.read_json(directory / taxonomy_asset["path"])
            if spec["schema_version"] == 6:
                from mixed_application import build_mixed, load_inputs
                upstream = load_inputs(directory, definition["application_inputs"])
                root = Path(runs.read_json(directory / "locations.json")["data_root"])
                dataset, report = build_mixed(lock["run_id"], taxonomy, taxonomy_asset["sha256"], upstream,
                                             definition["sources"], spec["application"], root)
            else:
                upstream = []
                for reference in definition["application_inputs"]:
                    papers, mappings = [], None
                    for artifact in reference["outputs"]:
                        data = runs.read_json(directory / artifact["path"])
                        if artifact["role"] == "paper_evidence":
                            papers.append(data)
                        else:
                            mappings = data
                    upstream.append({**reference, "papers": papers, "mappings": mappings})
                dataset, report = build_dataset(lock["run_id"], taxonomy, taxonomy_asset["sha256"], upstream,
                                                definition["sources"], spec["application"]["value_bindings"])
            work = directory / "work"
            work.mkdir(exist_ok=True)
            for name, data in (("dataset", dataset), ("application_report", report)):
                path = work / (name + ".json")
                runs.atomic_json(path, data)
                runs.record_output(directory, name, path)
            records_path = work / "dataset_records.jsonl"
            records_path.write_text("".join(runs.canonical(record).decode("utf-8") + "\n" for record in dataset["records"]), encoding="utf-8")
            runs.record_output(directory, "dataset_records", records_path)
            markdown = work / "application_report.md"
            markdown.write_text(report_markdown(dataset, report), encoding="utf-8")
            runs.record_output(directory, "application_report", markdown)
            result = runs.transition(directory, "completed", "Versioned study-evidence dataset generated; review and statistical analysis remain explicit later stages.")
            return {**result, "reused": False, "dataset_id": dataset["dataset_id"], "record_counts": dataset["record_counts"]}
        except BaseException:
            runs.transition(directory, "failed", "Dataset application failed; restore inputs or fix the explicit mappings before retrying.")
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    parser.add_argument("--store", action="store_true", help="Store the completed dataset in the configured Supabase project and verify a readback.")
    args = parser.parse_args(argv)
    try:
        result = execute(args.spec, args.runs_dir)
        if args.store:
            from dataset_store import publish
            artifact = next(o for o in result["outputs"] if o["name"] == "dataset")
            result["storage"] = publish(Path(result["run_dir"]) / artifact["path"], receipt_path=Path(result["run_dir"]) / "work/storage_receipt.json")
        print(json.dumps({k: result[k] for k in ("run_id", "run_dir", "status", "reused", "dataset_id", "record_counts", "outputs", "storage") if k in result}, indent=2))
        return 0
    except Exception as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Dataset application failed; inspect the recipe and saved input/output artifacts."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
