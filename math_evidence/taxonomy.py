"""Taxonomy contracts and conservative, evidence-linked dataset discovery."""

import copy
import difflib
import hashlib
import json
import re
import unicodedata

from storage import EvidenceError


DATA_TYPES = {"continuous", "integer", "boolean", "categorical", "ordinal", "text", "datetime", "unresolved"}
ROLES = {"identifier", "context", "measure", "unknown"}
REVIEW_STATES = {"provisional", "reviewed", "unresolved"}
VARIABLE_FIELDS = {"id", "name", "definition", "data_type", "unit", "unit_status",
                   "measurement_context", "outcome_family", "observation_levels", "categories",
                   "aliases", "evidence_refs", "review_status", "role", "record_kinds"}


class TaxonomyError(EvidenceError):
    pass


def stable_id(prefix, value):
    content = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return prefix + hashlib.sha256(content.encode("utf-8")).hexdigest()[:24]


def label_key(label, field=False):
    label = unicodedata.normalize("NFKC", label).casefold().strip()
    return re.sub(r"[_\s]+" if field else r"\s+", " ", label)


def require(condition, message):
    if not condition:
        raise TaxonomyError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def refs(value):
    return isinstance(value, list) and all(nonempty(item) for item in value) and len(value) == len(set(value))


def validate_alias(alias):
    require(isinstance(alias, dict) and set(alias) == {"label", "source_id", "evidence_refs", "review_status"},
            "Invalid alias fields.")
    require(nonempty(alias["label"]) and (alias["source_id"] is None or nonempty(alias["source_id"])), "Invalid alias label or scope.")
    require(refs(alias["evidence_refs"]) and alias["review_status"] in REVIEW_STATES, "Invalid alias evidence or review state.")


def validate_taxonomy(taxonomy):
    extra = {"reconciliation"} if isinstance(taxonomy, dict) and taxonomy.get("schema_version") in (3, 4) else set()
    if isinstance(taxonomy, dict) and taxonomy.get("schema_version") == 4:
        extra.add("concept_seed")
    require(isinstance(taxonomy, dict) and set(taxonomy) == {"schema_version", "taxonomy_id", "version", "status",
                                                         "base_version", "outcome_families", "variables"} | extra,
            "Invalid taxonomy document fields.")
    require(type(taxonomy["schema_version"]) is int and taxonomy["schema_version"] in (1, 2, 3, 4), "Unsupported taxonomy schema version.")
    require(nonempty(taxonomy["taxonomy_id"]) and nonempty(taxonomy["version"]), "Taxonomy IDs and versions must be nonempty.")
    require(taxonomy["status"] in {"seed", "candidate", "finalized"}, "Invalid taxonomy status.")
    require(taxonomy["base_version"] is None or nonempty(taxonomy["base_version"]), "Invalid base taxonomy version.")
    require(refs(taxonomy["outcome_families"]) and set(taxonomy["outcome_families"]) <= {"performance", "engagement"},
            "Invalid taxonomy outcome families.")
    require(isinstance(taxonomy["variables"], list), "Taxonomy variables must be a list.")
    ids = set()
    for variable in taxonomy["variables"]:
        expected = VARIABLE_FIELDS | ({"evidence_support"} if taxonomy["schema_version"] >= 2 else set())
        require(isinstance(variable, dict) and set(variable) == expected, "Invalid variable fields.")
        for name in ("id", "name", "definition"):
            require(nonempty(variable[name]), "Variable identifiers, names, and definitions must be nonempty.")
        require(variable["id"] not in ids, "Taxonomy identifiers must be unique.")
        ids.add(variable["id"])
        require(variable["data_type"] in DATA_TYPES and variable["role"] in ROLES, "Invalid variable type or role.")
        require(variable["unit_status"] in {"known", "unknown", "not_applicable"}, "Invalid unit status.")
        require((variable["unit_status"] == "known" and nonempty(variable["unit"])) or
                (variable["unit_status"] != "known" and variable["unit"] is None), "Unit value and status disagree.")
        require(isinstance(variable["measurement_context"], dict), "Measurement context must be an object.")
        require(variable["outcome_family"] is None or variable["outcome_family"] in taxonomy["outcome_families"],
                "Invalid variable outcome family.")
        require(refs(variable["observation_levels"]) and variable["observation_levels"], "Observation levels are required.")
        require(refs(variable["record_kinds"]) and variable["record_kinds"] and
                set(variable["record_kinds"]) <= {"source_row", "event", "aggregate_statistic", "study_definition"}, "Invalid variable record kinds.")
        if taxonomy["schema_version"] >= 2:
            from evidence_confidence import validate_support
            require(isinstance(variable["evidence_support"], list), "Paper evidence support must be a list.")
            for support in variable["evidence_support"]:
                validate_support(support)
        require(refs(variable["evidence_refs"]) and variable["review_status"] in REVIEW_STATES, "Invalid variable evidence or review state.")
        require(isinstance(variable["aliases"], list) and isinstance(variable["categories"], list), "Aliases and categories must be lists.")
        if variable["data_type"] not in {"categorical", "ordinal"}:
            require(not variable["categories"], "Only categorical or ordinal variables enumerate categories.")
        for alias in variable["aliases"]:
            validate_alias(alias)
        for category in variable["categories"]:
            require(isinstance(category, dict) and set(category) == {"id", "label", "order", "aliases", "evidence_refs", "review_status"},
                    "Invalid category fields.")
            require(nonempty(category["id"]) and category["id"] not in ids and nonempty(category["label"]), "Invalid or duplicate category ID.")
            ids.add(category["id"])
            require(category["order"] is None or type(category["order"]) is int, "Category order must be an integer or null.")
            require(refs(category["evidence_refs"]) and category["review_status"] in REVIEW_STATES, "Invalid category evidence or review state.")
            require(isinstance(category["aliases"], list), "Category aliases must be a list.")
            for alias in category["aliases"]:
                validate_alias(alias)
        if taxonomy["status"] == "finalized":
            require(variable["review_status"] == "reviewed" and variable["data_type"] != "unresolved", "Finalized variables must be reviewed and typed.")
            require(all(c["review_status"] == "reviewed" for c in variable["categories"]), "Finalized categories must be reviewed.")
            require(all(a["review_status"] == "reviewed" for a in variable["aliases"] +
                        [a for c in variable["categories"] for a in c["aliases"]]), "Finalized aliases must be reviewed.")
            if variable["data_type"] == "ordinal":
                orders = [c["order"] for c in variable["categories"]]
                require(None not in orders and len(orders) == len(set(orders)), "Finalized ordinal categories need unique ordering.")
    if taxonomy["schema_version"] in (3, 4):
        from taxonomy_merge import validate_reconciliation
        validate_reconciliation(taxonomy)
    if taxonomy["schema_version"] == 4:
        from seed_reconciliation import validate_seed_taxonomy
        validate_seed_taxonomy(taxonomy)
    return taxonomy


