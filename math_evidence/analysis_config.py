"""Contracts and immutable inputs for comparison segments and derived summaries."""

import runs
from storage import EvidenceError


OUTPUTS = {"dataset", "analysis_cases", "analysis_units", "comparison_segments", "covariate_profiles",
           "design_profiles", "aggregation_lineage", "review_report"}
ROLES = {"assigned_intervention", "received_exposure", "measured_predictor", "adjustment_covariate",
         "candidate_instrument", "mediator", "hypothesized_contributor"}


def need(condition, message):
    if not condition:
        raise EvidenceError(message)


def validate_config(spec):
    config = spec["analysis"]
    runs.object_fields(config, ("dataset_run", "question", "covariates", "latent_variables", "annotations", "aggregations"), "analysis configuration")
    runs.object_fields(config["dataset_run"], ("path", "fingerprint"), "input dataset run")
    runs.text_value(config["dataset_run"]["path"], "dataset run path")
    need(isinstance(config["dataset_run"]["fingerprint"], str) and runs.SHA256.fullmatch(config["dataset_run"]["fingerprint"]), "Pin the input dataset run's full fingerprint.")
    need(spec["mode"] == "analysis" and spec["model"] is None and not spec["prompts"] and spec["taxonomy"] is None,
         "Analysis preparation reuses a pinned dataset, with no model or separate taxonomy input.")
    need(all(p == {"method": "all", "partition": None} for p in spec["sampling"].values()), "Analysis preparation retains the input dataset's sampling.")
    question = config["question"]
    runs.object_fields(question, ("id", "label", "kind", "exposure_variables", "outcome_variables"), "analysis question")
    runs.text_value(question["id"], "question ID", identifier=True)
    runs.text_value(question["label"], "question label")
    need(question["kind"] in {"descriptive", "association", "effect_of_assignment", "effect_of_received_exposure"}, "Unknown analysis question kind.")
    for field in ("exposure_variables", "outcome_variables"):
        runs.strings(question[field], field, nonempty=False)
    if question["kind"] != "descriptive":
        need(question["exposure_variables"], "An association/effect question needs an explicit exposure.")
    need(all(isinstance(config[k], list) for k in ("covariates", "latent_variables", "aggregations")), "Covariates, latent hypotheses and aggregations must be lists.")
    runs.object_fields(config["annotations"], ("roles", "covariates", "comparison_groups"), "analysis annotations")
    need(all(isinstance(v, list) for v in config["annotations"].values()), "Annotation groups must be lists.")


def scope_matches(scope, row):
    return all(value is None or row.get(key) == value for key, value in scope.items())


