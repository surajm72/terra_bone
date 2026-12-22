"""Question-specific evidence diagnostics. No design score is a probability or pooling weight."""

from collections import Counter, defaultdict
from itertools import combinations
from math import sqrt
from statistics import mean

import runs
from analysis_config import need
from taxonomy import stable_id


def diversity(contexts, dimensions):
    """Modified Gower distance over predeclared ranges, one context per sample."""
    groups = {}
    for c in contexts:
        key = c["sample_id"]
        need(key not in groups or groups[key]["values"] == c["values"], "Conflicting environments for a shared sample.")
        groups[key] = c
    total = sum(d["weight"] for d in dimensions)
    known = sum(d["weight"] for c in groups.values() for d in dimensions if c["values"].get(d["id"]) is not None)
    distances, overlap = [], []
    for left, right in combinations(groups.values(), 2):
        diff = weight = 0
        for d in dimensions:
            x, y = (c["values"].get(d["id"]) for c in (left, right))
            if x is None or y is None:
                continue
            domain = d["domain"]
            if d["kind"] == "numeric":
                gap = abs(x - y) / (domain[1] - domain[0])
            elif d["kind"] == "ordinal":
                gap = abs(domain.index(x) - domain.index(y)) / (len(domain) - 1)
            else:
                gap = int(x != y)
            weight += d["weight"]
            diff += gap * d["weight"]
        if total:
            overlap.append(weight / total)
        if weight:
            distances.append(diff / weight)
    return {"samples": len(groups), "pair_count": len(distances),
            "mean_distance": mean(distances) if distances else None,
            "mean_shared_fraction": mean(overlap) if overlap else None,
            "completeness": known / (len(groups) * total) if groups and total else None,
            "status": "descriptive" if distances else "single_sample" if len(groups) == 1 else "no_shared_fields"}


def control_coverage(profiles, rule, randomized, unadjusted):
    """An absent mapping stays in the denominator; details distinguish missing evidence from non-use."""
    slots = []
    for slot in rule["slots"] if rule else []:
        variables = set(slot["variable_ids"])
        measured = bool(profiles) and all(variables.intersection(p["measured_covariate_ids"]) for p in profiles)
        adjusted = bool(profiles) and all(variables.intersection(p["adjusted_variable_ids"]) for p in profiles)
        need(not (unadjusted and adjusted), "Contradictory declared adjustment for an unadjusted result.")
        slots.append({**slot, "measurement": "documented" if measured else "unknown",
                      "adjustment": "documented" if adjusted else "not_used" if unadjusted else "unknown"})
    total = sum(s["weight"] for s in slots)
    def fraction(field):
        return sum(s["weight"] for s in slots if s[field] == "documented") / total if total else None
    return {"slots": slots, "weight_total": total, "documented_measurement": fraction("measurement"),
            "documented_adjustment": fraction("adjustment"),
            "unknown_adjustments": sum(s["adjustment"] == "unknown" for s in slots),
            "rationale": rule["rationale"] if rule else None,
            "purpose": "baseline_diagnostics" if randomized else "candidate_confounders",
            "control_sufficiency": "not_established", "latent_hypotheses": sorted({
                v for p in profiles for v in p["latent_hypothesis_ids"]})}


def checklist(checks):
    """Document support, concerns and uncertainty separately; never average away a failed assumption."""
    tally = Counter(checks.values())
    need(set(tally) <= {"supported", "concern", "unknown", "contradicted"}, "Invalid check status.")
    return {"checks": checks, "supported": tally["supported"], "total": len(checks), "unknown": tally["unknown"],
            "concerns": tally["concern"] + tally["contradicted"],
            "support_fraction": tally["supported"] / len(checks) if checks else None,
            "status": "blocked" if tally["contradicted"] else "concerns" if tally["concern"] else
                      "incomplete" if tally["unknown"] else "review_required"}


