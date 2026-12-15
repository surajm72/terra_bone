"""Reviewable concept/domain expansion over unchanged operational measurements."""

import copy
import difflib
import json
import re
from collections import Counter
from pathlib import Path

import runs
import seed_domains as domains
from storage import EvidenceError
from taxonomy import stable_id, validate_taxonomy


POLICY = "concept-domains-v1"
OUTPUTS = {"taxonomy_candidate", "concept_catalog", "value_domains", "concept_mappings",
           "change_proposals", "review_decisions", "review_report"}


def need(condition, message):
    if not condition:
        raise EvidenceError(message)


def document_bytes(value):
    """Exactly the serialization used by runs.atomic_json, including its newline."""
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def object_hash(value):
    return runs.digest_bytes(runs.canonical(value))


def validate_catalog(catalog):
    need(isinstance(catalog, dict) and catalog.get("kind") == "concept_seed_draft" and
         type(catalog.get("schema_version")) is int and catalog["schema_version"] == 1, "Unsupported concept catalog.")
    for key in ("catalog_id", "version"):
        runs.text_value(catalog[key], "catalog " + key)
    targets, keys = set(), set()
    need(isinstance(catalog["domains"], list) and isinstance(catalog["references"], list), "Catalog domains/references must be lists.")
    domain_ids = [v["id"] for v in catalog["domains"]]
    reference_ids = [v["id"] for v in catalog["references"]]
    need(len(domain_ids) == len(set(domain_ids)) and len(reference_ids) == len(set(reference_ids)), "Duplicate domain/reference ID.")
    for kind in ("concepts", "measurement_metadata"):
        need(isinstance(catalog[kind], list), "Catalog targets must be lists.")
        for target in catalog[kind]:
            prefix = "concept." if kind == "concepts" else "metadata."
            for key in ("id", "key", "definition"):
                runs.text_value(target[key], "target " + key)
            need(target["id"] == prefix + target["key"] and target["id"] not in targets and (kind, target["key"]) not in keys,
                 "Target identifiers/keys must be unique and use their namespace.")
            targets.add(target["id"])
            keys.add((kind, target["key"]))
            dtype = target["preferred_value_type"] if kind == "concepts" else target["value_type"]
            need(dtype in domains.DATA_TYPES, "Concept/metadata targets need an explicit supported type.")
            if kind == "concepts":
                runs.text_value(target["label"], "concept label")
                need(target["domain"] in domain_ids, "Concept domain does not exist.")
                for field in ("native_observation_levels", "possible_timing", "possible_analysis_roles", "reference_ids"):
                    runs.strings(target[field], "concept " + field)
                need(set(target["reference_ids"]) <= set(reference_ids), "Concept references do not exist.")
                need(target["priority"] in {"core", "extension"} and target["review_status"] in {"draft", "provisional", "reviewed"}, "Invalid concept priority/review state.")
    for relation in catalog["concept_relationships"]:
        need(relation["source"] in targets and relation["target"] in targets, "Unknown concept relationship endpoint.")
    return catalog


def validate_config(spec):
    config = spec["seed_reconciliation"]
    runs.object_fields(config, ("source_run", "catalog", "value_domains", "link_hints", "review", "previous_taxonomy"), "seed reconciliation")
    need(spec["mode"] == "reconciliation" and spec["model"] is None and not spec["prompts"], "Seed reconciliation reuses evidence without model calls.")
    need(all(p == {"method": "all", "partition": None} for p in spec["sampling"].values()), "Seed reconciliation retains upstream sampling.")
    runs.object_fields(config["source_run"], ("path", "fingerprint"), "source reconciliation run")
    runs.text_value(config["source_run"]["path"], "source run path")
    need(isinstance(config["source_run"]["fingerprint"], str) and runs.SHA256.fullmatch(config["source_run"]["fingerprint"]), "Pin the source run fingerprint.")
    for key in ("catalog", "value_domains", "link_hints", "review", "previous_taxonomy"):
        ref = config[key]
        if ref is None:
            need(key not in {"catalog", "value_domains"}, "Pin both the catalog and value domains.")
            continue
        fields = ("path", "version", "sha256") if key in {"catalog", "value_domains", "previous_taxonomy"} else ("path", "sha256")
        runs.object_fields(ref, fields, key)
        runs.text_value(ref["path"], key + " path")
        need(isinstance(ref["sha256"], str) and runs.SHA256.fullmatch(ref["sha256"]), "Pin the " + key + " SHA-256.")
        if "version" in ref:
            runs.text_value(ref["version"], key + " version")


