"""Frozen policy, outcome contexts and validated assessment inputs for synthesis."""

from collections import Counter

import runs
from analysis_config import need
from assessment_metrics import numeric
from assess import artifact


def validate_config(spec):
    cfg = spec["synthesis"]
    fields = ("assessment_run", "dimensions", "contexts", "controls", "reviewed_pools", "human_reviews", "max_model_calls")
    if "readiness" in cfg:
        fields += ("readiness",)
        section = cfg["readiness"]
        runs.object_fields(section, ("evidence", "registry", "prior", "base_graph", "references",
                                     "human_checks", "discoveries"), "readiness")
        need(isinstance(section["discoveries"], list), "Specify the paper discoveries.")
        for ref in section["discoveries"]:
            runs.object_fields(ref, ("path", "fingerprint"), "paper discovery")
            runs.text_value(ref["path"], "paper discovery path")
            need(isinstance(ref["fingerprint"], str) and runs.SHA256.fullmatch(ref["fingerprint"]),
                 "Pin the paper discovery fingerprint.")
    runs.object_fields(cfg, fields, "synthesis")
    parent = cfg["assessment_run"]
    runs.object_fields(parent, ("path", "fingerprint", "sha256"), "assessment run")
    runs.text_value(parent["path"], "assessment path")
    for key in ("fingerprint", "sha256"):
        need(isinstance(parent[key], str) and runs.SHA256.fullmatch(parent[key]), "Pin the assessment run and artifact.")
    need(all(s == {"method": "all", "partition": None} for s in spec["sampling"].values()),
         "Synthesis retains the assessment's sampling.")
    need({o["name"] for o in spec["outputs"] if o["required"]} == {"synthesis", "review_report", "qualitative_reviews"}
         and len(spec["outputs"]) == 3, "Synthesis requires all three outputs.")
    runs.positive_integer(cfg["max_model_calls"], "max_model_calls", minimum=0)
    if spec["model"] is not None:
        model = spec["model"]
        need(model["provider"] == "openai" and len(spec["prompts"]) == 1 and cfg["max_model_calls"] > 0,
             "Model review requires OpenAI, one versioned prompt and a call limit.")
        runs.object_fields(model["parameters"], ("max_output_tokens", "reasoning_effort"), "model parameters")
        runs.positive_integer(model["parameters"]["max_output_tokens"], "max_output_tokens")
        need(model["parameters"]["reasoning_effort"] in ("low", "medium", "high"), "Unknown reasoning effort.")
    else:
        need(not spec["prompts"] and cfg["max_model_calls"] == 0, "Offline review uses no model calls or prompts.")
    for name in ("dimensions", "contexts", "controls", "reviewed_pools", "human_reviews"):
        need(isinstance(cfg[name], list), name + " must be a list.")
    keys = set()
    for dim in cfg["dimensions"]:
        runs.object_fields(dim, ("id", "kind", "weight", "domain"), "environment dimension")
        runs.text_value(dim["id"], "dimension ID", identifier=True)
        need(dim["id"] not in keys and numeric(dim["weight"]) and dim["weight"] > 0, "Duplicate dimension or invalid weight.")
        keys.add(dim["id"])
        domain = dim["domain"]
        if dim["kind"] == "numeric":
            need(isinstance(domain, list) and len(domain) == 2 and all(map(numeric, domain)) and domain[1] > domain[0],
                 "Numeric dimensions need fixed ascending bounds.")
        else:
            need(dim["kind"] in ("categorical", "ordinal"), "Unknown dimension type.")
            runs.strings(domain, "categories")
            need(len(domain) >= 2, "At least two levels required.")

    seen = set()
    for ctx in cfg["contexts"]:
        runs.object_fields(ctx, ("scope_id", "sample_id", "values", "sites", "counts", "district_id", "evidence"), "context")
        for key in ("scope_id", "sample_id", "evidence"):
            runs.text_value(ctx[key], key)
        need(ctx["scope_id"] not in seen, "Repeated context scope.")
        seen.add(ctx["scope_id"])
        need(isinstance(ctx["values"], dict) and set(ctx["values"]) <= keys, "Unknown environment dimension.")
        for dim in cfg["dimensions"]:
            value = ctx["values"].get(dim["id"])
            if value is not None:
                domain = dim["domain"]
                valid = (numeric(value) and domain[0] <= value <= domain[1]) if dim["kind"] == "numeric" else value in domain
                need(valid, "Context value outside dimension domain.")
        if ctx["sites"] is not None:
            runs.positive_integer(ctx["sites"], "site count")
        if ctx["counts"] is not None:
            runs.object_fields(ctx["counts"], ("entered", "analyzed"), "study counts")
            for value in ctx["counts"].values():
                runs.positive_integer(value, "study count")
            need(ctx["counts"]["entered"] >= ctx["counts"]["analyzed"], "Invalid attrition counts.")
    for rule in cfg["controls"]:
        runs.object_fields(rule, ("x_ids", "y_ids", "rationale", "slots"), "control policy")
        runs.strings(rule["x_ids"], "exposures")
        runs.strings(rule["y_ids"], "outcomes", nonempty=False)
        runs.text_value(rule["rationale"], "control rationale")
        need(isinstance(rule["slots"], list) and rule["slots"], "Name the control requirements.")
        ids, used = set(), set()
        for slot in rule["slots"]:
            runs.object_fields(slot, ("id", "weight", "variable_ids"), "control slot")
            runs.text_value(slot["id"], "control ID", identifier=True)
            runs.strings(slot["variable_ids"], "control variables", nonempty=False)
            need(numeric(slot["weight"]) and slot["weight"] > 0 and slot["id"] not in ids
                 and not used.intersection(slot["variable_ids"]), "Invalid weight or duplicated control.")
            ids.add(slot["id"])
            used.update(slot["variable_ids"])


