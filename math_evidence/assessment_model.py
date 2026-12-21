"""Build traceable X/Y evidence from one validated analysis dataset."""

from collections import Counter, defaultdict

import runs
from analysis_config import need
from assessment_metrics import association, coverage, describe, difference, inference, numeric
from taxonomy import stable_id


def validate_config(spec):
    config = spec["assessment"]
    runs.object_fields(config, ("dataset_run", "selections", "precision_links", "associations"), "assessment")
    runs.object_fields(config["dataset_run"], ("path", "fingerprint"), "analysis run")
    runs.text_value(config["dataset_run"]["path"], "analysis path")
    digest = config["dataset_run"]["fingerprint"]
    need(isinstance(digest, str) and runs.SHA256.fullmatch(digest), "Pin the full analysis fingerprint.")
    need(spec["model"] is None and not spec["prompts"] and
         all(s == {"method": "all", "partition": None} for s in spec["sampling"].values()),
         "Assessment reuses the whole frozen analysis without a model.")
    need({o["name"] for o in spec["outputs"] if o["required"]} == {"assessment", "review_report"} and
         len(spec["outputs"]) == 2, "Assessment requires assessment and review_report outputs.")
    for key, fields in (("selections", ("arm_ids", "rationale")),
                        ("precision_links", ("arm_ids", "method", "support_ids", "rationale")),
                        ("associations", ("x_id", "segment_id", "increment", "rationale"))):
        need(isinstance(config[key], list), key + " must be a list.")
        seen = set()
        for item in config[key]:
            runs.object_fields(item, fields, key)
            runs.text_value(item["rationale"], key + " rationale")
            if key == "associations":
                for field in ("x_id", "segment_id"):
                    runs.text_value(item[field], field, identifier=True)
                need(numeric(item["increment"]) and item["increment"] > 0, "Specify a positive X increment.")
                identity = (item["x_id"], item["segment_id"])
            else:
                runs.strings(item["arm_ids"], "arm_ids")
                need(len(item["arm_ids"]) == 2, "Specify intervention then comparator record IDs.")
                identity = tuple(item["arm_ids"])
                if key == "precision_links":
                    runs.strings(item["support_ids"], "support_ids")
                    n = {"reported_se": 1, "reported_interval": 2, "independent_means": 2, "arm_sds": 2}.get(item["method"])
                    need(n == len(item["support_ids"]), "Unsupported precision method or incorrect number of inputs.")
            need(identity not in seen, "Duplicate " + key + " entry.")
            seen.add(identity)


def categories(binding, x_id):
    if binding["variable_id"] == x_id and binding["status"] in ("mapped", "mapped_set"):
        return tuple(sorted(binding["category_ids"]))
    return ()


def match_arms(assigned, stats, cases):
    """Return candidate comparisons per reported outcome component, within one finding."""
    groups = defaultdict(lambda: [[], []])
    if len(assigned) != 1 or assigned[0]["payload"]["mapping_status"] != "mapped":
        return {}, "requires_one_mapped_assignment"
    x_id = assigned[0]["variable_id"]
    targets = [categories(assigned[0]["payload"][k], x_id) for k in ("intervention", "comparator")]
    if not all(targets) or set(targets[0]).intersection(targets[1]):
        return {}, "no_disjoint_bound_comparison"
    for record in stats:
        s = record["payload"]
        group = categories(s["group_binding"], x_id)
        if group not in targets or record["id"] not in cases or s["operator"] != "=":
            continue
        comp = s["outcome_comparison"]
        if comp["status"] != "provisional" or s["statistic_type"] not in ("group_mean", "group_percentage"):
            continue
        # A reported pooled intervention can face a single control. All other
        # measurement dimensions, including adjustment and component, must match.
        dims = {k: v for k, v in comp["dimensions"].items() if k != "record_unit"}
        groups[runs.canonical([dims, s["label"]])][targets.index(group)].append(record)
    candidates = defaultdict(list)
    for left, right in groups.values():
        if left and right:
            component = left[0]["payload"]["outcome_comparison"]["dimensions"]["reported_component"]
            for treatment in left:
                for reference in right:
                    candidates[component].append((treatment["id"], reference["id"]))
    return candidates, None if candidates else "no_matching_arm_summaries"


def statistic(record, case):
    s = record["payload"]
    return {"id": record["id"], "case_id": case and case["id"], "segment_id": case and case["segment_id"],
            "pages": sorted({c["page"] for c in s["citations"]}),
            **{k: s[k] for k in ("statistic_type", "label", "value", "operator", "unit", "group", "adjustment")}}


