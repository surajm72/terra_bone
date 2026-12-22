"""Read-only local/stored experiment inventory and dependency metadata."""

import re
from pathlib import Path

import runs
from outcome_comparability import bucket_ids
from storage import EvidenceError


RUN_ID = re.compile(r"(?:discovery|application|reconciliation|analysis|assessment|synthesis)-[a-f0-9]{24}\Z")
DATASET_ID = re.compile(r"dataset-[a-f0-9]{24}\Z")
OPERATION_ID = re.compile(r"cleanup-[a-f0-9]{64}\Z")


def need(condition, message):
    if not condition:
        raise EvidenceError(message)


def checked_root(path):
    raw = Path(path).absolute()
    need(not raw.is_symlink(), "The runs root must be a real directory, not a symlink.")
    root = raw.resolve()
    protected = (runs.ROOT, runs.ROOT / "downloads", runs.ROOT / "model_cache", runs.ROOT / "taxonomies",
                 runs.ROOT / "run_specs", runs.ROOT / "examples")
    need(all(root != p and p not in root.parents for p in protected[1:]) and root != protected[0],
         "Choose a generated runs directory, outside source/configuration/cache directories.")
    need(not root.exists() or root.is_dir(), "The runs root must be a directory.")
    return root


def taxonomy_sources(document):
    ids = {m["source_id"] for m in document.get("reconciliation", {}).get("members", [])}
    ids.update(a["source_id"] for v in document["variables"] for a in v["aliases"] if a["source_id"] is not None)
    return sorted(ids)


def scan_local(root):
    root = checked_root(root)
    catalog = {"runs_root": str(root), "runs": [], "datasets": [], "taxonomies": [], "problems": []}
    if not root.exists():
        return catalog
    for path in sorted(root.iterdir()):
        if not RUN_ID.fullmatch(path.name):
            continue
        if path.is_symlink() or not path.is_dir():
            catalog["problems"].append({"run_id": path.name, "error": "Run paths must be real directories."})
            continue
        try:
            lock, state = runs.load_run(path)
            need(lock["run_id"] == path.name, "The run ID does not match its directory.")
            definition = lock["definition"]
            spec = definition["spec"]
            raw_root = Path(runs.read_json(path / "locations.json")["data_root"])
            raw_paths = []
            for source in definition["sources"]:
                ref = Path(source["cache_path"])
                need(not ref.is_absolute() and ".." not in ref.parts, "Invalid raw-source cache reference.")
                raw_paths.append(str((raw_root / ref).resolve()))
            row = {"id": path.name, "name": spec["name"], "mode": spec["mode"], "status": state["status"],
                   "created_at": state["created_at"], "updated_at": state["updated_at"], "fingerprint": lock["fingerprint"],
                   "source_ids": spec["inputs"]["source_ids"], "path": str(path),
                   "dataset_ids": [], "produced_taxonomies": [],
                   "upstream_run_ids": sorted({r["run_id"] for key in ("application_inputs", "reconciliation_inputs", "seed_inputs", "analysis_inputs", "assessment_inputs", "synthesis_inputs")
                                               for r in definition.get(key, [])}),
                   "taxonomy_inputs": sorted({a["sha256"] for a in definition["assets"] if a["kind"] in {"taxonomy", "base_taxonomy", "seed_previous_taxonomy"}}),
                   "raw_source_paths": raw_paths, "problems": []}
            chosen = {}
            for output in state["outputs"]:
                if output["name"] in {"dataset", "taxonomy_candidate"} and output["path"].endswith(".json"):
                    chosen[output["name"]] = output
            for kind, artifact in chosen.items():
                try:
                    target = runs.contained_file(path, artifact["path"])
                    runs.check_file(target, artifact, "Registered " + kind)
                    data = runs.read_json(target)
                    copy = {"run_id": path.name, "path": str(target), "embedded": False}
                    if kind == "dataset":
                        need(DATASET_ID.fullmatch(data["dataset_id"]), "Invalid dataset identity.")
                        need(data["application_run_id"] == path.name, "Dataset producer identity mismatch.")
                        row["dataset_ids"].append(data["dataset_id"])
                        catalog["datasets"].append({"id": data["dataset_id"], "fingerprint": data["fingerprint"],
                            "status": data["review_status"], "created_at": state["created_at"], "application_run_id": path.name,
                            "taxonomy_sha256": data["taxonomy"]["sha256"], "record_counts": data["record_counts"],
                            "source_ids": sorted({r["source_id"] for r in data["records"] if r["kind"] == "source"}),
                            "bucket_count": len(bucket_ids(data["records"])),
                            "comparison_policy": data.get("outcome_comparability", {}).get("policy_version"), "copy": copy})
                        if data.get("schema_version") == 3:
                            catalog["datasets"][-1]["analysis_summary"] = data["analysis"]["summary"]
                        tax, sha = data["taxonomy"]["document"], data["taxonomy"]["sha256"]
                        tax_copy = {**copy, "embedded": True, "dataset_id": data["dataset_id"]}
                    else:
                        tax, sha, tax_copy = data, artifact["sha256"], copy
                        row["produced_taxonomies"].append(sha)
                    need(runs.SHA256.fullmatch(sha), "Invalid taxonomy hash.")
                    catalog["taxonomies"].append({"id": sha, "taxonomy_id": tax["taxonomy_id"], "version": tax["version"],
                        "status": tax["status"], "created_at": state["created_at"], "variable_count": len(tax["variables"]),
                        "source_ids": taxonomy_sources(tax), "copy": tax_copy})
                    if tax.get("schema_version") == 4:
                        catalog["taxonomies"][-1].update(concept_count=len(tax["concept_seed"]["catalog"]["concepts"]),
                            domain_profile_count=len(tax["concept_seed"]["value_domains"]["profiles"]),
                            concept_mapping_count=len(tax["concept_seed"]["mappings"]))
                except (EvidenceError, OSError, ValueError, KeyError, TypeError):
                    row["problems"].append("Unreadable or changed registered " + kind + " artifact.")
            catalog["runs"].append(row)
        except (EvidenceError, OSError, ValueError, KeyError, TypeError):
            catalog["problems"].append({"run_id": path.name, "error": "Run metadata/snapshots are unreadable or fail integrity checks."})
    producers = {}
    for row in catalog["runs"]:
        for sha in row["produced_taxonomies"]:
            producers.setdefault(sha, set()).add(row["id"])
    for row in catalog["runs"]:
        row["dependencies"] = sorted((set(row["upstream_run_ids"]) |
                                      {p for sha in row["taxonomy_inputs"] for p in producers.get(sha, [])}) - {row["id"]})
    return catalog