def study_support(dataset, data, contexts):
    """Preserve source facts and aggregate geography only, never school-level rows in review prompts."""
    facts = {}
    for row in dataset["records"]:
        payload = row["payload"]
        if row["kind"] == "study":
            facts[row["id"]] = {"pages": sorted({c["page"] for c in payload["citations"]})}
        elif row["kind"] == "finding":
            facts[row["id"]] = {key: payload["quality"][key]["reason"] for key in ("bias_controls", "analysis_status")}
    geo = {c["scope_id"]: c["district_id"] for c in contexts if c["district_id"] is not None}
    if not geo:
        return facts
    analysis = dataset["analysis"]
    units = {u["id"]: u for u in analysis["units"]}
    by_segment = {}
    for case in analysis["cases"]:
        if case["source_id"] in geo and case["value_status"] == "reported" and numeric(case["value"]):
            by_segment.setdefault(case["segment_id"], []).append(case)
    for a in data["row_associations"]:
        if a["source_id"] not in geo:
            continue
        key = geo[a["source_id"]]
        need(key in data["variables"] and key not in {a["x_id"], a["y_id"]}, "Invalid grouping variable.")
        counts = Counter()
        for case in by_segment.get(a["segment_id"], []):
            fields = {f["variable_id"]: f["value"] for f in units[case["unit_id"]]["features"] if f["status"] == "reported"}
            if numeric(fields.get(a["x_id"])):
                counts[fields.get(key)] += 1
        need(sum(counts.values()) == a["complete_rows"], "Association and grouping denominators differ.")
        missing = counts.pop(None, 0)
        n = sum(counts.values())
        facts[a["id"]] = {"districts": len(counts), "known_rows": n, "unknown_rows": missing,
            "different_district_fraction": 1 - sum(k * (k - 1) for k in counts.values()) / (n * (n - 1)) if n > 1 else None}
    return facts


def freeze_inputs(spec, base, sources, add_asset):
    cfg = spec["synthesis"]
    parent = cfg["assessment_run"]
    directory = (base / parent["path"]).resolve()
    need(directory.is_dir(), "Assessment run not found.")
    with runs.locked(directory / ".lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        definition = lock["definition"]
        need(state["status"] == "completed" and definition["spec"]["schema_version"] == 9 and
             lock["fingerprint"] == parent["fingerprint"], "Use a completed, pinned assessment.")
        need({s["source_id"]: s["sha256"] for s in sources} ==
             {s["source_id"]: s["sha256"] for s in definition["sources"]}, "Assessment sources changed.")
        raw = artifact(directory, state["outputs"], "assessment").read_bytes()
        need(runs.digest_bytes(raw) == parent["sha256"], "Assessment artifact fingerprint mismatch.")
        data = runs.parse_json(raw)
        need(data["kind"] == "evidence_assessment" and data["run_id"] == lock["run_id"], "Unexpected assessment artifact.")
        asset = next(a for a in definition["assets"] if a["kind"] == "assessment_input")
        dataset = runs.read_json(directory / asset["path"])
        need(data["input"]["fingerprint"] == dataset["fingerprint"], "Assessment does not match its analysis dataset.")
        facts = study_support(dataset, data, cfg["contexts"])
        add_asset("synthesis_input", "assessment", parent["sha256"], raw, ".json")
        add_asset("source_support", "facts", asset["sha256"], runs.canonical(facts), ".json")
        add_asset("upstream_lock", lock["run_id"], "1", (directory / "run.lock.json").read_bytes(), ".json")
        add_asset("upstream_state", lock["run_id"], "1", (directory / "state.json").read_bytes(), ".json")
        dependencies = [{"run_id": lock["run_id"], "fingerprint": lock["fingerprint"], "assessment_sha256": parent["sha256"]}]
    if "readiness" in cfg:
        dependencies.extend(freeze_review(cfg["readiness"], base, sources, data, add_asset))
    return dependencies


def freeze_review(section, base, sources, data, add_asset):
    from study_evidence import read_discovery
    hashes = {s["source_id"]: s["sha256"] for s in sources}
    documents, packets, dependencies = {}, {}, []
    for name, ref in section.items():
        if name == "discoveries":
            continue
        runs.object_fields(ref, ("path", "sha256"), "review input")
        runs.text_value(ref["path"], "review path")
        content = runs.local_file(base, ref["path"]).read_bytes()
        need(runs.digest_bytes(content) == ref["sha256"], "Review input changed: " + name)
        documents[name] = runs.parse_json(content)
        runs.no_credentials(documents[name])
        add_asset("review_" + name, name, ref["sha256"], content, ".json")
    need(documents["prior"]["base_graph_sha256"] == section["base_graph"]["sha256"], "Prior graph changed.")
    for ref in section["discoveries"]:
        dependency, incoming = read_discovery((base / ref["path"]).resolve(), ref["fingerprint"])
        dependencies.append(dependency)
        for sid, packet in incoming.items():
            need(sid not in packets and hashes.get(sid) == packet["source_sha256"], "Unexpected or duplicate paper source.")
            packets[sid] = packet
    need({s["source_id"] for s in data["studies"].values()} <= set(packets), "Missing study paper packet.")
    add_asset("review_packets", "papers", "1", runs.canonical(packets), ".json")
    return dependencies
