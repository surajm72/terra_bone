#!/usr/bin/env python3
"""Review design-specific evidence from a frozen v9 assessment."""

import argparse
import json
import sys
from pathlib import Path

import runs
from analysis_config import need
from assess import artifact, number, table
from storage import EvidenceError
from synthesis_metrics import build
from synthesis_review import BATCH_SIZE, METRICS, prepare_reviews, review


def percent(value):
    return "—" if value is None else "{:.1%}".format(value)


def describe(row, x_name):
    r = row["result"]
    if "estimate" in r:
        a, b = r["arms"]
        effect = r["estimate"]
        unit = effect["unit"]
        if abs(effect["value"]) == 1 and unit in ("percentage points", "errors", "credits", "scale points"):
            unit = unit[:-1]
        value = number(effect["value"], True) + " " + unit
        return a["group"] + " vs " + b["group"], value
    return (x_name + " (+" + str(r["x_increment"]) + ")",
            "r = " + number(r["pearson_r"]) + ", slope " + number(r["slope_per_increment"], True) + " " + r["slope_unit"])


def review_tables(lines, data):
    r = data["readiness"]
    refs, humans = r["reference_results"], r["human_results"]
    lines.extend(["## Validation and sample reuse", "",
        f"The source review verified {data['summary']['verified_flow_counts']} participant and setting counts. "
        f"{len(r['repeated_arms'])} arm categories recur in multiple estimates. "
        "A study count does not supply an outcome denominator.", "",
        f"Source-reference cases matched {refs['passed']} of {refs['total']} "
        f"({refs['matching_fields']} of {refs['fields']} field checks). "
        "These checks cover selected cases. They do not estimate corpus-wide recall.", "",
        (f"Human checks matched {humans['passed']} of {humans['total']}." if humans["total"]
         else "No independent human checks are recorded for this run."), ""])
    for case in refs["cases"]:
        if not case["passed"]:
            lines.append("- **Review needed** — " + case["id"] + " · " +
                         ", ".join(k for k, v in case["fields"].items() if not v["match"]))
    for case in humans["checks"]:
        lines.append("- " + case["field"] + " · " + ("match" if case["match"] else "disagreement") +
                     " · " + case["evidence"])
    lines.extend(["", "### Participant flow and study settings", ""])
    flow = []
    for key, record in r["studies"].items():
        study = data["studies"][key]
        facts = record["flow"]
        pages = sorted({f["evidence"]["page"] for f in record["evidence"]})
        settings = ", ".join(f"{facts[k]} {k}" for k in ("schools", "classrooms", "sections") if k in facts)
        flow.append((study["source_id"] + " " + study["id"], ", ".join(map(str, pages)) or "—",
                     *(facts.get(k, "—") for k in ("entered", "assigned", "analyzed", "lost")),
                     percent(facts.get("loss_fraction")), settings or "—", record["clustering"]))
    table(lines, ["Study", "PDF page", "Entered", "Assigned", "Analyzed", "Lost", "Loss", "Settings", "Cluster adjustment"], flow)
    for key, record in r["studies"].items():
        groups = [name + " " + ", ".join(f"{n} {k}" for k, n in values.items() if k != "loss_fraction")
                  for name, values in record["arms"].items()]
        lines.append("- **" + data["studies"][key]["id"] + "** — " + " · ".join(groups) +
                     ". " + " ".join(record["limitations"]))
    lines.extend(["", "### Cohorts and research areas", "",
                  "The first area is primary. Further tags describe overlap. A common topic does not make two results comparable.", ""])
    table(lines, ["Sample", "Population", "Area tags", "Estimates"], [
        (sid, sample["population"], ", ".join(sample["areas"]) or "Outcome context only",
         len(r["estimates_by_sample"].get(sid, []))) for sid, sample in r["samples"].items()])
    lines.extend(["### Baseline and confounder review", "",
        "Priority weights reflect provisional collection priorities. Equal weights give each domain one vote. "
        "Measured and adjusted coverage count only explicit documentation.", ""])
    groups = {}
    for row in data["estimates"]:
        c = row["confounders"]
        key = (row["sample_id"], row["prior_question"], c["documented_measurement"], c["equal_weight_measurement"],
               c["documented_adjustment"], c["equal_weight_adjustment"])
        groups[key] = groups.get(key, 0) + 1
    table(lines, ["Sample", "Question", "Estimates", "Measured · priority", "Measured · equal",
                  "Adjusted · priority", "Adjusted · equal"],
          [(k[0], k[1], count, *(percent(v) for v in k[2:])) for k, count in groups.items()])
    for q in r["prior"]["questions"]:
        domains = ", ".join(f"{k.replace('_', ' ')} ({w})" for k, w in q["priorities"].items())
        lines.append("- **" + q["id"].replace("_", " ") + "** — " + domains + ". " + q["rationale"])
    lines.append("")


