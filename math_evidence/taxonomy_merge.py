"""Evidence-linked source-taxonomy reconciliation; no model calls or value conversions."""

import copy
import difflib
import itertools
import re
from collections import Counter

import runs
from storage import EvidenceError
from taxonomy import compatible, label_key, stable_id, validate_taxonomy


POLICY = "exact-context-v1"
DIMENSIONS = ("construct", "instrument", "scoring", "population", "timing", "aggregation", "scope")
CONTEXT_KEYS = {
    "construct": ("construct", "concept"),
    "instrument": ("instrument", "identifier_system"),
    "scoring": ("scoring", "statistic"),
    "population": ("population",),
    "timing": ("timing", "timepoint", "administration"),
    "aggregation": ("aggregation",),
}
ACTIONS = {"merge", "related", "different", "defer"}


def need(condition, message):
    if not condition:
        raise EvidenceError(message)


def norm(value):
    """Normalize spelling only; numbers, qualifiers and semantics stay distinct."""
    if isinstance(value, str):
        return label_key(value)
    if isinstance(value, list):
        return [norm(v) for v in value]
    if isinstance(value, dict):
        return {k: norm(v) for k, v in value.items()}
    return value


def pair_key(a, b):
    return tuple(sorted((a, b)))


def validate_merge_config(spec):
    config = spec["reconciliation"]
    runs.object_fields(config, ("discovery_runs", "review"), "reconciliation")
    need(spec["mode"] == "reconciliation" and spec["model"] is None and not spec["prompts"],
         "Reconciliation is deterministic: use reconciliation mode, model: null and prompts: [].")
    need(all(p == {"method": "all", "partition": None} for p in spec["sampling"].values()),
         "Reconciliation reuses upstream sampling; it cannot select a new sample.")
    need(isinstance(config["discovery_runs"], list) and config["discovery_runs"],
         "Pin at least one completed discovery run.")
    seen = set()
    for ref in config["discovery_runs"]:
        runs.object_fields(ref, ("path", "fingerprint"), "discovery run")
        runs.text_value(ref["path"], "discovery run path")
        need(isinstance(ref["fingerprint"], str) and runs.SHA256.fullmatch(ref["fingerprint"]),
             "Pin a discovery run's full fingerprint.")
        need(ref["fingerprint"] not in seen, "Duplicate discovery inputs are not allowed.")
        seen.add(ref["fingerprint"])
    if config["review"] is not None:
        runs.object_fields(config["review"], ("path", "sha256"), "reconciliation review")
        runs.text_value(config["review"]["path"], "review path")
        need(isinstance(config["review"]["sha256"], str) and runs.SHA256.fullmatch(config["review"]["sha256"]),
             "Pin the review file's SHA-256.")


def validate_review(review):
    runs.object_fields(review, ("schema_version", "context_annotations", "decisions"), "merge review")
    need(type(review["schema_version"]) is int and review["schema_version"] == 1, "Unsupported merge review schema.")
    need(isinstance(review["context_annotations"], list) and isinstance(review["decisions"], list),
         "Review annotations and decisions must be lists.")
    annotated, pairs = set(), set()
    for annotation in review["context_annotations"]:
        runs.object_fields(annotation, ("member_id", "context", "reviewer", "rationale", "evidence_refs"), "context annotation")
        for k in ("member_id", "reviewer", "rationale"):
            runs.text_value(annotation[k], "annotation " + k)
        need(norm(annotation["reviewer"]) != "unreviewed", "Context annotations require an identified reviewer.")
        need(annotation["member_id"] not in annotated, "Combine context annotations for the same member.")
        annotated.add(annotation["member_id"])
        need(isinstance(annotation["context"], dict) and annotation["context"] and
             set(annotation["context"]) <= set(DIMENSIONS), "Unknown or empty identity-context annotation.")
        runs.strings(annotation["evidence_refs"], "annotation evidence")
        for value in annotation["context"].values():
            runs.object_fields(value, ("status", "value"), "context value")
            need(value["status"] in {"known", "not_applicable"}, "Annotations must supply supported context, not unknowns.")
            need((value["status"] == "known" and isinstance(value["value"], str) and value["value"].strip()) or
                 (value["status"] == "not_applicable" and value["value"] is None), "Invalid annotated context value.")
    for decision in review["decisions"]:
        runs.object_fields(decision, ("members", "action", "reviewer", "rationale", "evidence_refs", "category_pairs"), "merge decision")
        runs.strings(decision["members"], "decision members")
        need(len(decision["members"]) == 2, "Decisions compare exactly two distinct source members.")
        key = pair_key(*decision["members"])
        need(key not in pairs and decision["action"] in ACTIONS, "Duplicate pair or unknown merge decision.")
        pairs.add(key)
        for k in ("reviewer", "rationale"):
            runs.text_value(decision[k], "decision " + k)
        need(decision["action"] == "defer" or norm(decision["reviewer"]) != "unreviewed",
             "Accepted decisions require an identified reviewer.")
        runs.strings(decision["evidence_refs"], "decision evidence")
        need(isinstance(decision["category_pairs"], list), "Category pairs must be a list.")
        for cp in decision["category_pairs"]:
            runs.object_fields(cp, ("left", "right"), "category pair")
            runs.text_value(cp["left"], "left category")
            runs.text_value(cp["right"], "right category")
        need(decision["action"] == "merge" or not decision["category_pairs"],
             "Only merge decisions can map categories.")
    return review


