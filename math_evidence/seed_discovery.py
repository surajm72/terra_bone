#!/usr/bin/env python3
"""Map completed source discoveries into a concept seed and reviewed value domains."""

import argparse
import json
import sys
from pathlib import Path

import runs
from seed_reconciliation import OUTPUTS, build, make_review_template
from storage import EvidenceError


def markdown(artifacts, run_id):
    report = artifacts["review_report"]
    lines = ["# Concept seed discovery review", "", "Run: " + run_id, "",
        "Candidate only; human review required. No extraction or model calls were performed.", "",
        "{} source members retain {} operational variables. The catalog contains {} concepts and {} metadata fields.".format(
            report["source_members"], report["operational_variables"], report["concepts"], report["metadata_fields"]),
        "Mapping states: " + json.dumps(report["mapping_status_counts"], sort_keys=True),
        "{} measurements received a profile; {} available values/extrema/categories were checked.".format(report["domain_assessed_members"], report["checked_values"]),
        "", "Lexical scores rank candidate labels; they are not semantic confidence or evidence-quality scores.",
        "Domain checks cover discovery profiles, not every dataset row or every statistic in a paper.",
        "Composite links never create component values. Concept links do not merge measurements or establish causal effects.",
        "", "| Source | Variable | Suggested/selected concepts | Profile | Link state | Domain state |", "| --- | --- | --- | --- | --- | --- |"]
    members = {m["id"]: m for m in artifacts["taxonomy_candidate"]["reconciliation"]["members"]}
    def clean(value):
        return str(value).replace("|", "/").replace("\n", " ")
    for mapping in artifacts["concept_mappings"]["mappings"]:
        assessment = mapping["domain_assessment"]
        lines.append("| {} | {} | {} | {} | {} | {} |".format(mapping["source_id"], clean(members[mapping["member_id"]]["variable"]["name"]),
            clean(", ".join(mapping["target_ids"]) or "unmapped; propose a target"), mapping["profile_id"] or "needs selection/representation",
            mapping["status"], assessment["status"] if assessment else "not assessed"))
    lines.extend(["", "Use the JSON proposals for alternatives, evidence field IDs, raw values and detailed issues.",
                  "Fill a separate review file, pin its hash in a new recipe and rerun. Earlier inputs and outputs remain immutable.", ""])
    return "\n".join(lines)


def artifacts_for(result):
    directory = Path(result["run_dir"])
    return {o["name"]: runs.read_json(directory / o["path"]) for o in result["outputs"] if o["path"].endswith(".json")}


def execute(spec_path, runs_dir=None):
    spec = runs.validate_spec(runs.read_json(spec_path))
    if spec["schema_version"] != 7 or {o["name"] for o in spec["outputs"]} != OUTPUTS or not all(o["required"] for o in spec["outputs"]):
        raise EvidenceError("Seed discovery requires a v7 recipe and all seven required outputs.")
    created = runs.create_run(spec_path, runs_dir)
    directory = Path(created["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        if state["status"] == "completed":
            result = runs.inspect_run(directory, verify=True)
            return {**result, "reused": True, "report": artifacts_for(result)["review_report"]}
        if state["status"] == "running":
            runs.transition(directory, "failed", "Restarting interrupted seed reconciliation.")
        runs.transition(directory, "running", "Mapping frozen source evidence to a versioned concept seed and value domains.")
        try:
            definition = lock["definition"]
            docs = {}
            for asset in definition["assets"]:
                if asset["kind"].startswith("seed_") or (asset["kind"] == "taxonomy" and asset["name"] == "source_taxonomy"):
                    docs[asset["name"]] = runs.read_json(directory / asset["path"])
            artifacts = build(docs["source_taxonomy"], docs["catalog"], docs["value_domains"], docs["field_profiles"]["fields"],
                "seeded-" + lock["fingerprint"][:16], definition["seed_binding"], docs.get("link_hints"), docs.get("review"), docs.get("previous_taxonomy"))
            work = directory / "work"
            work.mkdir(exist_ok=True)
            for name, data in sorted(artifacts.items()):
                path = work / (name + ".json")
                runs.atomic_json(path, data)
                runs.record_output(directory, name, path)
            report = work / "review_report.md"
            report.write_text(markdown(artifacts, lock["run_id"]), encoding="utf-8")
            runs.record_output(directory, "review_report", report)
            result = runs.transition(directory, "completed", "Concept/domain proposals and an application-compatible candidate taxonomy saved; review remains required.")
            return {**result, "reused": False, "report": artifacts["review_report"]}
        except BaseException:
            runs.transition(directory, "failed", "Seed reconciliation failed; inspect source lineage, pinned seed versions and review decisions.")
            raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    parser.add_argument("--write-review-template", type=Path)
    parser.add_argument("--publish", action="store_true", help="Save the candidate in Supabase and verify its exact readback.")
    args = parser.parse_args(argv)
    try:
        result = execute(args.spec, args.runs_dir)
        if args.write_review_template:
            with args.write_review_template.open("x", encoding="utf-8") as handle:
                json.dump(make_review_template(artifacts_for(result)), handle, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
                handle.write("\n")
        payload = {k: result[k] for k in ("run_id", "run_dir", "fingerprint", "status", "reused", "outputs", "report")}
        storage_failed = False
        if args.publish:
            from taxonomy_store import publish
            output = next(o for o in result["outputs"] if o["name"] == "taxonomy_candidate")
            try:
                payload["storage"] = publish(Path(result["run_dir"]) / output["path"])
            except (EvidenceError, OSError, ValueError, KeyError, TypeError) as exc:
                payload["storage"] = {"status": "unconfirmed", "round_trip_verified": False, "error": str(exc)}
                storage_failed = True
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 2 if storage_failed else 0
    except (EvidenceError, ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