def markdown(data):
    summary = data["summary"]
    rows = data["estimates"]
    labels = {key: v["name"] for key, v in data["variables"].items()}
    lines = ["# Algebra I | Evidence by comparison", "",
        "Run `" + data["run_id"] + "` · Assessment `" + data["assessment_run_id"] + "` · Taxonomy `" + data["taxonomy_version"] + "`", "",
        f"**{len(rows)} estimates** cover {summary['pairs_with_estimates']} of {summary['indexed_pairs']} indexed X/Y pairs. "
        f"{summary['pools']} reviewed pools. {summary['cross_design_pairs']} pairs represented by more than one design. "
        "The analysis keeps designs separate. Causal identification remains unverified.", "",
        "## Evidence inventory", ""]
    table(lines, ["Design", "Question", "Estimates"],
          [(*k.split(":", 1), n) for k, n in summary["by_design_and_question"].items()])
    upstream = data["input_summary"]
    table(lines, ["Diagnostic", "Count"], [
        *[(k.capitalize() + " estimates", n) for k, n in summary["estimates_by_family"].items()],
        ("Distinct samples across all questions", summary["distinct_samples"]),
        ("Comparisons with multiple samples", summary["multiple_sample_bodies"]),
        ("Comparisons with measurable setting distance", summary["with_environment_distance"]),
        ("Arm differences with outcome-specific group sizes", summary.get("outcome_denominator_pairs", upstream["differences_with_group_sizes"])),
        ("Arm differences with intervals", summary.get("contrasts_with_intervals", upstream["differences_with_intervals"])),
        ("Arm differences with descriptive standardization", upstream["descriptive_standardized_differences"]),
        ("Arm differences with Hedges’ g", upstream["differences_with_hedges_g"]),
        ("Estimates with a measured control on the checklist", summary["measured_control_evidence"]),
        ("Estimates with documented adjustment on the checklist", summary["confirmed_adjustment_evidence"]),
        ("Estimates with candidate instrument checks", summary["with_instrument_review"]),
        ("Findings held separately", summary["held_findings"]),
        ("Qualitative reviews", summary["review_packets"]), ("Human reviews", summary["human_reviews"])])
    if "readiness" in data:
        review_tables(lines, data)
    lines.extend(["## Metric overlay", "",
        "Read differences as A minus B. Lower values can be favorable for error counts. "
        "Each row is one estimate. Several rows can share the same participants. "
        "SMD is the descriptive standardized difference. Intervals refer to the raw difference. "
        "A dash means unavailable. Design checks count documented protections. They do not estimate causal probability.", "",
        "Measured and adjusted are the shares of provisional control weight with documentation. "
        "Zero documented does not prove absence. For randomized assignment these are baseline diagnostics. "
        "Adjustment applies to the selected values only. A paper may also report a separate adjusted test.", ""])
    entries = []
    for index, row in enumerate(rows, 1):
        result = row["result"]
        question, value = describe(row, labels[row["x_id"]])
        p = result.get("precision", {})
        ci = p.get("confidence_interval")
        env = data["bodies"][row["body_id"]]["environment"]
        outcome = result["measurement"]["reported_component"] or labels[row["y_id"]]
        checks, controls = row["credibility"], row["confounders"]
        n = " / ".join(str(a["outcome_n"] or "—") for a in result["arms"]) if "arms" in result else result["complete_rows"]
        entries.append((index, row["reference"] if row["study_id"] else row["source_id"], outcome, question, value, n,
                        number(p.get("descriptive_smd"), True), number(ci["lower"]) + " to " + number(ci["upper"]) if ci else "—",
                        percent(env["completeness"]), number(env["mean_distance"]),
                        f"{checks['supported']}/{checks['total']} · {checks['status']}",
                        percent(controls["documented_measurement"]), percent(controls["documented_adjustment"])))
    table(lines, ["#", "Source", "Outcome", "Comparison", "Estimate", "N (A / B or rows)", "SMD", "Interval", "Setting fields",
                  "Distance", "Design checks", "Measured", "Adjusted"], entries)
    lines.extend(["## Settings and follow-up", "",
        "Distance uses only comparable samples with overlapping known context fields. A single sample has no distance. "
        "Sites are not independent effect estimates. Geographic spread does not describe income or other demographics.", ""])
    seen = set()
    for row in rows:
        if row["sample_id"] in seen:
            continue
        seen.add(row["sample_id"])
        note = row["context"]["evidence"]
        geo = row["geography"]
        if geo:
            note += (f" {geo['known_rows']} rows with known districts across {geo['districts']} district codes. "
                     f"{percent(geo['different_district_fraction'])} of distinct row pairs cross districts.")
        attrition = row["credibility"]["diagnostics"]["study_attrition"]
        if attrition is not None:
            note += " Study attrition: " + percent(attrition) + "."
        lines.append("- **" + row["sample_id"] + "** — " + note)
    native = [(i, row["result"]) for i, row in enumerate(rows, 1) if "complete_rows" in row["result"]]
    if native:
        lines.extend(["", "### Row coverage", ""])
        table(lines, ["Row", "Definition of X", "Complete", "Excluded", "Complete share"],
              [(i, data["variables"][r["x_id"]]["definition"], r["complete_rows"],
                ", ".join(f"{k} {n}" for k, n in r["exclusions"].items()) or "0",
                percent(rows[i - 1]["credibility"]["diagnostics"]["complete_fraction"])) for i, r in native])
    for group in data["bodies"].values():
        pool = group["pooled"]
        if pool:
            lines.extend(["", "### Reviewed exploratory estimate · " + group["id"], "",
                f"{number(pool['value'], True)} {pool['unit']} (approximate 95% interval "
                f"{number(pool['normal_95_interval'][0])} to {number(pool['normal_95_interval'][1])}) "
                f"across {group['studies']} studies. Q = {number(pool['Q'])}, τ² = {number(pool['tau_squared'])}, "
                f"I² = {number(pool['I_squared_percent'])}%. " + group["review"]["rationale"]])
            if pool["small_study_count_warning"]:
                lines.append("Few studies contribute. Heterogeneity and interval estimates can be unstable.")
    lines.extend(["", "## Qualitative review", "",
        "Drafts require human verification. References identify the input finding or row segment. "
        "One review can cover multiple components of the same finding. No draft changes a numeric result.", ""])
    for item in data["reviews"].values():
        related = [(i, r) for i, r in enumerate(rows, 1) if r["id"] in item["estimate_ids"]]
        first = related[0][1]
        ref = first["reference"] if first["study_id"] else first["source_id"] + " " + labels[first["y_id"]]
        pages = " · pp. " + ", ".join(map(str, first["source_pages"])) if first["source_pages"] else ""
        notes = item["human"]["notes"] if item["human"] else item["draft"]
        status = "human reviewed" if item["human"] else "OpenAI draft" if item["draft_origin"] == "openai" else "rules draft"
        lines.extend(["### " + ref + pages + " · rows " + ", ".join(str(i) for i, _ in related) + " · " + status, ""])
        checks = first["credibility"]["checks"]
        if first["question"] == "unadjusted_association" or first["result"]["measurement"]["adjustment"] == "unadjusted":
            lines.append("- **Scope** — Only this unadjusted comparison. Separate tests may use controls.")
        for label, values in (("Supported", ("supported",)), ("Concerns", ("concern", "contradicted")), ("Unknown", ("unknown",))):
            names = [k.replace("_", " ") for k, v in checks.items() if v in values]
            if names:
                lines.append("- **" + label + "** — " + ", ".join(names))
        for k in METRICS:
            lines.append("- **" + k.capitalize() + "** — " + notes[k].replace("\n", " "))
        lines.append("")
    lines.extend(["## Held for review", "",
        "These findings lack a matched two-arm difference. They remain available for review.", ""])
    for f in data["unmatched_findings"]:
        lines.append("- " + f["source_finding_id"] + " — " + f["summary"])
    return "\n".join(lines) + "\n"