def instrument_reviews(designs):
    instruments = {}
    for d in designs:
        for iv in d["candidate_instruments"]:
            key = (iv["variable_id"], iv["treatment_variable_id"])
            assumptions = iv["assumptions"]
            checks = {k: assumptions.get(k, {}).get("status", "unknown") for k in
                      ("relevance", "independence", "exclusion", "monotonicity")}
            checks = {k: v if v in ("supported", "contradicted") else "unknown" for k, v in checks.items()}
            if key in instruments:
                need(instruments[key]["checks"] == checks, "Conflicting IV assumptions for the same instrument.")
            instruments[key] = {**checklist(checks), "instrument_id": key[0], "treatment_id": key[1],
                                "reported_assumptions": assumptions, "first_stage_strength": None,
                                "method": "candidate_instrument_only", "estimate": None}
    return list(instruments.values())


def credibility(study, estimate, finding, context, controls, designs):
    """Checklist of *documented* design protections, not an estimate of bias."""
    counts = context.get("counts")
    diagnostics = {"study_attrition": 1 - counts["analyzed"] / counts["entered"] if counts else None,
                   "robustness_value": None, "first_stage_strength": None}
    randomized = study.get("design") == "randomized"
    if randomized:
        claim = finding["claim_basis"]
        questions = {"randomization_reported": "supported",
            "assignment_integrity_verified": "unknown",
            "assignment_contrast": "supported" if claim in ("randomized_package", "isolated_randomized_contrast") else "unknown",
            "selection_and_bias_controls": {"reported_controls": "supported", "some_concerns": "concern",
                                           "high_risk": "contradicted"}.get(finding["bias_controls"], "unknown"),
            "outcome_denominators": "supported" if all(arm["outcome_n"] for arm in estimate["arms"]) else "unknown",
            "analysis_as_assigned_verified": "unknown"}
        diagnostics["compliance_rate"] = None
    else:
        adjusted = controls["documented_adjustment"]
        questions = {"temporal_order": "unknown", "balance": "unknown", "overlap": "unknown",
            "specified_adjustment": "supported" if adjusted == 1 else
                "concern" if estimate["question"] == "unadjusted_association" else "unknown",
            "unmeasured_confounding_sensitivity": "unknown", "outcome_availability": "unknown"}
        if "complete_rows" in estimate:
            total = estimate["complete_rows"] + sum(estimate["exclusions"].values())
            diagnostics["complete_fraction"] = estimate["complete_rows"] / total if total else None
            if total:
                questions["outcome_availability"] = "supported" if estimate["complete_rows"] == total else "concern"
    return {**checklist(questions), "diagnostics": diagnostics, "instrument_checks": instrument_reviews(designs),
            "causal_identification": "not_certified"}


def classify(study, finding, result):
    if "complete_rows" in result:
        return "observational", "unadjusted_association"
    if study["design"] == "randomized":
        if finding["claim_basis"] in ("randomized_package", "isolated_randomized_contrast"):
            return "randomized", "assignment_comparison"
        return "randomized", "descriptive_arm_difference"
    return study["design"], "reported_arm_difference"


def control_rule(rules, result):
    matches = [r for r in rules if result["x_id"] in r["x_ids"] and (not r["y_ids"] or result["y_id"] in r["y_ids"])]
    need(len(matches) <= 1, "Multiple control policies match a result.")
    return matches[0] if matches else None


