"""Descriptive analysis views: outcome segments, coverage, design roles and rollups."""

import copy
from collections import Counter, defaultdict

import runs
from analysis_config import need, scope_matches, validate_recipe
from analysis_aggregation import aggregate
from outcome_comparability import OUTCOME_FORMS
from taxonomy import stable_id


POLICY = "analysis-preparation-v1"


def intern(collection, prefix, body):
    identifier = stable_id(prefix, body)
    collection.setdefault(identifier, {"id": identifier, **body})
    return identifier


def scope(case):
    return {"source_id": case["source_id"], "study_id": case["study_id"], "finding_id": case["finding_id"], "record_id": case["origin_record_id"]}


def matching(items, case):
    return [a for a in items if scope_matches(a["scope"], scope(case))]


def design_profile(case, records, roles_by_finding, variables, recipe):
    study = records.get(case["study_id"], {}).get("payload", {})
    finding = records.get(case["finding_id"], {}).get("payload", {})
    roles = []
    for row in roles_by_finding.get(case["finding_id"], []):
        supports = variables.get(row["variable_id"], {}).get("evidence_support", [])
        verified = sorted({s["verified_as"] for s in supports if s["finding_id"] == finding.get("id") and s["role"] == row["payload"]["role"]})
        roles.append({"variable_id": row["variable_id"], "role": row["payload"]["role"], "origin": "reported_finding_relation",
                      "verified_as": verified, "evidence_refs": [row["id"]]})
    for annotation in matching(recipe["annotations"]["roles"], case):
        roles.append({"variable_id": annotation["variable_id"], "role": annotation["role"], "origin": "review_annotation",
                      "verified_as": [], "evidence_refs": annotation["evidence_refs"], "annotation": copy.deepcopy(annotation)})
    instruments = []
    for role in roles:
        if role["role"] == "candidate_instrument":
            annotation = role["annotation"]
            instruments.append({"variable_id": role["variable_id"], "treatment_variable_id": annotation["treatment_variable_id"],
                "assumptions": annotation["assumptions"], "validity": "not_certified",
                "review_issue": "contradicted_assumption" if any(v["status"] == "contradicted" for v in annotation["assumptions"].values()) else "identification_requires_analysis_review"})
    assigned = [r["variable_id"] for r in roles if r["role"] == "assigned_intervention"]
    return {"source_id": case["source_id"], "study_id": case["study_id"], "finding_id": case["finding_id"],
        "question_kind": recipe["question"]["kind"], "reported_design": study.get("design", "not_reported"),
        "assignment_unit": study.get("assignment_unit"), "reported_claim_basis": finding.get("claim_basis"),
        "roles": roles, "candidate_instruments": instruments,
        "assignment_effect_basis": "randomization_reported_review_required" if study.get("design") == "randomized" and assigned else "not_established",
        "received_exposure_effect_basis": "requires_additional_identification", "causal_identification": "not_assessed",
        "dependence_scope": {"source_id": case["source_id"], "study_id": case["study_id"]}}


