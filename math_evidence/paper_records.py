"""Structured paper evidence, grounding checks, and taxonomy-profile adaptation."""

import math
import re

from evidence_confidence import ATTRIBUTION_POINTS, DESIGN_POINTS, QUALITY_DOMAINS, RUBRIC_VERSION, score_finding, variable_support
from paper_reader import check_citation, check_number
from storage import EvidenceError
from taxonomy import DATA_TYPES, stable_id
from outcome_comparability import describe_outcome


def obj(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def arr(items):
    return {"type": "array", "items": items}


def enum(values):
    return {"type": "string", "enum": list(values)}


STRING = {"type": "string"}
NULL_STRING = {"type": ["string", "null"]}
CITATION = obj({"page": {"type": "integer"}, "quote": STRING})
CITATIONS = arr(CITATION)
QUALITY = obj({name: obj({"value": enum(rules["points"]), "reason": STRING, "citations": CITATIONS}) for name, rules in QUALITY_DOMAINS.items()})
CATEGORY = obj({"label": STRING, "order": {"type": ["integer", "null"]}, "aliases": arr(STRING), "citations": CITATIONS})
STUDY = obj({"id": STRING, "name": STRING, "design": enum(DESIGN_POINTS), "assignment_unit": STRING,
             "population": STRING, "sample_size": {"type": ["integer", "null"]},
             "sample_size_kind": enum(["randomized", "analyzed", "reported_unspecified", "not_reported"]), "citations": CITATIONS})
VARIABLE = obj({"id": STRING, "study_ids": arr(STRING), "name": STRING, "definition": STRING,
                "data_type": enum(sorted(DATA_TYPES)), "unit": NULL_STRING,
                "outcome_family": {"type": ["string", "null"], "enum": ["performance", "engagement", None]},
                "role": enum(["intervention", "outcome", "covariate", "moderator", "component", "context"]),
                "verified_as": enum(["randomized", "measured", "described", "not_established"]),
                "observation_level": STRING, "measurement_context": STRING,
                "categories": arr(CATEGORY), "aliases": arr(STRING), "citations": CITATIONS})
STATISTIC = obj({"label": STRING, "statistic_type": enum(["group_mean", "group_percentage", "effect_size", "p_value",
                "confidence_interval_low", "confidence_interval_high", "standard_error", "standard_deviation", "sample_size", "test_statistic"]),
                 "value": {"type": "number"}, "operator": enum(["=", "<", ">", "<=", ">="]), "unit": NULL_STRING,
                 "group": NULL_STRING, "adjustment": enum(["adjusted", "unadjusted", "not_reported"]), "citations": CITATIONS})
RELATION = obj({"variable_id": STRING, "role": enum(["assigned_intervention", "tested_predictor", "covariate", "described_component", "hypothesized_contributor"]),
                "rationale": STRING, "citations": CITATIONS})
FINDING = obj({"id": STRING, "study_id": STRING, "summary": STRING, "outcome_variable_id": STRING,
               "outcome_family": enum(["performance", "engagement"]),
               "intervention": STRING, "comparator": STRING, "time_point": STRING,
               "direction": enum(["favors_intervention", "favors_comparator", "no_clear_difference", "mixed", "not_reported"]),
               "statistical_conclusion": enum(["significant", "not_significant", "mixed", "not_reported"]),
               "claim_basis": enum(ATTRIBUTION_POINTS), "relations": arr(RELATION), "statistics": arr(STATISTIC),
               "quality": QUALITY, "limitations": arr(STRING), "citations": CITATIONS})
PAPER_SCHEMA = obj({"studies": arr(STUDY), "variables": arr(VARIABLE), "findings": arr(FINDING), "coverage_notes": arr(STRING)})


def validate_paper_config(spec):
    config = spec["paper_discovery"]
    expected = {"base_taxonomy", "sources", "max_pages", "max_chars", "max_findings", "max_model_calls", "max_repairs", "confidence_rubric"}
    if not isinstance(config, dict) or set(config) != expected:
        raise EvidenceError("Invalid paper discovery configuration fields.")
    base = config["base_taxonomy"]
    if not isinstance(base, dict) or set(base) != {"path", "version", "sha256"} or not all(isinstance(base[k], str) and base[k].strip() for k in base) or not re.fullmatch(r"[a-f0-9]{64}", base["sha256"]):
        raise EvidenceError("Pin the base taxonomy path, version, and SHA-256.")
    limits = {"max_pages": (1, 200), "max_chars": (1000, 500000), "max_findings": (1, 24), "max_model_calls": (1, 8), "max_repairs": (0, 2)}
    for name, (low, high) in limits.items():
        if type(config[name]) is not int or not low <= config[name] <= high:
            raise EvidenceError("Invalid bounded paper setting: " + name)
    if config["confidence_rubric"] != RUBRIC_VERSION:
        raise EvidenceError("Unsupported paper confidence rubric.")
    if not isinstance(config["sources"], dict) or set(config["sources"]) != set(spec["inputs"]["source_ids"]):
        raise EvidenceError("Declare results and visual-review pages for every selected paper.")
    for source in config["sources"].values():
        if not isinstance(source, dict) or not {"result_pages", "render_pages"} <= set(source) <= {"result_pages", "render_pages", "max_output_tokens"}:
            raise EvidenceError("Paper sources require result_pages and render_pages.")
        if "max_output_tokens" in source and (type(source["max_output_tokens"]) is not int or not 1000 <= source["max_output_tokens"] <= 32000):
            raise EvidenceError("Per-paper max_output_tokens must be between 1000 and 32000.")
        for key in ("result_pages", "render_pages"):
            pages = source[key]
            if not isinstance(pages, list) or (key == "result_pages" and not pages) or any(type(p) is not int or not 1 <= p <= config["max_pages"] for p in pages) or len(pages) != len(set(pages)):
                raise EvidenceError("Paper page selections must be unique physical page numbers within the page limit.")
    model = spec["model"]
    if spec["mode"] != "discovery" or model is None or model["provider"] != "openai" or not re.fullmatch(r"[A-Za-z0-9_.-]+", model["model_id"]):
        raise EvidenceError("Paper discovery requires discovery mode and an OpenAI model.")
    params = model["parameters"]
    if set(params) - {"max_output_tokens", "reasoning_effort"} or type(params.get("max_output_tokens")) is not int or not 1000 <= params["max_output_tokens"] <= 32000 or params.get("reasoning_effort", "medium") not in {"low", "medium", "high"}:
        raise EvidenceError("Set bounded max_output_tokens and an optional reasoning_effort.")
    if len(spec["prompts"]) != 1 or spec["prompts"][0]["name"] != "paper_evidence":
        raise EvidenceError("Paper discovery requires exactly one versioned paper_evidence prompt.")
    if any(policy != {"method": "all", "partition": None} for policy in spec["sampling"].values()):
        raise EvidenceError("The first-pass paper reader processes complete selected PDFs.")


def validate_shape(value, schema, path="paper"):
    types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    matches = {"object": isinstance(value, dict), "array": isinstance(value, list), "string": isinstance(value, str),
               "number": type(value) in (int, float) and math.isfinite(value), "integer": type(value) is int, "null": value is None}
    if not any(matches[t] for t in types) or ("enum" in schema and value not in schema["enum"]):
        raise EvidenceError("Invalid structured paper value at {}.".format(path))
    if isinstance(value, dict):
        if set(value) != set(schema["properties"]):
            raise EvidenceError("Invalid structured paper fields at {}.".format(path))
        for name, child in value.items():
            validate_shape(child, schema["properties"][name], path + "." + name)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            validate_shape(child, schema["items"], path + "[{}]".format(index))


def _citations(citations, packet, required=True):
    if required and not citations:
        raise EvidenceError("Paper evidence requires source quotations and page references.")
    return [check_citation(citation, packet) for citation in citations]


def validate_evidence(extracted, packet, result_pages, max_findings=20):
    validate_shape(extracted, PAPER_SCHEMA)
    if not extracted["studies"] or not extracted["variables"] or not extracted["findings"]:
        raise EvidenceError("The paper produced no complete study/variable/finding evidence.")
    if len(extracted["findings"]) > max_findings:
        raise EvidenceError("The model exceeded the configured finding limit.")
    studies, variables = {}, {}
    for study in extracted["studies"]:
        if not study["id"].strip() or study["id"] in studies:
            raise EvidenceError("Study identifiers must be nonempty and unique within a source.")
        studies[study["id"]] = study
        _citations(study["citations"], packet)
        if study["sample_size"] is not None:
            if study["sample_size"] <= 0 or study["sample_size_kind"] == "not_reported":
                raise EvidenceError("Invalid reported sample size.")
            check_number(study["sample_size"], study["citations"], packet)
    for variable in extracted["variables"]:
        if not variable["id"].strip() or variable["id"] in variables:
            raise EvidenceError("Paper variable identifiers must be nonempty and unique.")
        variables[variable["id"]] = variable
        if not variable["study_ids"] or not set(variable["study_ids"]) <= set(studies):
            raise EvidenceError("A paper variable references an unknown study.")
        if not variable["name"].strip() or not variable["definition"].strip() or not variable["measurement_context"].strip():
            raise EvidenceError("Paper variables require names, definitions, and measurement context.")
        if variable["role"] in {"component", "context"} and variable["verified_as"] == "randomized":
            raise EvidenceError("A described component/context is not itself a randomized intervention.")
        _citations(variable["citations"], packet)
        if variable["categories"] and variable["data_type"] not in {"categorical", "ordinal"}:
            raise EvidenceError("Only categorical/ordinal paper variables enumerate values.")
        labels = [category["label"] for category in variable["categories"]]
        if any(not label.strip() for label in labels) or len(labels) != len(set(labels)):
            raise EvidenceError("Reported categories must have unique nonempty labels.")
        for category in variable["categories"]:
            _citations(category["citations"], packet)
    ids, linked = set(), set()
    for finding in extracted["findings"]:
        if not finding["id"].strip() or finding["id"] in ids or finding["study_id"] not in studies:
            raise EvidenceError("A finding has a duplicate ID or unknown study.")
        ids.add(finding["id"])
        study = studies[finding["study_id"]]
        outcome = variables.get(finding["outcome_variable_id"])
        if outcome is None or outcome["role"] != "outcome" or outcome["verified_as"] != "measured" or outcome["outcome_family"] != finding["outcome_family"]:
            raise EvidenceError("A finding must reference a measured outcome in the same outcome family.")
        if finding["study_id"] not in outcome["study_ids"]:
            raise EvidenceError("The finding and outcome refer to different studies.")
        linked.add(outcome["id"])
        _citations(finding["citations"], packet)
        if not any(c["page"] in result_pages for c in finding["citations"]):
            raise EvidenceError("A finding has no citation within the configured current-study results pages.")
        if finding["claim_basis"] in {"randomized_package", "isolated_randomized_contrast"} and study["design"] != "randomized":
            raise EvidenceError("A nonrandomized study cannot acquire randomized causal support.")
        if finding["statistical_conclusion"] == "not_significant" and finding["direction"] in {"favors_intervention", "favors_comparator"}:
            raise EvidenceError("A nonsignificant result must not be promoted to a verified directional effect.")
        if not finding["relations"]:
            raise EvidenceError("A finding must identify the tested comparison or predictor.")
        assigned = [r for r in finding["relations"] if r["role"] == "assigned_intervention"]
        if finding["claim_basis"] in {"randomized_package", "isolated_randomized_contrast"} and not assigned:
            raise EvidenceError("Randomized support requires a randomized comparison, not an association within a randomized study.")
        if finding["claim_basis"] == "isolated_randomized_contrast" and (len(assigned) != 1 or any(r["role"] == "described_component" for r in finding["relations"])):
            raise EvidenceError("A bundled or multi-component comparison cannot claim an isolated component effect.")
        for relation in finding["relations"]:
            variable = variables.get(relation["variable_id"])
            if variable is None or finding["study_id"] not in variable["study_ids"]:
                raise EvidenceError("A finding relationship references an unknown or different-study variable.")
            _citations(relation["citations"], packet)
            linked.add(variable["id"])
            if relation["role"] == "assigned_intervention" and (variable["role"] != "intervention" or variable["verified_as"] != "randomized" or study["design"] != "randomized"):
                raise EvidenceError("Experimental attribution requires a randomized intervention in the cited study.")
            if relation["role"] in {"tested_predictor", "covariate"} and variable["verified_as"] != "measured":
                raise EvidenceError("Tested predictors and adjustment variables require measured status.")
            if variable["role"] in {"component", "context"} and relation["role"] not in {"described_component", "hypothesized_contributor"}:
                raise EvidenceError("A described component cannot be promoted to a tested contribution.")
        for statistic in finding["statistics"]:
            _citations(statistic["citations"], packet)
            check_number(statistic["value"], statistic["citations"], packet)
            if statistic["statistic_type"] == "p_value" and not 0 <= statistic["value"] <= 1:
                raise EvidenceError("A p-value must be between zero and one.")
        for domain, assessment in finding["quality"].items():
            known = QUALITY_DOMAINS[domain]["points"][assessment["value"]] is not None
            _citations(assessment["citations"], packet, required=known)
            if not assessment["reason"].strip():
                raise EvidenceError("Each evidence assessment needs a reason, including unknown domains.")
    if not set(variables) <= linked:
        raise EvidenceError("Only variables linked to a reported performance/engagement finding belong in this first-pass taxonomy.")
    return extracted


def evidence_profiles(extracted, packet):
    """Attach result-level confidence and turn paper constructs into shared profiles."""
    source_id = packet["source_id"]
    studies = {s["id"]: s for s in extracted["studies"]}
    support = {v["id"]: [] for v in extracted["variables"]}
    findings = []
    for item in extracted["findings"]:
        finding = dict(item)
        study = studies[item["study_id"]]
        citation_count = len(item["citations"])
        confidence = score_finding(study, finding, citation_count)
        finding.update(source_id=source_id, source_sha256=packet["source_sha256"], confidence=confidence,
                       evidence_id=source_id + ":" + item["id"], source_verified=True, review_status="provisional")
        findings.append(finding)
        outcome = next(v for v in extracted["variables"] if v["id"] == item["outcome_variable_id"])
        support[outcome["id"]].append(variable_support(source_id, study, item, "outcome", outcome["verified_as"], confidence))
        for relation in item["relations"]:
            variable = next(v for v in extracted["variables"] if v["id"] == relation["variable_id"])
            support[variable["id"]].append(variable_support(source_id, study, item, relation["role"], variable["verified_as"], confidence))
    profiles = []
    for variable in extracted["variables"]:
        data_type = variable["data_type"]
        unit = variable["unit"]
        profiles.append({"id": stable_id("paper_field_", [packet["source_sha256"], variable["id"]]),
                         "source_id": source_id, "source_sha256": packet["source_sha256"], "source_kind": "research_paper",
                         "paper_variable_id": variable["id"], "label": variable["name"], "raw_label": variable["name"],
                         "definition": variable["definition"], "data_type": data_type, "unit": unit,
                         "unit_status": "known" if unit else ("unknown" if data_type in {"integer", "continuous"} else "not_applicable"),
                         "role": "measure" if variable["role"] in {"outcome", "covariate", "moderator"} else "context",
                         "study_role": variable["role"], "verified_as": variable["verified_as"],
                         "outcome_family": variable["outcome_family"], "observation_level": variable["observation_level"],
                         "record_kind": "study_definition", "measurement_context": {"source_scope": source_id, "description": variable["measurement_context"]},
                         "citations": variable["citations"], "observed_values_complete": True,
                         "observed_values": [{"value": c["label"], "order": c["order"], "proposed_aliases": c["aliases"], "citations": c["citations"]} for c in variable["categories"]],
                         "proposed_aliases": variable["aliases"], "evidence_support": support[variable["id"]], "warnings": []})
    for profile in profiles:
        descriptor = describe_outcome(profile)
        if descriptor is not None:
            profile["outcome_measurement"] = descriptor
    return profiles, findings