def combine(local, stored=None, storage_error=None, storage_requested=False):
    result = {"runs_root": local["runs_root"], "runs": local["runs"], "datasets": [], "taxonomies": [],
              "problems": local["problems"], "storage": {"requested": storage_requested,
                "available": stored is not None, "error": storage_error},
              "cleanup_history": stored.get("cleanup_history", []) if stored else []}
    for kind in ("datasets", "taxonomies"):
        by_id = {}
        for source in local[kind]:
            row = by_id.setdefault(source["id"], {k: v for k, v in source.items() if k != "copy"})
            row.setdefault("local_copies", []).append(source["copy"])
            row["source_ids"] = sorted(set(row["source_ids"]) | set(source["source_ids"]))
        for source in stored[kind] if stored else []:
            row = by_id.setdefault(source["id"], {**source, "local_copies": []})
            row["stored"] = source
            row["source_ids"] = sorted(set(row.get("source_ids", [])) | set(source.get("source_ids", [])))
        for row in by_id.values():
            row.setdefault("stored", None)
            row["storage_state"] = "stored" if row["stored"] else "not_stored" if stored is not None else "unknown"
            row["locations"] = (["local"] if row["local_copies"] else []) + (["stored"] if row["stored"] else [])
            if kind == "taxonomies":
                row["local_dataset_ids"] = sorted(d["id"] for d in local["datasets"] if d["taxonomy_sha256"] == row["id"])
            result[kind].append(row)
        result[kind].sort(key=lambda r: (r.get("created_at", ""), r["id"]), reverse=True)
    result["summary"] = {"local_runs": len(local["runs"]),
        "local_datasets": sum(bool(r["local_copies"]) for r in result["datasets"]),
        "local_taxonomies": sum(bool(r["local_copies"]) for r in result["taxonomies"]),
        "stored_datasets": len(stored["datasets"]) if stored else None,
        "stored_taxonomies": len(stored["taxonomies"]) if stored else None}
    return result


def inventory(root, location="all", store=None):
    need(location in {"local", "stored", "all"}, "Choose local, stored or all locations.")
    local = scan_local(root) if location != "stored" else {"runs_root": str(checked_root(root)), "runs": [], "datasets": [], "taxonomies": [], "problems": []}
    stored, error = None, None
    if location != "local":
        try:
            if store is None:
                from experiment_store import ExperimentStore
                store = ExperimentStore()
            stored = store.catalog()
        except EvidenceError as exc:
            error = str(exc)
    return combine(local, stored, error, location != "local")


def find(catalog, identifier, kind=None):
    found = []
    for plural in (("runs", "datasets", "taxonomies") if kind is None else (kind,)):
        for row in catalog[plural]:
            if identifier in {row["id"], row.get("version"), row.get("taxonomy_id", "") + "@" + row.get("version", "")}:
                found.append((plural, row))
    need(len(found) == 1, "Identifier is missing or ambiguous; use the full run/dataset ID or taxonomy SHA-256.")
    return found[0]