def coverage_profile(case, unit, recipe, design):
    features = {}
    for feature in unit["features"]:
        vid = feature["variable_id"]
        if vid is None:
            continue
        status = feature["status"]
        availability = "observed" if status == "reported" else "reported_measured_no_unit_value" if status == "measured_no_unit_value_reported" else status
        features[vid] = {"variable_id": vid, "availability": availability, "reported_role": feature["role"],
                         "timing": feature.get("timing", "unknown"), "used_for_adjustment": "not_reported"}
    annotations = matching(recipe["annotations"]["covariates"], case)
    need(len({a["variable_id"] for a in annotations}) == len(annotations), "Overlapping covariate annotations are ambiguous for this case.")
    for annotation in annotations:
        vid = annotation["variable_id"]
        old = features.get(vid)
        need(not old or old["availability"] not in {"observed", "reported_measured_no_unit_value"} or annotation["availability"] == "measured",
             "A covariate annotation contradicts a reported measurement.")
        availability = old["availability"] if old and annotation["availability"] == "measured" else "reported_measured_no_unit_value" if annotation["availability"] == "measured" else annotation["availability"]
        features[vid] = {"variable_id": vid, "availability": availability, "reported_role": (old or {}).get("reported_role", "review_declared_covariate"),
                         "timing": annotation["timing"], "used_for_adjustment": annotation["used_for_adjustment"]}
    declared_adjusted = sorted(v["variable_id"] for v in features.values() if v["used_for_adjustment"] == "yes")
    adjustment = case["dimensions"]["adjustment"]
    need(adjustment != "unadjusted" or not declared_adjusted, "Adjustment annotations contradict an explicitly unadjusted estimate.")
    slots = []
    for requirement in recipe["covariates"]:
        matches = [features[v] for v in requirement["variable_ids"] if v in features]
        available = [v for v in matches if v["availability"] in {"observed", "reported_measured_no_unit_value"}]
        unavailable = {v["availability"] for v in matches}
        slots.append({"id": requirement["id"], "label": requirement["label"], "matched_variable_ids": [v["variable_id"] for v in matches],
            "availability": "available" if available else next(iter(unavailable)) if len(unavailable) == 1 else "not_reported" if not matches else "unresolved",
            "timing_status": "satisfied" if requirement["required_timing"] == "any" or available and all(v["timing"] == "pre_exposure" for v in available) else "unresolved",
            "required_timing": requirement["required_timing"]})
    return {"features": sorted(features.values(), key=lambda v: v["variable_id"]), "required_covariates": slots,
        "reported_adjustment": adjustment, "declared_adjustment_variables": declared_adjusted,
        "adjustment_set_status": "reported_unadjusted" if adjustment == "unadjusted" else "review_declared" if declared_adjusted else "not_reported",
        "latent_hypotheses": [{**copy.deepcopy(v), "value": None, "status": "hypothesized_unmeasured"} for v in recipe["latent_variables"]]}


def compare_coverage(left, right):
    def available(profile):
        return {f["variable_id"] for f in profile["features"] if f["availability"] in {"observed", "reported_measured_no_unit_value"}}
    a, b = available(left), available(right)
    known = left["adjustment_set_status"] != "not_reported" and right["adjustment_set_status"] != "not_reported"
    return {"shared_available_variables": sorted(a & b), "left_only": sorted(a - b), "right_only": sorted(b - a),
        "same_declared_adjustment_variables": sorted(left["declared_adjustment_variables"]) == sorted(right["declared_adjustment_variables"]) if known else None,
        "same_reported_adjustment_set": True if left["adjustment_set_status"] == right["adjustment_set_status"] == "reported_unadjusted" else None,
        "adjustment_set_completeness": "not_assessed",
        "causal_control_sufficiency": "not_assessed", "latent_values_inferred": False}


