"""Source-bound qualitative notes, with optional cached model drafts and separate human reviews."""

import runs
from analysis_config import need
from paper_api import cached_response, response_evidence
from paper_records import STRING, obj

METRICS = ("environment", "credibility", "confounders")
BATCH_SIZE = 24


def packet(row, result):
    context = row["context"]
    study = result["studies"].get(row["study_id"], {})
    return {"population": study.get("population"), "design": row["design"], "question": row["question"],
            "x": result["variables"][row["x_id"]]["definition"], "y": result["variables"][row["y_id"]]["definition"],
            "time": row["result"]["measurement"]["time_point"],
            "assignment_unit": study.get("assignment_unit"), "setting": context["values"],
            "sites": context["sites"], "setting_evidence": context["evidence"], "geography": row["geography"],
            "environment": result["bodies"][row["body_id"]]["environment"],
            "checks": row["credibility"]["checks"], "diagnostics": row["credibility"]["diagnostics"],
            **({"candidate_instruments": row["credibility"]["instrument_checks"]}
               if row["credibility"]["instrument_checks"] else {}),
            "design_notes": row["diagnostic_sources"], "limitations": row["limitations"],
            "controls": [{k: s[k] for k in ("id", "measurement", "adjustment")} for s in row["confounders"]["slots"]],
            "adjustment": row["result"]["measurement"]["adjustment"]}


def offline_notes(item):
    environment = item["environment"]
    known = [s["id"] for s in item["controls"] if s["measurement"] == "documented"]
    adjusted = [s["id"] for s in item["controls"] if s["adjustment"] == "documented"]
    population = item["population"] or item["setting_evidence"]
    limitations = item["design_notes"].get("bias_controls") or next(iter(item["limitations"]), "Design review is needed.")
    return {"environment": population + (" Only one sample represents this comparison." if environment["samples"] == 1
              else "Check representation against the target population."),
            "credibility": item["question"].replace("_", " ").capitalize() + ". " + limitations,
            "confounders": ("Measurement documented: " + (", ".join(known) or "none") +
                            ". Adjustment documented: " + (", ".join(adjusted) or "none") + ". " +
                            ("Baseline coverage is diagnostic for randomized assignment." if item["design"] == "randomized"
                             else "Residual confounding remains possible.")) if item["controls"] else "No control policy supplied."}


def validate_notes(notes):
    runs.object_fields(notes, METRICS, "qualitative review")
    for note in notes.values():
        runs.text_value(note, "review note")
        need(len(note) <= 750, "Review note exceeds length limit.")
    runs.no_credentials(notes)


def draft_batch(items, model, prompt, directory, limit):
    # Fixed response keys prevent missing, invented or repeated input IDs.
    keys = {"r" + str(i + 1): checksum for i, checksum in enumerate(items)}
    schema = obj({k: obj({name: STRING for name in METRICS}) for k in keys})
    request = {"model": model["model_id"], "store": False, "stream": True,
        "input": [{"role": "system", "content": prompt},
                  {"role": "user", "content": runs.canonical({k: items[v] for k, v in keys.items()}).decode()}],
        "max_output_tokens": model["parameters"]["max_output_tokens"],
        "reasoning": {"effort": model["parameters"]["reasoning_effort"]},
        "text": {"format": {"type": "json_schema", "name": "study_review", "strict": True, "schema": schema}}}
    response, receipt = cached_response(request, directory, limit)
    notes = response_evidence(response)
    runs.object_fields(notes, keys, "model review keys")
    for value in notes.values():
        validate_notes(value)
    return {v: notes[k] for k, v in keys.items()}, {k: receipt[k] for k in
            ("resolved_model", "request_sha256", "response_sha256", "response_id")}


def prepare_reviews(result, spec):
    cfg = spec["synthesis"]
    packets, refs = {}, {}
    for row in result["estimates"]:
        item = packet(row, result)
        # Narrative review can be shared by components of the exact same reported finding.
        context = row["finding_id"] or row["id"]
        key = runs.digest_bytes(runs.canonical([context, item]))
        row["review_id"] = key
        packets[key] = item
        refs.setdefault(key, []).append(row["id"])
    humans = {}
    for item in cfg["human_reviews"]:
        runs.object_fields(item, ("review_id", "reviewer", "rationale", "notes"), "human review")
        key = item["review_id"]
        need(key in packets and key not in humans, "Stale or duplicate human review.")
        for label in ("reviewer", "rationale"):
            runs.text_value(item[label], label)
        validate_notes(item["notes"])
        humans[key] = item
    if spec["model"]:
        need(len(packets) <= BATCH_SIZE * cfg["max_model_calls"], "Review exceeds call budget. Split the corpus or raise the limit.")
    return packets, refs, humans


def review(result, spec, prompt, directory):
    cfg = spec["synthesis"]
    packets, refs, humans = prepare_reviews(result, spec)
    reviews, keys, receipts = {}, list(packets), []
    for offset in range(0, len(keys), BATCH_SIZE):
        items = {k: packets[k] for k in keys[offset:offset + BATCH_SIZE]}
        if spec["model"]:
            notes, receipt = draft_batch(items, spec["model"], prompt, directory, cfg["max_model_calls"])
            receipts.append(receipt)
        else:
            notes = {k: offline_notes(item) for k, item in items.items()}
            receipt = None
        for key, item in items.items():
            reviews[key] = {"estimate_ids": refs[key], "evidence": item,
                "draft_origin": "openai" if receipt else "rules", "draft": notes[key],
                "request_sha256": receipt["request_sha256"] if receipt else None,
                "human": humans.get(key), "review_required": key not in humans}
    return {"reviews": reviews, "receipts": receipts}
