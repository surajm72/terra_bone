"""Provisional outcome groupings, separate from statistical pooling decisions."""

import copy
from collections import Counter, defaultdict

from storage import EvidenceError
from taxonomy import compatible, label_key, stable_id


POLICY_VERSION = "outcome-comparability-v1"
POLICY = {"policy_version": POLICY_VERSION, "bucket_scope": "source_study",
          "cross_source_pooling": "not_assessed", "environment_compatibility": "not_assessed",
          "control_set_compatibility": "not_assessed", "statistical_eligibility": "not_assessed"}
OUTCOME_FORMS = {"individual_value", "group_mean", "group_percentage", "effect_size"}
PROFILE_FIELDS = ("id", "source_id", "source_sha256", "label", "definition", "role", "data_type", "unit", "unit_status",
                  "outcome_family", "observation_level", "record_kind", "measurement_context")
LEVELS = {
    "student": ("student", "student"), "students": ("student", "student"),
    "individual student": ("student", "student"),
    "student respondent": ("student", "student_response"),
    "student course": ("student", "student_course"),
    "student semester": ("student", "student_semester"),
    "student, second high school year": ("student", "student_second_high_school_year"),
    "student problem step": ("student", "student_problem_step"),
    "class": ("classroom", "classroom"), "classroom": ("classroom", "classroom"),
    "school": ("school", "school"), "district": ("district", "district"),
    "state": ("state", "state"), "national": ("national", "national"),
}


def observation_level(raw):
    # Explicit spelling aliases only. Participant count is never an input.
    key = label_key(raw, True).replace("-", " ") if isinstance(raw, str) else ""
    level, grain = LEVELS.get(key, ("unknown", None))
    return {"level": level, "grain": grain, "raw_label": raw,
            "status": "reported" if grain else "unresolved"}


def context_value(profile, name, identity_context=None):
    if identity_context is not None:
        value = identity_context["dimensions"][name]
        return {k: copy.deepcopy(value[k]) for k in ("status", "value")}
    keys = {"instrument": ("instrument",), "scoring": ("scoring", "statistic")}[name]
    values = [profile["measurement_context"][k] for k in keys
              if isinstance(profile["measurement_context"].get(k), str) and profile["measurement_context"][k].strip()]
    known = values and all(label_key(v) == label_key(values[0]) for v in values)
    return {"status": "known" if known else "unknown", "value": values[0] if known else None}


def describe_outcome(profile, identity_context=None):
    """Discovery metadata; no new taxonomy definitions or prose interpretation."""
    if profile.get("role") != "measure" or profile.get("outcome_family") not in {"performance", "engagement"}:
        return None
    return {"policy_version": POLICY_VERSION, "source_field_id": profile["id"],
            "outcome_family": profile["outcome_family"], "data_type": profile["data_type"], "definition": profile["definition"],
            "observation_level": observation_level(profile["observation_level"]),
            "source_record_kind": profile["record_kind"],
            "instrument": context_value(profile, "instrument", identity_context),
            "scoring": context_value(profile, "scoring", identity_context)}


def profile_snapshot(profile):
    return {k: copy.deepcopy(profile[k]) for k in PROFILE_FIELDS}


def source_definition(taxonomy, source_id, field_id, variable_id):
    """Find the original definition and any reviewed structured context."""
    if taxonomy["schema_version"] in (3, 4):
        members = [m for m in taxonomy["reconciliation"]["members"] if m["source_id"] == source_id and field_id in m["field_ids"]]
        if len(members) == 1:
            m = members[0]
            if variable_id is not None and m["canonical_variable_id"] != variable_id:
                raise EvidenceError("Outcome comparison points at another canonical definition.")
            return m["variable"], m["identity_context"]
        if variable_id is not None:
            raise EvidenceError("Outcome comparison has no source definition.")
        return None, None
    return next((v for v in taxonomy["variables"] if v["id"] == variable_id), None), None


def group_key(statistic, binding):
    if binding and binding["status"] in {"mapped", "mapped_set"}:
        return ("canonical", binding["variable_id"], tuple(sorted(binding["category_ids"])))
    label = statistic.get("group")
    return ("raw", label_key(label)) if label is not None else ("no_reported_group",)


