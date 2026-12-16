"""Deterministic application of a pinned taxonomy to published study evidence."""

import copy
import math
import re
from collections import Counter

import runs
from storage import EvidenceError
from taxonomy import compatible, label_key, stable_id, validate_taxonomy
from outcome_comparability import (POLICY as COMPARISON_POLICY, describe_outcome, inventory, make_comparison,
                                   paper_record_unit, profile_snapshot, source_definition, validate_comparisons)


RECORD_KINDS = {"source", "study", "finding", "variable_role", "statistic", "observation"}


def validate_application_config(spec):
    config = spec["application"]
    fields = ("evidence_runs", "taxonomy_policy", "value_bindings")
    runs.object_fields(config, fields + (("tabular_sources",) if spec["schema_version"] == 6 else ()), "application")
    if spec["mode"] != "application" or spec["model"] is not None or spec["prompts"]:
        raise EvidenceError("Taxonomy application is deterministic; use application mode, model: null and prompts: [].")
    if spec["schema_version"] == 6:
        from tabular_application import validate_tabular_config
        validate_tabular_config(config["tabular_sources"], spec["inputs"]["source_ids"])
    if config["taxonomy_policy"] not in {"require_finalized", "allow_provisional"}:
        raise EvidenceError("Choose require_finalized or explicitly allow_provisional taxonomy policy.")
    if not isinstance(config["evidence_runs"], list) or not config["evidence_runs"]:
        raise EvidenceError("Application requires at least one completed evidence run.")
    seen = set()
    for reference in config["evidence_runs"]:
        runs.object_fields(reference, ("path", "fingerprint"), "evidence run")
        runs.text_value(reference["path"], "evidence run path")
        if not isinstance(reference["fingerprint"], str) or not runs.SHA256.fullmatch(reference["fingerprint"]) or reference["fingerprint"] in seen:
            raise EvidenceError("Pin unique evidence-run fingerprints.")
        seen.add(reference["fingerprint"])
    if not isinstance(config["value_bindings"], list):
        raise EvidenceError("value_bindings must be a list.")
    seen = set()
    for binding in config["value_bindings"]:
        runs.object_fields(binding, ("source_id", "paper_variable_id", "raw_label", "category_labels", "review_status", "rationale"), "value binding")
        for key in ("source_id", "paper_variable_id", "raw_label", "rationale"):
            runs.text_value(binding[key], "value binding " + key)
        runs.strings(binding["category_labels"], "value binding category_labels")
        key = (binding["source_id"], binding["paper_variable_id"], binding["raw_label"])
        if key in seen or binding["source_id"] not in spec["inputs"]["source_ids"] or binding["review_status"] not in {"reviewed", "provisional"}:
            raise EvidenceError("Value bindings require unique scoped labels and explicit review status.")
        seen.add(key)
    if any(policy != {"method": "all", "partition": None} for sid, policy in spec["sampling"].items()
           if sid not in config.get("tabular_sources", {})):
        raise EvidenceError("Paper application consumes all selected accepted evidence; it does not resample published findings.")


def category_matches(variable, label, source_id):
    key = label_key(label)
    return [c for c in variable["categories"] if key in {label_key(c["label"])} |
            {label_key(a["label"]) for a in c["aliases"] if a["source_id"] in (None, source_id)}]


def bind_value(variable, source_id, paper_variable_id, raw_label, bindings):
    """Use whole-label aliases or an explicit scoped set; never infer a pooled arm."""
    result = {"raw_label": raw_label, "variable_id": variable["id"] if variable else None,
              "category_ids": [], "status": "not_applicable", "review_status": "provisional", "basis": None}
    if raw_label is None:
        return result
    if variable is None or variable["data_type"] not in {"categorical", "ordinal"}:
        result["status"] = "unresolved"
        return result
    selected = next((b for b in bindings if (b["source_id"], b["paper_variable_id"], b["raw_label"]) ==
                     (source_id, paper_variable_id, raw_label)), None)
    labels = selected["category_labels"] if selected else [raw_label]
    categories = []
    for label in labels:
        matches = category_matches(variable, label, source_id)
        if len(matches) != 1:
            if selected:
                raise EvidenceError("An explicit value binding has an unknown or ambiguous category.")
            result["status"] = "ambiguous" if matches else "unresolved"
            return result
        categories.append(matches[0])
    ids = [c["id"] for c in categories]
    if len(ids) != len(set(ids)):
        raise EvidenceError("A category-set binding must not repeat semantic categories through aliases.")
    result.update(category_ids=ids, status="mapped_set" if len(ids) > 1 else "mapped",
                  review_status=selected["review_status"] if selected else categories[0]["review_status"],
                  basis="explicit_binding" if selected else "canonical_label_or_scoped_alias")
    return result