def contrast(finding, x_id, arms, cases, segments, selection, link, stats):
    left, right = [s["payload"] for s in arms]
    dims = left["outcome_comparison"]["dimensions"]
    ids = [a["id"] for a in arms]
    selected = [cases[k] for k in ids]
    need(all(c["finding_id"] == finding["id"] and c["variable_id"] == finding["variable_id"] for c in selected),
         "Contrast crosses finding or outcome boundaries.")
    estimate = difference(left["value"], right["value"], left["statistic_type"], left["unit"])
    support = []
    if link:
        by_id = {s["id"]: s for s in stats}
        need(set(link["support_ids"]) <= set(by_id), "Precision must be linked within the same finding.")
        support = [by_id[k] for k in link["support_ids"]]
    precision = inference(estimate, arms, support, link and link["method"])
    issues = set()
    for c in selected:
        issues.update(segments[c["segment_id"]]["review_issues"])
    if not all(c["sample_size"]["outcome_n"] for c in selected):
        issues.add("missing_outcome_group_sizes")
    if precision["confidence_interval"] is None:
        issues.add("no_linked_contrast_precision")
    if selection:
        issues.add("multiple_presentations")
    return {"id": stable_id("contrast_", [finding["id"], ids]), "finding_id": finding["id"],
            "source_id": finding["source_id"], "study_id": finding["study_id"],
            "x_id": x_id, "y_id": finding["variable_id"], "arm_ids": ids,
            "arms": [{**statistic(s, c), "category_ids": s["payload"]["group_binding"]["category_ids"],
                      "outcome_n": c["sample_size"]["outcome_n"],
                      "design_profile_id": c["design_profile_id"], "covariate_profile_id": c["covariate_profile_id"]}
                     for s, c in zip(arms, selected)],
            "measurement": {k: v for k, v in dims.items() if k != "record_unit"},
            "question": "assignment_comparison", "method": "intervention_minus_comparator",
            "estimate": estimate, "precision": precision, "precision_link": link,
            "selection": selection, "review_issues": sorted(issues),
            "causal_identification": "not_assessed", "pooling": "not_performed"}


def paper_evidence(dataset, config, segments):
    cases = {c["origin_record_id"]: c for c in dataset["analysis"]["cases"] if c["finding_id"]}
    designs = {p["id"]: p for p in dataset["analysis"]["design_profiles"]}
    selections = {tuple(s["arm_ids"]): s for s in config["selections"]}
    links = {tuple(s["arm_ids"]): s for s in config["precision_links"]}
    records = {r["id"]: r for r in dataset["records"]}
    grouped = defaultdict(list)
    for r in records.values():
        if r["finding_id"]:
            grouped[r["finding_id"]].append(r)
    findings, contrasts = [], []
    wanted = dataset["analysis"]["recipe"]["question"]["outcome_variables"]
    for fid, rows in grouped.items():
        finding = records[fid]
        if wanted and finding["variable_id"] not in wanted:
            continue
        f = finding["payload"]
        stats = [s for s in rows if s["kind"] == "statistic"]
        roles = [s for s in rows if s["kind"] == "variable_role" and s["payload"]["role"] != "outcome"]
        assigned = [s for s in roles if s["payload"]["role"] == "assigned_intervention"]
        x_id = assigned[0]["variable_id"] if len(assigned) == 1 else None
        candidates, reason = match_arms(assigned, stats, cases)
        issues = [reason] if reason else []
        accepted = []
        for options in candidates.values():
            requested = [key for key in options if key in selections]
            need(len(requested) <= 1, "Select at most one presentation per finding and outcome component.")
            if len(options) > 1 and not requested:
                issues.append("ambiguous_presentations")
                continue
            key = (requested or options)[0]
            entry = contrast(finding, x_id, [records[k] for k in key], cases, segments,
                             selections.pop(key, None), links.pop(key, None), stats)
            contrasts.append(entry)
            accepted.append(entry["id"])
        case_rows = [cases[s["id"]] for s in stats if s["id"] in cases]
        design_ids = sorted({c["design_profile_id"] for c in case_rows})
        reported_roles = [{"variable_id": r["variable_id"], "role": r["payload"]["role"],
                           "record_id": r["id"], "mapping_status": r["payload"]["mapping_status"]} for r in roles]
        annotated = {(r["variable_id"], r["role"]) for k in design_ids for r in designs[k]["roles"]
                     if r["origin"] == "review_annotation"}
        findings.append({"id": fid, "source_id": finding["source_id"], "study_id": finding["study_id"],
            "source_finding_id": f["id"], "y_id": finding["variable_id"], "assigned_x_id": x_id,
            "roles": reported_roles + [{"variable_id": v, "role": role, "origin": "review_annotation"}
                                       for v, role in sorted(annotated)],
            "design_profile_ids": design_ids, "covariate_profile_ids": sorted({c["covariate_profile_id"] for c in case_rows}),
            "contrast_ids": accepted, "review_issues": sorted(set(issues)),
            "statistics": [statistic(s, cases.get(s["id"])) for s in stats],
            "reported_direction": f["direction"], "bias_controls": f["quality"]["bias_controls"]["value"],
            "pages": sorted({c["page"] for c in f["citations"]}),
            **{k: f[k] for k in ("intervention", "comparator", "time_point", "outcome_family", "statistical_conclusion",
                                  "claim_basis", "limitations", "review_status", "summary")}})
    need(not selections and not links, "Unused or incompatible arm selection or precision link. Check IDs, order and measurement.")
    return findings, contrasts


