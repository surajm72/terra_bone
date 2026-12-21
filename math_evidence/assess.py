#!/usr/bin/env python3
"""Assess a frozen analysis dataset, or inspect one X/Y relationship in a completed run."""

import argparse
import json
import sys
from pathlib import Path

import runs
from analysis_config import need
from assessment_model import build_assessment
from storage import EvidenceError


def number(value, signed=False):
    if value is None:
        return "—"
    return format(value, "+.4g" if signed else ".5g")


def table(lines, headers, rows):
    def clean(value):
        return str(value).replace("|", "/").replace("\n", " ").replace("_", " ")
    for row in (headers, ["---"] * len(headers), *rows):
        lines.append("| " + " | ".join(clean(v) for v in row) + " |")
    lines.append("")


def markdown(data):
    s = data["summary"]
    names = {k: v["name"] for k, v in data["variables"].items()}
    findings = {f["id"]: f for f in data["findings"]}
    lines = ["# Algebra I evidence assessment", "",
             "Input: `" + data["input"]["dataset_id"] + "` · Taxonomy: `" + data["taxonomy_version"] + "`", "",
             f"**{s['arm_differences']} group differences** across {s['findings_with_differences']} of "
             f"{s['paper_findings']} paper findings, from {s['study_records']} studies. "
             f"{s['descriptive_standardized_differences']} differences can be expressed in SD units; "
             f"{s['differences_with_intervals']} have intervals. "
             "Multiple results from one experiment are dependent. No effects were pooled or certified causal.", "",
             "## Study coverage", "",
             "Study counts describe different stages of recruitment or analysis. They are not outcome denominators.", ""]
    table(lines, ["Source", "Study", "Design", "Reported N", "Population"],
          [(v["source_id"], v["id"], v["design"], f"{v['sample_size']} ({v['sample_size_kind']})", v["population"])
           for v in data["studies"].values()])
    lines.extend(["## What the evidence supports", "",
        f"- {s['pairs_with_arm_differences']} X–Y pairs have group differences. "
        f"{s['multi_study_strata']} exact comparison groups include multiple studies. "
        "Counting sources or populations does not measure how representative they are.",
        f"- {s['findings_with_covariate_role']} findings name a covariate. "
        f"The input recipe specifies {s['control_requirements']} required controls. "
        "A reported covariate need not be a verified adjustment.",
        f"- {s['differences_with_group_sizes']} differences have both outcome-specific group sizes. "
        f"{s['differences_with_hedges_g']} have a Hedges’ g estimate. "
        "A missing interval is unknown precision, not evidence of no difference.", "",
        "## Differences between assigned groups", "",
        "A minus B on the reported measure. A positive value means higher, which may be worse for errors or difficulty. "
        "The descriptive SD difference divides by the square root of the average arm variance. "
        "It is not a bias-corrected Hedges’ g. A dash indicates unavailable information.", "",
        "Each row is a comparison, not an independent study. An assigned package does not isolate its components. "
        "Page numbers refer to the source PDF. The authors’ statistical conclusions are recorded separately below.", ""])
    rows = []
    for c in data["contrasts"]:
        f = findings[c["finding_id"]]
        left, right = c["arms"]
        e, m = c["estimate"], c["measurement"]
        pages = ", ".join(map(str, sorted(set(left["pages"] + right["pages"]))))
        measure = m["reported_component"] or names[c["y_id"]]
        rows.append((f["source_finding_id"] + " p. " + pages, measure, m["time_point"],
                     f"{left['group']}: {left['value']} vs {right['group']}: {right['value']} ({m['reported_unit']})",
                     number(e["value"], True) + " " + e["unit"],
                     number(c["precision"]["descriptive_smd"], True), m["adjustment"]))
    table(lines, ["Finding", "Outcome", "Time", "A vs B", "A − B", "SD units", "Adjustment"], rows)
    selected = [c for c in data["contrasts"] if c["selection"]]
    if selected:
        lines.extend(["### Choices between presentations", "",
                      "The other presentations remain in the assessment’s source statistics.", ""])
        lines.extend("- " + c["selection"]["rationale"] for c in selected)
        lines.append("")
    if data["row_associations"]:
        lines.extend(["## Descriptive associations", "",
            "Each complete row has equal weight. Slopes are unadjusted differences in Y units per specified increase "
            "in X. No individual-level or causal inference is implied.", ""])
        table(lines, ["Source", "Level", "X", "Y", "Paired rows", "Excluded", "Pearson r", "X increase", "Slope", "Y unit"],
              [(a["source_id"], a["measurement"]["observation_level"], names[a["x_id"]], names[a["y_id"]],
                a["complete_rows"], sum(a["exclusions"].values()), number(a["pearson_r"]), a["x_increment"],
                number(a["slope_per_increment"], True), a["slope_unit"])
               for a in data["row_associations"]])
        lines.extend(dict.fromkeys(a["rationale"] for a in data["row_associations"]))
        lines.append("")
    if data["native_outcomes"]:
        lines.extend(["## Native dataset outcomes", "", "Unweighted summaries of reported numeric rows only.", ""])
        table(lines, ["Source", "Outcome", "Level", "Unit", "Rows", "Used", "Suppressed", "Mean", "Median", "SD"],
              [(o["source_id"], names.get(o["y_id"], "unmapped"), o["measurement"]["observation_level"],
                o["measurement"]["reported_unit"], o["rows"], o["numeric_n"], o["statuses"].get("suppressed", 0),
                number(o["mean"]), number(o["median"]), number(o["sample_sd"])) for o in data["native_outcomes"]])
    lines.extend(["## Reported results and limitations", "",
        "Reported effect sizes and tests refer to the authors’ analyses, which can involve multiple outcomes or adjustments. "
        "They are not tests of the arithmetic above. An unsigned effect size does not indicate which arm scored higher.", ""])
    rows = []
    for f in findings.values():
        effects = [v["label"] + " " + v["operator"] + " " + str(v["value"]) for v in f["statistics"] if v["statistic_type"] == "effect_size"]
        rows.append((f["source_finding_id"], f["summary"], "; ".join(effects) or "—",
                     str(len(f["contrast_ids"])) if f["contrast_ids"] else ", ".join(f["review_issues"]),
                     " ".join(f["limitations"])))
    table(lines, ["Finding", "Authors’ result", "Reported size", "Differences or reason held", "Limitations"], rows)
    lines.extend(["## Review before synthesis", "",
        "- Check which intervention was assigned, missing outcomes, population, measurement, timing and controls. "
        "A covariate or proposed mechanism does not inherit the assigned package’s effect.",
        "- Coverage counts require named control requirements. A missing requirement list has no score.",
        "- Pooling requires compatible contrasts, independent samples or modeled dependence, and suitable uncertainty. "
        "Extraction confidence, p-values and study enrollment cannot substitute for a contrast standard error.", ""])
    return "\n".join(lines)