def resolve_variable(profile, mapping, taxonomy):
    variables = taxonomy["variables"]
    if taxonomy["schema_version"] in (3, 4):
        # Reconciled IDs/context can differ from a discovery's source IDs.
        # Resolve only through the recorded source member, never a global label.
        members = [m for m in taxonomy["reconciliation"]["members"]
                   if m["source_id"] == profile["source_id"] and profile["id"] in m["field_ids"]]
        if len(members) != 1:
            return None, "ambiguous" if members else "unmapped"
        member = members[0]
        if (member["source_sha256"] != profile["source_sha256"] or
                member["source_variable_id"] != mapping.get("variable_id") or
                not compatible(member["variable"], profile)):
            return None, "incompatible"
        target = next((v for v in variables if v["id"] == member["canonical_variable_id"]), None)
        return target, "unresolved_type" if target and target["data_type"] == "unresolved" else "mapped" if target else "unmapped"
    previous = next((v for v in variables if v["id"] == mapping.get("variable_id")), None)
    if previous is not None:
        if not compatible(previous, profile):
            return None, "incompatible"
        return previous, "unresolved_type" if previous["data_type"] == "unresolved" else "mapped"
    candidates = [v for v in variables if compatible(v, profile) and label_key(profile["label"], True) in
                  {label_key(v["name"], True)} | {label_key(a["label"], True) for a in v["aliases"] if a["source_id"] in (None, profile["source_id"])}]
    if len(candidates) != 1:
        return None, "ambiguous" if candidates else "unmapped"
    return candidates[0], "unresolved_type" if candidates[0]["data_type"] == "unresolved" else "mapped"


