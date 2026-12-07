"""Transparent, uncalibrated result-level evidence scoring; not a formal risk-of-bias review."""

from storage import EvidenceError


RUBRIC_VERSION = "paper-triage-v1"
QUALITY_DOMAINS = {
    "bias_controls": {"weight": 20, "points": {"reported_controls": 20, "some_concerns": 10, "high_risk": 0, "not_assessed": None}},
    "measurement": {"weight": 15, "points": {"direct_assessment": 15, "administrative_record": 13, "validated_self_report": 12, "unvalidated_self_report": 8, "behavioral_proxy": 8, "not_assessed": None}},
    "uncertainty": {"weight": 15, "points": {"interval_or_standard_error": 15, "effect_and_significance": 10, "significance_only": 5, "not_reported": None}},
    "analysis_status": {"weight": 10, "points": {"preregistered": 10, "planned_as_described": 6, "exploratory": 3, "not_reported": None}},
}
DESIGN_POINTS = {"randomized": 25, "quasi_experimental": 18, "observational": 8, "descriptive": 3, "unknown": None}
ATTRIBUTION_POINTS = {"isolated_randomized_contrast": 15, "randomized_package": 12, "quasi_experimental_contrast": 9,
                      "tested_association": 6, "descriptive_comparison": 2, "author_hypothesis": 0}
SUPPORT_ROLES = {"assigned_intervention", "tested_predictor", "covariate", "described_component", "hypothesized_contributor", "outcome"}


def score_finding(study, finding, citation_count):
    """Unknown domains contribute no guaranteed points and widen the score range."""
    dimensions = [
        {"name": "study_design", "value": study["design"], "weight": 25,
         "points": DESIGN_POINTS[study["design"]], "reason": "Design as described in the cited study methods.", "citations": study["citations"]},
        {"name": "attribution_scope", "value": finding["claim_basis"], "weight": 15,
         "points": ATTRIBUTION_POINTS[finding["claim_basis"]], "reason": "Support is restricted to this reported comparison, not every intervention component.", "citations": finding["citations"]},
    ]
    for name, rules in QUALITY_DOMAINS.items():
        assessment = finding["quality"][name]
        dimensions.append({"name": name, "value": assessment["value"], "weight": rules["weight"],
                           "points": rules["points"][assessment["value"]], "reason": assessment["reason"], "citations": assessment["citations"]})
    lower = sum(d["points"] or 0 for d in dimensions)
    unknown = sum(d["weight"] for d in dimensions if d["points"] is None)
    return {"rubric_version": RUBRIC_VERSION, "calibrated": False, "traceability_score": 100 if citation_count else 0,
            "evidence_index": lower, "evidence_index_upper_bound": lower + unknown, "assessed_weight": 100 - unknown,
            "assessment_status": "incomplete" if unknown else "assessed", "dimensions": dimensions,
            "interpretation": "Custom conservative evidence index, not a probability, WWC rating, or completed RoB assessment.",
            "review_required": True}


def variable_support(source_id, study, finding, role, verified_as, confidence):
    tested = role in {"assigned_intervention", "tested_predictor"}
    isolated = finding["claim_basis"] == "isolated_randomized_contrast" and role == "assigned_intervention"
    package = finding["claim_basis"] == "randomized_package" and role == "assigned_intervention"
    no_clear = finding["direction"] == "no_clear_difference"
    if role == "outcome":
        contribution, attribution_score = "outcome_measure", None
    elif role == "covariate":
        contribution, attribution_score = "adjustment_only", None
    elif role in {"described_component", "hypothesized_contributor"}:
        contribution, attribution_score = "not_separately_tested", 0
    elif no_clear:
        contribution, attribution_score = "tested_no_clear_difference", None
    else:
        contribution = "experimental_contrast" if isolated else ("experimental_package" if package else "association_or_descriptive")
        attribution_score = confidence["evidence_index"] if tested else None
    return {"finding_id": source_id + ":" + finding["id"], "source_id": source_id, "study_id": source_id + ":" + study["id"],
            "role": role, "verified_as": verified_as, "contribution": contribution,
            "isolated_causal_effect": bool(isolated and finding["statistical_conclusion"] == "significant" and finding["direction"] in {"favors_intervention", "favors_comparator"}), "package_comparison": bool(package),
            "attribution_score": attribution_score, "confidence": confidence}


def validate_support(value):
    fields = {"finding_id", "source_id", "study_id", "role", "verified_as", "contribution", "isolated_causal_effect", "package_comparison", "attribution_score", "confidence"}
    if not isinstance(value, dict) or set(value) != fields or value["role"] not in SUPPORT_ROLES:
        raise EvidenceError("Invalid paper support record.")
    if not all(isinstance(value[k], str) and value[k].strip() for k in ("finding_id", "source_id", "study_id", "verified_as", "contribution")):
        raise EvidenceError("Paper support records require source, study, and finding references.")
    for name in ("isolated_causal_effect", "package_comparison"):
        if type(value[name]) is not bool:
            raise EvidenceError("Invalid experimental support flag.")
    score = value["attribution_score"]
    if score is not None and (type(score) is not int or not 0 <= score <= 100):
        raise EvidenceError("Invalid attribution score.")
    confidence = value["confidence"]
    if not isinstance(confidence, dict) or confidence.get("rubric_version") != RUBRIC_VERSION or confidence.get("calibrated") is not False:
        raise EvidenceError("Paper confidence must identify the uncalibrated rubric.")
    for name in ("traceability_score", "evidence_index", "evidence_index_upper_bound", "assessed_weight"):
        if type(confidence.get(name)) is not int or not 0 <= confidence[name] <= 100:
            raise EvidenceError("Paper confidence indices must be between 0 and 100.")
    if confidence["evidence_index_upper_bound"] < confidence["evidence_index"]:
        raise EvidenceError("Invalid evidence confidence range.")
    if value["role"] in {"described_component", "hypothesized_contributor"} and (value["isolated_causal_effect"] or score != 0):
        raise EvidenceError("Described or hypothesized components cannot inherit a tested causal effect.")