def freeze_inputs(spec, base, sources, add_asset):
    config = spec["seed_reconciliation"]
    documents, hashes = {}, {}
    for role in ("catalog", "value_domains", "link_hints", "review", "previous_taxonomy"):
        ref = config[role]
        if ref is None:
            continue
        raw = runs.local_file(base, ref["path"]).read_bytes()
        need(runs.digest_bytes(raw) == ref["sha256"], "Seed input hash mismatch: " + role)
        value = runs.parse_json(raw)
        if "version" in ref:
            need(value["version"] == ref["version"], "Seed input version mismatch: " + role)
        add_asset("seed_" + role, role, ref.get("version", "1"), raw, ".json")
        documents[role], hashes[role] = value, ref["sha256"]
    validate_catalog(documents["catalog"])
    domains.validate_registry(documents["value_domains"], documents["catalog"],
                              runs.local_file(base, config["catalog"]["path"]).read_bytes())
    directory = (base / config["source_run"]["path"]).resolve()
    with runs.locked(directory / ".lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        definition = lock["definition"]
        need(state["status"] == "completed" and definition["spec"]["schema_version"] == 5 and
             lock["fingerprint"] == config["source_run"]["fingerprint"], "Use a completed, fingerprint-pinned source reconciliation run.")
        need({s["source_id"]: s["sha256"] for s in sources} == {s["source_id"]: s["sha256"] for s in definition["sources"]},
             "Seed reconciliation must retain the source run's exact sources and hashes.")
        chosen = [o for o in state["outputs"] if o["name"] == "taxonomy_candidate" and o["path"].endswith(".json")]
        need(len(chosen) == 1, "The source run must have one current taxonomy candidate.")
        raw = runs.contained_file(directory, chosen[0]["path"]).read_bytes()
        taxonomy = validate_taxonomy(runs.parse_json(raw))
        need(taxonomy["schema_version"] == 3, "The source reconciliation must retain schema-3 operational lineage.")
        asset = add_asset("taxonomy", "source_taxonomy", taxonomy["version"], raw, ".json")
        hashes["source_taxonomy"] = asset["sha256"]
        fields = []
        for upstream in definition["reconciliation_inputs"]:
            role = "field_profiles" if any(o["role"] == "field_profiles" for o in upstream["outputs"]) else "source_mappings"
            output = next(o for o in upstream["outputs"] if o["role"] == role)
            data = runs.read_json(runs.contained_file(directory, output["path"]))
            fields.extend(p for p in data["fields"] if p["source_id"] in upstream["source_ids"])
        add_asset("seed_fields", "field_profiles", "1", document_bytes({"fields": fields}), ".json")
        add_asset("upstream_lock", lock["run_id"], "1", (directory / "run.lock.json").read_bytes(), ".json")
        add_asset("upstream_state", lock["run_id"], "1", (directory / "state.json").read_bytes(), ".json")
        upstream_ref = {"run_id": lock["run_id"], "fingerprint": lock["fingerprint"]}
    binding = {key + "_sha256": hashes[key] for key in ("catalog", "value_domains", "source_taxonomy")}
    if documents.get("link_hints"):
        hints = documents["link_hints"]
        need(hints.get("kind") == "concept_link_review" and hints["source_taxonomy_sha256"] == hashes["source_taxonomy"], "Link hints refer to a different source taxonomy.")
    if documents.get("review"):
        validate_review(documents["review"], taxonomy, binding)
    if documents.get("previous_taxonomy"):
        previous = validate_taxonomy(documents["previous_taxonomy"])
        need(previous["schema_version"] == 4 and previous["concept_seed"]["catalog"] == documents["catalog"] and
             previous["concept_seed"]["value_domains"] == documents["value_domains"], "Carry-forward inputs must match the previous taxonomy's seed exactly.")
    return {"inputs": [upstream_ref], "binding": binding}


def identified(review):
    for key in ("reviewer", "rationale"):
        runs.text_value(review[key], "review " + key)
    need(review["reviewer"].strip().casefold() != "unreviewed", "Accepted changes require an identified reviewer.")
    runs.strings(review["evidence_refs"], "review evidence")


def validate_review(review, taxonomy, binding):
    runs.object_fields(review, ("schema_version", "inputs", "decisions", "extensions"), "seed review")
    need(type(review["schema_version"]) is int and review["schema_version"] == 1 and review["inputs"] == binding, "Seed review is stale or bound to different inputs.")
    need(isinstance(review["decisions"], list) and isinstance(review["extensions"], list), "Review decisions/extensions must be lists.")
    members = {m["id"]: m for m in taxonomy["reconciliation"]["members"]}
    all_fields = {f for m in members.values() for f in m["field_ids"]}
    seen = set()
    for decision in review["decisions"]:
        runs.object_fields(decision, ("member_id", "action", "target_ids", "profile_id", "relationship", "context", "reviewer", "rationale", "evidence_refs"), "seed decision")
        mid = decision["member_id"]
        need(mid in members and mid not in seen, "Unknown/duplicate source member in seed review.")
        seen.add(mid)
        need(decision["action"] in {"link", "reject", "defer"} and decision["relationship"] in {"single", "composite"}, "Invalid seed decision.")
        runs.strings(decision["target_ids"], "decision targets", nonempty=False)
        need(decision["profile_id"] is None or domains.nonempty(decision["profile_id"]), "Invalid profile selection.")
        need(isinstance(decision["context"], dict), "Reviewed context must be an object.")
        if decision["action"] != "defer":
            identified(decision)
        else:
            runs.strings(decision["evidence_refs"], "deferred evidence", nonempty=False)
        need(set(decision["evidence_refs"]) <= set(members[mid]["field_ids"]), "A link decision's evidence must come from its source member.")
        if decision["action"] == "link":
            need(decision["target_ids"], "A reviewed link needs a concept/metadata target.")
            need((len(decision["target_ids"]) == 1) == (decision["relationship"] == "single"), "Multiple targets describe a composite, not scalar decompositions.")
            need(decision["relationship"] == "single" or decision["profile_id"] is None, "Composite links cannot assign one scalar profile to multiple components.")
        else:
            need(not decision["target_ids"] and decision["profile_id"] is None and not decision["context"], "Reject/defer decisions cannot apply mappings or context.")
    for extension in review["extensions"]:
        runs.object_fields(extension, ("kind", "payload", "expected_sha256", "reviewer", "rationale", "evidence_refs"), "seed extension")
        need(extension["kind"] in {"add_concept", "add_metadata", "add_domain", "add_profile", "set_assignment", "revise_profile"} and isinstance(extension["payload"], dict), "Unknown extension kind or payload.")
        identified(extension)
        need(set(extension["evidence_refs"]) <= all_fields, "Extension evidence must belong to the selected source measurements.")
        expected = extension["expected_sha256"]
        need(expected is None or (isinstance(expected, str) and runs.SHA256.fullmatch(expected)), "Invalid expected definition hash.")
    return review


def apply_extensions(catalog, registry, extensions):
    """Only explicit reviewed operations can change concepts or domain definitions."""
    destinations = {"add_concept": (catalog, "concepts"), "add_metadata": (catalog, "measurement_metadata"),
                    "add_domain": (catalog, "domains"), "add_profile": (registry, "profiles"),
                    "set_assignment": (registry, "assignments"), "revise_profile": (registry, "profiles")}
    touched = set()
    for change in extensions:
        owner, field = destinations[change["kind"]]
        payload = copy.deepcopy(change["payload"])
        key = "target_id" if field == "assignments" else "id"
        runs.text_value(payload[key], "extension identity")
        identity = (field, payload[key])
        need(identity not in touched, "Combine multiple edits to the same seed definition.")
        touched.add(identity)
        current = next((v for v in owner[field] if v[key] == payload[key]), None)
        if change["kind"] in {"set_assignment", "revise_profile"} and current is not None:
            need(change["expected_sha256"] == object_hash(current), "Definition changed since review; expected hash mismatch.")
            if change["kind"] == "set_assignment":
                need(set(current["profile_ids"]) <= set(payload["profile_ids"]), "Do not silently remove existing representations; retain them or make an explicit later retirement design.")
            owner[field][owner[field].index(current)] = payload
        else:
            need(current is None and change["expected_sha256"] is None and change["kind"] != "revise_profile", "An addition must not overwrite an existing definition.")
            owner[field].append(payload)


def tokens(value):
    stop = {"the", "of", "and", "in", "at", "to", "a", "as", "with", "from", "for", "reported", "source"}
    return set(re.findall(r"[a-z0-9]+", value.casefold().replace("_", " "))) - stop


def proposals_for(member, catalog, registry, hints):
    targets = catalog["concepts"] + catalog["measurement_metadata"]
    known = {t["id"] for t in targets}
    hint = next((h for h in hints.get("links", []) if h["variable_id"] == member["source_variable_id"]), None)
    if hint:
        need(set(hint["target_ids"]) <= known, "A link hint references an absent target.")
        return [{"target_ids": hint["target_ids"], "basis": "prior_unreviewed_link_hint", "lexical_score": None,
                 "relationship": "composite" if len(hint["target_ids"]) > 1 else "single"}]
    variable = member["variable"]
    labels = [variable["name"]] + [a["label"] for a in variable["aliases"]]
    scored = []
    for target in targets:
        target_labels = [target["key"], target.get("label", target["key"])]
        scores = []
        for label in labels:
            for target_label in target_labels:
                a, b = tokens(label), tokens(target_label)
                overlap = len(a & b) / max(1, len(a | b))
                lexical = difflib.SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio()
                scores.append(max(overlap, lexical * 0.65 if a & b else 0))
        score = max(scores)
        if score >= 0.32:
            scored.append((score, target["id"]))
    return [{"target_ids": [tid], "basis": "lexical_candidate_not_semantic_confidence", "lexical_score": round(score, 4), "relationship": "single"}
            for score, tid in sorted(scored, key=lambda pair: (-pair[0], pair[1]))[:3]]


def profile_issues(variable, profile):
    compatible = variable["data_type"] == profile["data_type"] or (variable["data_type"] == "integer" and profile["data_type"] == "continuous")
    issues = [] if compatible else ["source_type_differs"]
    if profile["unit_status"] == "known" and variable["unit_status"] == "known" and variable["unit"] != profile["unit"]:
        issues.append("source_unit_differs")
    return issues


def suggest_profiles(member, target_ids, registry):
    if len(target_ids) != 1:
        return []
    assignment = next(a for a in registry["assignments"] if a["target_id"] == target_ids[0])
    profiles = {p["id"]: p for p in registry["profiles"]}
    return [{"profile_id": pid, "definition_issues": profile_issues(member["variable"], profiles[pid]),
             "exact_unit_match": profiles[pid]["unit_status"] == "known" and member["variable"]["unit_status"] == "known" and
                                 profiles[pid]["unit"] == member["variable"]["unit"]}
            for pid in assignment["profile_ids"]]


def new_target_suggestion(member):
    """A source-linked draft, deliberately requiring a reviewer to choose its domain."""
    variable = member["variable"]
    key = "discovered_" + re.sub(r"[^a-z0-9]+", "_", variable["name"].casefold()).strip("_")[:60] + "_" + member["id"][-6:]
    if variable["role"] == "identifier":
        return {"kind": "add_metadata", "payload": {"id": "metadata." + key, "key": key,
                "value_type": variable["data_type"], "definition": variable["definition"]}, "needs": ["domain assignment and measurement profile"]}
    return {"kind": "add_concept", "payload": {"id": "concept." + key, "key": key, "label": variable["name"].replace("_", " "),
        "domain": "REVIEW_REQUIRED", "definition": variable["definition"], "preferred_value_type": variable["data_type"],
        "native_observation_levels": variable["observation_levels"], "possible_timing": ["unspecified"], "possible_analysis_roles": ["unknown"],
        "priority": "extension", "reference_ids": ["evidence." + member["id"]], "reference_role": "discovered_measurement_not_proof_of_effect", "review_status": "draft"},
        "needs": ["construct meaning and domain review", "source timing/role review", "domain assignment and measurement profile"]}


def measurement_profile_suggestion(member):
    variable = member["variable"]
    dtype = variable["data_type"]
    if dtype not in domains.DATA_TYPES:
        return None
    numeric = dtype in {"integer", "continuous"}
    categorical = dtype in {"categorical", "ordinal"}
    profile = {"id": "source_" + member["id"][-16:], "label": variable["name"].replace("_", " ") + " source representation",
        "data_type": dtype, "unit": variable["unit"] if numeric else None,
        "unit_status": ("known" if variable["unit"] else "source_defined") if numeric else "not_applicable",
        "bounds": {"minimum": None, "maximum": None, "minimum_inclusive": True, "maximum_inclusive": True} if numeric else None,
        "bounds_status": "source_defined" if numeric else "not_applicable", "category_policy": "source_defined" if categorical else "not_applicable",
        "categories": [], "cardinality": "source_defined" if dtype == "categorical" else "single",
        "required_context": ["unit_definition", "measurement_window"] if numeric else ["category_scheme_id"] if categorical else [],
        "review_status": "provisional", "rationale": "Source-specific representation proposed from declared type/unit. Review the definition, category scheme and source bounds; observed extrema are not permissible limits."}
    domains.validate_profile(profile)
    return profile


def domain_proposals(mapping, member, fields):
    """Flatten domain conflicts and source alias observations into an editable queue."""
    result = []
    base = {"member_id": member["id"], "source_id": member["source_id"], "target_ids": mapping["target_ids"],
            "profile_id": mapping["profile_id"], "evidence_refs": member["field_ids"], "status": "needs_review"}
    if mapping["status"] == "rejected":
        return result
    if mapping["relationship"] == "single" and mapping["profile_id"] is None:
        result.append({**base, "kind": "measurement_profile_needed", "suggested_profile": measurement_profile_suggestion(member)})
    assessment = mapping["domain_assessment"]
    if assessment:
        for item in assessment["issues"]:
            result.append({**base, "kind": item["code"], "detail": item})
        for check in assessment["checks"]:
            for issue in check["result"]["issues"]:
                result.append({**base, "kind": issue["code"], "field_id": check["field_id"],
                    "raw_value": check["result"]["raw_value"], "detail": issue})
    for field in fields:
        for observed in field.get("observed_values", []):
            for alias in observed.get("proposed_aliases", []):
                result.append({**base, "kind": "source_category_alias_observation", "field_id": field["id"],
                               "raw_value": observed["value"], "alias": alias,
                               "note": "Retain source scope and review equivalence; this is not an accepted value-domain alias."})
    unique = {object_hash(item): item for item in result}
    return [{"id": stable_id("seed_domain_", [key]), **item} for key, item in sorted(unique.items())]


def assess_measurement(member, fields, target_id, profile_id, registry, annotation):
    profile = next(p for p in registry["profiles"] if p["id"] == profile_id)
    assignment = next(a for a in registry["assignments"] if a["target_id"] == target_id)
    checks, issues = [], []
    variable = member["variable"]
    for code in profile_issues(variable, profile):
        issues.append({"code": code, "level": "error"})
    for source in fields:
        context = copy.deepcopy(source["measurement_context"])
        context.update(source_id=member["source_id"], observation_level=source["observation_level"], measurement_definition=source["definition"])
        for old, new in (("instrument", "instrument_id"), ("timing", "measurement_time"), ("timepoint", "measurement_time")):
            if context.get(old) and new not in context:
                context[new] = context[old]
        for key, value in annotation.items():
            need(key not in context or context[key] == value, "Review annotations cannot replace a known source context value: " + key)
            context[key] = copy.deepcopy(value)
        unit = source["unit"]
        if "unit" in annotation:
            need(unit is None or unit == annotation["unit"], "A review cannot silently convert a known source unit.")
            unit = annotation["unit"]
        required = set(registry["policy"]["required_context"] + assignment["required_context"] + profile["required_context"])
        missing = sorted(k for k in required if k not in context or context[k] is None or context[k] == "" or context[k] == [])
        if missing:
            issues.append({"code": "missing_measurement_context", "level": "review", "field_id": source["id"], "fields": missing})
        if profile["bounds_status"] == "source_defined" and not context.get("source_bounds"):
            issues.append({"code": "source_bounds_required", "level": "review", "field_id": source["id"]})
        values = []
        if source["data_type"] in {"integer", "continuous"}:
            interval = source.get("numeric_range")
            if interval:
                values.extend(("observed_range_" + key, value) for key, value in interval.items() if value is not None)
            # Numeric extrema cover the profiled sample without mistaking reported
            # effect sizes or p values for direct measurement values in papers.
        elif source["data_type"] in {"categorical", "ordinal"}:
            values.extend(("observed_category", item["value"]) for item in source.get("observed_values", []))
        else:
            values.extend(("source_example", item["raw_value"]) for item in source.get("examples", [])[:5])
        if not values:
            issues.append({"code": "no_values_in_discovery_profile", "level": "review", "field_id": source["id"]})
        for basis, value in values:
            result = domains.assess_value(registry, target_id, profile_id, value, unit, context)
            checks.append({"field_id": source["id"], "basis": basis, "result": result})
    levels = {issue["level"] for issue in issues} | {issue["level"] for c in checks for issue in c["result"]["issues"]}
    return {"status": "violates_domain" if "error" in levels else "needs_review" if levels else "compatible",
            "coverage": "discovery_profile_extrema_categories_and_examples_only", "issues": issues, "checks": checks}


def validate_seed_taxonomy(taxonomy):
    seed = taxonomy["concept_seed"]
    runs.object_fields(seed, ("schema_version", "policy", "catalog", "value_domains", "mappings", "field_profiles", "review", "lineage", "review_required"), "concept seed layer")
    need(seed["schema_version"] == 1 and seed["policy"] == POLICY and seed["review_required"] is True and taxonomy["status"] == "candidate", "Seed reconciliation v1 emits review-required candidates.")
    catalog = validate_catalog(seed["catalog"])
    domains.validate_registry(seed["value_domains"], catalog, document_bytes(catalog))
    runs.object_fields(seed["lineage"], ("catalog_sha256", "value_domains_sha256", "source_taxonomy_sha256", "previous_taxonomy_sha256"), "seed lineage")
    binding = {k: seed["lineage"][k] for k in ("catalog_sha256", "value_domains_sha256", "source_taxonomy_sha256")}
    need(all(isinstance(v, str) and runs.SHA256.fullmatch(v) for v in binding.values()), "Invalid seed lineage hashes.")
    previous_hash = seed["lineage"]["previous_taxonomy_sha256"]
    need(previous_hash is None or (isinstance(previous_hash, str) and runs.SHA256.fullmatch(previous_hash)), "Invalid predecessor hash.")
    validate_review(seed["review"], taxonomy, binding)
    need(catalog["base_sha256"] == binding["catalog_sha256"] and seed["value_domains"]["base_sha256"] == binding["value_domains_sha256"],
         "Candidate predecessor hashes disagree with seed lineage.")
    need(taxonomy["version"] == catalog["version"] == seed["value_domains"]["version"], "Seed layer versions disagree.")
    members = {m["id"]: m for m in taxonomy["reconciliation"]["members"]}
    targets = {t["id"] for t in catalog["concepts"] + catalog["measurement_metadata"]}
    fields = {p["id"]: p for p in seed["field_profiles"]}
    need(len(fields) == len(seed["field_profiles"]) and set(fields) == {f for m in members.values() for f in m["field_ids"]}, "Seed profiles must cover every source field exactly once.")
    seen = set()
    for mapping in seed["mappings"]:
        runs.object_fields(mapping, ("member_id", "source_id", "source_variable_id", "canonical_variable_id", "field_ids", "target_ids", "profile_id",
                                    "relationship", "status", "basis", "review", "domain_assessment"), "concept mapping")
        mid = mapping["member_id"]
        need(mid in members and mid not in seen, "Unknown/duplicate concept mapping member.")
        seen.add(mid)
        member = members[mid]
        for key in ("source_id", "source_variable_id", "canonical_variable_id", "field_ids"):
            need(mapping[key] == member[key], "Concept mapping changed operational lineage: " + key)
        runs.strings(mapping["target_ids"], "mapped targets", nonempty=False)
        need(set(mapping["target_ids"]) <= targets and mapping["status"] in {"proposed", "reviewed", "rejected", "unmapped"}, "Invalid concept mapping targets/state.")
        need(mapping["relationship"] in {"single", "composite"}, "Invalid construct relationship.")
        if mapping["target_ids"]:
            need((len(mapping["target_ids"]) == 1) == (mapping["relationship"] == "single"), "Composite mappings cannot manufacture component measurements.")
        if mapping["profile_id"] is not None:
            need(len(mapping["target_ids"]) == 1 and mapping["relationship"] == "single", "Profiles apply to one concrete representation.")
            assignment = next(a for a in seed["value_domains"]["assignments"] if a["target_id"] == mapping["target_ids"][0])
            need(mapping["profile_id"] in assignment["profile_ids"], "Mapped profile is not assigned to its target.")
            if mapping["status"] == "reviewed":
                profile = next(p for p in seed["value_domains"]["profiles"] if p["id"] == mapping["profile_id"])
                need(not profile_issues(member["variable"], profile), "A reviewed profile conflicts with known source type/unit.")
        if mapping["status"] == "reviewed":
            need(mapping["target_ids"] and mapping["review"] is not None, "Reviewed links need targets and a decision.")
            identified(mapping["review"])
            need(set(mapping["review"]["evidence_refs"]) <= set(member["field_ids"]), "Reviewed link evidence escaped its source member.")
            need(mapping["review"]["action"] == "link" and mapping["review"]["member_id"] == mid and
                 all(mapping[k] == mapping["review"][k] for k in ("target_ids", "profile_id", "relationship")), "Reviewed mapping disagrees with its decision.")
        for field_id in member["field_ids"]:
            p = fields[field_id]
            need(p["source_id"] == member["source_id"] and p["source_sha256"] == member["source_sha256"], "Seed field source/hash mismatch.")
            need(p["unit"] == member["variable"]["unit"] and p["unit_status"] == member["variable"]["unit_status"], "Seed profile changed original units.")
        if mapping["profile_id"] is not None:
            recomputed = assess_measurement(member, [fields[f] for f in member["field_ids"]], mapping["target_ids"][0],
                mapping["profile_id"], seed["value_domains"], (mapping["review"] or {}).get("context", {}))
            need(mapping["domain_assessment"] == recomputed, "Domain assessment does not match the pinned definitions and source profiles.")
        else:
            need(mapping["domain_assessment"] is None, "An unselected profile cannot claim a domain assessment.")
    need(seen == set(members), "Every operational source member must remain visible in concept mapping.")
    return taxonomy


def build(taxonomy, catalog, registry, fields, version, binding, hints=None, review=None, previous=None):
    """Derive proposals and a new candidate; all input dictionaries remain unchanged."""
    validate_taxonomy(taxonomy)
    need(taxonomy["schema_version"] == 3, "Seed expansion starts from a source reconciliation candidate.")
    validate_catalog(catalog)
    domains.validate_registry(registry, catalog)
    review = review or {"schema_version": 1, "inputs": binding, "decisions": [], "extensions": []}
    validate_review(review, taxonomy, binding)
    out_catalog, out_registry = copy.deepcopy(catalog), copy.deepcopy(registry)
    if previous is not None:
        validate_taxonomy(previous)
        need(previous["schema_version"] == 4 and previous["concept_seed"]["catalog"] == catalog and
             previous["concept_seed"]["value_domains"] == registry, "Carry-forward seed definitions differ from the selected previous version.")
    for member in taxonomy["reconciliation"]["members"]:
        reference_id = "evidence." + member["id"]
        if not any(r["id"] == reference_id for r in out_catalog["references"]):
            out_catalog["references"].append({"id": reference_id, "title": member["variable"]["name"], "url": None,
                "kind": "discovery_provenance", "scope": "Source {} (SHA-256 {}), fields {}. A discovered measurement; not proof of causal contribution.".format(
                    member["source_id"], member["source_sha256"], ", ".join(member["field_ids"]))})
    apply_extensions(out_catalog, out_registry, review["extensions"])
    validate_catalog(out_catalog)
    out_catalog.update(version=version, base_version=catalog["version"], base_sha256=binding["catalog_sha256"], review_status="draft")
    catalog_hash = runs.digest_bytes(document_bytes(out_catalog))
    out_registry.update(version=version, base_version=registry["version"], base_sha256=binding["value_domains_sha256"],
                        review_status="provisional", revision_note="Source-linked seed reconciliation; only explicitly reviewed extensions change definitions.")
    out_registry["catalog"].update(version=version, sha256=catalog_hash,
                                  path="../../concept_catalog/" + catalog_hash + "/concept_catalog.json")
    domains.validate_registry(out_registry, out_catalog, document_bytes(out_catalog))
    selected_fields = {f for m in taxonomy["reconciliation"]["members"] for f in m["field_ids"]}
    field_map = {f["id"]: f for f in fields if f["id"] in selected_fields}
    need(len(field_map) == len(fields) and set(field_map) == selected_fields, "Source profiles are missing, duplicated or outside the operational taxonomy.")
    targets = {t["id"] for t in out_catalog["concepts"] + out_catalog["measurement_metadata"]}
    decisions = {d["member_id"]: d for d in review["decisions"]}
    old = {m["member_id"]: m for m in previous["concept_seed"]["mappings"]} if previous else {}
    mappings, proposals, domain_changes = [], [], []
    for member in sorted(taxonomy["reconciliation"]["members"], key=lambda m: m["id"]):
        mid = member["id"]
        candidates = proposals_for(member, out_catalog, out_registry, hints or {})
        for candidate in candidates:
            candidate["profiles"] = suggest_profiles(member, candidate["target_ids"], out_registry)
        proposed = candidates[0] if candidates else {"target_ids": [], "relationship": "single", "basis": "new_target_review_required", "profiles": []}
        compatible = [p["profile_id"] for p in proposed["profiles"] if not p["definition_issues"]]
        exact = [p["profile_id"] for p in proposed["profiles"] if not p["definition_issues"] and p["exact_unit_match"]]
        if exact:
            compatible = exact
        pid = compatible[0] if len(compatible) == 1 else None
        mapping = {k: copy.deepcopy(member[k]) for k in ("source_id", "source_variable_id", "canonical_variable_id", "field_ids")}
        mapping.update(member_id=mid, target_ids=proposed["target_ids"], profile_id=pid, relationship=proposed["relationship"],
                       status="proposed" if proposed["target_ids"] else "unmapped", basis=proposed["basis"], review=None, domain_assessment=None)
        prior = old.get(mid)
        if prior and prior["status"] == "reviewed":
            need(all(prior[k] == member[k] for k in ("source_id", "source_variable_id", "canonical_variable_id", "field_ids")), "A carried link's operational identity changed.")
            mapping.update({k: copy.deepcopy(prior[k]) for k in ("target_ids", "profile_id", "relationship", "review")})
            mapping.update(status="reviewed", basis="previous_reviewed_mapping")
        decision = decisions.get(mid)
        if decision and decision["action"] == "link":
            need(set(decision["target_ids"]) <= targets, "Reviewed link references a missing target; add it with an explicit extension.")
            mapping.update(target_ids=decision["target_ids"], profile_id=decision["profile_id"], relationship=decision["relationship"],
                           status="reviewed", basis="review_file", review=copy.deepcopy(decision))
        elif decision and decision["action"] == "reject":
            mapping.update(target_ids=[], profile_id=None, status="rejected", relationship="single", basis="review_file", review=copy.deepcopy(decision))
        elif decision and decision["action"] == "defer":
            mapping.update(status="proposed" if mapping["target_ids"] else "unmapped", basis="review_deferred", review=None)
        if mapping["profile_id"] is not None:
            assignment = next(a for a in out_registry["assignments"] if a["target_id"] == mapping["target_ids"][0])
            need(mapping["profile_id"] in assignment["profile_ids"], "Selected profile does not belong to the selected target.")
            profile = next(p for p in out_registry["profiles"] if p["id"] == mapping["profile_id"])
            need(mapping["status"] != "reviewed" or not profile_issues(member["variable"], profile), "Reviewed profile conflicts with a known source type/unit; propose a distinct representation.")
            mapping["domain_assessment"] = assess_measurement(member, [field_map[f] for f in member["field_ids"]],
                mapping["target_ids"][0], mapping["profile_id"], out_registry, (mapping["review"] or {}).get("context", {}))
        proposal = {"id": stable_id("seed_link_", [mid]), "member_id": mid, "source_id": member["source_id"],
                    "variable_name": member["variable"]["name"], "definition": member["variable"]["definition"],
                    "evidence_refs": member["field_ids"], "candidates": candidates, "status": mapping["status"],
                    "domain_assessment": mapping["domain_assessment"],
                    "extension_needed": not candidates, "new_target_suggestion": new_target_suggestion(member) if not candidates else None,
                    "source_definition_sha256": object_hash(member["variable"])}
        proposals.append(proposal)
        mappings.append(mapping)
        domain_changes.extend(domain_proposals(mapping, member, [field_map[f] for f in member["field_ids"]]))
    result = copy.deepcopy(taxonomy)
    result.update(schema_version=4, version=version, base_version=taxonomy["version"], status="candidate")
    result["concept_seed"] = {"schema_version": 1, "policy": POLICY, "catalog": out_catalog, "value_domains": out_registry,
        "mappings": mappings, "field_profiles": [copy.deepcopy(field_map[k]) for k in sorted(field_map)],
        "review": copy.deepcopy(review), "lineage": {**binding, "previous_taxonomy_sha256": runs.digest_bytes(document_bytes(previous)) if previous else None}, "review_required": True}
    validate_taxonomy(result)
    statuses = Counter(m["status"] for m in mappings)
    report = {"schema_version": 1, "policy": POLICY, "taxonomy_version": version, "review_required": True,
        "source_ids": sorted({m["source_id"] for m in mappings}), "operational_variables": len(result["variables"]),
        "source_members": len(mappings), "concepts": len(out_catalog["concepts"]), "metadata_fields": len(out_catalog["measurement_metadata"]),
        "domain_profiles": len(out_registry["profiles"]), "mapping_status_counts": dict(sorted(statuses.items())),
        "reviewed_extensions": len(review["extensions"]), "new_concepts": len(out_catalog["concepts"]) - len(catalog["concepts"]),
        "domain_proposals": len(domain_changes),
        "linked_concepts": len({t for m in mappings for t in m["target_ids"] if t.startswith("concept.")}),
        "domain_assessed_members": sum(m["domain_assessment"] is not None for m in mappings),
        "checked_values": sum(len(m["domain_assessment"]["checks"]) for m in mappings if m["domain_assessment"]),
        "domain_status_counts": dict(Counter(m["domain_assessment"]["status"] for m in mappings if m["domain_assessment"])),
        "unprofiled_members": [m["member_id"] for m in mappings if not m["profile_id"] and m["status"] != "rejected"],
        "composite_members": [m["member_id"] for m in mappings if m["relationship"] == "composite"],
        "scope": "Concept relationships only. Original operational variables, categories, observations and causal graph are not merged, converted, split or estimated."}
    return {"taxonomy_candidate": result, "concept_catalog": out_catalog, "value_domains": out_registry,
            "concept_mappings": {"schema_version": 1, "mappings": mappings}, "change_proposals": {"schema_version": 1, "proposals": proposals, "domain_proposals": domain_changes},
            "review_decisions": copy.deepcopy(review), "review_report": report}


def make_review_template(artifacts):
    taxonomy = artifacts["taxonomy_candidate"]
    seed = taxonomy["concept_seed"]
    decisions = []
    for mapping in seed["mappings"]:
        if mapping["review"] is not None:
            decisions.append(copy.deepcopy(mapping["review"]))
        else:
            decisions.append({"member_id": mapping["member_id"], "action": "defer", "target_ids": [], "profile_id": None,
                "relationship": "single", "context": {}, "reviewer": "unreviewed", "rationale": "Pending concept/domain review; see candidate suggestions.", "evidence_refs": mapping["field_ids"]})
    return {"schema_version": 1, "inputs": {k: seed["lineage"][k] for k in ("catalog_sha256", "value_domains_sha256", "source_taxonomy_sha256")},
            "decisions": decisions, "extensions": copy.deepcopy(seed["review"]["extensions"])}