def build_dataset(application_run_id, taxonomy, taxonomy_sha256, upstream, sources, value_bindings):
    validate_taxonomy(taxonomy)
    records, review_items, coverage = [], [], []
    expected_sources = {s["source_id"]: s for s in sources}
    processed, used_binding_keys = set(), set()

    def add(kind, identity, source_id, payload, study_id=None, finding_id=None, variable_id=None):
        record_id = stable_id(kind + "_", identity)
        records.append({"id": record_id, "kind": kind, "source_id": source_id, "study_id": study_id,
                        "finding_id": finding_id, "variable_id": variable_id, "payload": copy.deepcopy(payload)})
        return record_id

    for bundle in upstream:
        fields = {p["id"]: p for p in bundle["mappings"]["fields"]}
        mappings = {m["field_id"]: m for m in bundle["mappings"]["mappings"]}
        profiles = {(p["source_id"], p["paper_variable_id"]): p for p in fields.values() if p.get("source_kind") == "research_paper"}
        for paper in bundle["papers"]:
            sid = paper["source_id"]
            if sid not in expected_sources:
                continue
            if sid in processed or paper["source_sha256"] != expected_sources[sid]["sha256"]:
                raise EvidenceError("Each selected paper must have one accepted extraction matching its source hash.")
            processed.add(sid)
            add("source", [sid, paper["source_sha256"]], sid, {**expected_sources[sid], "evidence_run_id": bundle["run_id"],
                "evidence_fingerprint": bundle["fingerprint"], "extraction_method": paper["extraction_method"],
                "accepted_model": paper["accepted_model"], "coverage_notes": paper["coverage_notes"]})
            variable_map = {}
            for variable in paper["variables"]:
                profile = profiles.get((sid, variable["id"]))
                if profile is None or profile["id"] not in mappings or profile["source_sha256"] != paper["source_sha256"]:
                    raise EvidenceError("Accepted paper variables require their frozen discovery field mappings.")
                variable_map[variable["id"]] = resolve_variable(profile, mappings[profile["id"]], taxonomy)
            for binding in value_bindings:
                if binding["source_id"] == sid:
                    if binding["paper_variable_id"] not in variable_map:
                        raise EvidenceError("A value binding references an unknown paper variable.")
                    canonical, _ = variable_map[binding["paper_variable_id"]]
                    bind_value(canonical, sid, binding["paper_variable_id"], binding["raw_label"], value_bindings)
            study_ids = {}
            for study in paper["studies"]:
                study_ids[study["id"]] = add("study", [sid, paper["source_sha256"], study["id"]], sid, study)
                records[-1]["study_id"] = study_ids[study["id"]]
            for finding in paper["findings"]:
                if finding.get("source_verified") is not True:
                    raise EvidenceError("Application requires source-validated findings from a completed extraction.")
                if finding["study_id"] not in study_ids:
                    raise EvidenceError("A finding references an unknown study.")
                study_id = study_ids[finding["study_id"]]
                outcome, outcome_status = variable_map[finding["outcome_variable_id"]]
                outcome_id = outcome["id"] if outcome else None
                outcome_profile = profiles[(sid, finding["outcome_variable_id"])]
                _, identity_context = source_definition(taxonomy, sid, outcome_profile["id"], outcome_id)
                finding_id = add("finding", [sid, paper["source_sha256"], finding["id"]], sid,
                    {**{k: v for k, v in finding.items() if k not in {"statistics", "relations"}},
                     "outcome_profile": profile_snapshot(outcome_profile),
                     "outcome_measurement": describe_outcome(outcome_profile, identity_context)}, study_id, variable_id=outcome_id)
                records[-1]["finding_id"] = finding_id
                roles = [{"variable_id": finding["outcome_variable_id"], "role": "outcome", "rationale": "Measured outcome of this reported finding.", "citations": finding["citations"]}] + finding["relations"]
                assigned = [role for role in roles if role["role"] == "assigned_intervention"]
                assigned_variable = variable_map[assigned[0]["variable_id"]][0] if len(assigned) == 1 else None
                assigned_local = assigned[0]["variable_id"] if len(assigned) == 1 else None

                def binding(label):
                    bound = bind_value(assigned_variable, sid, assigned_local, label, value_bindings)
                    if bound["basis"] == "explicit_binding":
                        used_binding_keys.add((sid, assigned_local, label))
                    return bound

                intervention, comparator = binding(finding["intervention"]), binding(finding["comparator"])
                mapping_issues = []
                for role in roles:
                    canonical, status = variable_map[role["variable_id"]]
                    if status != "mapped":
                        mapping_issues.append({"paper_variable_id": role["variable_id"], "status": status})
                    payload = {**role, "paper_variable_id": role["variable_id"], "mapping_status": status,
                               "value": None, "value_status": "reported_in_statistics" if role["role"] == "outcome" else "not_reported",
                               "review_status": canonical["review_status"] if canonical else "unresolved"}
                    if role["role"] == "assigned_intervention":
                        payload.update(intervention=intervention, comparator=comparator, value_status="condition_labels")
                    if role["role"] in {"described_component", "hypothesized_contributor"}:
                        payload["value_status"] = "described_only"
                    add("variable_role", [finding_id, role["variable_id"], role["role"]], sid, payload, study_id, finding_id, canonical["id"] if canonical else None)
                entries = [{"statistic": s, "group_binding": binding(s["group"])} for s in finding["statistics"]]
                finding_buckets = set()
                for index, entry in enumerate(entries):
                    statistic, bound = entry["statistic"], entry["group_binding"]
                    comparison = make_comparison(outcome_profile, outcome_id, statistic, finding["time_point"],
                        sid, study_id, paper_record_unit(statistic, bound), mapping_status=outcome_status,
                        identity_context=identity_context, group_binding=bound, entries=entries,
                        study=next(s for s in paper["studies"] if s["id"] == finding["study_id"]))
                    if comparison["bucket_id"]:
                        finding_buckets.add(comparison["bucket_id"])
                    add("statistic", [finding_id, index], sid, {**statistic, "source_statistic_index": index,
                        "group_binding": bound, "outcome_mapping_status": outcome_status,
                        "value_origin": "reported", "derived": False, "outcome_comparison": comparison}, study_id, finding_id, outcome_id)
                flags = []
                if outcome_status != "mapped":
                    flags.append("outcome_mapping_" + outcome_status)
                if mapping_issues:
                    flags.append("variable_mappings_require_review")
                if any(b["status"] not in {"mapped", "mapped_set"} for b in (intervention, comparator)):
                    flags.append("comparison_labels_unresolved")
                statistics = finding["statistics"]
                types = {s["statistic_type"] for s in statistics}
                contrast_types = {s["statistic_type"] for s in statistics if s["group"] is None}
                precision = "standard_error" in contrast_types or {"confidence_interval_low", "confidence_interval_high"} <= contrast_types
                if not precision:
                    flags.append("contrast_precision_not_reported")
                if "sample_size" not in types:
                    flags.append("outcome_sample_size_not_reported")
                if not types & {"group_mean", "group_percentage", "effect_size"}:
                    flags.append("outcome_estimate_not_reported")
                if outcome and (outcome["unit_status"] == "unknown" or (outcome["unit"] and " or " in outcome["unit"])):
                    flags.append("canonical_unit_requires_review")
                if finding["review_status"] != "reviewed" or taxonomy["status"] != "finalized":
                    flags.append("provisional_evidence_or_taxonomy")
                coverage.append({"finding_id": finding_id, "source_finding_id": finding["id"], "source_id": sid,
                    "outcome_variable_id": outcome_id, "mapping_issues": mapping_issues,
                    "has_reported_effect_size": "effect_size" in types, "has_reported_precision": precision,
                    "has_outcome_sample_size": "sample_size" in types,
                    "has_bound_comparison": all(b["status"] in {"mapped", "mapped_set"} for b in (intervention, comparator)),
                    "outcome_bucket_ids": sorted(finding_buckets), "cross_source_pooling": "not_assessed",
                    "statistical_eligibility": "not_assessed", "causal_identification": "not_assessed", "flags": flags})
                review_items.extend({"finding_id": finding_id, "source_id": sid, "kind": flag} for flag in flags)
    if processed != set(expected_sources):
        raise EvidenceError("The application evidence does not cover exactly the selected sources.")
    supplied = {(b["source_id"], b["paper_variable_id"], b["raw_label"]) for b in value_bindings}
    if supplied - used_binding_keys:
        raise EvidenceError("An explicit value binding was not used by any selected comparison or statistic.")
    body = {"schema_version": 1, "kind": "paper_evidence", "application_run_id": application_run_id,
            "review_status": "provisional", "review_required": True,
            "outcome_comparability": copy.deepcopy(COMPARISON_POLICY),
            "taxonomy": {"taxonomy_id": taxonomy["taxonomy_id"], "version": taxonomy["version"], "status": taxonomy["status"],
                         "sha256": taxonomy_sha256, "document": copy.deepcopy(taxonomy)},
            "upstream_runs": [{"run_id": u["run_id"], "fingerprint": u["fingerprint"]} for u in upstream],
            "record_counts": dict(sorted(Counter(r["kind"] for r in records).items())), "records": records}
    fingerprint = runs.digest_bytes(runs.canonical(body))
    dataset = {**body, "dataset_id": "dataset-" + fingerprint[:24], "fingerprint": fingerprint}
    validate_dataset(dataset)
    report = {"schema_version": 1, "dataset_id": dataset["dataset_id"], "review_required": True,
              "record_counts": dataset["record_counts"], "finding_checks": coverage, "review_items": review_items,
              "flag_counts": dict(sorted(Counter(i["kind"] for i in review_items).items())),
              "outcome_comparability": inventory(records),
              "interpretation": "Readiness inventory only; no statistical eligibility or causal identification has been certified."}
    return dataset, report