def prepare(base, config):
    validate_recipe(config, base)
    variables = {v["id"]: v for v in base["taxonomy"]["document"]["variables"]}
    records = {r["id"]: r for r in base["records"]}
    roles_by_finding, stats_by_finding, source_rows = defaultdict(list), defaultdict(list), defaultdict(list)
    fields = {}
    for row in base["records"]:
        if row["kind"] == "source" and row["payload"].get("source_kind") == "tabular_dataset":
            fields[row["source_id"]] = {f["profile"]["id"]: f for f in row["payload"]["tabular_application"]["fields"]}
        if row["kind"] == "variable_role":
            roles_by_finding[row["finding_id"]].append(row)
        if row["kind"] == "statistic":
            stats_by_finding[row["finding_id"]].append(row)
        if row["kind"] == "observation":
            source_rows[row["source_id"]].append(row)
    units, cases = {}, []
    wanted = set(config["question"]["outcome_variables"])
    for row in base["records"]:
        if row["kind"] == "observation":
            sid = row["source_id"]
            uid = stable_id("analysis_unit_", [base["fingerprint"], row["id"]])
            unit = {"id": uid, "source_id": sid, "study_id": None, "level": row["payload"]["observation_level"],
                "record_unit": row["payload"]["record_kind"], "membership_status": "original_source_row", "parent_record_ids": [row["id"]], "features": []}
            for cell in row["payload"]["values"]:
                field = fields[sid][cell["field_id"]]
                profile = field["profile"]
                unit["features"].append({"field_id": cell["field_id"], "variable_id": cell["variable_id"], "value": cell["value"],
                    "status": cell["status"], "role": "outcome" if profile["outcome_family"] else profile["role"], "timing": "unknown"})
                comparison = field["outcome_comparison"]
                if comparison is None or wanted and cell["variable_id"] not in wanted:
                    continue
                cases.append({"id": stable_id("analysis_case_", [base["fingerprint"], row["id"], cell["field_id"]]),
                    "source_id": sid, "study_id": None, "finding_id": None, "unit_id": uid, "origin_record_id": row["id"],
                    "field_id": cell["field_id"], "variable_id": cell["variable_id"], "value": cell["value"], "value_status": cell["status"],
                    "derived": False, "dimensions": copy.deepcopy(comparison["dimensions"]), "group": None,
                    "source_bucket_id": comparison["bucket_id"], "supporting_record_ids": [], "sample_size": {"outcome_n": None, "cluster_count": None},
                    "uncertainty": {"precision_status": "not_reported"}, "lineage": {"record_id": row["id"], "field_id": cell["field_id"]}})
            units[uid] = unit
        elif row["kind"] == "statistic" and row["payload"]["statistic_type"] in OUTCOME_FORMS:
            comparison = row["payload"]["outcome_comparison"]
            if wanted and row["variable_id"] not in wanted:
                continue
            uid = stable_id("analysis_unit_", [base["fingerprint"], row["id"]])
            features = []
            for relation in roles_by_finding[row["finding_id"]]:
                role = relation["payload"]["role"]
                if role == "outcome":
                    continue
                value, status = relation["payload"].get("value"), "not_reported"
                if role in {"covariate", "tested_predictor"}:
                    status = "measured_no_unit_value_reported"
                if role == "assigned_intervention" and row["payload"]["group_binding"].get("variable_id") == relation["variable_id"]:
                    value = row["payload"]["group"]
                    status = "reported" if value is not None else "not_reported"
                features.append({"variable_id": relation["variable_id"], "value": value, "status": status, "role": role, "timing": "unknown"})
            units[uid] = {"id": uid, "source_id": row["source_id"], "study_id": row["study_id"], "level": comparison["dimensions"]["observation_level"],
                "record_unit": comparison["dimensions"]["record_unit"], "membership_status": "reported_summary_membership_not_individual_ids",
                "features": features, "parent_record_ids": [row["id"]]}
            support = [r["id"] for r in stats_by_finding[row["finding_id"]] if r["payload"]["statistic_type"] not in OUTCOME_FORMS]
            samples = comparison["sample_sizes"]
            cases.append({"id": stable_id("analysis_case_", [base["fingerprint"], row["id"]]), "source_id": row["source_id"],
                "study_id": row["study_id"], "finding_id": row["finding_id"], "unit_id": uid, "origin_record_id": row["id"], "field_id": None,
                "variable_id": row["variable_id"], "value": row["payload"]["value"], "value_status": "reported", "derived": False,
                "dimensions": copy.deepcopy(comparison["dimensions"]), "group": row["payload"]["group"], "source_bucket_id": comparison["bucket_id"],
                "supporting_record_ids": support, "sample_size": {"outcome_n": samples["outcome_group_n"], "reported_study_n": samples["reported_study_n"], "cluster_count": None},
                "uncertainty": {"precision_status": "see_linked_reported_supporting_statistics"}, "lineage": {"record_id": row["id"]}})
    derived_units, derived_cases, receipts = aggregate(base, config["aggregations"], fields, source_rows)
    need(not wanted or all(c["variable_id"] in wanted for c in derived_cases), "An aggregation outcome is outside the selected question outcomes.")
    units.update({u["id"]: u for u in derived_units})
    cases.extend(derived_cases)
    coverage, designs, segments = {}, {}, {}
    for case in cases:
        design = design_profile(case, records, roles_by_finding, variables, config)
        case["design_profile_id"] = intern(designs, "design_profile_", design)
        cov_unit = copy.deepcopy(units[case["unit_id"]])
        # An outcome is not automatically a control for itself or other outcomes.
        required_ids = {v for c in config["covariates"] for v in c["variable_ids"]}
        cov_unit["features"] = [f for f in cov_unit["features"] if f["variable_id"] != case["variable_id"] and
            (f["role"] != "outcome" or f["variable_id"] in required_ids)]
        cov = coverage_profile(case, cov_unit, config, design)
        case["covariate_profile_id"] = intern(coverage, "covariate_profile_", cov)
        descriptor = {"source_id": case["source_id"], "study_id": case["study_id"], "dimensions": case["dimensions"]}
        segment_id = stable_id("segment_", descriptor)
        case["segment_id"] = segment_id
        segment = segments.setdefault(segment_id, {"id": segment_id, **descriptor, "case_ids": [], "covariate_strata": {},
            "design_profile_ids": [], "review_issues": [], "status": "candidate", "statistical_eligibility": "not_assessed", "cross_source_pooling": "not_performed"})
        segment["case_ids"].append(case["id"])
        stratum = segment["covariate_strata"].setdefault(case["covariate_profile_id"], [])
        stratum.append(case["id"])
        if case["design_profile_id"] not in segment["design_profile_ids"]:
            segment["design_profile_ids"].append(case["design_profile_id"])
        dimensions = case["dimensions"]
        issues = []
        if dimensions["observation_level"] == "unknown" or not dimensions["reported_unit"] or not dimensions["time_point"] or (not case["derived"] and case["source_bucket_id"] is None):
            issues.append("unresolved_outcome_definition")
            segment["status"] = "unresolved"
        for key in ("instrument", "scoring"):
            if dimensions[key]["status"] != "known":
                issues.append("unknown_" + key)
        if cov["adjustment_set_status"] == "not_reported":
            issues.append("adjustment_set_not_reported")
        if any(s["availability"] != "available" or s["timing_status"] != "satisfied" for s in cov["required_covariates"]):
            issues.append("required_covariate_coverage_or_timing_unresolved")
        segment["review_issues"] = sorted(set(segment["review_issues"] + issues))
    for segment in segments.values():
        segment["case_count"] = len(segment["case_ids"])
        segment["case_ids"].sort()
        segment["reported_count"] = sum(c["value_status"] == "reported" for c in cases if c["segment_id"] == segment["id"])
    comparisons = []
    for declared in config["annotations"]["comparison_groups"]:
        selected = [s for s in segments.values() if s["dimensions"]["outcome_variable_id"] in declared["outcome_variables"]]
        differences = []
        for key in ("outcome_family", "observation_level", "observation_grain", "record_unit", "value_form", "reported_unit", "time_point", "adjustment", "reported_component"):
            if len({runs.canonical(s["dimensions"][key]) for s in selected}) > 1:
                differences.append(key)
        if len({s["dimensions"].get("derived_measure_id") for s in selected}) > 1:
            differences.append("derivation_definition")
        known = all(s["dimensions"][key]["status"] == "known" for s in selected for key in ("instrument", "scoring"))
        for key in ("instrument", "scoring"):
            known_values = {runs.canonical(s["dimensions"][key]) for s in selected if s["dimensions"][key]["status"] == "known"}
            if len(known_values) > 1:
                differences.append(key)
        comparisons.append({"declaration": declared, "segment_ids": sorted(s["id"] for s in selected), "differences": differences,
            "status": "incompatible_measurements" if differences else "needs_measurement_review" if not known or not selected else "candidate_measurements_match",
            "environment_compatibility": "not_assessed", "control_set_compatibility": "not_assessed", "pooling": "not_performed"})
    excluded_support = [r["id"] for r in base["records"] if r["kind"] == "statistic" and r["payload"]["statistic_type"] not in OUTCOME_FORMS]
    # The segment owns measurement dimensions. Original record/field references
    # already provide native lineage; only derived cases need a lineage object.
    # Avoid repeating those descriptors for every cell in large source tables.
    for case in cases:
        case.pop("dimensions")
        if not case["derived"]:
            case.pop("lineage")
    for unit in units.values():
        unit["features"] = [f for f in unit["features"] if f["role"] != "outcome"]
    return {"schema_version": 1, "policy": POLICY, "recipe": copy.deepcopy(config),
        "cases": sorted(cases, key=lambda c: c["id"]), "units": sorted(units.values(), key=lambda u: u["id"]),
        "segments": sorted(segments.values(), key=lambda s: s["id"]), "covariate_profiles": sorted(coverage.values(), key=lambda p: p["id"]),
        "design_profiles": sorted(designs.values(), key=lambda p: p["id"]), "aggregation_jobs": receipts,
        "comparison_groups": comparisons, "supporting_statistics_not_analysis_outcomes": sorted(excluded_support),
        "findings_without_numeric_outcome": sorted({r["id"] for r in base["records"] if r["kind"] == "finding"} - {c["finding_id"] for c in cases}),
        "summary": {"outcome_cases": len(cases), "units": len(units), "segments": len(segments), "covariate_profiles": len(coverage),
            "design_profiles": len(designs), "derived_cases": len(derived_cases), "aggregation_jobs": len(receipts),
            "value_status_counts": dict(sorted(Counter(c["value_status"] for c in cases).items())), "original_record_count": len(base["records"])},
        "statistical_eligibility": "not_assessed", "causal_identification": "not_assessed"}