def freeze_inputs(spec, base, selected, add_asset):
    """Verify registered upstream artifacts before snapshotting them into a run."""
    result, covered = [], set()
    wanted = {s["source_id"]: s for s in selected}
    for ref in spec["reconciliation"]["discovery_runs"]:
        directory = (base / ref["path"]).resolve()
        need(directory.is_dir(), "A pinned discovery directory is missing.")
        with runs.locked(directory / ".lock"):
            lock, state = runs.load_run(directory)
            runs.verify_files(directory, lock, state)
            upstream = lock["definition"]
            need(lock["fingerprint"] == ref["fingerprint"] and state["status"] == "completed" and
                 upstream["spec"]["schema_version"] in (2, 3) and upstream["spec"]["mode"] == "discovery",
                 "Reconciliation requires completed v2/v3 discoveries with matching fingerprints.")
            chosen = {}
            for artifact in state["outputs"]:
                if artifact["name"] in {"taxonomy_candidate", "source_mappings", "field_profiles"} and artifact["path"].endswith(".json"):
                    chosen[(artifact["name"], artifact["path"].split("/")[-1])] = artifact
            outputs = []
            expected = {"taxonomy_candidate", "source_mappings"} | ({"field_profiles"} if upstream["spec"]["schema_version"] == 2 else set())
            need(Counter(a["name"] for a in chosen.values()) == Counter({k: 1 for k in expected}),
                 "A discovery must supply one current taxonomy, mapping and (for datasets) field-profile artifact.")
            ids = []
            for source in upstream["sources"]:
                sid = source["source_id"]
                if sid not in wanted:
                    continue
                need(sid not in covered and source["sha256"] == wanted[sid]["sha256"],
                     "Selected sources need one discovery each and matching raw-source hashes.")
                covered.add(sid)
                ids.append(sid)
            need(ids, "A pinned discovery contains no selected sources.")
            for (role, filename), artifact in sorted(chosen.items()):
                content = runs.contained_file(directory, artifact["path"]).read_bytes()
                asset = add_asset("reconciliation_input", filename, lock["run_id"], content, ".json")
                outputs.append({"role": role, "path": asset["path"], "sha256": asset["sha256"]})
            add_asset("upstream_lock", lock["run_id"], "1", (directory / "run.lock.json").read_bytes(), ".json")
            add_asset("upstream_state", lock["run_id"], "1", (directory / "state.json").read_bytes(), ".json")
            result.append({"run_id": lock["run_id"], "fingerprint": lock["fingerprint"],
                           "source_ids": sorted(ids), "outputs": outputs})
    need(covered == set(wanted), "Pinned discoveries must cover exactly the selected reconciliation sources.")
    return result


def cell(value, refs, basis="source_context"):
    return {"status": "known" if value is not None else "unknown", "value": value,
            "evidence_refs": sorted(refs), "basis": basis}


def source_context(variable, field_ids):
    raw = variable["measurement_context"]
    context = {}
    for dimension, names in CONTEXT_KEYS.items():
        values = [raw[k] for k in names if isinstance(raw.get(k), str) and raw[k].strip()]
        # Conflicting structured synonyms cannot silently select the first value.
        value = values[0] if values and all(norm(v) == norm(values[0]) for v in values) else None
        context[dimension] = cell(value, field_ids)
    context["scope"] = cell(raw.get("description", "{}"), field_ids)
    recognized = {"source_scope", "description"} | {k for names in CONTEXT_KEYS.values() for k in names}
    qualifiers = {k: v for k, v in raw.items() if k not in recognized}
    return {"dimensions": context, "qualifiers": qualifiers}