def validate_dataset(dataset):
    if isinstance(dataset, dict) and dataset.get("schema_version") == 3:
        from analysis_model import validate_analysis
        return validate_analysis(dataset)
    fields = {"schema_version", "kind", "application_run_id", "review_status", "review_required", "taxonomy", "upstream_runs", "record_counts", "records", "dataset_id", "fingerprint"}
    if "outcome_comparability" in dataset:
        fields.add("outcome_comparability")
    runs.object_fields(dataset, fields, "dataset")
    if (dataset["schema_version"], dataset["kind"]) not in {(1, "paper_evidence"), (2, "mixed_evidence")} or dataset["review_status"] != "provisional" or dataset["review_required"] is not True:
        raise EvidenceError("Unsupported dataset contract or review status.")
    taxonomy = validate_taxonomy(dataset["taxonomy"]["document"])
    if (taxonomy["taxonomy_id"], taxonomy["version"], taxonomy["status"]) != (dataset["taxonomy"]["taxonomy_id"], dataset["taxonomy"]["version"], dataset["taxonomy"]["status"]):
        raise EvidenceError("Dataset taxonomy metadata does not match its pinned document.")
    if not runs.SHA256.fullmatch(dataset["taxonomy"]["sha256"]):
        raise EvidenceError("Dataset taxonomy requires its original file hash.")
    variables = {v["id"]: v for v in taxonomy["variables"]}
    records = dataset["records"]
    if not isinstance(records, list) or not records:
        raise EvidenceError("Dataset records must be nonempty.")
    by_id = {}
    for record in records:
        runs.object_fields(record, ("id", "kind", "source_id", "study_id", "finding_id", "variable_id", "payload"), "dataset record")
        if record["id"] in by_id or record["kind"] not in RECORD_KINDS or (record["kind"] == "observation" and dataset["schema_version"] != 2) or not isinstance(record["payload"], dict):
            raise EvidenceError("Duplicate or invalid dataset record.")
        by_id[record["id"]] = record
        if record["variable_id"] is not None and record["variable_id"] not in variables:
            raise EvidenceError("A dataset value refers to a variable outside the pinned taxonomy.")
    sources = {r["source_id"] for r in records if r["kind"] == "source"}
    if len(sources) != sum(r["kind"] == "source" for r in records):
        raise EvidenceError("Each dataset source requires exactly one source record.")

    def check_binding(binding):
        variable = variables.get(binding["variable_id"])
        categories = binding["category_ids"]
        if not isinstance(categories, list) or len(categories) != len(set(categories)):
            raise EvidenceError("Dataset condition bindings must have unique category IDs.")
        if binding["status"] not in {"mapped", "mapped_set", "unresolved", "ambiguous", "not_applicable"}:
            raise EvidenceError("Invalid dataset condition-binding status.")
        if categories and (variable is None or not set(categories) <= {c["id"] for c in variable["categories"]}):
            raise EvidenceError("A dataset condition category does not belong to its canonical X variable.")
        if (binding["status"] == "mapped" and len(categories) != 1) or (binding["status"] == "mapped_set" and len(categories) < 2) or (binding["status"] in {"unresolved", "ambiguous", "not_applicable"} and categories):
            raise EvidenceError("Condition-binding status and cardinality disagree.")
    for record in records:
        if record["source_id"] not in sources:
            raise EvidenceError("A dataset record refers to an unknown source.")
        kind = record["kind"]
        if ((kind in {"source", "observation"} and any(record[k] is not None for k in ("study_id", "finding_id", "variable_id"))) or
            (kind == "study" and (record["study_id"] != record["id"] or record["finding_id"] is not None or record["variable_id"] is not None)) or
            (kind == "finding" and (record["study_id"] is None or record["finding_id"] != record["id"])) or
            (kind in {"variable_role", "statistic"} and (record["study_id"] is None or record["finding_id"] is None))):
            raise EvidenceError("Dataset record hierarchy is invalid for its record kind.")
        for key, kind in (("study_id", "study"), ("finding_id", "finding")):
            if record[key] is not None:
                parent = by_id.get(record[key])
                if parent is None or parent["kind"] != kind or parent["source_id"] != record["source_id"]:
                    raise EvidenceError("Dataset references must stay within their source and record kind.")
                if key == "finding_id" and parent["study_id"] != record["study_id"]:
                    raise EvidenceError("Dataset findings and values must belong to the same study.")
        if record["kind"] == "statistic":
            value = record["payload"]["value"]
            if type(value) not in (int, float) or not math.isfinite(value) or record["payload"].get("derived") is not False or record["payload"].get("value_origin") != "reported":
                raise EvidenceError("Application statistics must retain reported numeric values.")
            check_binding(record["payload"]["group_binding"])
        if record["kind"] == "variable_role" and record["payload"]["role"] == "assigned_intervention":
            for key in ("intervention", "comparator"):
                check_binding(record["payload"][key])
    if dict(Counter(r["kind"] for r in records)) != dataset["record_counts"]:
        raise EvidenceError("Dataset counts do not match its records.")
    validate_comparisons(dataset, by_id)
    if dataset["schema_version"] == 2:
        from tabular_application import validate_observations
        if "outcome_comparability" not in dataset or not any(r["kind"] == "finding" for r in records):
            raise EvidenceError("Mixed evidence requires paper findings and an explicit outcome comparison policy.")
        validate_observations(dataset, by_id, variables)
    body = {k: v for k, v in dataset.items() if k not in {"dataset_id", "fingerprint"}}
    checksum = runs.digest_bytes(runs.canonical(body))
    if dataset["fingerprint"] != checksum or dataset["dataset_id"] != "dataset-" + checksum[:24]:
        raise EvidenceError("Dataset failed its content fingerprint check.")
    return dataset