def validate_recipe(config, base):
    validate_config({"analysis": config, "mode": "analysis", "model": None, "prompts": [], "taxonomy": None, "sampling": {}})
    variables = {v["id"] for v in base["taxonomy"]["document"]["variables"]}
    records = {r["id"]: r for r in base["records"]}
    sources = {r["source_id"] for r in records.values() if r["kind"] == "source"}
    need(set(config["question"]["exposure_variables"] + config["question"]["outcome_variables"]) <= variables, "Question references an unknown variable.")
    seen = set()
    for cov in config["covariates"]:
        runs.object_fields(cov, ("id", "label", "variable_ids", "required_timing"), "covariate slot")
        runs.text_value(cov["id"], "covariate slot ID", identifier=True)
        runs.text_value(cov["label"], "covariate label")
        runs.strings(cov["variable_ids"], "covariate variables")
        need(set(cov["variable_ids"]) <= variables and cov["id"] not in seen, "Unknown covariate variables or duplicate slot.")
        need(cov["required_timing"] in {"pre_exposure", "any"}, "Unknown covariate timing requirement.")
        seen.add(cov["id"])
    seen = set()
    for latent in config["latent_variables"]:
        runs.object_fields(latent, ("id", "label", "rationale"), "latent hypothesis")
        for key in ("id", "label", "rationale"):
            runs.text_value(latent[key], "latent " + key)
        need(latent["id"].startswith("latent.") and latent["id"] not in seen, "Latent hypotheses need distinct latent.* IDs.")
        seen.add(latent["id"])

    def reviewed(item, scoped=True):
        for key in ("reviewer", "rationale"):
            runs.text_value(item[key], "annotation " + key)
        need(item["reviewer"].strip().casefold() != "unreviewed", "Annotations need an identified reviewer.")
        runs.strings(item["evidence_refs"], "annotation evidence")
        need(set(item["evidence_refs"]) <= set(records), "Annotation evidence must reference the input dataset.")
        if scoped:
            scope = item["scope"]
            runs.object_fields(scope, ("source_id", "study_id", "finding_id", "record_id"), "annotation scope")
            need(scope["source_id"] in sources, "Unknown annotation source.")
            for key, kind in (("study_id", "study"), ("finding_id", "finding")):
                if scope[key] is not None:
                    row = records.get(scope[key])
                    need(row is not None and row["kind"] == kind and scope_matches({"source_id": scope["source_id"]}, row), "Annotation scope has an unknown/wrong-source parent.")
            if scope["finding_id"] and scope["study_id"]:
                need(records[scope["finding_id"]]["study_id"] == scope["study_id"], "Finding and study scopes disagree.")
            if scope["record_id"] is not None:
                need(scope["record_id"] in records and scope_matches({k:v for k,v in scope.items() if k!='record_id'}, records[scope["record_id"]]), "Record annotation scope disagrees with its parent.")
            need(all(records[r]["source_id"] == scope["source_id"] for r in item["evidence_refs"]), "Annotation evidence crosses its source.")
            if scope["study_id"]:
                need(all(records[r]["study_id"] in (None, scope["study_id"]) for r in item["evidence_refs"]), "Annotation evidence crosses studies.")

    seen = set()
    for item in config["annotations"]["roles"]:
        runs.object_fields(item, ("scope", "variable_id", "role", "treatment_variable_id", "assumptions", "reviewer", "rationale", "evidence_refs"), "role annotation")
        reviewed(item)
        identity = (runs.canonical(item["scope"]), item["variable_id"], item["role"])
        need(identity not in seen and item["variable_id"] in variables and item["role"] in ROLES, "Unknown/duplicate role declaration.")
        seen.add(identity)
        if item["role"] == "candidate_instrument":
            need(item["treatment_variable_id"] in variables and item["treatment_variable_id"] != item["variable_id"], "An instrument needs a distinct target treatment variable.")
            runs.object_fields(item["assumptions"], ("relevance", "independence", "exclusion"), "instrument assumptions")
            for assessment in item["assumptions"].values():
                runs.object_fields(assessment, ("status", "rationale"), "instrument assumption")
                need(assessment["status"] in {"unassessed", "assumed", "supported", "contradicted"}, "Unknown instrument assumption state.")
                runs.text_value(assessment["rationale"], "assumption rationale")
        else:
            need(item["treatment_variable_id"] is None and item["assumptions"] == {}, "Only candidate instruments declare IV assumptions.")
    seen = set()
    for item in config["annotations"]["covariates"]:
        runs.object_fields(item, ("scope", "variable_id", "availability", "used_for_adjustment", "timing", "reviewer", "rationale", "evidence_refs"), "covariate annotation")
        reviewed(item)
        identity = (runs.canonical(item["scope"]), item["variable_id"])
        need(identity not in seen and item["variable_id"] in variables, "Unknown/duplicate covariate annotation.")
        seen.add(identity)
        need(item["availability"] in {"measured", "not_collected", "not_reported", "unknown"} and
             item["used_for_adjustment"] in {"yes", "no", "not_reported"} and
             item["timing"] in {"pre_exposure", "post_exposure", "unknown"}, "Invalid covariate coverage annotation.")
        need(item["used_for_adjustment"] != "yes" or item["availability"] == "measured",
             "An adjustment covariate must be reported as measured.")
    seen = set()
    for item in config["annotations"]["comparison_groups"]:
        runs.object_fields(item, ("id", "label", "outcome_variables", "reviewer", "rationale", "evidence_refs"), "comparison group")
        reviewed(item, False)
        runs.text_value(item["id"], "comparison group ID", identifier=True)
        runs.strings(item["outcome_variables"], "comparison outcome variables")
        need(set(item["outcome_variables"]) <= variables and item["id"] not in seen, "Unknown variables/duplicate comparison group.")
        seen.add(item["id"])
    return config


def freeze_inputs(spec, base_dir, sources, add_asset):
    from dataset_model import validate_dataset
    assessment = spec["mode"] == "assessment"
    config = spec[spec["mode"]]
    directory = (base_dir / config["dataset_run"]["path"]).resolve()
    need(directory.is_dir(), "Input dataset run is missing.")
    with runs.locked(directory / ".lock"):
        lock, state = runs.load_run(directory)
        runs.verify_files(directory, lock, state)
        upstream = "analysis" if assessment else "application"
        need(lock["fingerprint"] == config["dataset_run"]["fingerprint"] and state["status"] == "completed" and
             lock["definition"]["spec"]["schema_version"] in ((8,) if assessment else (4, 6)),
             "Use a completed, pinned " + upstream + " run.")
        need({s["source_id"]:s["sha256"] for s in sources} == {s["source_id"]:s["sha256"] for s in lock["definition"]["sources"]}, "Analysis must retain the input's exact sources and hashes.")
        outputs = [o for o in state["outputs"] if o["name"] == "dataset" and o["path"].endswith(".json")]
        need(len(outputs) == 1, "Input run must contain one current dataset.")
        raw = runs.contained_file(directory, outputs[0]["path"]).read_bytes()
        dataset = validate_dataset(runs.parse_json(raw))
        if assessment:
            need(dataset["schema_version"] == 3 and dataset["application_run_id"] == lock["run_id"],
                 "Assess the analysis dataset produced by the pinned run.")
        else:
            need(dataset["schema_version"] in (1, 2), "Prepare new versions from original evidence datasets, not earlier analysis views.")
            validate_recipe(config, dataset)
        add_asset(spec["mode"] + "_input", "dataset", dataset["fingerprint"], raw, ".json")
        add_asset("upstream_lock", lock["run_id"], "1", (directory / "run.lock.json").read_bytes(), ".json")
        add_asset("upstream_state", lock["run_id"], "1", (directory / "state.json").read_bytes(), ".json")
        return [{"run_id":lock["run_id"],"fingerprint":lock["fingerprint"],"dataset_id":dataset["dataset_id"],"dataset_fingerprint":dataset["fingerprint"]}]