def tabular_evidence(analysis, config, variables):
    cases = {c["id"]: c for c in analysis["cases"]}
    units = {u["id"]: u for u in analysis["units"]}
    summaries, estimates = [], []
    specs = defaultdict(list)
    for item in config["associations"]:
        specs[item["segment_id"]].append(item)
    for segment in analysis["segments"]:
        rows = [cases[k] for k in segment["case_ids"]]
        if any(c["finding_id"] or c["derived"] for c in rows):
            continue
        sid, dims = segment["id"], segment["dimensions"]
        y_id = dims["outcome_variable_id"]
        scope = {"source_id": segment["source_id"], "segment_id": sid, "y_id": y_id, "measurement": dims,
                 "covariate_profile_ids": sorted(segment["covariate_strata"]),
                 "design_profile_ids": segment["design_profile_ids"]}
        summaries.append({**scope, **describe(rows), "weighting": "equal_per_reported_row"})
        for item in specs.pop(sid, []):
            x_id = item["x_id"]
            need(segment["status"] == "candidate" and x_id != y_id and
                 all(variables.get(v, {}).get("data_type") in ("integer", "continuous") for v in (x_id, y_id)),
                 "Association requires a resolved numeric segment and distinct numeric X and Y.")
            slope_unit = "percentage points" if dims["reported_unit"] in ("percent", "%", "% correct") else dims["reported_unit"]
            estimates.append({**scope, "x_id": x_id, "rationale": item["rationale"], "slope_unit": slope_unit,
                "id": stable_id("association_", [sid, x_id]), "weighting": "equal_per_complete_row",
                "question": "unadjusted_association", "causal_identification": "not_assessed",
                **association(rows, units, x_id, item["increment"])})
    need(not specs, "An association references a missing or non-native segment.")
    return summaries, estimates


def pair_index(findings, contrasts, associations, studies):
    """Index mentions separately from estimates. One study can supply many of both."""
    index = defaultdict(list)
    for f in findings:
        for role in f["roles"]:
            if role["variable_id"] and f["y_id"]:
                index[role["variable_id"], f["y_id"]].append((f, role["role"]))
    by_pair, rows_by_pair = defaultdict(list), defaultdict(list)
    for c in contrasts:
        by_pair[c["x_id"], c["y_id"]].append(c)
    for a in associations:
        rows_by_pair[a["x_id"], a["y_id"]].append(a)
    pairs = []
    for x, y in sorted(index.keys() | rows_by_pair.keys()):
        mentions, estimates, rows = index[x, y], by_pair[x, y], rows_by_pair[x, y]
        assigned = {f["id"] for f, role in mentions if role == "assigned_intervention" and f["assigned_x_id"] == x}
        study_ids = sorted({f["study_id"] for f, _ in mentions})
        source_ids = sorted({f["source_id"] for f, _ in mentions} | {a["source_id"] for a in rows})
        contrast_studies = sorted({e["study_id"] for e in estimates})
        # Same X/Y alone never justifies pooling different arms, components or follow-up times.
        strata = defaultdict(list)
        for e in estimates:
            key = [[sorted(arm["category_ids"]) for arm in e["arms"]], e["measurement"]]
            strata[stable_id("stratum_", key)].append(e)
        strata_rows = []
        for key, group in sorted(strata.items()):
            ids = sorted({e["study_id"] for e in group})
            issues = ["independence_and_compatibility_not_reviewed"]
            if len(ids) < 2:
                issues.append("fewer_than_two_studies")
            if len(ids) < len(group):
                issues.append("same_study_repeated")
            if any(e["precision"]["standard_error"] is None for e in group):
                issues.append("missing_standard_error")
            strata_rows.append({"id": key, "contrast_ids": [e["id"] for e in group], "study_ids": ids,
                                "pooling": "not_performed", "blockers": issues})
        pairs.append({"x_id": x, "y_id": y, "source_ids": source_ids, "study_ids": study_ids,
            "finding_ids": sorted({f["id"] for f, _ in mentions}),
            "roles": sorted({role for _, role in mentions} | ({"row_predictor"} if rows else set())),
            "assigned_finding_ids": sorted(assigned),
            "contrast_ids": [e["id"] for e in estimates], "association_ids": [a["id"] for a in rows],
            "volume": {"sources_mentioning_pair": len(source_ids), "studies_mentioning_pair": len(study_ids),
                       "studies_with_arm_differences": len(contrast_studies), "arm_differences": len(estimates),
                       "row_associations": len(rows), "independent_sample_size": None},
            "populations_with_arm_differences": sorted({studies[i]["population"] for i in contrast_studies}),
            "strata": strata_rows, "causal_identification": "not_assessed"})
    return pairs