def sample_sizes(statistic, binding, entries, study):
    wanted = group_key(statistic, binding)
    matches = [(index, entry["statistic"]) for index, entry in enumerate(entries)
               if entry["statistic"]["statistic_type"] == "sample_size" and
               group_key(entry["statistic"], entry.get("group_binding")) == wanted]
    valid = [(i, s) for i, s in matches if type(s["value"]) in (int, float) and
             s["value"] > 0 and float(s["value"]).is_integer() and s["operator"] == "="]
    status = "not_reported"
    value = None
    if matches:
        status = "reported" if len(matches) == len(valid) == 1 else "unresolved"
        value = int(valid[0][1]["value"]) if status == "reported" else None
    return {"reported_study_n": study.get("sample_size"), "reported_study_n_kind": study.get("sample_size_kind", "not_reported"),
            "outcome_group_n": value, "outcome_group_n_status": status,
            "outcome_n_statistic_indices": [i for i, _ in matches],
            "cluster_count": None, "cluster_count_status": "not_reported"}


def paper_record_unit(statistic, group_binding):
    kind = statistic["statistic_type"]
    if kind in {"group_mean", "group_percentage"}:
        status = group_binding["status"] if group_binding else None
        if status == "mapped":
            return "study_arm_summary"
        if status == "mapped_set":
            return "study_arm_set_summary"
        return "reported_group_summary"
    return "reported_effect" if kind == "effect_size" else "supporting_statistic"


def make_comparison(profile, variable_id, statistic, time_point, source_id, study_id,
                    record_unit, *, mapping_status="mapped", identity_context=None,
                    group_binding=None, entries=(), study=None):
    measurement = describe_outcome(profile, identity_context)
    issues, hard = [], []
    if measurement is None:
        raise EvidenceError("Outcome comparison requires a discovered outcome measure.")
    if variable_id is None or mapping_status != "mapped":
        hard.append("outcome_mapping_" + mapping_status)
    if measurement["observation_level"]["status"] == "unresolved":
        hard.append("unresolved_observation_level")
    if measurement["data_type"] == "unresolved":
        hard.append("unresolved_outcome_structure")
    if not isinstance(time_point, str) or not time_point.strip():
        hard.append("missing_measurement_occasion")
    form = statistic["statistic_type"]
    unit = statistic["unit"]
    is_outcome = form in OUTCOME_FORMS
    if not isinstance(unit, str) or not unit.strip() or " or " in unit:
        hard.append("missing_or_ambiguous_reported_unit")
    for name in ("instrument", "scoring"):
        if measurement[name]["status"] == "unknown":
            issues.append("missing_" + name)
    if statistic.get("adjustment") == "not_reported":
        issues.append("adjustment_not_reported")
    if record_unit == "reported_group_summary":
        issues.append("group_definition_requires_review")
    component = None
    if form == "effect_size" or measurement["data_type"] in {"categorical", "ordinal", "boolean"}:
        # A grade-A percentage must not acquire the same local bucket as grade-B,
        # nor an unspecified effect metric as another effect definition.
        component = statistic["label"]
        issues.append("reported_component_definition_requires_review")
    dimensions = {"outcome_variable_id": variable_id, "outcome_family": measurement["outcome_family"],
                  "outcome_definition": measurement["definition"],
                  "observation_level": measurement["observation_level"]["level"],
                  "observation_grain": measurement["observation_level"]["grain"],
                  "source_record_kind": measurement["source_record_kind"], "record_unit": record_unit,
                  "value_form": form, "reported_unit": unit, "time_point": time_point,
                  "adjustment": statistic.get("adjustment", "not_reported"),
                  "instrument": measurement["instrument"], "scoring": measurement["scoring"],
                  "reported_component": component}
    scope = {"source_id": source_id, "study_id": study_id}
    key = {"policy_version": POLICY_VERSION, "scope": scope, "dimensions": dimensions}
    status = "not_applicable" if not is_outcome else "unresolved" if hard else "provisional"
    return {"policy_version": POLICY_VERSION, "bucket_id": stable_id("ybucket_", key) if status == "provisional" else None,
            "status": status, "scope": scope, "dimensions": dimensions, "measurement": measurement,
            "sample_sizes": sample_sizes(statistic, group_binding, entries, study or {}),
            "review_issues": sorted(set(issues + hard)) if is_outcome else ["supporting_statistic"],
            "statistical_eligibility": "not_assessed", "cross_source_pooling": "not_assessed"}


