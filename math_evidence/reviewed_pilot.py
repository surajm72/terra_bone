#!/usr/bin/env python3
"""Rebuild the reviewed three-source pilot locally from frozen discoveries or the original files."""

import argparse
import json
import os
import sys
from pathlib import Path

import analysis_dataset
import apply_taxonomy
import assess
import discover
import merge_taxonomies
import papers
import runs
import seed_discovery
import synthesis
from storage import EvidenceError
from taxonomy import stable_id


ROOT = runs.ROOT
SPECS = ROOT / "run_specs"
RECIPES = ROOT / "runs" / ".reviewed-pilot"


def load_recipe(name):
    spec = runs.read_json(SPECS / ("three_source_" + name + ".json"))
    spec["name"] = "reviewed-pilot-" + name.replace("_", "-")
    # Derived recipes live under runs/.reviewed-pilot/ instead of run_specs/.
    def relocate(value):
        if isinstance(value, dict):
            for k, v in value.items():
                if k in ("data_root", "manifest", "path") and isinstance(v, str):
                    value[k] = os.path.relpath(SPECS / v, RECIPES)
                else:
                    relocate(v)
        elif isinstance(value, list):
            for child in value:
                relocate(child)
    relocate(spec)
    return spec


def pinned(result):
    directory = Path(result["run_dir"])
    lock, _ = runs.load_run(directory)
    return {"path": os.path.relpath(directory, RECIPES), "fingerprint": lock["fingerprint"]}


def reference(path):
    return {"path": os.path.relpath(path, RECIPES), "sha256": runs.file_hash(path)[0]}


def save(spec):
    RECIPES.mkdir(parents=True, exist_ok=True)
    path = RECIPES / (spec["name"] + "-" + runs.digest_bytes(runs.canonical(spec))[:16] + ".json")
    runs.atomic_json(path, spec)
    return path


def refresh_discoveries(stage):
    """Review member IDs include run IDs. Rebind only when the underlying source evidence is identical."""
    tabular = stage("tabular", discover, SPECS / "three_source_florida.json")
    paper = stage("papers", papers, SPECS / "three_source_papers.json")
    recipe = load_recipe("reviewed_merge")
    reconciliation = recipe["reconciliation"]
    original = reconciliation["discovery_runs"]
    reconciliation["discovery_runs"] = [pinned(tabular), pinned(paper)]
    review = reconciliation["review"]
    content = (RECIPES / review["path"]).read_bytes()
    if runs.digest_bytes(content) != review["sha256"]:
        raise EvidenceError("The reviewed decisions changed. Check their reference.")
    decisions = runs.parse_json(content)
    replacements = {}
    for fresh, old in zip((tabular, paper), original):
        directory = Path(fresh["run_dir"])
        lock, _ = runs.load_run(directory)
        taxonomy = runs.read_json(assess.artifact(directory, fresh["outputs"], "taxonomy_candidate"))
        for source in lock["definition"]["sources"]:
            for variable in taxonomy["variables"]:
                pair = [source["source_id"], variable["id"]]
                before = stable_id("member_", [Path(old["path"]).name, *pair])
                replacements[before] = stable_id("member_", [fresh["run_id"], *pair])
    for row in decisions["context_annotations"]:
        row["member_id"] = replacements[row["member_id"]]
    for row in decisions["decisions"]:
        row["members"] = [replacements[k] for k in row["members"]]
    path = RECIPES / ("decisions-" + runs.digest_bytes(runs.canonical(decisions))[:16] + ".json")
    RECIPES.mkdir(parents=True, exist_ok=True)
    runs.atomic_json(path, decisions)
    reconciliation["review"] = reference(path)
    return save(recipe), [pinned(paper), pinned(tabular)]


