"""Locate statistical evidence in frozen paper packets and verify explicitly scoped values."""

import argparse
import json
import re
from pathlib import Path

import runs
from analysis_config import need
from assessment_metrics import numeric
from paper_reader import check_number
from storage import EvidenceError

PATTERNS = {
    "participant_counts": r"\bn\s*=\s*\d|\b[\d,]+ (?:students|participants|pupils|subjects|children|freshmen)|final sample|assigned to|randomly assigned",
    "attrition": r"attrition|drop(?:ped|out)|withdraw|lost to follow|excluded from|missing data|did not complete|persisted",
    "uncertainty": r"\b(?:CI|SE|S\.E\.)\b|confidence (?:interval|limits)|standard error",
    "dependence": r"cluster|multilevel|hierarchical|intraclass|random intercept|nest(?:ed|ing)|classrooms?|sections?|schools?",
}
NUMBER = r"[-+−]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)"
SCALARS = {
    "reported_n": re.compile(r"\bn\s*[=:]\s*([\d,]+)", re.I),
    "standard_error": re.compile(r"\b(?:SE|standard error)\s*[=:]?\s*(" + NUMBER + ")", re.I),
    "interval": re.compile(r"(?:(\d+(?:\.\d+)?)\s*%\s*)?\b(?:CI|confidence interval)\s*[=:]?\s*[\[(]?\s*("
                           + NUMBER + r")\s*(?:,|to|–)\s*(" + NUMBER + ")", re.I),
}


def candidates(line):
    values = []
    for kind, pattern in SCALARS.items():
        for match in pattern.finditer(line):
            fields = ("level_percent", "lower", "upper") if kind == "interval" else ("value",)
            values.append({"kind": kind, "quote": match.group(), "status": "unlinked",
                           **{k: float(v.replace(",", "").replace("−", "-")) if v else None
                              for k, v in zip(fields, match.groups())}})
    return values


def candidate_lines(packet):
    """High recall locator only. Do not assign a number to an arm from proximity."""
    for page in packet["pages"]:
        lines = page["text"].splitlines()
        for i, line in enumerate(lines):
            tags = [k for k, pattern in PATTERNS.items() if re.search(pattern, line, re.I)]
            found = candidates(line)
            if tags or found:
                yield {"page": page["page"], "line": i + 1, "tags": tags,
                       "candidates": found,
                       "text": " ".join(lines[max(0, i-1):i+2])}


def read_discovery(directory, fingerprint=None):
    directory = Path(directory)
    need(directory.is_dir(), "Missing paper discovery.")
    with runs.locked(directory / ".lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        need(lock["definition"]["spec"]["schema_version"] == 3 and state["status"] == "completed"
             and (fingerprint is None or lock["fingerprint"] == fingerprint), "Use a completed, pinned paper discovery.")
        packets = {}
        for entry in state["outputs"]:
            if entry["name"] != "paper_packets" or not entry["path"].endswith(".json"):
                continue
            item = runs.read_json(runs.contained_file(directory, entry["path"]))
            need(item["source_id"] not in packets, "Ambiguous paper packet.")
            packets[item["source_id"]] = item
        need({k: v["source_sha256"] for k, v in packets.items()} ==
             {s["source_id"]: s["sha256"] for s in lock["definition"]["sources"]}, "Incomplete paper packet inventory.")
        return {"run_id": lock["run_id"], "fingerprint": lock["fingerprint"]}, packets


def checked_value(item, packet, count=False):
    """Verify a numeric value against its own page and short quotation."""
    runs.object_fields(item, ("page", "quote", "value"), "statistical evidence")
    value = item["value"]
    need(numeric(value), "The cited value must be a finite number.")
    if count:
        runs.positive_integer(value, "observed count", minimum=0)
    check_number(value, [item], packet)
    return value


def counts(study, evidence, packet):
    runs.object_fields(evidence, ("study_id", "facts", "clustering", "limitations"), "study evidence")
    runs.strings(evidence["limitations"], "study limitations", nonempty=False)
    need(evidence["clustering"] in {"accounted_for", "not_accounted_for", "not_reported", "not_applicable"},
         "Specify cluster handling separately from the assignment unit.")
    rows, arms, groups = {}, {}, {}
    for fact in evidence["facts"]:
        runs.object_fields(fact, ("field", "arm", "evidence"), "flow fact")
        field, arm = fact["field"], fact["arm"]
        need(field in {"entered", "assigned", "analyzed", "lost", "schools", "classrooms", "sections"},
             "Unsupported count scope.")
        bucket = rows
        if arm is not None:
            runs.text_value(arm, "arm label")
            need(field in {"assigned", "analyzed", "lost"}, "Only arm-specific flow counts can name a group.")
            bucket = arms.setdefault(arm, {})
        need(field not in bucket, "Duplicate count. Reconcile conflicting reports before use.")
        value = checked_value(fact["evidence"], packet, True)
        need(value > 0 or field == "lost", "Only losses can be zero.")
        bucket[field] = value
    base = {"randomized": "assigned", "analyzed": "analyzed"}.get(study["sample_size_kind"])
    if base and base in rows:
        need(rows[base] == study["sample_size"], "Study count conflicts with the frozen assessment.")
    for field in ("assigned", "analyzed", "lost"):
        if field in rows:
            total = sum(a.get(field, 0) for a in arms.values())
            need(total <= rows[field], "Arm counts exceed the study total. Do not include overlapping subtotals.")
            if total:
                groups[field] = {"reported": total, "unallocated": rows[field] - total}
    for item in [rows, *arms.values()]:
        initial = item.get("assigned", item.get("entered"))
        if initial is not None and "analyzed" in item:
            loss = initial - item["analyzed"]
            need(loss >= 0 and loss == item.get("lost", loss), "Inconsistent participant flow.")
            item["loss_fraction"] = loss / initial
    return {"flow": rows, "arms": arms, "arm_totals": groups, "clustering": evidence["clustering"],
            "limitations": evidence["limitations"], "evidence": evidence["facts"]}