def local_members(bundles, sources):
    members, locals_out = [], []
    selected = {s["source_id"]: s for s in sources}
    for bundle in sorted(bundles, key=lambda b: b["run_id"]):
        tax = validate_taxonomy(bundle["taxonomy"])
        need(tax["schema_version"] in (1, 2), "Use source discoveries, not an already reconciled taxonomy, as merge inputs.")
        variables = {v["id"]: v for v in tax["variables"]}
        fields = bundle["fields"]
        need(len({p["id"] for p in fields}) == len(fields), "Discovery field IDs must be unique.")
        mappings = bundle["mappings"]["mappings"]
        need(len({m["field_id"] for m in mappings}) == len(mappings), "Discovery field mappings must be unique.")
        by_field = {m["field_id"]: m for m in mappings}
        for sid in sorted(bundle["source_ids"]):
            groups = {}
            for profile in fields:
                if profile["source_id"] != sid:
                    continue
                need(profile["source_sha256"] == selected[sid]["sha256"], "A discovery field has stale source provenance.")
                mapping = by_field.get(profile["id"])
                need(mapping is not None and mapping["source_id"] == sid, "A source field needs its own discovery mapping.")
                vid = mapping["variable_id"]
                need(vid in variables, "Resolve unmapped discovery fields before reconciliation; no fields may disappear.")
                groups.setdefault(vid, []).append(profile)
            need(groups, "A selected source has no discovered variables.")
            local_variables, ids = [], []
            for vid, profiles in sorted(groups.items()):
                variable = copy.deepcopy(variables[vid])
                variable.setdefault("evidence_support", [])
                field_ids = sorted(p["id"] for p in profiles)
                variable["evidence_refs"] = field_ids
                variable["aliases"] = [a for a in variable["aliases"] if a["source_id"] in (None, sid)]
                variable["evidence_support"] = [s for s in variable["evidence_support"] if s["source_id"] == sid]
                for category in variable["categories"]:
                    category["aliases"] = [a for a in category["aliases"] if a["source_id"] in (None, sid)]
                # Preserve the source's definitions, even if the discovery base
                # already had matching labels from another source.
                for p in profiles:
                    need(compatible(variable, p), "A source definition disagrees with its discovery field type, unit or context.")
                definitions = {norm(p["definition"]) for p in profiles}
                need(len(definitions) == 1, "One source variable has conflicting field definitions; resolve that discovery first.")
                variable["definition"] = profiles[0]["definition"]
                for key in ("data_type", "role", "unit", "unit_status", "outcome_family"):
                    values = {runs.canonical(p[key]) for p in profiles}
                    need(len(values) == 1, "One source variable has conflicting field properties: " + key)
                    variable[key] = copy.deepcopy(profiles[0][key])
                variable["observation_levels"] = sorted({p["observation_level"] for p in profiles})
                variable["record_kinds"] = sorted({p["record_kind"] for p in profiles})
                mid = stable_id("member_", [bundle["run_id"], sid, vid])
                member = {"id": mid, "source_id": sid, "source_sha256": selected[sid]["sha256"],
                          "input_run_id": bundle["run_id"], "input_fingerprint": bundle["fingerprint"],
                          "source_variable_id": vid, "field_ids": field_ids, "variable": variable,
                          "field_evidence": [{k: p[k] for k in ("id", "label", "definition", "measurement_context", "citations",
                                             "table", "column", "header_row") if k in p} for p in sorted(profiles, key=lambda p: p["id"])],
                          "identity_context": source_context(variable, field_ids),
                          "category_domain_complete": all(p["observed_values_complete"] for p in profiles)}
                members.append(member)
                local_variables.append(copy.deepcopy(variable))
                ids.append(mid)
            local_tax = {"schema_version": 2, "taxonomy_id": tax["taxonomy_id"], "version": "source-" + stable_id("", [bundle["run_id"], sid])[:16],
                         "status": "candidate", "base_version": tax["version"], "outcome_families": tax["outcome_families"],
                         "variables": local_variables}
            validate_taxonomy(local_tax)
            locals_out.append({"source_id": sid, "source_sha256": selected[sid]["sha256"],
                               "input_run_id": bundle["run_id"], "member_ids": ids, "taxonomy": local_tax})
    need(len({m["id"] for m in members}) == len(members), "Duplicate source taxonomy members.")
    return sorted(members, key=lambda m: m["id"]), locals_out


def annotate(members, review):
    lookup = {m["id"]: m for m in members}
    for annotation in review["context_annotations"]:
        need(annotation["member_id"] in lookup, "A context annotation references a missing source member.")
        member = lookup[annotation["member_id"]]
        need(set(annotation["evidence_refs"]) <= set(member["field_ids"]), "Context evidence must reference this member's source fields.")
        for dim, value in annotation["context"].items():
            old = member["identity_context"]["dimensions"][dim]
            # Construct/scope may be explicitly interpreted by a reviewer.
            # Known measurement facts require a corrected discovery, not a
            # contradictory annotation hidden inside a merge decision.
            need(dim in {"construct", "scope"} or old["status"] == "unknown" or
                 (old["status"] == value["status"] and norm(old["value"]) == norm(value["value"])),
                 "Context annotations cannot overwrite a reported measurement fact: " + dim)
            member["identity_context"]["dimensions"][dim] = {**value, "basis": "reviewed_annotation",
                "evidence_refs": sorted(annotation["evidence_refs"]), "reviewer": annotation["reviewer"],
                "rationale": annotation["rationale"]}