def inspect_pair(data, x, y):
    def resolve(key):
        candidates = [vid for vid, v in data["variables"].items() if key in (vid, v["name"])]
        need(len(candidates) == 1, "Expected one taxonomy ID or exact variable name for " + key)
        return candidates[0]
    x_id, y_id = resolve(x), resolve(y)
    pair = next((p for p in data["pairs"] if p["x_id"] == x_id and p["y_id"] == y_id), None)
    result = {"x": data["variables"][x_id], "y": data["variables"][y_id], "input": data["input"],
              "status": "no_indexed_evidence" if pair is None else "linked", "pair": pair}
    if pair is None:
        return result
    findings = [f for f in data["findings"] if f["id"] in pair["finding_ids"]]
    rows = [a for a in data["row_associations"] if a["id"] in pair["association_ids"]]
    if not (pair["assigned_finding_ids"] or rows):
        result["status"] = "mention_only"
    result.update(contrasts=[e for e in data["contrasts"] if e["id"] in pair["contrast_ids"]],
                  associations=rows,
                  studies={i: data["studies"][i] for i in pair["study_ids"]},
                  coverage={i: data["coverage"][i] for f in findings + rows for i in f["covariate_profile_ids"]},
                  designs={i: data["designs"][i] for f in findings + rows for i in f["design_profile_ids"]},
                  findings=[f for f in findings if f["id"] in pair["assigned_finding_ids"]],
                  other_mentions=[{"finding_id": f["id"], "role": r["role"], "estimate_attributed": False}
                                  for f in findings for r in f["roles"]
                                  if r["variable_id"] == x_id and f["id"] not in pair["assigned_finding_ids"]])
    return result