def profile(data, result, finding, contexts, cfg, facts, review=None):
    sid = result.get("study_id")
    study = data["studies"].get(sid, {})
    scope = sid or result["source_id"]
    ctx = contexts.get(scope, {"sample_id": scope, "values": {}, "sites": None, "evidence": "No supplied context."})
    design, question = classify(study, finding, result)
    if finding:
        cov_ids = {a["covariate_profile_id"] for a in result["arms"]}
        design_ids = {a["design_profile_id"] for a in result["arms"]}
        alternatives = [sorted(arm["category_ids"]) for arm in result["arms"]]
        adjustment = result["measurement"]["adjustment"]
    else:
        cov_ids, design_ids = result["covariate_profile_ids"], result["design_profile_ids"]
        alternatives = {"increment": result["x_increment"]}
        adjustment = "unadjusted"
    profiles = [data["coverage"][k] for k in sorted(cov_ids)]
    designs = [data["designs"][k] for k in sorted(design_ids)]
    rule = control_rule(cfg["controls"], result)
    extra = {}
    if review:
        import research_policy
        q, rule = research_policy.policy_for(review["prior"], result, design, data["variables"], rule)
        need(scope in contexts, "Missing cohort and context for a result.")
        sample = review["samples"][ctx["sample_id"]]
        extra.update(prior_question=q["id"], areas=sample["areas"])
        if sid:
            extra["participant_flow"] = review["studies"][sid]
    if rule:
        need(all(not {result["x_id"], result["y_id"]}.intersection(slot["variable_ids"]) for slot in rule["slots"]),
             "An exposure or its outcome cannot be its own control.")
    controls = control_coverage(profiles, rule, design == "randomized", adjustment == "unadjusted")
    if review:
        controls.update(research_policy.sensitivity(controls))
    evidence = credibility(study, result, finding, ctx, controls, designs)
    claim = finding["claim_basis"] if finding else None
    key = [result["x_id"], result["y_id"], design, question, claim, study.get("assignment_unit"),
           alternatives, result["measurement"], result.get("estimate", {}).get("unit"),
           sorted({tuple(sorted(p["adjusted_variable_ids"])) for p in profiles})]
    group_id = stable_id("body_", key)
    return {**extra, "id": result["id"], "source_id": result["source_id"], "study_id": sid,
            "finding_id": result.get("finding_id"), "x_id": result["x_id"], "y_id": result["y_id"],
            "reference": finding["source_finding_id"] if finding else result["segment_id"],
            "design": design, "question": question, "claim_basis": claim,
            "body_id": group_id, "sample_id": ctx["sample_id"],
            "source_pages": finding["pages"] if finding else [],
            "context": ctx, "geography": facts.get(result["id"]), "credibility": evidence,
            "confounders": controls, "diagnostic_sources": facts.get(result.get("finding_id"), {}),
            "limitations": finding["limitations"] if finding else [result["rationale"]],
            "result": result}


def random_effects(estimates):
    """Exploratory DerSimonian-Laird synthesis for explicitly reviewed independent contrasts."""
    values = [e["estimate"]["value"] for e in estimates]
    variances = [e["precision"]["standard_error"] ** 2 for e in estimates]
    w = [1 / v for v in variances]
    fixed = sum(a * b for a, b in zip(w, values)) / sum(w)
    q = sum(a * (b - fixed) ** 2 for a, b in zip(w, values))
    df = len(w) - 1
    denominator = sum(w) - sum(a * a for a in w) / sum(w)
    need(denominator > 0, "Unable to estimate between-study variance.")
    tau2 = max(0, (q - df) / denominator)
    weights = [1 / (v + tau2) for v in variances]
    value = sum(a * b for a, b in zip(weights, values)) / sum(weights)
    se = sqrt(1 / sum(weights))
    return {"method": "exploratory_DL", "unit": estimates[0]["estimate"]["unit"], "value": value,
            "standard_error": se, "normal_95_interval": [value - 1.96 * se, value + 1.96 * se],
            "Q": q, "tau_squared": tau2, "I_squared_percent": 100 * max(0, 1 - df / q) if q else 0,
            "weights": {e["id"]: w / sum(weights) for e, w in zip(estimates, weights)},
            "small_study_count_warning": len(estimates) < 10}