def execute(through_assessment=False, model_review=False, rediscover=False):
    completed = {}
    def stage(name, module, path):
        result = module.execute(path)
        completed[name] = result["run_id"]
        return result

    merge_path, fresh = (refresh_discoveries(stage) if rediscover else
                         (SPECS / "three_source_reviewed_merge.json", None))
    merged = stage("reconciliation", merge_taxonomies, merge_path)
    seed = load_recipe("seed")
    seed["seed_reconciliation"]["source_run"] = pinned(merged)
    # Carry draft concept hints over only when all original measurement definitions match.
    candidate = assess.artifact(Path(merged["run_dir"]), merged["outputs"], "taxonomy_candidate")
    source = runs.read_json(candidate)
    if runs.digest_bytes(runs.canonical(source["variables"])) != "ff0e3f490b7739736510acdb27c5ef033cad94989707017a72bc7770e13cb951":
        raise EvidenceError("Operational definitions changed. Review the pilot concept hints again.")
    hint_ref = seed["seed_reconciliation"]["link_hints"]
    hint_raw = (RECIPES / hint_ref["path"]).read_bytes()
    if runs.digest_bytes(hint_raw) != hint_ref["sha256"]:
        raise EvidenceError("The original concept hints changed.")
    hints = runs.parse_json(hint_raw)
    hints.update(source_taxonomy_sha256=runs.file_hash(candidate)[0], source_taxonomy_version=source["version"])
    hint_path = RECIPES / ("hints-" + runs.digest_bytes(runs.canonical(hints))[:16] + ".json")
    RECIPES.mkdir(parents=True, exist_ok=True)
    runs.atomic_json(hint_path, hints)
    seed["seed_reconciliation"]["link_hints"] = reference(hint_path)
    enriched = stage("concepts", seed_discovery, save(seed))
    taxonomy = assess.artifact(Path(enriched["run_dir"]), enriched["outputs"], "taxonomy_candidate")
    application = load_recipe("seed_application")
    if fresh:
        application["application"]["evidence_runs"] = fresh
    application["taxonomy"] = {**reference(taxonomy), "version": runs.read_json(taxonomy)["version"]}
    dataset = stage("application", apply_taxonomy, save(application))
    analysis = load_recipe("analysis")
    analysis["analysis"]["dataset_run"] = pinned(dataset)
    segmented = stage("analysis", analysis_dataset, save(analysis))
    assessment = load_recipe("assessment")
    assessment["assessment"]["dataset_run"] = pinned(segmented)
    assessed = stage("assessment", assess, save(assessment))
    result = {"runs": completed, "dataset_id": dataset["dataset_id"], "analysis_id": segmented["dataset_id"],
              "assessment": assessed["assessment"]}
    if through_assessment:
        return result

    review = load_recipe("synthesis")
    cfg = review["synthesis"]
    if not model_review:
        review.update(model=None, prompts=[])
        cfg["max_model_calls"] = 0
    cfg.update(assessment_run={**pinned(assessed),
               "sha256": runs.file_hash(Path(assessed["assessment"]))[0]})
    cfg["readiness"] = {k: reference(ROOT / v) for k, v in {
        "evidence": "examples/readiness/study_evidence.json",
        "registry": "examples/readiness/cohorts.json",
        "prior": "taxonomies/algebra_question_prior_v2.json",
        "base_graph": "taxonomies/algebra_causal_prior_v1.json",
        "references": "examples/papers/pilot_reference_checks.json",
        "human_checks": "examples/readiness/human_checks.json"}.items()}
    cfg["readiness"]["discoveries"] = [p for p in application["application"]["evidence_runs"]
                                        if runs.load_run((RECIPES / p["path"]).resolve())[0]["definition"]["spec"]["schema_version"] == 3]
    path = save(review)
    synthesis.preflight(path)
    final = stage("synthesis", synthesis, path)
    return {**result, "recipe": str(path), "summary": final["summary"], "artifacts": final["artifacts"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through-assessment", action="store_true")
    parser.add_argument("--model-review", action="store_true", help="Use the synthesis recipe's bounded OpenAI review.")
    parser.add_argument("--rediscover", action="store_true", help="Reread the pilot files under the original prompt. Cache misses use OpenAI.")
    try:
        args = parser.parse_args()
        print(json.dumps(execute(args.through_assessment, args.model_review, args.rediscover), indent=2))
    except (EvidenceError, OSError, KeyError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)
