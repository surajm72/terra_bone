"""Compare actual reported findings with the pilot's pre-existing, source-reviewed examples."""

import runs
from analysis_config import need


def evaluate(data, references, studies, hashes):
    """Pilot adapter. Look up by source and experiment, never by matching an expected numeric value."""
    need(references["source_hashes"] == hashes, "Reference cases belong to different sources.")
    papers = {(s["source_id"], s["id"]): studies[sid] for sid, s in data["studies"].items()}
    findings = {(f["source_id"], f["source_finding_id"]): f for f in data["findings"]}
    need(len(findings) == len(data["findings"]), "Ambiguous source finding identifier.")
    checks = []

    def compare(case, observed, attached=()):
        expected = case["expected"]
        # Narrative names are locators, not exact string matches. Check the linked operational outcome instead.
        fields = {k: {"expected": value, "observed": observed.get(k),
                      "match": k in observed and value == observed[k]}
                  for k, value in expected.items() if k != "outcome"}
        for f in attached:
            pages = set(case["pdf_pages"]).intersection(f["pages"])
            fields["source_page." + f["source_finding_id"]] = {"expected": case["pdf_pages"],
                "observed": f["pages"], "match": bool(pages)}
        checks.append({"id": case["id"], "source_id": case["source_id"],
                       "finding_ids": [f["id"] for f in attached], "fields": fields,
                       "passed": bool(fields) and all(v["match"] for v in fields.values())})

    mapping = {
        "credit_recovery_engagement_null": ("P005-engagement", "student_engagement"),
        "credit_recovery_posttest": ("P005-post", "end_of_course_algebra_posttest_score"),
        "credit_recovery_credit": ("P005-recovery", "summer_algebra_ib_credit_recovery"),
        "worked_examples_exp1_conceptual": ("E1-F2", "broad_conceptual_knowledge"),
        "worked_examples_exp1_isomorphic_null": ("E1-F3", "experiment_1_isomorphic_procedural_knowledge"),
        "worked_examples_exp1_transfer_trend": ("E1-F4", "experiment_1_transfer_procedural_knowledge"),
        "worked_examples_exp2_overall_pairwise": ("E2-F2", "experiment_2_overall_posttest_score"),
        "worked_examples_exp2_conceptual": ("E2-F5", "targeted_conceptual_feature_knowledge"),
        "worked_examples_exp2_procedural_null": ("E2-F11", "experiment_2_procedural_posttest_battery")}

    def statistic(finding, kind, group=None, key="value", index=0):
        matches = [s for s in finding["statistics"] if s["statistic_type"] == kind and s["group"] == group]
        return matches[index][key] if len(matches) > index else None

    for case in references["checks"]:
        code, source = case["id"], case["source_id"]
        if code == "credit_recovery_randomization":
            trial = papers.get((source, "P005-rct"), {})
            arms = trial.get("arms", {})
            f = findings.get((source, "P005-recovery"))
            if not f:
                compare(case, {})
                continue
            components = {key for key, v in data["variables"].items()
                          if v["name"] in ("instructional_staffing_and_in_person_support",
                                           "curriculum_sequencing_and_earlier_content_remediation")}
            compare(case, {"randomized_sample": trial.get("flow", {}).get("assigned"),
                    "online_n": arms.get("Online", {}).get("assigned"),
                    "face_to_face_n": arms.get("Face-to-Face", {}).get("assigned"),
                    "attribution_scope": f["claim_basis"],
                    "independent_mentor_or_content_effect": len(components) != 2 or any(
                        e["x_id"] in components for e in data["contrasts"] if e["source_id"] == source)})
            continue
        if code == "worked_examples_distinct_experiments":
            one = papers.get((source, "E1"), {}).get("flow", {})
            two = papers.get((source, "E2"), {})
            compare(case, {"experiment_count": sum(k[0] == source for k in papers),
                "experiment_1_randomized_n": one.get("entered"),
                "experiment_1_analyzed_n": one.get("analyzed"),
                "experiment_2_methods_reported_n": two.get("flow", {}).get("assigned"),
                "experiment_2_sample_or_df_inconsistency_must_be_flagged":
                    any("degrees of freedom" in l for l in two.get("limitations", []))})
            continue
        need(code in mapping, "Add a scoring adapter for the new reference case.")
        fid, variable = mapping[code]
        f = findings.get((source, fid))
        if not f:
            compare(case, {})
            continue
        sid = data["studies"][f["study_id"]]["id"]
        observed = {"statistical_conclusion": f["statistical_conclusion"], "direction": f["reported_direction"],
                    "favored_group": f["comparator"].lower() if f["reported_direction"] == "favors_comparator" else None,
                    "experiment": {"E1": 1, "E2": 2}.get(sid),
                    "established_at_005": f["statistical_conclusion"] == "significant"}
        for prefix, name in (("online", "Online"), ("face_to_face", "Face-to-Face"),
                             ("pooled_examples", "Pooled example-based conditions"), ("control", "Control"),
                             ("combined", "Combined"), ("correct_only", "Correct Only")):
            mean = statistic(f, "group_mean", name)
            observed[prefix + "_mean"] = mean
            observed[prefix + "_percent"] = statistic(f, "group_percentage", name) if fid == "P005-recovery" else mean
            observed["figure_" + prefix + "_percent"] = mean
            observed["narrative_rounded_" + prefix + "_percent"] = statistic(f, "group_mean", name, index=1)
        for prefix in ("", "pairwise_", "multivariate_"):
            observed[prefix + "p_value"] = statistic(f, "p_value")
            observed[prefix + "p_value_operator"] = statistic(f, "p_value", key="operator")
        attached = [f]
        if fid == "E2-F2":
            observed["multiplicity_adjustment"] = "Bonferroni" if "bonferroni" in f["summary"].lower() else None
            omnibus = findings.get((source, "E2-F1"))
            if omnibus:
                attached.append(omnibus)
                observed.update(omnibus_p_value=statistic(omnibus, "p_value"),
                                omnibus_p_value_operator=statistic(omnibus, "p_value", key="operator"),
                                omnibus_established_at_005=omnibus["statistical_conclusion"] == "significant")
        compare(case, observed, attached)
        name = data["variables"][f["y_id"]]["name"]
        checks[-1]["fields"]["outcome_id"] = {"expected": variable, "observed": name, "match": name == variable}
        checks[-1]["passed"] &= name == variable
    return {"cases": checks, "passed": sum(c["passed"] for c in checks), "total": len(checks),
            "fields": sum(len(c["fields"]) for c in checks),
            "matching_fields": sum(f["match"] for c in checks for f in c["fields"].values())}


