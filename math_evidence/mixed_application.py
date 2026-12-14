"""Freeze and apply paper and tabular discoveries without pooling their rows."""

import copy
import importlib.metadata
from collections import Counter
from pathlib import Path

import runs
from dataset_model import build_dataset, validate_dataset
from tabular_application import build_tabular, require, tabular_inventory


def freeze_inputs(spec, base, sources, add_asset):
    selected = {s["source_id"]: s for s in sources}
    covered, tabular, result = set(), set(), []
    for reference in spec["application"]["evidence_runs"]:
        directory = (base / reference["path"]).resolve()
        require(directory.is_dir(), "A pinned discovery directory is missing.")
        with runs.locked(directory / ".lock"):
            lock, state = runs.load_run(directory)
            runs.verify_files(directory, lock, state)
            definition = lock["definition"]
            upstream = definition["spec"]
            version = upstream["schema_version"]
            require(lock["fingerprint"] == reference["fingerprint"] and state["status"] == "completed" and
                    version in (2, 3) and upstream["mode"] == "discovery",
                    "Mixed application requires completed v2/v3 discoveries with matching fingerprints.")
            ids = []
            for source in definition["sources"]:
                sid = source["source_id"]
                if sid not in selected:
                    continue
                require(sid not in covered and source["sha256"] == selected[sid]["sha256"],
                        "Each selected source needs one discovery with matching raw-source provenance.")
                require(spec["sampling"][sid] == upstream["sampling"][sid],
                        "Application must retain each discovery's exact sampling policy.")
                covered.add(sid)
                ids.append(sid)
            require(ids, "A pinned discovery contains no selected sources.")
            expected = {"source_mappings", "field_profiles"} if version == 2 else {"source_mappings", "paper_evidence"}
            chosen = {}
            for artifact in state["outputs"]:
                if artifact["name"] in expected and artifact["path"].endswith(".json"):
                    chosen[(artifact["name"], Path(artifact["path"]).name)] = artifact
            counts = Counter(role for role, _ in chosen)
            require(counts["source_mappings"] == 1 and
                    (counts["field_profiles"] == 1 if version == 2 else counts["paper_evidence"] >= 1),
                    "Discovery is missing its current evidence and mapping artifacts.")
            outputs, accepted = [], set()
            for (role, filename), artifact in sorted(chosen.items()):
                content = runs.contained_file(directory, artifact["path"]).read_bytes()
                data = runs.parse_json(content)
                if role == "paper_evidence":
                    sid = data.get("source_id")
                    if sid not in ids:
                        continue
                    require(sid not in accepted and data.get("source_sha256") == selected[sid]["sha256"],
                            "Accepted paper evidence is duplicated or stale.")
                    accepted.add(sid)
                asset = add_asset("evidence", filename, lock["run_id"], content, ".json")
                outputs.append({"role": role, "path": asset["path"], "sha256": asset["sha256"]})
            require(version == 2 or accepted == set(ids), "Accepted paper evidence does not cover the selected papers.")
            bundle = {"run_id": lock["run_id"], "fingerprint": lock["fingerprint"], "source_ids": sorted(ids),
                      "kind": "tabular" if version == 2 else "paper", "outputs": outputs}
            if version == 2:
                tabular.update(ids)
                bundle["readers"] = {sid: copy.deepcopy(upstream["discovery"]["readers"][sid]) for sid in ids}
                bundle["sampling"] = {sid: copy.deepcopy(upstream["sampling"][sid]) for sid in ids}
                if any(reader["format"] == "florida_xls" for reader in bundle["readers"].values()):
                    require(importlib.metadata.version("xlrd") == "2.0.2", "Mixed Florida application requires xlrd==2.0.2.")
            add_asset("upstream_lock", lock["run_id"], "1", (directory / "run.lock.json").read_bytes(), ".json")
            add_asset("upstream_state", lock["run_id"], "1", (directory / "state.json").read_bytes(), ".json")
            result.append(bundle)
    require(covered == set(selected) and tabular and tabular != covered,
            "Mixed application requires paper and tabular discovery coverage for exactly the selected sources.")
    require(tabular == set(spec["application"]["tabular_sources"]), "Declare exactly the selected tabular source settings.")
    require(all(b["source_id"] not in tabular for b in spec["application"]["value_bindings"]),
            "Paper condition bindings cannot refer to tabular sources.")
    return result


def load_inputs(directory, references):
    result = []
    for reference in references:
        bundle = {**reference, "papers": []}
        for artifact in reference["outputs"]:
            data = runs.read_json(directory / artifact["path"])
            if artifact["role"] == "paper_evidence":
                bundle["papers"].append(data)
            elif artifact["role"] == "source_mappings":
                bundle["mappings"] = data
            elif artifact["role"] == "field_profiles":
                bundle.update(fields=data["fields"], coverage=data["sources"])
        result.append(bundle)
    return result


def build_mixed(run_id, taxonomy, taxonomy_sha, upstream, sources, config, data_root):
    paper_bundles = [u for u in upstream if u["kind"] == "paper"]
    paper_ids = {sid for u in paper_bundles for sid in u["source_ids"]}
    dataset, report = build_dataset(run_id, taxonomy, taxonomy_sha, paper_bundles,
                                   [s for s in sources if s["source_id"] in paper_ids], config["value_bindings"])
    source_map = {s["source_id"]: s for s in sources}
    coverage = []
    for bundle in upstream:
        if bundle["kind"] != "tabular":
            continue
        for sid in bundle["source_ids"]:
            source = source_map[sid]
            rows, summary = build_tabular(taxonomy, bundle, source,
                runs.contained_file(data_root, source["cache_path"]), config["tabular_sources"][sid])
            dataset["records"].extend(rows)
            coverage.append(summary)
    dataset.update(schema_version=2, kind="mixed_evidence",
                   upstream_runs=[{k: u[k] for k in ("run_id", "fingerprint")} for u in upstream],
                   record_counts=dict(sorted(Counter(r["kind"] for r in dataset["records"]).items())))
    body = {k: v for k, v in dataset.items() if k not in {"fingerprint", "dataset_id"}}
    fingerprint = runs.digest_bytes(runs.canonical(body))
    dataset.update(dataset_id="dataset-" + fingerprint[:24], fingerprint=fingerprint)
    validate_dataset(dataset)
    report.update(dataset_id=dataset["dataset_id"], record_counts=dataset["record_counts"], tabular_coverage=coverage,
                  outcome_comparability=tabular_inventory(dataset["records"], report["outcome_comparability"]))
    return dataset, report