def artifact(directory, outputs, name):
    matches = [o for o in outputs if o["name"] == name]
    need(len(matches) == 1, "Expected one registered " + name + " artifact.")
    return runs.contained_file(directory, matches[0]["path"])


def read_assessment(directory):
    lock, state = runs.load_run(directory)
    need(lock["definition"]["spec"]["schema_version"] == 9 and state["status"] == "completed",
         "Use a completed assessment run.")
    runs.verify_files(directory, lock, state)
    return runs.read_json(artifact(directory, state["outputs"], "assessment"))


def execute(spec_path, runs_dir=None):
    spec = runs.validate_spec(runs.read_json(spec_path))
    need(spec["schema_version"] == 9, "Use a v9 assessment recipe.")
    directory = Path(runs.create_run(spec_path, runs_dir)["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        reused = state["status"] == "completed"
        if reused:
            data = runs.read_json(artifact(directory, state["outputs"], "assessment"))
        else:
            if state["status"] == "running":
                runs.transition(directory, "failed", "Restarting interrupted assessment.")
            runs.transition(directory, "running", "Comparing matched arms and assessing source coverage.")
            try:
                definition = lock["definition"]
                asset = next(a for a in definition["assets"] if a["kind"] == "assessment_input")
                dataset = runs.read_json(directory / asset["path"])
                data = build_assessment(dataset, definition["spec"]["assessment"])
                data["run_id"] = lock["run_id"]
                work = directory / "work"
                work.mkdir(exist_ok=True)
                runs.atomic_json(work / "assessment.json", data)
                (work / "review_report.md").write_text(markdown(data), encoding="utf-8")
                runs.record_output(directory, "assessment", work / "assessment.json")
                runs.record_output(directory, "review_report", work / "review_report.md")
                state = runs.transition(directory, "completed", "Descriptive evidence assessed; no pooling or causal certification.")
            except BaseException:
                runs.transition(directory, "failed", "Assessment failed. Check the pinned input and selections.")
                raise
        return {"run_id": lock["run_id"], "run_dir": str(directory), "reused": reused,
                "summary": data["summary"], "input": data["input"],
                "assessment": str(artifact(directory, state["outputs"], "assessment")),
                "report": str(artifact(directory, state["outputs"], "review_report"))}


def main(argv=None):
    command = argparse.ArgumentParser(description=__doc__)
    sub = command.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Assess a pinned analysis run.")
    run.add_argument("spec", type=Path)
    run.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    for mode in ("list", "pair"):
        view = sub.add_parser(mode, help="Inspect " + ("one X/Y pair by variable names or IDs." if mode == "pair" else "available X/Y pairs."))
        view.add_argument("run", type=Path)
        if mode == "pair":
            view.add_argument("x")
            view.add_argument("y")
    args = command.parse_args(argv)
    try:
        if args.command == "run":
            result = execute(args.spec, args.runs_dir)
        else:
            data = read_assessment(args.run)
            if args.command == "pair":
                result = inspect_pair(data, args.x, args.y)
            else:
                result = [{"x": data["variables"][p["x_id"]]["name"], "y": data["variables"][p["y_id"]]["name"],
                           "x_id": p["x_id"], "y_id": p["y_id"], "roles": p["roles"], **p["volume"]} for p in data["pairs"]]
        print(json.dumps(result, indent=2, allow_nan=False))
    except (EvidenceError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