def attach_precision(result, record, packet):
    """Only the exact selected, ordered contrast can receive additional outcome or precision evidence."""
    runs.object_fields(record, ("contrast_id", "arm_ids", "unit", "outcome_ns", "se", "interval",
                                "adjustment", "rationale"), "contrast supplement")
    runs.text_value(record["rationale"], "precision rationale")
    need(record["contrast_id"] == result["id"] and record["arm_ids"] == result["arm_ids"] and
         record["unit"] == result["estimate"]["unit"] and
         record["adjustment"] == result["measurement"]["adjustment"], "Wrong contrast, order, unit or adjustment.")
    ns = record["outcome_ns"]
    need(isinstance(ns, list) and len(ns) == 2, "Provide two outcome counts in contrast order or nulls.")
    p = result["precision"]
    for arm, item in zip(result["arms"], ns):
        if item is None:
            continue
        n = checked_value(item, packet, True)
        need(n > 0 and arm["outcome_n"] in (None, n), "Conflicting outcome denominator.")
        arm["outcome_n"] = n
    if record["se"] is not None:
        se = checked_value(record["se"], packet)
        need(se > 0 and p["standard_error"] in (None, se), "Conflicting or invalid contrast SE.")
        p.update(standard_error=se, status="verified_reported_se")
        if p["confidence_interval"] is None and record["interval"] is None:
            effect = result["estimate"]["value"]
            p["confidence_interval"] = {"lower": effect - 1.96 * se, "upper": effect + 1.96 * se,
                                        "level": .95, "method": "normal_from_contrast_se"}
    if record["interval"] is not None:
        ci = record["interval"]
        runs.object_fields(ci, ("lower", "upper", "level_percent"), "reported interval")
        lo, hi = [checked_value(ci[k], packet) for k in ("lower", "upper")]
        level = checked_value(ci["level_percent"], packet) if ci["level_percent"] else None
        need(lo <= result["estimate"]["value"] <= hi and lo < hi and (level is None or 0 < level < 100),
             "Invalid reported interval or confidence level.")
        old = p["confidence_interval"]
        need(not old or (old["lower"], old["upper"]) == (lo, hi) and old["level"] in (None, level),
             "Reported interval disagrees with existing precision. Review separately.")
        p.update(confidence_interval={"lower": lo, "upper": hi, "level": level / 100 if level else None,
                                      "method": "reported"}, status="verified_reported_interval")
    result["supplement"] = record
    if all(a["outcome_n"] for a in result["arms"]):
        result["review_issues"] = [x for x in result["review_issues"] if x != "missing_outcome_group_sizes"]
    if p["confidence_interval"] is not None:
        result["review_issues"] = [x for x in result["review_issues"] if x != "no_linked_contrast_precision"]


def extract(data, review, packets):
    runs.object_fields(review, ("schema_version", "reviewer", "source_hashes", "studies", "contrasts"), "statistics review")
    need(review["schema_version"] == 1 and review["source_hashes"] ==
         {k: v["source_sha256"] for k, v in packets.items()}, "Statistical review source hashes changed.")
    runs.text_value(review["reviewer"], "statistical reviewer")
    output = {}
    for entry in review["studies"]:
        sid = entry["study_id"]
        need(sid in data["studies"] and sid not in output, "Unknown or duplicate study in review.")
        study = data["studies"][sid]
        output[sid] = counts(study, entry, packets[study["source_id"]])
    need(set(output) == set(data["studies"]), "Each study needs a flow and clustering review.")
    contrasts = {r["id"]: r for r in data["contrasts"]}
    for entry in review["contrasts"]:
        need(entry["contrast_id"] in contrasts, "Unknown or duplicate contrast supplement.")
        result = contrasts.pop(entry["contrast_id"])
        attach_precision(result, entry, packets[result["source_id"]])
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("discovery", type=Path)
    args = parser.parse_args()
    try:
        _, sources = read_discovery(args.discovery)
        print(json.dumps({s: list(candidate_lines(v)) for s, v in sources.items()}, indent=2))
    except (EvidenceError, OSError) as exc:
        parser.error(str(exc))
