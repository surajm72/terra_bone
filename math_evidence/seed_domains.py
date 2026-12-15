#!/usr/bin/env python3
"""Inspect and check proposed value domains for the Algebra I concept seed.

This companion contract is deliberately separate from operational taxonomy
schemas. Checks report review items; they do not alter data or approve a mapping.
"""

import argparse
import copy
import hashlib
import json
import math
import sys
from datetime import date, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_REGISTRY = ROOT / "taxonomies/algebra_seed_value_domains_v1.json"
DATA_TYPES = {"continuous", "integer", "boolean", "categorical", "ordinal", "text", "datetime"}
REVIEW_STATES = {"provisional", "reviewed"}
PROFILE_FIELDS = {"id", "label", "data_type", "unit", "unit_status", "bounds", "bounds_status",
                  "category_policy", "categories", "cardinality", "required_context", "review_status", "rationale"}
BOUND_FIELDS = {"minimum", "maximum", "minimum_inclusive", "maximum_inclusive"}


class DomainError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise DomainError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def strings(value):
    return isinstance(value, list) and all(nonempty(v) for v in value) and len(value) == len(set(value))


def numeric(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def label_key(value):
    return value.strip().casefold()


def validate_bounds(bounds):
    require(isinstance(bounds, dict) and {"minimum", "maximum"} <= set(bounds) <= BOUND_FIELDS,
            "Bounds need minimum/maximum and optional inclusive flags.")
    for key in ("minimum", "maximum"):
        require(bounds[key] is None or numeric(bounds[key]), "Bounds must be finite numbers or null.")
    for key in ("minimum_inclusive", "maximum_inclusive"):
        require(type(bounds.get(key, True)) is bool, "Boundary inclusion must be boolean.")
    low, high = bounds["minimum"], bounds["maximum"]
    if low is not None and high is not None:
        require(low <= high, "Minimum cannot exceed maximum.")
        require(low < high or (bounds.get("minimum_inclusive", True) and bounds.get("maximum_inclusive", True)),
                "Bounds describe an empty interval.")


def validate_profile(profile):
    require(isinstance(profile, dict) and set(profile) == PROFILE_FIELDS, "Invalid domain profile fields.")
    require(all(nonempty(profile[k]) for k in ("id", "label", "rationale")), "Profiles need IDs, labels and rationales.")
    dtype = profile["data_type"]
    require(dtype in DATA_TYPES and profile["review_status"] in REVIEW_STATES, "Invalid profile type or review status.")
    require(strings(profile["required_context"]), "Required context must contain unique field names.")
    require(profile["cardinality"] in {"single", "multiple", "source_defined"}, "Invalid value cardinality.")
    require(profile["unit_status"] in {"known", "source_defined", "not_applicable"}, "Invalid unit status.")
    require((profile["unit_status"] == "known" and nonempty(profile["unit"])) or
            (profile["unit_status"] != "known" and profile["unit"] is None), "Unit and unit status disagree.")
    if dtype in {"continuous", "integer"}:
        require(profile["cardinality"] == "single", "Numeric profiles describe a single measured value.")
        require(profile["unit_status"] != "not_applicable", "Numeric measurements need a unit or source-defined unit.")
        require(profile["bounds_status"] in {"proposed", "source_defined"}, "Numeric profiles need a bounds status.")
        validate_bounds(profile["bounds"])
        if profile["bounds_status"] == "source_defined":
            require(profile["bounds"]["minimum"] is None and profile["bounds"]["maximum"] is None,
                    "Source-defined bounds cannot also declare a universal interval.")
    else:
        require(profile["bounds"] is None and profile["bounds_status"] == "not_applicable", "Only numeric profiles have bounds.")
        require(profile["unit_status"] == "not_applicable", "Non-numeric profiles must not invent numeric units.")
    policy, categories = profile["category_policy"], profile["categories"]
    require(isinstance(categories, list), "Categories must be a list.")
    if dtype in {"categorical", "ordinal"}:
        require(policy in {"source_defined", "extendable", "closed"}, "Categorical profiles need a category policy.")
        require((policy == "source_defined" and not categories) or (policy != "source_defined" and categories),
                "Source-defined categories are supplied per measurement; other domains enumerate their starting values.")
    else:
        require(policy == "not_applicable" and not categories, "Only categorical/ordinal profiles enumerate categories.")
        require(profile["cardinality"] != "source_defined", "Source-defined cardinality is for categorical measurements.")
    labels, values, orders, alias_labels = {}, set(), [], []
    for category in categories:
        require(isinstance(category, dict) and set(category) == {"value", "label", "order", "aliases"}, "Invalid category fields.")
        require(nonempty(category["value"]) and nonempty(category["label"]) and category["value"] not in values,
                "Categories need distinct values and labels.")
        values.add(category["value"])
        keys = {label_key(category["value"]), label_key(category["label"])}
        require(not keys & set(labels), "Category values/labels must be unambiguous.")
        labels.update({k: category["value"] for k in keys})
        require(category["order"] is None or type(category["order"]) is int, "Category order must be an integer or null.")
        orders.append(category["order"])
        require(isinstance(category["aliases"], list), "Aliases must be a list.")
        for alias in category["aliases"]:
            require(isinstance(alias, dict) and set(alias) == {"label", "source_id", "evidence_refs", "review_status"}, "Invalid alias fields.")
            require(nonempty(alias["label"]) and (alias["source_id"] is None or nonempty(alias["source_id"])), "Invalid alias label/scope.")
            require(strings(alias["evidence_refs"]) and alias["review_status"] in REVIEW_STATES, "Invalid alias evidence/review status.")
            if alias["review_status"] == "reviewed":
                require(alias["evidence_refs"], "Reviewed aliases need evidence references.")
            alias_labels.append((label_key(alias["label"]), alias["source_id"], category["value"]))
    for index, (label, source, value) in enumerate(alias_labels):
        require(label not in labels or labels[label] == value, "Alias conflicts with a canonical category.")
        require(not any(label == other_label and value != other_value and
                        (source is None or other_source is None or source == other_source)
                        for other_label, other_source, other_value in alias_labels[:index]),
                "Alias scopes overlap for different categories.")
    if dtype == "ordinal" and categories:
        require(None not in orders and len(orders) == len(set(orders)), "Enumerated ordinal values need unique ordering.")


def validate_registry(registry, catalog, catalog_bytes=None):
    require(isinstance(registry, dict) and set(registry) == {"schema_version", "kind", "version", "base_version", "base_sha256",
            "review_status", "catalog", "policy", "revision_policy", "revision_note", "profiles", "assignments"}, "Invalid registry fields.")
    require(type(registry["schema_version"]) is int and registry["schema_version"] == 1 and registry["kind"] == "seed_value_domains",
            "Unsupported seed-domain schema.")
    require(nonempty(registry["version"]) and registry["review_status"] in REVIEW_STATES, "Invalid registry version/review state.")
    base, base_hash = registry["base_version"], registry["base_sha256"]
    require((base is None and base_hash is None) or (nonempty(base) and base != registry["version"] and
            isinstance(base_hash, str) and len(base_hash) == 64 and all(c in "0123456789abcdef" for c in base_hash)),
            "A revision needs a different base version and its SHA-256.")
    require(nonempty(registry["revision_policy"]) and nonempty(registry["revision_note"]), "Describe the revision policy and reason.")
    ref = registry["catalog"]
    require(isinstance(ref, dict) and set(ref) == {"path", "catalog_id", "version", "sha256"}, "Invalid catalog reference.")
    require(nonempty(ref["path"]) and isinstance(ref["sha256"], str) and len(ref["sha256"]) == 64 and
            all(c in "0123456789abcdef" for c in ref["sha256"]), "Invalid catalog path/hash.")
    require(ref["catalog_id"] == catalog["catalog_id"] and ref["version"] == catalog["version"], "Catalog ID/version mismatch.")
    if catalog_bytes is not None:
        require(hashlib.sha256(catalog_bytes).hexdigest() == ref["sha256"], "Pinned catalog SHA-256 mismatch; revise the domain registry explicitly.")
    policy = registry["policy"]
    require(isinstance(policy, dict) and set(policy) == {"mode", "missing_statuses", "required_context"}, "Invalid domain policy.")
    require(policy["mode"] == "review_only", "This seed checker supports review_only, not automatic application.")
    require(strings(policy["missing_statuses"]) and policy["missing_statuses"] and "reported" not in policy["missing_statuses"], "Invalid missing statuses.")
    require(strings(policy["required_context"]), "Invalid global context requirements.")
    require(isinstance(registry["profiles"], list) and registry["profiles"], "Declare domain profiles.")
    profile_map = {}
    for profile in registry["profiles"]:
        validate_profile(profile)
        require(profile["id"] not in profile_map, "Duplicate domain profile ID.")
        profile_map[profile["id"]] = profile
    targets = {v["id"]: v for v in catalog["concepts"] + catalog["measurement_metadata"]}
    require(len(targets) == len(catalog["concepts"]) + len(catalog["measurement_metadata"]), "Duplicate catalog target ID.")
    require(isinstance(registry["assignments"], list), "Assignments must be a list.")
    seen, used = set(), set()
    for assignment in registry["assignments"]:
        require(isinstance(assignment, dict) and set(assignment) == {"target_id", "profile_ids", "required_context", "note"}, "Invalid assignment fields.")
        target = assignment["target_id"]
        require(target in targets and target not in seen, "Unknown or duplicate assignment target.")
        seen.add(target)
        require(strings(assignment["profile_ids"]) and assignment["profile_ids"] and set(assignment["profile_ids"]) <= set(profile_map), "Invalid assigned profiles.")
        used.update(assignment["profile_ids"])
        require(strings(assignment["required_context"]) and nonempty(assignment["note"]), "Assignments need context requirements and a note.")
        preferred = targets[target].get("preferred_value_type", targets[target].get("value_type"))
        require(any(profile_map[p]["data_type"] == preferred for p in assignment["profile_ids"]), "Assignment omits the target's preferred type.")
    require(seen == set(targets), "Every concept and metadata field needs exactly one domain assignment.")
    require(used == set(profile_map), "Remove unused domain profiles.")
    return registry


def read_json(path):
    def reject_constant(value):
        raise DomainError("Non-finite JSON number: " + value)
    return json.loads(Path(path).read_text(encoding="utf-8"), parse_constant=reject_constant)


def load_registry(path=DEFAULT_REGISTRY, catalog_path=None):
    registry = read_json(path)
    if catalog_path is None:
        relative = Path(path).resolve().parent / registry["catalog"]["path"]
        catalog_path = relative if relative.is_file() else ROOT / registry["catalog"]["path"]
    catalog_path = Path(catalog_path)
    raw = catalog_path.read_bytes()
    catalog = read_json(catalog_path)
    return validate_registry(registry, catalog, raw), catalog


def revise(registry_path, output_path, version, note, catalog_path=None):
    """Create a separately reviewable revision; never overwrite either snapshot."""
    registry, catalog = load_registry(registry_path, catalog_path)
    require(nonempty(version) and version != registry["version"], "Choose a new nonempty revision version.")
    require(nonempty(note), "Describe the reason for this revision.")
    revised = copy.deepcopy(registry)
    revised.update(version=version, base_version=registry["version"],
                   base_sha256=hashlib.sha256(Path(registry_path).read_bytes()).hexdigest(),
                   review_status="provisional", revision_note=note)
    for profile in revised["profiles"]:
        profile["review_status"] = "provisional"
    validate_registry(revised, catalog)
    with Path(output_path).open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(revised, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    return {"path": str(output_path), "version": version, "base_version": revised["base_version"],
            "base_sha256": revised["base_sha256"], "review_status": "provisional"}


def describe(registry, target_id):
    matches = [a for a in registry["assignments"] if a["target_id"] == target_id]
    require(len(matches) == 1, "Use a full concept.* or metadata.* target ID from the catalog.")
    result = copy.deepcopy(matches[0])
    result["profiles"] = [copy.deepcopy(p) for pid in result["profile_ids"] for p in registry["profiles"] if p["id"] == pid]
    result.update(registry_version=registry["version"], review_status=registry["review_status"], application_policy="review_only")
    return result


def assess_value(registry, target_id, profile_id, value, unit=None, context=None, value_status="reported"):
    """Assess an explicitly selected representation without changing the input or registry."""
    description = describe(registry, target_id)
    require(profile_id in description["profile_ids"], "The selected profile is not assigned to this target.")
    profile = next(p for p in description["profiles"] if p["id"] == profile_id)
    require(context is None or isinstance(context, dict), "Measurement context must be an object.")
    context = {} if context is None else context
    require(value_status in {"reported", *registry["policy"]["missing_statuses"]}, "Unknown value status.")
    result = {"target_id": target_id, "profile_id": profile_id, "registry_version": registry["version"],
              "catalog": copy.deepcopy(registry["catalog"]), "context": copy.deepcopy(context),
              "raw_value": copy.deepcopy(value), "unit": unit, "value_status": value_status,
              "canonical_value": None, "status": None, "approved": False, "review_required": True, "issues": []}

    def issue(code, message, level="review", **extra):
        result["issues"].append({"code": code, "level": level, "message": message, **extra})

    def finish():
        levels = {i["level"] for i in result["issues"]}
        result["status"] = "violates_domain" if "error" in levels else "needs_review" if levels else "missing" if value_status != "reported" else "compatible"
        return result

    if value_status != "reported":
        if value is not None:
            issue("missing_status_with_value", "Keep the source sentinel in evidence; a non-reported normalized value must be null.", "error")
        return finish()
    if value is None:
        issue("missing_status_required", "A null value needs an explicit missing/suppressed/not-reported status.")
        return finish()
    required = set(registry["policy"]["required_context"] + description["required_context"] + profile["required_context"])
    missing = sorted(k for k in required if k not in context or context[k] is None or context[k] == "" or context[k] == [] or context[k] == {})
    if missing:
        issue("missing_measurement_context", "Supply the required source/measurement context.", fields=missing)
    if profile["unit_status"] == "known" and unit != profile["unit"]:
        issue("unit_mismatch", "Select a matching representation or propose a documented conversion; no conversion was applied.", "error", expected=profile["unit"])
    elif profile["unit_status"] == "source_defined" and not nonempty(unit):
        issue("source_unit_required", "Record the source's unit; no universal unit was assumed.")
    elif profile["unit_status"] == "not_applicable" and unit is not None:
        issue("unexpected_unit", "This representation does not take a numeric unit.", "error")
    cardinality = profile["cardinality"]
    if cardinality == "source_defined":
        cardinality = context.get("value_cardinality")
        if cardinality not in {"single", "multiple"}:
            issue("source_cardinality_required", "Record whether this source allows one or multiple category values.")
            cardinality = "multiple" if isinstance(value, list) else "single"
    if cardinality == "multiple":
        if not isinstance(value, list) or not value:
            issue("cardinality_mismatch", "This representation expects a nonempty list.", "error")
            return finish()
        values = value
    else:
        if isinstance(value, list):
            issue("cardinality_mismatch", "This representation expects one value.", "error")
            return finish()
        values = [value]
    dtype = profile["data_type"]
    source_bounds = None
    if profile["bounds_status"] == "source_defined":
        source_bounds = context.get("source_bounds")
        try:
            validate_bounds(source_bounds)
            if source_bounds["minimum"] is None and source_bounds["maximum"] is None:
                issue("source_bounds_unresolved", "The instrument's bounds remain unknown; do not infer them from observed minimum/maximum.")
        except DomainError as exc:
            issue("source_bounds_required", str(exc))
            source_bounds = None
    canonical = []
    for item in values:
        if dtype in {"integer", "continuous"}:
            if not numeric(item) or (dtype == "integer" and type(item) is float and not item.is_integer()):
                issue("type_mismatch", "Expected a finite " + dtype + " JSON number; strings and booleans are not coerced.", "error")
                continue
            bounds = source_bounds if profile["bounds_status"] == "source_defined" else profile["bounds"]
            if bounds is not None:
                low, high = bounds["minimum"], bounds["maximum"]
                below = low is not None and (item < low or (item == low and not bounds.get("minimum_inclusive", True)))
                above = high is not None and (item > high or (item == high and not bounds.get("maximum_inclusive", True)))
                if below or above:
                    issue("outside_bounds", "Value is outside this representation's declared interval; retain it for review.", "error", bounds=bounds)
        elif dtype == "boolean":
            if type(item) is not bool:
                issue("type_mismatch", "Expected JSON true/false; numeric and text codes need a reviewed source mapping.", "error")
        elif dtype in {"text", "datetime", "categorical", "ordinal"}:
            if not nonempty(item):
                issue("type_mismatch", "Expected a nonempty string in this representation.", "error")
                continue
            if dtype == "datetime":
                try:
                    if len(item) == 10:
                        date.fromisoformat(item)
                    else:
                        require("T" in item, "Use an ISO date or a timestamp with T.")
                        datetime.fromisoformat(item.replace("Z", "+00:00"))
                except (ValueError, DomainError):
                    issue("invalid_datetime", "Expected an ISO calendar date or timestamp.", "error")
            elif dtype in {"categorical", "ordinal"}:
                policy = profile["category_policy"]
                if policy == "source_defined":
                    domain = context.get("source_categories")
                    if not strings(domain) or not domain:
                        issue("source_categories_required", "Record this source's category definitions; demographic/ordinal schemes are not guessed.")
                    elif item not in domain:
                        issue("category_outside_source_domain", "Value is absent from the supplied source category domain.", "error")
                    if dtype == "ordinal":
                        order = context.get("source_category_order")
                        if not strings(order) or not strings(domain) or set(order) != set(domain):
                            issue("source_order_required", "Supply an explicit ordering covering the source category domain.")
                else:
                    matches = [c for c in profile["categories"] if label_key(item) in {label_key(c["value"]), label_key(c["label"])}]
                    if not matches:
                        aliases = [(c, a) for c in profile["categories"] for a in c["aliases"]
                                   if label_key(a["label"]) == label_key(item) and a["source_id"] in (None, context.get("source_id"))]
                        reviewed = [c for c, a in aliases if a["review_status"] == "reviewed"]
                        matches = list({c["value"]: c for c in reviewed}.values())
                        if not matches and aliases:
                            issue("alias_requires_review", "This proposed alias has not been approved; no canonical mapping was made.", suggestions=sorted({c["value"] for c, _ in aliases}))
                            continue
                    if len(matches) == 1:
                        canonical.append(matches[0]["value"])
                    elif len(matches) > 1:
                        issue("ambiguous_category", "Multiple canonical values match; resolve the aliases manually.")
                    else:
                        issue("new_category" if policy == "extendable" else "category_outside_domain",
                              "Propose an additional category or a separate measurement; the seed was not changed.",
                              "review" if policy == "extendable" else "error", proposed_value=item)
    if canonical and len(canonical) == len(values):
        if len(canonical) != len(set(canonical)):
            issue("duplicate_semantic_values", "Multiple inputs map to the same canonical category.", "error")
        else:
            result["canonical_value"] = canonical if cardinality == "multiple" else canonical[0]
    return finish()


def summary(registry, catalog):
    return {"version": registry["version"], "review_status": registry["review_status"], "mode": "review_only",
            "concepts": len(catalog["concepts"]), "metadata_fields": len(catalog["measurement_metadata"]),
            "assigned_targets": len(registry["assignments"]), "profiles": len(registry["profiles"]), "valid": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--catalog", type=Path, help="Explicit catalog snapshot, checked against the registry's hash.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="Validate definitions, coverage and the pinned catalog.")
    show = sub.add_parser("show", help="Show a concept/metadata field and its proposed measurement profiles.")
    show.add_argument("target_id")
    check = sub.add_parser("check", help="Assess a JSON value against an explicitly selected representation.")
    check.add_argument("target_id")
    check.add_argument("--profile", required=True)
    check.add_argument("--value", required=True, help="JSON value; use null with an explicit non-reported status.")
    check.add_argument("--unit")
    check.add_argument("--context", default="{}", help="JSON measurement-context object.")
    check.add_argument("--status", default="reported")
    revision = sub.add_parser("revise", help="Copy a pinned snapshot to a new provisional version without overwriting files.")
    revision.add_argument("--output", type=Path, required=True)
    revision.add_argument("--version", required=True)
    revision.add_argument("--note", required=True)
    args = parser.parse_args(argv)
    try:
        registry, catalog = load_registry(args.registry, args.catalog)
        if args.command == "validate":
            result = summary(registry, catalog)
        elif args.command == "show":
            result = describe(registry, args.target_id)
        elif args.command == "revise":
            result = revise(args.registry, args.output, args.version, args.note, args.catalog)
        else:
            result = assess_value(registry, args.target_id, args.profile, json.loads(args.value), args.unit,
                                  json.loads(args.context), args.status)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 2 if result.get("status") in {"needs_review", "violates_domain"} else 0
    except (DomainError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