def category_alignment(left, right, explicit=()):
    a, b = left["variable"], right["variable"]
    issues, pairs = [], []
    if a["data_type"] not in {"categorical", "ordinal"} or b["data_type"] not in {"categorical", "ordinal"}:
        return (["category_pairs_on_non_categorical_variable"] if explicit else []), pairs
    if not left["category_domain_complete"] or not right["category_domain_complete"]:
        issues.append("incomplete_category_domain")
    if not a["categories"] or len(a["categories"]) != len(b["categories"]):
        issues.append("different_or_empty_category_domains")
    ac, bc = {c["id"]: c for c in a["categories"]}, {c["id"]: c for c in b["categories"]}
    overrides = {}
    for p in explicit:
        need(p["left"] in ac and p["right"] in bc and p["left"] not in overrides,
             "Explicit category pairs must reference unique categories in their respective members.")
        overrides[p["left"]] = p["right"]
    used = set()
    for cid, category in sorted(ac.items()):
        if cid in overrides:
            matches = [bc[overrides[cid]]]
        else:
            labels = {label_key(category["label"])} | {label_key(x["label"]) for x in category["aliases"]}
            matches = [c for c in bc.values() if labels & ({label_key(c["label"])} | {label_key(x["label"]) for x in c["aliases"]})]
        if len(matches) != 1 or matches[0]["id"] in used:
            issues.append("ambiguous_or_unmatched_category:" + cid)
            continue
        target = matches[0]
        used.add(target["id"])
        pairs.append({"left": cid, "right": target["id"]})
        if a["data_type"] == "ordinal" and (category["order"] is None or target["order"] is None or category["order"] != target["order"]):
            issues.append("conflicting_or_unknown_category_order:" + cid)
    if used != set(bc):
        issues.append("unmatched_target_categories")
    return sorted(set(issues)), pairs


def compare(left, right, category_pairs=()):
    a, b = left["variable"], right["variable"]
    blockers = []
    for key in ("data_type", "role", "unit", "unit_status", "outcome_family"):
        matches = a[key] == b[key] if key == "unit" else norm(a[key]) == norm(b[key])
        if not matches:
            blockers.append("different_" + key)
    if a["data_type"] == "unresolved" or b["data_type"] == "unresolved":
        blockers.append("unresolved_data_type")
    if a["role"] == "unknown" or b["role"] == "unknown":
        blockers.append("unknown_variable_role")
    if "unknown" in (a["unit_status"], b["unit_status"]):
        blockers.append("unknown_unit")
    for key in ("observation_levels", "record_kinds"):
        if sorted(norm(a[key])) != sorted(norm(b[key])):
            blockers.append("different_" + key)
    comparisons = {}
    for dim in DIMENSIONS:
        ca, cb = (m["identity_context"]["dimensions"][dim] for m in (left, right))
        match = ca["status"] != "unknown" and ca["status"] == cb["status"] and norm(ca["value"]) == norm(cb["value"])
        comparisons[dim] = {"left": ca, "right": cb, "matches": match}
        if not match:
            blockers.append(("unknown_context:" if "unknown" in (ca["status"], cb["status"]) else "different_context:") + dim)
    if norm(left["identity_context"]["qualifiers"]) != norm(right["identity_context"]["qualifiers"]):
        blockers.append("different_measurement_qualifiers")
    issues, pairs = category_alignment(left, right, category_pairs)
    blockers.extend(issues)
    specific = all("requires review" not in norm(v["definition"]) for v in (a, b))
    exact_definition = specific and norm(a["definition"]) == norm(b["definition"])
    return {"blockers": sorted(set(blockers)), "context_comparison": comparisons,
            "exact_definition": exact_definition, "category_pairs": pairs}


def labels(member):
    v = member["variable"]
    return {label_key(v["name"], True)} | {label_key(a["label"], True) for a in v["aliases"]}


def similar(left, right):
    la, lb = labels(left), labels(right)
    if la & lb:
        return "matching_label_or_alias"
    a, b = (m["identity_context"]["dimensions"]["construct"] for m in (left, right))
    if a["status"] == b["status"] == "known" and norm(a["value"]) == norm(b["value"]):
        return "matching_construct_review_only"
    for a, b in itertools.product(la, lb):
        ta, tb = set(re.findall(r"[a-z0-9]+", a)), set(re.findall(r"[a-z0-9]+", b))
        shared = ta & tb - {"the", "of", "in", "and", "at", "a", "or", "for"}
        if len(shared) >= 2 and difflib.SequenceMatcher(None, a, b).ratio() >= .78:
            return "similar_label_review_only"
    return None


def components(members, edges, blocked):
    """Check the entire equivalence group, including transitive category aliases."""
    parent = {m["id"]: m["id"] for m in members}
    cats = {(m["id"], c["id"]): (m["id"], c["id"]) for m in members for c in m["variable"]["categories"]}

    def find(p, x):
        while p[x] != x:
            x = p[x]
        return x

    def union(p, a, b):
        a, b = find(p, a), find(p, b)
        p[max(a, b)] = min(a, b)

    for edge in edges:
        a, b = edge["members"]
        union(parent, a, b)
        for cp in edge["category_pairs"]:
            union(cats, (a, cp["left"]), (b, cp["right"]))
    need(all(find(parent, a) != find(parent, b) for a, b in blocked),
         "Merge decisions conflict transitively with a related, different or deferred pair.")
    for m in members:
        roots = [find(cats, (m["id"], c["id"])) for c in m["variable"]["categories"]]
        need(len(roots) == len(set(roots)), "Transitive category mappings collapse distinct values from the same source.")
    groups = {}
    for mid in parent:
        groups.setdefault(find(parent, mid), []).append(mid)
    category_roots = {key: find(cats, key) for key in cats}
    return sorted((sorted(g) for g in groups.values())), category_roots


