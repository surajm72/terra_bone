"""Review hypotheses and known sample dependence before comparing or combining estimates."""

from collections import Counter, defaultdict
from itertools import combinations

import runs
from analysis_config import need
from assessment_metrics import numeric


def register(registry, contexts):
    runs.object_fields(registry, ("schema_version", "areas", "samples", "relationships"), "cohort registry")
    need(registry["schema_version"] == 1 and isinstance(registry["areas"], dict), "Invalid cohort registry.")
    for key, value in registry["areas"].items():
        runs.text_value(key, "research area", identifier=True)
        runs.text_value(value, "area definition")
    samples, scopes, links = {}, {}, {}
    for item in registry["samples"]:
        runs.object_fields(item, ("id", "scopes", "population", "period", "regions", "areas", "evidence"), "sample")
        for k in ("id", "population", "evidence"):
            runs.text_value(item[k], k)
        if item["period"] is not None:
            runs.text_value(item["period"], "period")
        for k in ("scopes", "regions", "areas"):
            runs.strings(item[k], k, nonempty=k == "scopes")
        need(item["id"] not in samples and set(item["areas"]) <= set(registry["areas"]),
             "Duplicate sample or unknown research area.")
        samples[item["id"]] = item
        for scope in item["scopes"]:
            need(scope not in scopes, "One scope cannot map to two samples.")
            scopes[scope] = item["id"]
    need(scopes == {c["scope_id"]: c["sample_id"] for c in contexts}, "Contexts must match the cohort register.")
    for rel in registry["relationships"]:
        runs.object_fields(rel, ("samples", "status", "evidence"), "sample relationship")
        runs.strings(rel["samples"], "samples")
        runs.text_value(rel["evidence"], "overlap evidence")
        key = tuple(sorted(rel["samples"]))
        need(len(key) == 2 and key not in links and set(key) <= set(samples) and
             rel["status"] in ("disjoint", "overlapping", "possible_overlap"), "Invalid sample relationship.")
        links[key] = rel["status"]
    return samples, links


def dependence(rows, links):
    """Unknown across reports is different from evidence of disjoint recruitment."""
    pairs = []
    for a, b in combinations(sorted({r["sample_id"] for r in rows}), 2):
        pairs.append({"samples": [a, b], "status": links.get((a, b), "unreviewed")})
    return {"pairs": pairs, "unresolved": any(p["status"] != "disjoint" for p in pairs)}


def repeat_inventory(rows):
    samples, shared = defaultdict(list), defaultdict(set)
    for row in rows:
        samples[row["sample_id"]].append(row["id"])
        for arm in row["result"].get("arms", []):
            for category in arm["category_ids"]:
                shared[(row["sample_id"], row["x_id"], category)].add(row["id"])
    return {"estimates_by_sample": dict(samples),
            "repeated_arms": [{"sample_id": s, "x_id": x, "category_id": c, "estimate_ids": sorted(ids)}
                               for (s, x, c), ids in sorted(shared.items()) if len(ids) > 1],
            "samples_with_repeated_estimates": sum(len(group) > 1 for group in samples.values())}


def validate_prior(prior, graph):
    need(prior["schema_version"] == 2 and prior["status"] == "untested_prior", "Expected an unfitted prior.")
    nodes = {n["id"] for n in graph["nodes"]}
    need(not nodes.intersection(prior["additional_nodes"]), "Prior node ID already exists.")
    nodes.update(prior["additional_nodes"])
    edges = [(e["source"], e["target"]) for e in graph["edges"]] + [tuple(e) for e in prior["hypotheses"]]
    children = defaultdict(set)
    for x, y in edges:
        need(x in nodes and y in nodes and x != y, "Invalid prior edge.")
        children[x].add(y)
    def descendants(start):
        seen, todo = set(), [start]
        while todo:
            child = todo.pop()
            for n in children[child] - seen:
                seen.add(n)
                todo.append(n)
        return seen
    need(all(n not in descendants(n) for n in nodes), "Prior contains a cycle.")
    ids = set()
    for q in prior["questions"] + prior["future_questions"]:
        target, controls = q["exposure_node"], set(q["priorities"])
        need(q["id"] not in ids and target in nodes and controls and controls <= nodes, "Invalid question or prior node.")
        ids.add(q["id"])
        runs.strings(q["outcome_nodes"], "prior outcomes")
        runs.strings(q["exclude"], "excluded controls", nonempty=False)
        runs.text_value(q["rationale"], "question rationale")
        need(set(q["outcome_nodes"] + q["exclude"]) <= nodes and
             not controls.intersection({target, *q["outcome_nodes"], *q["exclude"]} | descendants(target)),
             "An exposure, outcome, excluded variable or downstream node cannot be a baseline control.")
        need(all(numeric(v) and v > 0 for v in q["priorities"].values()), "Invalid prior weight.")
        if q in prior["questions"]:
            runs.strings(q["x"], "operational exposures")
            need(q["family"] in ("performance", "engagement") and
                 q["purpose"] == ("baseline_diagnostics" if q["design"] == "randomized" else "candidate_confounders"),
                 "Control purpose or family conflicts with the design.")
    return prior


def policy_for(prior, result, design, variables, rule):
    name = variables[result["x_id"]]["name"]
    family = result["measurement"]["outcome_family"]
    found = [q for q in prior["questions"] if name in q["x"] and q["family"] == family and q["design"] == design]
    need(len(found) == 1, "Expected one question prior for " + name + " / " + family + " / " + design)
    question = found[0]
    mappings = {s["id"]: s["variable_ids"] for s in rule["slots"]} if rule else {}
    slots = [{"id": k, "weight": w, "variable_ids": mappings.get(k, [])} for k, w in question["priorities"].items()]
    return question, {"slots": slots, "rationale": question["rationale"]}


def sensitivity(controls):
    slots = controls["slots"]
    return {"equal_weight_measurement": sum(s["measurement"] == "documented" for s in slots) / len(slots),
            "equal_weight_adjustment": sum(s["adjustment"] == "documented" for s in slots) / len(slots),
            "unmapped": [s["id"] for s in slots if not s["variable_ids"]]}


def inventory(rows, registry):
    counts = Counter(tag for row in rows for tag in row["areas"])
    return {"area_estimates": {tag: counts[tag] for tag in registry["areas"]},
            "unclassified_estimates": sum(not r["areas"] for r in rows), **repeat_inventory(rows)}