def body(members, dimensions, approval, links=None):
    first = members[0]
    need(all(all(r[k] == first[k] for k in ("body_id", "design", "question", "x_id", "y_id"))
             for r in members), "Different designs or comparisons must remain separate.")
    samples = {r["sample_id"] for r in members}
    studies = {r["study_id"] for r in members if r["study_id"]}
    estimates = [r["result"] for r in members]
    issues = []
    overlap = None
    if links is not None:
        from research_policy import dependence
        overlap = dependence(members, links)
        if overlap["unresolved"]:
            issues.append("sample_overlap_or_independence_unresolved")
    if len(studies) < 2:
        issues.append("fewer_than_two_studies")
    if len(samples) != len(members) or len(studies) != len({r["id"] for r in members if r["study_id"]}):
        issues.append("shared_sample_or_study")
    if first["design"] != "randomized" or first["question"] != "assignment_comparison":
        issues.append("not_an_assignment_comparison")
    if any((e.get("precision", {}).get("standard_error") or 0) <= 0 for e in estimates):
        issues.append("missing_contrast_se")
    if any(r["credibility"]["status"] == "blocked" for r in members):
        issues.append("critical_design_problem")
    if any(r["credibility"]["instrument_checks"] for r in members):
        issues.append("instrument_requires_separate_analysis")
    if approval is None:
        issues.append("not_reviewed_for_pooling")
    else:
        need(not issues, "Cannot pool: " + ", ".join(issues))
        need(sorted(approval["estimate_ids"]) == sorted(r["id"] for r in members),
             "Approval must match the full exact body and its sample membership.")
    environment = diversity([r["context"] for r in members], dimensions)
    if overlap and overlap["unresolved"]:
        environment.update(status="overlap_review_required", mean_distance=None, pair_count=0)
    return {"id": first["body_id"], "x_id": first["x_id"], "y_id": first["y_id"],
            "design": first["design"], "question": first["question"], "studies": len(studies),
            "estimate_ids": [r["id"] for r in members], "review": approval, "dependence": overlap,
            "environment": environment,
            "blockers": issues, "pooled": random_effects(estimates) if not issues else None}