def calculate(definition, read):
    spec = definition["spec"]
    assets = {a["kind"]: a["path"] for a in definition["assets"]}
    data = runs.parse_json(read(assets["synthesis_input"]))
    facts = runs.parse_json(read(assets["source_support"]))
    documents = {kind[7:]: runs.parse_json(read(path)) for kind, path in assets.items() if kind.startswith("review_")}
    result = build(data, spec["synthesis"], facts, documents)
    return result, read(assets["prompts"]).decode() if spec["model"] else None


def preflight(path):
    lock, snapshots, _ = runs.prepare(path)
    need(lock["definition"]["spec"]["schema_version"] == 10, "Use a v10 recipe.")
    result, _ = calculate(lock["definition"], snapshots.__getitem__)
    spec = lock["definition"]["spec"]
    packets, _, humans = prepare_reviews(result, spec)
    batches = (len(packets) + BATCH_SIZE - 1) // BATCH_SIZE if spec["model"] else 0
    return {"run_id": lock["run_id"], "summary": result["summary"], "model_calls": 0,
            "review_packets": len(packets), "human_reviews": len(humans), "model_batches_before_cache": batches}


def execute(path, runs_dir=None):
    need(runs.validate_spec(runs.read_json(path))["schema_version"] == 10, "Use a v10 synthesis recipe.")
    directory = Path(runs.create_run(path, runs_dir)["run_dir"])
    with runs.locked(directory / ".execution.lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        reused = state["status"] == "completed"
        if reused:
            result = runs.read_json(artifact(directory, state["outputs"], "synthesis"))
        else:
            if state["status"] == "running":
                runs.transition(directory, "failed", "Restarting interrupted review from cached responses.")
            runs.transition(directory, "running", "Assessing evidence within design and comparison.")
            try:
                definition = lock["definition"]
                result, prompt = calculate(definition, lambda name: (directory / name).read_bytes())
                notes = review(result, definition["spec"], prompt, directory)
                result.update(run_id=lock["run_id"], **notes)
                result["summary"]["review_packets"] = len(notes["reviews"])
                result["summary"]["human_reviews"] = sum(not item["review_required"] for item in notes["reviews"].values())
                work = directory / "work"
                work.mkdir(exist_ok=True)
                runs.atomic_json(work / "synthesis.json", result)
                runs.atomic_json(work / "qualitative_reviews.json", notes)
                (work / "review_report.md").write_text(markdown(result), encoding="utf-8")

                for name, filename in (("synthesis", "synthesis.json"), ("qualitative_reviews", "qualitative_reviews.json"),
                                       ("review_report", "review_report.md")):
                    runs.record_output(directory, name, work / filename)
                state = runs.transition(directory, "completed", "Separate comparisons and assessment notes recorded.")
            except BaseException:
                runs.transition(directory, "failed", "Synthesis stopped. Check inputs, review notes and call ledger.")
                raise
        return {"run_id": lock["run_id"], "run_dir": str(directory), "reused": reused,
                "summary": result["summary"], "artifacts": {k: str(artifact(directory, state["outputs"], k))
                    for k in ("synthesis", "qualitative_reviews", "review_report")}}


def lookup(directory, x, y):
    lock, state = runs.load_run(directory)
    need(lock["definition"]["spec"]["schema_version"] == 10 and state["status"] == "completed", "Use a completed synthesis.")
    runs.verify_files(directory, lock, state)
    result = runs.read_json(artifact(directory, state["outputs"], "synthesis"))
    def resolve(name):
        ids = [k for k, v in result["variables"].items() if name in (k, v["name"])]
        need(len(ids) == 1, "Use an exact variable ID or unique name: " + name)
        return ids[0]
    pair_id = (resolve(x), resolve(y))
    pair = next((p for p in result["pairs"] if (p["x_id"], p["y_id"]) == pair_id), None)
    if pair is None:
        return {"status": "no_indexed_evidence"}
    rows = [v for v in result["estimates"] if v["body_id"] in pair["body_ids"]]
    return {"pair": pair, "estimates": rows, "bodies": [result["bodies"][k] for k in pair["body_ids"]],
            "reviews": {r["review_id"]: result["reviews"][r["review_id"]] for r in rows}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    for mode in ("run", "preflight"):
        sub = cmds.add_parser(mode)
        sub.add_argument("spec", type=Path)
        if mode == "run":
            sub.add_argument("--runs-dir", type=Path, default=runs.ROOT / "runs")
    pair = cmds.add_parser("pair")
    pair.add_argument("directory", type=Path)
    pair.add_argument("x")
    pair.add_argument("y")
    args = parser.parse_args(argv)
    try:
        if args.command == "pair":
            result = lookup(args.directory, args.x, args.y)
        elif args.command == "preflight":
            result = preflight(args.spec)
        else:
            result = execute(args.spec, args.runs_dir)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (EvidenceError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