def bucket_ids(records):
    result = set()
    for row in records:
        if row["kind"] == "statistic":
            result.add(row["payload"].get("outcome_comparison", {}).get("bucket_id"))
        elif row["kind"] == "observation":
            result.update(v["outcome_bucket_id"] for v in row["payload"]["values"])
    return result - {None}


def inventory(records):
    comparisons = [(r, r["payload"]["outcome_comparison"]) for r in records if r["kind"] == "statistic"]
    groups = defaultdict(list)
    for record, comparison in comparisons:
        if comparison["bucket_id"]:
            groups[comparison["bucket_id"]].append((record, comparison))
    buckets = []
    for bucket_id, entries in sorted(groups.items()):
        first = entries[0][1]
        buckets.append({"bucket_id": bucket_id, "scope": first["scope"], "dimensions": first["dimensions"],
                        "status": "provisional", "statistic_count": len(entries),
                        "finding_count": len({r["finding_id"] for r, _ in entries}),
                        "review_issues": sorted({i for _, c in entries for i in c["review_issues"]})})
    return {"policy": copy.deepcopy(POLICY), "bucket_count": len(buckets), "buckets": buckets,
            "statistic_status_counts": dict(sorted(Counter(c["status"] for _, c in comparisons).items())),
            "record_unit_counts": dict(sorted(Counter(c["dimensions"]["record_unit"] for _, c in comparisons).items())),
            "observation_level_counts": dict(sorted(Counter(c["dimensions"]["observation_level"] for _, c in comparisons).items()))}


def validate_comparisons(dataset, by_id):
    """Recompute metadata from the pinned definitions, parents and reported stats."""
    present = "outcome_comparability" in dataset
    rows = [r for r in dataset["records"] if r["kind"] == "statistic"]
    if not present:
        if any("outcome_comparison" in r["payload"] for r in rows):
            raise EvidenceError("Outcome comparison metadata requires its dataset policy.")
        return
    if dataset["outcome_comparability"] != POLICY:
        raise EvidenceError("Unsupported outcome comparison/pooling policy.")
    taxonomy = dataset["taxonomy"]["document"]
    sources = {r["source_id"]: r["payload"] for r in dataset["records"] if r["kind"] == "source"}
    definitions = {}
    for row in dataset["records"]:
        if row["kind"] != "finding":
            continue
        profile = row["payload"].get("outcome_profile")
        if (not isinstance(profile, dict) or set(profile) != set(PROFILE_FIELDS) or
                profile["source_id"] != row["source_id"] or
                profile["source_sha256"] != sources[row["source_id"]]["sha256"] or
                profile["outcome_family"] != row["payload"]["outcome_family"]):
            raise EvidenceError("Outcome profile has invalid source or outcome-family provenance.")
        original, context = source_definition(taxonomy, row["source_id"], profile["id"], row["variable_id"])
        if row["variable_id"] is not None and (original is None or profile["id"] not in original["evidence_refs"] or not compatible(original, profile)):
            raise EvidenceError("Outcome comparison changed its original field or measurement definition.")
        descriptor = describe_outcome(profile, context)
        if descriptor is None or row["payload"].get("outcome_measurement") != descriptor:
            raise EvidenceError("Finding outcome metadata disagrees with its source profile.")
        definitions[row["id"]] = (profile, context)
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["finding_id"]].append(row)
    for row in rows:
        saved = row["payload"].get("outcome_comparison")
        if not isinstance(saved, dict):
            raise EvidenceError("Every statistic needs explicit outcome comparison status.")
        profile, context = definitions[row["finding_id"]]
        if row["variable_id"] != by_id[row["finding_id"]]["variable_id"]:
            raise EvidenceError("Statistic and finding have different outcome definitions.")
        finding = by_id[row["finding_id"]]["payload"]
        study = by_id[row["study_id"]]["payload"]
        entries = [{"statistic": r["payload"], "group_binding": r["payload"]["group_binding"]}
                   for r in sorted(grouped[row["finding_id"]], key=lambda r: r["payload"]["source_statistic_index"])]
        expected = make_comparison(profile, row["variable_id"], row["payload"], finding["time_point"],
            row["source_id"], row["study_id"], paper_record_unit(row["payload"], row["payload"]["group_binding"]),
            mapping_status=row["payload"]["outcome_mapping_status"], identity_context=context,
            group_binding=row["payload"]["group_binding"], entries=entries, study=study)
        if saved != expected:
            raise EvidenceError("Outcome comparison metadata disagrees with its source, grouping or reported values.")