def validate_discovery_config(config, source_ids):
    require(isinstance(config, dict) and set(config) == {"base_taxonomy", "readers", "category_limit"}, "Invalid discovery configuration fields.")
    base = config["base_taxonomy"]
    require(isinstance(base, dict) and set(base) == {"path", "version", "sha256"}, "Pin the base taxonomy path, version, and SHA-256.")
    require(nonempty(base["path"]) and nonempty(base["version"]) and isinstance(base["sha256"], str) and
            re.fullmatch(r"[a-f0-9]{64}", base["sha256"]), "Invalid base taxonomy reference.")
    require(type(config["category_limit"]) is int and 1 <= config["category_limit"] <= 1000, "category_limit must be between 1 and 1000.")
    require(isinstance(config["readers"], dict) and set(config["readers"]) == set(source_ids), "Declare one reader for every selected source.")
    allowed_hints = {"role", "data_type", "unit", "definition", "outcome_family", "measurement_context", "missing_values"}
    for reader in config["readers"].values():
        require(isinstance(reader, dict) and {"format", "observation_level", "fields"} <= set(reader) <=
                {"format", "observation_level", "fields", "record_kind"}, "Invalid reader configuration fields.")
        require(reader["format"] in {"csv", "tsv", "zip_tsv", "florida_xls"}, "Supported readers: csv, tsv, zip_tsv, florida_xls. PDF extraction is not implemented.")
        require(nonempty(reader["observation_level"]) and isinstance(reader["fields"], dict), "Reader observation level and field hints are required.")
        if "record_kind" in reader:
            require(reader["record_kind"] in {"source_row", "event", "aggregate_statistic"}, "Invalid source record kind.")
        if reader["format"] == "florida_xls":
            require(reader.get("record_kind", "aggregate_statistic") == "aggregate_statistic", "Florida school results are aggregate statistics.")
        for label, hints in reader["fields"].items():
            require(nonempty(label) and isinstance(hints, dict) and set(hints) <= allowed_hints, "Invalid field hints.")
            if "role" in hints:
                require(hints["role"] in ROLES, "Invalid field role hint.")
            if "data_type" in hints:
                require(hints["data_type"] in DATA_TYPES, "Invalid field type hint.")
            if hints.get("role") == "identifier":
                require(hints.get("data_type", "text") == "text", "Identifier fields must preserve text.")
            if "unit" in hints:
                require(hints["unit"] is None or nonempty(hints["unit"]), "Invalid field unit hint.")
            if "definition" in hints:
                require(nonempty(hints["definition"]), "Invalid field definition hint.")
            if "outcome_family" in hints:
                require(hints["outcome_family"] in {None, "performance", "engagement"}, "Invalid outcome family hint.")
            if "measurement_context" in hints:
                require(isinstance(hints["measurement_context"], dict), "Field measurement context must be an object.")
            if "missing_values" in hints:
                require(isinstance(hints["missing_values"], dict) and all(isinstance(key, str) and value in
                        {"missing", "suppressed", "not_reported", "not_applicable"} for key, value in hints["missing_values"].items()),
                        "Missing-value hints must map original strings to explicit missing statuses.")