def build_assessment(dataset, config):
    analysis = dataset["analysis"]
    variables = {v["id"]: {k: v[k] for k in ("name", "definition", "unit", "data_type")}
                 for v in dataset["taxonomy"]["document"]["variables"]}
    studies = {s["id"]: {"source_id": s["source_id"], **{k: s["payload"][k] for k in
        ("id", "name", "population", "sample_size", "sample_size_kind", "design", "assignment_unit")}}
        for s in dataset["records"] if s["kind"] == "study"}
    segments = {s["id"]: s for s in analysis["segments"]}
    findings, contrasts = paper_evidence(dataset, config, segments)
    summaries, associations = tabular_evidence(analysis, config, variables)
    pairs = pair_index(findings, contrasts, associations, studies)
    stat_counts = Counter(s["statistic_type"] for f in findings for s in f["statistics"])
    support = {p["id"]: coverage(p) for p in analysis["covariate_profiles"]}
    summary = {"paper_findings": len(findings), "study_records": len({f["study_id"] for f in findings}),
               "findings_with_differences": sum(bool(f["contrast_ids"]) for f in findings),
               "arm_differences": len(contrasts), "reported_effect_sizes": stat_counts["effect_size"],
               "differences_by_family": dict(Counter(c["measurement"]["outcome_family"] for c in contrasts)),
               "differences_by_adjustment": dict(Counter(c["measurement"]["adjustment"] for c in contrasts)),
               "differences_with_group_sizes": sum(all(a["outcome_n"] is not None for a in c["arms"]) for c in contrasts),
               "findings_with_covariate_role": sum(any(r["role"] == "covariate" for r in f["roles"]) for f in findings),
               "control_requirements": len(analysis["recipe"]["covariates"]),
               "multi_study_strata": sum(len(s["study_ids"]) > 1 for p in pairs for s in p["strata"]),
               "differences_with_intervals": sum(e["precision"]["confidence_interval"] is not None for e in contrasts),
               "descriptive_standardized_differences": sum(e["precision"]["descriptive_smd"] is not None for e in contrasts),
               "differences_with_hedges_g": sum(e["precision"]["hedges_g"] is not None for e in contrasts),
               "pairs": len(pairs), "pairs_with_arm_differences": sum(bool(p["contrast_ids"]) for p in pairs),
               "native_outcome_segments": len(summaries), "row_associations": len(associations),
               "statistics_by_type": dict(stat_counts)}
    return {"schema_version": 1, "kind": "evidence_assessment", "review_required": True,
            "input": {k: dataset[k] for k in ("dataset_id", "fingerprint", "application_run_id")},
            "taxonomy_version": dataset["taxonomy"]["version"], "summary": summary,
            "variables": variables, "studies": studies, "pairs": pairs, "findings": findings,
            "contrasts": contrasts, "row_associations": associations, "native_outcomes": summaries,
            "coverage": support,
            "designs": {p["id"]: p for p in analysis["design_profiles"]},
            "policy": {"pooling": "not_performed", "causal_identification": "not_assessed",
                       "diversity_score": "target_population_and_weighting_required",
                       "causal_score": "design_and_bias_review_required",
                       "mediation": "not_estimated", "heterogeneity": "not_estimated",
                       "extraction_confidence_used_as_weight": False}}