def combine_variable(group, lookup, category_roots, reserved):
    ordered = sorted((lookup[mid] for mid in group), key=lambda m: (m["source_variable_id"], m["id"]))
    first = ordered[0]
    variable = copy.deepcopy(first["variable"])
    desired = first["source_variable_id"]
    variable["id"] = desired if desired not in reserved else stable_id("var_", ["reconciled", group])
    need(variable["id"] not in reserved, "Canonical variable identifier collision.")
    reserved.add(variable["id"])
    if len(group) > 1:
        variable["measurement_context"] = {
            "identity": {k: {f: first["identity_context"]["dimensions"][k][f] for f in ("status", "value")} for k in DIMENSIONS},
            "qualifiers": copy.deepcopy(first["identity_context"]["qualifiers"])}
    variable["aliases"], variable["evidence_refs"], variable["evidence_support"], variable["categories"] = [], [], [], []
    variable["review_status"] = "provisional"
    slots, mappings = {}, {}
    for member in ordered:
        raw = member["variable"]
        variable["evidence_refs"].extend(member["field_ids"])
        variable["evidence_support"].extend(copy.deepcopy(raw["evidence_support"]))
        aliases = copy.deepcopy(raw["aliases"])
        aliases.append({"label": raw["name"], "source_id": member["source_id"],
                        "evidence_refs": member["field_ids"], "review_status": "provisional"})
        for alias in aliases:
            if alias not in variable["aliases"]:
                variable["aliases"].append(alias)
        mappings[member["id"]] = {}
        for category in raw["categories"]:
            root = category_roots[(member["id"], category["id"])]
            if root not in slots:
                copied = copy.deepcopy(category)
                if copied["id"] in reserved:
                    copied["id"] = stable_id("cat_", [variable["id"], root])
                need(copied["id"] not in reserved, "Canonical category identifier collision.")
                reserved.add(copied["id"])
                slots[root] = copied
                variable["categories"].append(copied)
            target = slots[root]
            mappings[member["id"]][category["id"]] = target["id"]
            target["evidence_refs"] = sorted(set(target["evidence_refs"] + category["evidence_refs"]))
            for alias in category["aliases"] + [{"label": category["label"], "source_id": member["source_id"],
                                                "evidence_refs": member["field_ids"], "review_status": "provisional"}]:
                if alias["label"] != target["label"] and alias not in target["aliases"]:
                    target["aliases"].append(copy.deepcopy(alias))
    variable["evidence_refs"] = sorted(set(variable["evidence_refs"]))
    variable["evidence_support"] = [v for i, v in enumerate(variable["evidence_support"]) if v not in variable["evidence_support"][:i]]
    return variable, mappings