def _append_ref(item, field_id):
    if field_id not in item["evidence_refs"]:
        item["evidence_refs"].append(field_id)


def _alias(item, label, source_id, field_id):
    for alias in item["aliases"]:
        if alias["label"] == label and alias["source_id"] in (None, source_id):
            _append_ref(alias, field_id)
            return False
    item["aliases"].append({"label": label, "source_id": source_id,
                            "evidence_refs": [field_id], "review_status": "provisional"})
    return True


def _labels(item, profile, category=False):
    result = [(item["label"] if category else item["name"], "canonical_label")]
    for alias in item["aliases"]:
        if alias["source_id"] in (None, profile["source_id"]):
            result.append((alias["label"], "existing_alias"))
    return result


def compatible(variable, profile):
    same_type = variable["data_type"] == profile["data_type"] or (variable["data_type"] == "continuous" and profile["data_type"] == "integer")
    return (same_type and variable["role"] == profile["role"] and variable["unit"] == profile["unit"] and
            variable["unit_status"] == profile["unit_status"] and variable["measurement_context"] == profile["measurement_context"] and
            profile["observation_level"] in variable["observation_levels"] and profile["record_kind"] in variable["record_kinds"] and
            (variable["outcome_family"] is None or profile["outcome_family"] is None or variable["outcome_family"] == profile["outcome_family"]))