def build_analysis(run_id, base, config):
    from dataset_model import validate_dataset
    validate_dataset(base)
    need(base["schema_version"] in (1, 2), "Start analysis preparation from an original evidence dataset.")
    analysis = prepare(base, config)
    analysis["input_dataset"] = {k: base[k] for k in ("dataset_id", "fingerprint", "schema_version", "kind", "application_run_id")}
    result = {k: copy.deepcopy(v) for k, v in base.items() if k not in {"dataset_id", "fingerprint"}}
    result.update(schema_version=3, kind="analysis_evidence", application_run_id=run_id, analysis=analysis)
    checksum = runs.digest_bytes(runs.canonical(result))
    result.update(dataset_id="dataset-" + checksum[:24], fingerprint=checksum)
    validate_analysis(result, recompute=False)
    return result


def validate_analysis(dataset, recompute=True):
    from dataset_model import validate_dataset
    need(dataset.get("schema_version") == 3 and dataset.get("kind") == "analysis_evidence" and isinstance(dataset.get("analysis"), dict), "Unsupported analysis dataset.")
    base = {k: v for k, v in dataset.items() if k != "analysis"}
    input_meta = dataset["analysis"]["input_dataset"]
    runs.object_fields(input_meta, ("dataset_id", "fingerprint", "schema_version", "kind", "application_run_id"), "analysis input identity")
    need(input_meta["schema_version"] in (1, 2), "Analysis ancestry must reference original evidence, without nested analysis views.")
    base.update(input_meta)
    validate_dataset(base)
    if recompute:
        expected = prepare(base, dataset["analysis"]["recipe"])
        expected["input_dataset"] = input_meta
        need(dataset["analysis"] == expected, "Analysis metadata failed deterministic recomputation from source records and recipe.")
    body = {k:v for k,v in dataset.items() if k not in {"dataset_id", "fingerprint"}}
    checksum = runs.digest_bytes(runs.canonical(body))
    need(dataset["fingerprint"] == checksum and dataset["dataset_id"] == "dataset-" + checksum[:24], "Analysis dataset fingerprint mismatch.")
    return dataset