def reconcile_sources(bundles, sources, version, review=None):
    review = validate_review({"schema_version": 1, "context_annotations": [], "decisions": []} if review is None else review)
    members, local_taxonomies = local_members(bundles, sources)
    annotate(members, review)
    lookup = {m["id"]: m for m in members}
    decisions, explicit, edges, proposals = [], {}, [], []
    blocked = set()
    for decision in review["decisions"]:
        need(all(mid in lookup for mid in decision["members"]), "A decision references a missing source member.")
        a, b = (lookup[mid] for mid in decision["members"])
        refs = set(decision["evidence_refs"])
        need(refs <= set(a["field_ids"] + b["field_ids"]) and all(refs & set(m["field_ids"]) for m in (a, b)),
             "A decision needs source evidence from both members.")
        key = pair_key(*decision["members"])
        result = compare(a, b, decision["category_pairs"])
        if decision["action"] == "merge":
            need(not result["blockers"], "A reviewed merge has unresolved or conflicting context: " + ", ".join(result["blockers"]))
        else:
            blocked.add(key)
        recorded = {**copy.deepcopy(decision), "origin": "review_file",
                    "category_pairs": result["category_pairs"] if decision["action"] == "merge" else []}
        recorded["id"] = stable_id("decision_", {k: v for k, v in recorded.items() if k != "origin"})
        decisions.append(recorded)
        explicit[key] = recorded
        if decision["action"] == "merge":
            edges.append(recorded)
    components(members, edges, blocked)
    for left, right in itertools.combinations(members, 2):
        key = pair_key(left["id"], right["id"])
        approved = explicit.get(key)
        category_pairs = approved["category_pairs"] if approved else []
        if approved and approved["members"][0] != left["id"]:
            category_pairs = [{"left": p["right"], "right": p["left"]} for p in category_pairs]
        result = compare(left, right, category_pairs)
        basis = similar(left, right)
        automatic = not result["blockers"] and result["exact_definition"]
        if not basis and not approved and not automatic:
            continue
        status = approved["action"] if approved else "needs_review"
        if automatic and not approved:
            record = {"id": stable_id("decision_", [POLICY, key]), "members": list(key), "action": "merge",
                      "origin": "exact_context_rule", "reviewer": None,
                      "rationale": "Matching specific definitions, complete identity context, structural fields and categorical domains.",
                      "evidence_refs": sorted(set(left["field_ids"] + right["field_ids"])),
                      "category_pairs": result["category_pairs"]}
            try:
                components(members, edges + [record], blocked)
            except EvidenceError:
                result["blockers"].append("transitive_review_or_category_conflict")
            else:
                edges.append(record)
                decisions.append(record)
                status = "merge"
        if not result["exact_definition"] and status != "merge":
            result["blockers"].append("definition_requires_semantic_review")
        proposals.append({"id": stable_id("proposal_", key), "members": list(key),
                          "source_ids": [left["source_id"], right["source_id"]],
                          "names": [left["variable"]["name"], right["variable"]["name"]],
                          "basis": basis or ("review_file" if approved else "exact_definition_and_context"),
                          "status": status, **result})
    groups, category_roots = components(members, edges, blocked)
    variables, reserved, assignments = [], set(), {}
    for group in groups:
        variable, category_maps = combine_variable(group, lookup, category_roots, reserved)
        variables.append(variable)
        for mid in group:
            lookup[mid]["canonical_variable_id"] = variable["id"]
            lookup[mid]["category_mappings"] = category_maps[mid]
            assignments[mid] = variable["id"]
    for source in local_taxonomies:
        source["contexts"] = [{"member_id": mid, "field_ids": lookup[mid]["field_ids"],
                               "identity_context": copy.deepcopy(lookup[mid]["identity_context"])}
                              for mid in source["member_ids"]]
    relationships = [{"members": d["members"], "variable_ids": [assignments[mid] for mid in d["members"]],
                      "relationship": "related", "decision_id": d["id"], "reviewer": d["reviewer"]}
                     for d in decisions if d["action"] == "related"]
    taxonomy_ids = {b["taxonomy"]["taxonomy_id"] for b in bundles}
    need(len(taxonomy_ids) == 1, "Input taxonomies must belong to the same taxonomy.")
    families = sorted({f for b in bundles for f in b["taxonomy"]["outcome_families"]})
    candidate = {"schema_version": 3, "taxonomy_id": taxonomy_ids.pop(), "version": version, "status": "candidate",
                 "base_version": None, "outcome_families": families, "variables": sorted(variables, key=lambda v: v["id"]),
                 "reconciliation": {"policy_version": POLICY, "inputs": [{"run_id": b["run_id"], "fingerprint": b["fingerprint"]} for b in sorted(bundles, key=lambda b: b["run_id"])],
                                    "members": members, "context_annotations": review["context_annotations"],
                                    "decisions": decisions, "relationships": relationships}}
    validate_taxonomy(candidate)
    mappings = [{"source_id": m["source_id"], "source_sha256": m["source_sha256"], "input_run_id": m["input_run_id"],
                 "field_id": fid, "member_id": m["id"], "source_variable_id": m["source_variable_id"],
                 "variable_id": m["canonical_variable_id"], "category_mappings": m["category_mappings"]}
                for m in members for fid in m["field_ids"]]
    complete = sum(all(c["status"] != "unknown" for c in m["identity_context"]["dimensions"].values()) for m in members)
    report = {"schema_version": 1, "policy_version": POLICY, "taxonomy_version": version, "review_required": True,
              "source_count": len(local_taxonomies), "source_variable_count": len(members), "canonical_variable_count": len(variables),
              "merged_definition_count": len(members) - len(variables),
              "automatic_merge_decisions": sum(d["origin"] == "exact_context_rule" for d in decisions),
              "reviewed_merge_decisions": sum(d["origin"] == "review_file" and d["action"] == "merge" for d in decisions),
              "related_relationships": len(relationships), "proposal_count": len(proposals),
              "pending_proposals": sum(p["status"] == "needs_review" for p in proposals),
              "complete_context_members": complete, "incomplete_context_members": len(members) - complete,
              "sources": [{"source_id": s["source_id"], "variable_count": len(s["taxonomy"]["variables"])} for s in local_taxonomies],
              "context_inventory": [{"member_id": m["id"], "source_id": m["source_id"], "name": m["variable"]["name"],
                                     "unknown_dimensions": [k for k, c in m["identity_context"]["dimensions"].items() if c["status"] == "unknown"]}
                                    for m in members]}
    return {"taxonomy_candidate": candidate, "source_taxonomies": {"schema_version": 1, "sources": local_taxonomies},
            "source_mappings": {"schema_version": 2, "mappings": mappings},
            "merge_proposals": {"schema_version": 1, "proposals": proposals},
            "merge_decisions": {"schema_version": 1, "context_annotations": review["context_annotations"], "decisions": decisions},
            "review_report": report}