def reconcile(base, profiles, version):
    """Match known labels/aliases within context; all new semantics stay provisional."""
    validate_taxonomy(base)
    require(base["schema_version"] in (1, 2),
            "Discover against a source taxonomy; use merge_taxonomies.py to reconcile source discoveries.")
    candidate = copy.deepcopy(base)
    candidate.update(version=version, status="candidate", base_version=base["version"])
    paper_support = base["schema_version"] == 2 or any("evidence_support" in p for p in profiles)
    if paper_support:
        candidate["schema_version"] = 2
        for variable in candidate["variables"]:
            variable.setdefault("evidence_support", [])
    mappings, proposals, issues = [], [], []

    def proposal(action, field, target, detail):
        proposals.append({"id": stable_id("change_", [action, field["id"], target, detail]), "action": action,
                          "field_id": field["id"], "target_id": target, "detail": detail,
                          "evidence_refs": [field["id"]], "review_status": "provisional"})

    for profile in sorted(profiles, key=lambda p: p["id"]):
        label = profile["label"]
        matches = []
        for variable in candidate["variables"]:
            if compatible(variable, profile):
                bases = [basis for known, basis in _labels(variable, profile) if label_key(known, True) == label_key(label, True)]
                if bases:
                    matches.append((variable, bases[0]))
        mapping = {"field_id": profile["id"], "source_id": profile["source_id"], "source_label": label,
                   "variable_id": None, "status": "unresolved", "basis": None, "values": []}
        if len(matches) > 1:
            issues.append({"kind": "ambiguous_variable", "field_id": profile["id"],
                           "candidate_ids": [v["id"] for v, _ in matches]})
            mappings.append(mapping)
            continue
        if matches:
            variable, basis = matches[0]
            mapping.update(variable_id=variable["id"], status="matched", basis=basis)
            _append_ref(variable, profile["id"])
            proposal("match_variable", profile, variable["id"], basis)
            if variable["name"] != label and _alias(variable, label, profile["source_id"], profile["id"]):
                proposal("add_alias", profile, variable["id"], label)
        else:
            nearby = []
            for existing in candidate["variables"]:
                similarity = difflib.SequenceMatcher(None, label_key(existing["name"], True), label_key(label, True)).ratio()
                if similarity >= 0.8:
                    nearby.append(existing["id"])
            variable_id = stable_id("var_", [label_key(label, True), profile["data_type"], profile["role"],
                                             profile["unit"], profile["unit_status"], profile["measurement_context"], profile["observation_level"], profile["record_kind"]])
            if any(existing["id"] == variable_id for existing in candidate["variables"]):
                # A reviewed rename/scope/unit correction can retain an old ID.
                # An unmatched new definition must never reuse that identifier.
                variable_id = stable_id("var_", [variable_id, profile["id"], "unmatched_definition"])
            name = re.sub(r"[^a-z0-9]+", "_", label_key(label, True)).strip("_") or variable_id
            variable = {"id": variable_id, "name": name, "definition": profile["definition"], "data_type": profile["data_type"],
                        "role": profile["role"], "unit": profile["unit"], "unit_status": profile["unit_status"],
                        "measurement_context": copy.deepcopy(profile["measurement_context"]), "outcome_family": profile["outcome_family"],
                        "observation_levels": [profile["observation_level"]], "record_kinds": [profile["record_kind"]], "categories": [], "aliases": [],
                        "evidence_refs": [profile["id"]], "review_status": "provisional"}
            if paper_support:
                variable["evidence_support"] = []
            _alias(variable, label, profile["source_id"], profile["id"])
            candidate["variables"].append(variable)
            mapping.update(variable_id=variable_id, status="proposed", basis="new_variable")
            proposal("add_variable", profile, variable_id, label)
            issues.append({"kind": "new_variable", "field_id": profile["id"], "variable_id": variable_id})
            if nearby:
                issues.append({"kind": "possible_alias_or_context_conflict", "field_id": profile["id"],
                               "variable_id": variable_id, "candidate_ids": nearby})
        if paper_support:
            for support in profile.get("evidence_support", []):
                if support not in variable["evidence_support"]:
                    variable["evidence_support"].append(copy.deepcopy(support))
        for alias in profile.get("proposed_aliases", []):
            if _alias(variable, alias, profile["source_id"], profile["id"]):
                proposal("add_alias", profile, variable["id"], alias)
        if profile["data_type"] in {"categorical", "ordinal"}:
            if not profile["observed_values_complete"]:
                issues.append({"kind": "category_limit_exceeded", "field_id": profile["id"], "variable_id": variable["id"]})
            for observed in profile["observed_values"]:
                raw = observed["value"]
                matched = [c for c in variable["categories"] if any(label_key(known) == label_key(raw)
                           for known, _ in _labels(c, profile, category=True))]
                if len(matched) > 1:
                    mapping["values"].append({"raw_value": raw, "category_id": None, "status": "unresolved"})
                    issues.append({"kind": "ambiguous_category", "field_id": profile["id"], "raw_value": raw})
                    continue
                if matched:
                    category = matched[0]
                    _append_ref(category, profile["id"])
                    if category["label"] != raw and _alias(category, raw, profile["source_id"], profile["id"]):
                        proposal("add_category_alias", profile, category["id"], raw)
                    status = "matched"
                else:
                    category = {"id": stable_id("cat_", [variable["id"], label_key(raw)]), "label": raw.strip(), "order": observed.get("order"),
                                "aliases": [], "evidence_refs": [profile["id"]], "review_status": "provisional"}
                    variable["categories"].append(category)
                    proposal("add_category", profile, category["id"], raw)
                    status = "proposed"
                    issues.append({"kind": "new_category", "field_id": profile["id"], "category_id": category["id"]})
                for alias in observed.get("proposed_aliases", []):
                    if _alias(category, alias, profile["source_id"], profile["id"]):
                        proposal("add_category_alias", profile, category["id"], alias)
                mapping["values"].append({"raw_value": raw, "category_id": category["id"], "status": status})
        for warning in profile["warnings"]:
            issues.append({"kind": warning, "field_id": profile["id"]})
        mappings.append(mapping)
    validate_taxonomy(candidate)
    return candidate, mappings, proposals, issues