def human_comparison(document, studies, rows):
    """Only explicitly supplied human judgments count, including disagreements."""
    runs.object_fields(document, ("schema_version", "checks"), "human checks")
    need(document["schema_version"] == 1 and isinstance(document["checks"], list), "Invalid human review file.")
    observed = {}
    for sid, study in studies.items():
        for field, value in study["flow"].items():
            observed[(sid, field)] = value
        for group, flow in study["arms"].items():
            for field, value in flow.items():
                observed[(sid, group + "." + field)] = value
        estimates = [r for r in rows if r["study_id"] == sid]
        if estimates:
            observed[(sid, "has_outcome_denominators")] = any(
                arm["outcome_n"] is not None for r in estimates for arm in r["result"]["arms"])
    for row in rows:
        for key in ("question", "design", "sample_id"):
            observed[(row["id"], key)] = row[key]
        if "estimate" in row["result"]:
            for key in ("value", "unit"):
                observed[(row["id"], key)] = row["result"]["estimate"][key]
    seen, scores = set(), []
    for case in document["checks"]:
        runs.object_fields(case, ("reviewer", "id", "field", "expected", "evidence"), "human check")
        for name in ("reviewer", "evidence", "id", "field"):
            runs.text_value(case[name], name)
        key = case["id"], case["field"]
        identity = key + (case["reviewer"],)
        need(key in observed and identity not in seen, "Duplicate or unrecognized human reference.")
        seen.add(identity)
        value = observed[key]
        match = value == case["expected"] and isinstance(value, bool) == isinstance(case["expected"], bool)
        scores.append({**case, "observed": value, "match": match})
    return {"checks": scores, "passed": sum(s["match"] for s in scores), "total": len(scores)}