def make_review_template(taxonomy, proposals):
    """Seed pending pairs as unreviewed deferrals; preserve prior manual work."""
    meta = taxonomy["reconciliation"]
    lookup = {m["id"]: m for m in meta["members"]}
    decisions = [{k: v for k, v in d.items() if k not in {"id", "origin"}}
                 for d in meta["decisions"] if d["origin"] == "review_file"]
    existing = {pair_key(*d["members"]) for d in decisions}
    for proposal in proposals["proposals"]:
        if proposal["status"] != "needs_review" or pair_key(*proposal["members"]) in existing:
            continue
        decisions.append({"members": proposal["members"], "action": "defer", "reviewer": "unreviewed",
                          "rationale": "Pending source/context review; keep these definitions separate.",
                          "evidence_refs": sorted({fid for mid in proposal["members"] for fid in lookup[mid]["field_ids"]}),
                          "category_pairs": []})
    return validate_review({"schema_version": 1, "context_annotations": copy.deepcopy(meta["context_annotations"]), "decisions": copy.deepcopy(decisions)})


def validate_reconciliation(taxonomy):
    """Validate lineage before a merged vocabulary is used by application."""
    meta = taxonomy["reconciliation"]
    runs.object_fields(meta, ("policy_version", "inputs", "members", "context_annotations", "decisions", "relationships"), "taxonomy reconciliation")
    need(meta["policy_version"] == POLICY and isinstance(meta["members"], list) and meta["members"], "Invalid reconciliation policy or members.")
    need(isinstance(meta["inputs"], list) and meta["inputs"], "Reconciliation must retain its discovery inputs.")
    input_refs = {}
    for ref in meta["inputs"]:
        runs.object_fields(ref, ("run_id", "fingerprint"), "reconciliation input")
        runs.text_value(ref["run_id"], "input run ID")
        need(ref["run_id"] not in input_refs and isinstance(ref["fingerprint"], str) and runs.SHA256.fullmatch(ref["fingerprint"]),
             "Duplicate or invalid reconciliation input.")
        input_refs[ref["run_id"]] = ref["fingerprint"]
    variables = {v["id"]: v for v in taxonomy["variables"]}
    ids, fields, assigned = set(), set(), set()
    for member in meta["members"]:
        runs.object_fields(member, ("id", "source_id", "source_sha256", "input_run_id", "input_fingerprint", "source_variable_id", "field_ids",
                                   "variable", "field_evidence", "identity_context", "category_domain_complete",
                                   "canonical_variable_id", "category_mappings"), "source member")
        need(member["id"] not in ids, "Duplicate source member IDs.")
        ids.add(member["id"])
        need(member["id"] == stable_id("member_", [member["input_run_id"], member["source_id"], member["source_variable_id"]]),
             "Source member identity mismatch.")
        need(all(isinstance(member[k], str) and runs.SHA256.fullmatch(member[k]) for k in ("source_sha256", "input_fingerprint")),
             "Invalid source member provenance hashes.")
        need(input_refs.get(member["input_run_id"]) == member["input_fingerprint"], "Source member does not match a pinned discovery.")
        runs.strings(member["field_ids"], "source member fields")
        scoped_fields = {(member["source_id"], fid) for fid in member["field_ids"]}
        need(not fields & scoped_fields, "Source fields cannot map to multiple members.")
        fields.update(scoped_fields)
        need(member["source_variable_id"] == member["variable"]["id"], "Source variable lineage mismatch.")
        original = {"schema_version": 2, "taxonomy_id": taxonomy["taxonomy_id"], "version": "source-check", "status": "candidate",
                    "base_version": None, "outcome_families": taxonomy["outcome_families"], "variables": [member["variable"]]}
        validate_taxonomy(original)
        need(type(member["category_domain_complete"]) is bool, "Invalid category domain status.")
        need(member["canonical_variable_id"] in variables, "Source member has no canonical definition.")
        target = variables[member["canonical_variable_id"]]
        assigned.add(target["id"])
        for key in ("data_type", "role", "unit", "unit_status", "outcome_family"):
            need((target[key] == member["variable"][key]) if key == "unit" else
                 (norm(target[key]) == norm(member["variable"][key])), "Canonical definition changed a source measurement: " + key)
        for key in ("observation_levels", "record_kinds"):
            need(sorted(norm(target[key])) == sorted(norm(member["variable"][key])), "Canonical definition changed source grain.")
        need(set(member["category_mappings"]) == {c["id"] for c in member["variable"]["categories"]} and
             set(member["category_mappings"].values()) <= {c["id"] for c in target["categories"]} and
             len(set(member["category_mappings"].values())) == len(member["category_mappings"]),
             "Category lineage is incomplete, ambiguous or points to another variable.")
        runs.object_fields(member["identity_context"], ("dimensions", "qualifiers"), "identity context")
        need(set(member["identity_context"]["dimensions"]) == set(DIMENSIONS) and isinstance(member["identity_context"]["qualifiers"], dict),
             "Identity context must enumerate every comparison dimension.")
        for value in member["identity_context"]["dimensions"].values():
            need(isinstance(value, dict) and {"status", "value", "evidence_refs", "basis"} <= set(value),
                 "Context values require status, evidence and basis.")
            need(value["status"] in {"known", "unknown", "not_applicable"} and
                 ((value["status"] == "known" and isinstance(value["value"], str) and bool(value["value"].strip())) or
                  (value["status"] != "known" and value["value"] is None)), "Invalid context value or status.")
            need(isinstance(value["evidence_refs"], list) and value["evidence_refs"] and
                 set(value["evidence_refs"]) <= set(member["field_ids"]), "Context evidence must stay within its source member.")
    need(assigned == set(variables), "Every canonical variable needs source lineage.")
    lookup = {m["id"]: m for m in meta["members"]}
    # Context can only come from the retained source definition or a recorded
    # annotation. Merely editing a context cell cannot manufacture equivalence.
    reconstructed = [{**m, "identity_context": source_context(m["variable"], m["field_ids"])} for m in meta["members"]]
    validate_review({"schema_version": 1, "context_annotations": meta["context_annotations"], "decisions": []})
    annotate(reconstructed, {"context_annotations": meta["context_annotations"]})
    need(all(m["identity_context"] == lookup[m["id"]]["identity_context"] for m in reconstructed),
         "Identity context disagrees with its source or recorded annotation.")
    blocked, edges, seen = set(), [], set()
    manual = []
    for decision in meta["decisions"]:
        need(isinstance(decision, dict) and set(decision) == {"id", "members", "action", "origin", "reviewer", "rationale", "evidence_refs", "category_pairs"},
             "Invalid reconciliation decision.")
        need(decision["action"] in ACTIONS and all(mid in lookup for mid in decision["members"]) and
             len(decision["members"]) == 2 and len(set(decision["members"])) == 2, "Invalid decision members or action.")
        key = pair_key(*decision["members"])
        need(key not in seen, "A source pair has multiple decisions.")
        seen.add(key)
        need(decision["origin"] in {"review_file", "exact_context_rule"}, "Unknown decision origin.")
        a, b = (lookup[mid] for mid in decision["members"])
        evidence = set(decision["evidence_refs"])
        need(evidence <= set(a["field_ids"] + b["field_ids"]) and all(evidence & set(m["field_ids"]) for m in (a, b)),
             "Merge decision evidence must cover both source members.")
        result = compare(a, b, decision["category_pairs"])
        if decision["origin"] == "review_file":
            manual.append({k: v for k, v in decision.items() if k not in {"id", "origin"}})
        else:
            need(decision["action"] == "merge" and decision["reviewer"] is None and result["exact_definition"],
                 "Automatic decisions require exact supported definitions.")
        expected_id = stable_id("decision_", {k: v for k, v in decision.items() if k not in {"id", "origin"}}) if decision["origin"] == "review_file" else stable_id("decision_", [POLICY, key])
        need(decision["id"] == expected_id, "Merge decision content does not match its identity.")
        if decision["action"] == "merge":
            need(not result["blockers"], "Merged definitions have incompatible identity context.")
            edges.append(decision)
        else:
            blocked.add(key)
    validate_review({"schema_version": 1, "context_annotations": meta["context_annotations"], "decisions": manual})
    groups, roots = components(meta["members"], edges, blocked)
    for group in groups:
        need(len({lookup[mid]["canonical_variable_id"] for mid in group}) == 1, "Merge decisions disagree with canonical assignments.")
    need(len(groups) == len(variables), "Unrelated source definitions cannot silently share a canonical variable.")
    mapped_roots = {}
    for m in meta["members"]:
        for c in m["variable"]["categories"]:
            root = roots[(m["id"], c["id"])]
            target_id = m["category_mappings"][c["id"]]
            need(root not in mapped_roots or mapped_roots[root] == target_id, "Equivalent categories must share their canonical ID.")
            mapped_roots[root] = target_id
            target = next(x for x in variables[m["canonical_variable_id"]]["categories"] if x["id"] == target_id)
            need(c["order"] == target["order"], "Canonical category ordering disagrees with its source.")
    need(len(set(mapped_roots.values())) == len(mapped_roots), "Different category meanings cannot silently share a canonical ID.")
    related_ids = set()
    for relation in meta["relationships"]:
        runs.object_fields(relation, ("members", "variable_ids", "relationship", "decision_id", "reviewer"), "related relationship")
        need(relation["relationship"] == "related" and len(relation["variable_ids"]) == 2 and
             len(set(relation["variable_ids"])) == 2 and
             relation["variable_ids"] == [lookup[mid]["canonical_variable_id"] for mid in relation["members"]] and
             any(d["id"] == relation["decision_id"] and d["action"] == "related" and d["members"] == relation["members"] and
                 d["reviewer"] == relation["reviewer"] for d in meta["decisions"]),
             "Invalid related-variable lineage.")
        need(relation["decision_id"] not in related_ids, "Duplicate related relationship.")
        related_ids.add(relation["decision_id"])
    need(related_ids == {d["id"] for d in meta["decisions"] if d["action"] == "related"}, "Missing related relationship.")