def build(data, cfg, facts, documents=None):
    review, links = None, None
    if "readiness" in cfg:
        import research_policy
        import study_evidence
        import reference_check
        from copy import deepcopy
        need(documents, "Missing frozen review inputs.")
        data = deepcopy(data)
        prior = research_policy.validate_prior(documents["prior"], documents["base_graph"])
        samples, links = research_policy.register(documents["registry"], cfg["contexts"])
        studies = study_evidence.extract(data, documents["evidence"], documents["packets"])
        refs = documents["references"]
        benchmark = reference_check.evaluate(data, refs, studies, documents["evidence"]["source_hashes"])
        review = {"studies": studies, "prior": prior, "samples": samples, "reference_results": benchmark,
                  "reviewer": documents["evidence"]["reviewer"], "relationships": documents["registry"]["relationships"],
                  "area_definitions": documents["registry"]["areas"]}
    findings = {f["id"]: f for f in data["findings"]}
    contexts = {c["scope_id"]: c for c in cfg["contexts"]}
    variables = set(data["variables"])
    for rule in cfg["controls"]:
        need(set(rule["x_ids"] + rule["y_ids"]) <= variables and
             all(set(s["variable_ids"]) <= variables for s in rule["slots"]), "Unknown control or question variable.")
    results = data["contrasts"] + data["row_associations"]
    need(all(any(control_rule([rule], e) for e in results) for rule in cfg["controls"]),
         "A control policy has no matching estimate.")
    need(set(contexts) <= set(data["studies"]) | {a["source_id"] for a in data["row_associations"]},
         "A supplied context has no study or row source.")
    for scope, ctx in list(contexts.items()):
        counts = ctx["counts"]
        if review and scope in studies:
            flow = studies[scope]["flow"]
            entered = flow.get("assigned", flow.get("entered"))
            if "analyzed" in flow and entered:
                verified = {"entered": entered, "analyzed": flow["analyzed"]}
                need(counts is None or counts == verified, "Context and source participant counts conflict.")
                contexts[scope] = {**ctx, "counts": verified}
                counts = verified
            elif counts:
                need(False, "Unverified context counts cannot replace missing study flow.")
        if counts:
            study = data["studies"].get(ctx["scope_id"], {})
            key = {"randomized": "entered", "analyzed": "analyzed"}.get(study.get("sample_size_kind"))
            need(key and study["sample_size"] == counts[key], "Cohort counts conflict with the reported study count.")
    estimates = [profile(data, e, findings.get(e.get("finding_id")), contexts, cfg, facts, review) for e in results]
    if review:
        review.update(research_policy.inventory(estimates, documents["registry"]))
        review["human_results"] = reference_check.human_comparison(documents["human_checks"], studies, estimates)
    grouped, by_pair = defaultdict(list), defaultdict(list)
    for row in estimates:
        grouped[row["body_id"]].append(row)
        by_pair[row["x_id"], row["y_id"]].append(row)
    approvals = {}
    for approval in cfg["reviewed_pools"]:
        runs.object_fields(approval, ("body_id", "reviewer", "estimate_ids", "rationale", "independent",
                                      "measurements_compatible", "design_and_controls_reviewed"), "pool review")
        for field in ("reviewer", "rationale"):
            runs.text_value(approval[field], field)
        runs.strings(approval["estimate_ids"], "reviewed estimates")
        need(all(approval[k] is True for k in ("independent", "measurements_compatible", "design_and_controls_reviewed")),
             "Review sampling, design, controls and measurements before pooling.")
        key = approval["body_id"]
        need(key in grouped and key not in approvals, "Unknown or duplicate review body.")
        approvals[key] = approval
    bodies = {k: body(rows, cfg["dimensions"], approvals.get(k), links) for k, rows in grouped.items()}
    pairs = []
    for pair in data["pairs"]:
        rows = by_pair[pair["x_id"], pair["y_id"]]
        parts = sorted({r["body_id"] for r in rows})
        designs = sorted({r["design"] for r in rows})
        pairs.append({"x_id": pair["x_id"], "y_id": pair["y_id"], "body_ids": parts,
                      "roles": pair["roles"], "finding_ids": pair["finding_ids"], "designs": designs,
                      "review": "compare_designs_separately" if len(designs) > 1 else
                                "single_design" if rows else "no_attributable_estimate"})
    summary = {"indexed_pairs": len(pairs), "pairs_with_estimates": sum(bool(p["body_ids"]) for p in pairs),
               "estimates": len(estimates), "bodies": len(bodies),
               "estimates_by_family": dict(Counter(r["result"]["measurement"]["outcome_family"] for r in estimates)),
               "distinct_samples": len({r["sample_id"] for r in estimates}),
               "held_findings": sum(not f["contrast_ids"] for f in findings.values()),
               "multiple_sample_bodies": sum(b["environment"]["samples"] > 1 for b in bodies.values()),
               "by_design_and_question": dict(Counter(r["design"] + ":" + r["question"] for r in estimates)),
               "measured_control_evidence": sum(bool(r["confounders"]["documented_measurement"]) for r in estimates),
               "confirmed_adjustment_evidence": sum(bool(r["confounders"]["documented_adjustment"]) for r in estimates),
               "with_environment_distance": sum(b["environment"]["mean_distance"] is not None for b in bodies.values()),
               "pools": sum(b["pooled"] is not None for b in bodies.values()),
               "with_instrument_review": sum(bool(r["credibility"]["instrument_checks"]) for r in estimates),
               "cross_design_pairs": sum(len(p["designs"]) > 1 for p in pairs)}
    if review:
        summary.update(reference_checks_passed=benchmark["passed"], reference_checks=benchmark["total"],
                       human_checks=review["human_results"]["total"], human_checks_passed=review["human_results"]["passed"],
                       samples_with_repeated_estimates=review["samples_with_repeated_estimates"],
                       repeated_arms=len(review["repeated_arms"]),
                       verified_flow_counts=sum(len(s["evidence"]) for s in studies.values()),
                       outcome_denominator_pairs=sum(all(arm["outcome_n"] is not None for arm in c["arms"])
                                                     for c in data["contrasts"]),
                       contrasts_with_intervals=sum(c["precision"]["confidence_interval"] is not None for c in data["contrasts"]))
    return {"schema_version": 1, "kind": "evidence_synthesis", "assessment_run_id": data["run_id"],
            **({"readiness": review} if review else {}),
            "taxonomy_version": data["taxonomy_version"], "summary": summary, "input_summary": data["summary"],
            "variables": data["variables"], "studies": data["studies"], "pairs": pairs, "bodies": bodies,
            "coverage": data["coverage"], "dimensions": cfg["dimensions"],
            "estimates": estimates, "unmatched_findings": [f for f in findings.values() if not f["contrast_ids"]],
            "policy": {"cross_design_pooling": False, "causal_certification": False,
                       "control_weights": "proposed", "checklist_is_probability": False}}
