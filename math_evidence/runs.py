#!/usr/bin/env python3
"""Validate, freeze, and track evidence pipeline runs (Python 3.9+, stdlib only).

This module records work; it does not extract evidence or call a model.
Run `python3 math_evidence/runs.py --help` for the command-line interface.
"""

import argparse
import fcntl
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from storage import ROOT, EvidenceError


SCHEMA_VERSION = 1
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
TRANSITIONS = {"prepared": {"running"}, "running": {"completed", "failed"},
               "failed": {"running"}, "completed": set()}


class RunError(EvidenceError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest_bytes(content):
    return hashlib.sha256(content).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RunError("JSON contains a duplicate object key.")
        result[key] = value
    return result


def _constant(value):
    raise RunError("JSON numbers must be finite.")


def parse_json(content):
    try:
        return json.loads(content, object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, UnicodeError):
        raise RunError("Could not read valid UTF-8 JSON.") from None


def read_json(path):
    return parse_json(Path(path).read_bytes())


def atomic_json(path, value):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                                         suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(value, handle, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@contextmanager
def locked(path):
    # Lock a separate file, since state.json is replaced atomically.
    with Path(path).open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def object_fields(value, fields, label):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise RunError("{} must contain exactly: {}.".format(label, ", ".join(fields)))


def text_value(value, label, identifier=False):
    if not isinstance(value, str) or not value.strip():
        raise RunError(label + " must be a nonempty string.")
    if identifier and not IDENTIFIER.fullmatch(value):
        raise RunError(label + " must be a short identifier using letters, digits, '.', '_' or '-'.")


def strings(value, label, nonempty=True):
    if not isinstance(value, list) or (nonempty and not value):
        raise RunError(label + " must be a list" + (" with at least one item." if nonempty else "."))
    for item in value:
        text_value(item, label + " item")
    if len(value) != len(set(value)):
        raise RunError(label + " must not contain duplicates.")


def positive_integer(value, label, minimum=1):
    if type(value) is not int or value < minimum:
        raise RunError(label + " must be an integer >= {}.".format(minimum))


def no_credentials(value):
    """Keep credentials in environment configuration, outside frozen run files."""
    forbidden = {"api_key", "secret", "secret_key", "password", "authorization",
                 "access_token", "supabase_secret_key", "service_role_key"}
    if isinstance(value, dict):
        if any(key.lower() in forbidden for key in value):
            raise RunError("Run specifications must not contain credentials; use environment variables.")
        for child in value.values():
            no_credentials(child)
    elif isinstance(value, list):
        for child in value:
            no_credentials(child)
    elif isinstance(value, str) and re.search(r"sb_secret_[A-Za-z0-9_-]{16,}", value):
        raise RunError("Run specifications must not contain credentials.")
    elif isinstance(value, float) and not math.isfinite(value):
        raise RunError("JSON numbers must be finite.")


def validate_spec(spec):
    if not isinstance(spec, dict) or type(spec.get("schema_version")) is not int or spec["schema_version"] not in range(1, 11):
        raise RunError("Unsupported run spec schema_version.")
    fields = ("schema_version", "name", "mode", "inputs", "scope", "sampling",
              "extraction", "model", "prompts", "code", "taxonomy", "outputs")
    extra = {1: (), 2: ("discovery",), 3: ("paper_discovery",), 4: ("application",), 5: ("reconciliation",), 6: ("application",), 7: ("seed_reconciliation",), 8: ("analysis",), 9: ("assessment",), 10: ("synthesis",)}[spec["schema_version"]]
    object_fields(spec, fields + extra, "Run spec")
    text_value(spec["name"], "name", identifier=True)
    modes = {5: "reconciliation", 7: "reconciliation", 8: "analysis", 9: "assessment", 10: "synthesis"}
    required = modes.get(spec["schema_version"])
    if spec["mode"] not in ((required,) if required else ("discovery", "application")):
        raise RunError("Run mode does not match the schema version.")
    inputs = spec["inputs"]
    object_fields(inputs, ("manifest", "data_root", "source_ids"), "inputs")
    text_value(inputs["manifest"], "inputs.manifest")
    text_value(inputs["data_root"], "inputs.data_root")
    strings(inputs["source_ids"], "inputs.source_ids")
    for source_id in inputs["source_ids"]:
        text_value(source_id, "source ID", identifier=True)
    scope = spec["scope"]
    object_fields(scope, ("description", "inclusion_criteria", "exclusion_criteria", "outcome_families"), "scope")
    text_value(scope["description"], "scope.description")
    strings(scope["inclusion_criteria"], "scope.inclusion_criteria")
    strings(scope["exclusion_criteria"], "scope.exclusion_criteria", nonempty=False)
    strings(scope["outcome_families"], "scope.outcome_families")
    if not set(scope["outcome_families"]) <= {"performance", "engagement"}:
        raise RunError("Supported outcome families are performance and engagement.")
    sampling = spec["sampling"]
    if not isinstance(sampling, dict) or set(sampling) != set(inputs["source_ids"]):
        raise RunError("sampling must have exactly one policy for each selected source ID.")
    for policy in sampling.values():
        if not isinstance(policy, dict):
            raise RunError("Each sampling policy must be an object.")
        if policy.get("method") == "all":
            object_fields(policy, ("method", "partition"), "all sampling policy")
        elif policy.get("method") == "hash_sample":
            object_fields(policy, ("method", "partition", "unit", "id_field", "max_units", "seed"),
                          "hash_sample sampling policy")
            text_value(policy["unit"], "sampling.unit")
            text_value(policy["id_field"], "sampling.id_field")
            positive_integer(policy["max_units"], "sampling.max_units")
            positive_integer(policy["seed"], "sampling.seed", minimum=0)
        else:
            raise RunError("sampling.method must be all or hash_sample.")
        if policy["partition"] is not None:
            text_value(policy["partition"], "sampling.partition")
    object_fields(spec["extraction"], ("version", "settings"), "extraction")
    text_value(spec["extraction"]["version"], "extraction.version")
    if not isinstance(spec["extraction"]["settings"], dict):
        raise RunError("extraction.settings must be an object.")
    if spec["model"] is not None:
        object_fields(spec["model"], ("provider", "model_id", "parameters"), "model")
        text_value(spec["model"]["provider"], "model.provider")
        text_value(spec["model"]["model_id"], "model.model_id")
        if not isinstance(spec["model"]["parameters"], dict):
            raise RunError("model.parameters must be an object.")
    if not isinstance(spec["prompts"], list):
        raise RunError("prompts must be a list.")
    names = set()
    for prompt in spec["prompts"]:
        object_fields(prompt, ("name", "version", "path"), "prompt")
        text_value(prompt["name"], "prompt.name", identifier=True)
        text_value(prompt["version"], "prompt.version")
        text_value(prompt["path"], "prompt.path")
        if prompt["name"] in names:
            raise RunError("Prompt names must be unique.")
        names.add(prompt["name"])
    object_fields(spec["code"], ("version", "files"), "code")
    text_value(spec["code"]["version"], "code.version")
    strings(spec["code"]["files"], "code.files", nonempty=False)
    if spec["mode"] in ("discovery", "reconciliation", "analysis", "assessment", "synthesis"):
        if spec["taxonomy"] is not None:
            raise RunError("A discovery run must have taxonomy: null.")
    else:
        object_fields(spec["taxonomy"], ("path", "version", "sha256"), "application taxonomy")
        text_value(spec["taxonomy"]["path"], "taxonomy.path")
        text_value(spec["taxonomy"]["version"], "taxonomy.version")
        if not isinstance(spec["taxonomy"]["sha256"], str) or not SHA256.fullmatch(spec["taxonomy"]["sha256"]):
            raise RunError("Application taxonomy must include its exact SHA-256 hash.")
    if not isinstance(spec["outputs"], list) or not spec["outputs"]:
        raise RunError("outputs must be a nonempty list.")
    names = set()
    for output in spec["outputs"]:
        object_fields(output, ("name", "description", "required"), "output")
        text_value(output["name"], "output.name", identifier=True)
        text_value(output["description"], "output.description")
        if type(output["required"]) is not bool or output["name"] in names:
            raise RunError("Output names must be unique and required must be boolean.")
        names.add(output["name"])
    if not any(output["required"] for output in spec["outputs"]):
        raise RunError("Declare at least one required output.")
    if spec["schema_version"] == 2:
        from taxonomy import validate_discovery_config
        if spec["mode"] != "discovery" or spec["model"] is not None or spec["prompts"]:
            raise RunError("Run spec v2 executes deterministic dataset discovery; use discovery mode with model: null and prompts: [].")
        validate_discovery_config(spec["discovery"], inputs["source_ids"])
    if spec["schema_version"] == 3:
        from paper_records import validate_paper_config
        validate_paper_config(spec)
    if spec["schema_version"] in (4, 6):
        from dataset_model import validate_application_config
        validate_application_config(spec)
    if spec["schema_version"] == 5:
        from taxonomy_merge import validate_merge_config
        validate_merge_config(spec)
    if spec["schema_version"] == 7:
        from seed_reconciliation import validate_config
        validate_config(spec)
    if spec["schema_version"] == 8:
        from analysis_config import validate_config
        validate_config(spec)
    if spec["schema_version"] == 9:
        from assessment_model import validate_config
        validate_config(spec)
    if spec["schema_version"] == 10:
        from synthesis_config import validate_config
        validate_config(spec)
    no_credentials(spec)
    return spec


def local_file(base, reference):
    path = (Path(base) / Path(reference).expanduser()).resolve()
    if path.name.startswith(".env") or not path.is_file():
        raise RunError("A referenced input or asset is missing or is a configuration file.")
    return path


def contained_file(base, reference):
    if not isinstance(reference, str) or Path(reference).is_absolute() or ".." in Path(reference).parts:
        raise RunError("Stored file paths must be relative and stay inside their root.")
    root = Path(base).resolve()
    path = local_file(root, reference)
    if root not in path.parents:
        raise RunError("A file path escapes its configured root.")
    return path


def readiness(spec):
    if spec["schema_version"] in (2, 4, 5, 6, 7, 8, 9, 10):
        return []
    issues = []
    if spec["model"] is None:
        issues.append("Select a model provider, a versioned model_id, and parameters.")
    if not spec["prompts"]:
        issues.append("Add versioned prompt files.")
    return issues


def prepare(spec_path):
    """Resolve and verify inputs without writing files or making network calls."""
    spec_path = local_file(Path.cwd(), str(spec_path))
    spec_bytes = spec_path.read_bytes()
    spec = validate_spec(parse_json(spec_bytes))
    base = spec_path.parent
    manifest_path = local_file(base, spec["inputs"]["manifest"])
    manifest_bytes = manifest_path.read_bytes()
    manifest = parse_json(manifest_bytes)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("sources"), list):
        raise RunError("Manifest must contain a sources list.")
    by_id = {}
    for source in manifest["sources"]:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str) or source["id"] in by_id:
            raise RunError("Manifest source IDs must be present and unique.")
        by_id[source["id"]] = source
    data_root = (base / spec["inputs"]["data_root"]).resolve()
    sources = []
    for source_id in spec["inputs"]["source_ids"]:
        if source_id not in by_id:
            raise RunError("Selected source {} is not in the manifest.".format(source_id))
        source = by_id[source_id]
        acquisition = source.get("acquisition", {})
        if not isinstance(acquisition, dict):
            raise RunError("Source acquisition metadata must be an object.")
        checksum = acquisition.get("sha256")
        size = acquisition.get("bytes")
        if not isinstance(checksum, str) or not SHA256.fullmatch(checksum):
            raise RunError("Selected source {} is missing a valid SHA-256 hash.".format(source_id))
        positive_integer(size, "source bytes")
        reference = acquisition.get("local_path_relative_to_math_evidence")
        path = contained_file(data_root, reference)
        if file_hash(path) != (checksum, size):
            raise RunError("Source {} does not match its manifest hash and size.".format(source_id))
        bucket, object_path = acquisition.get("bucket"), acquisition.get("object_path")
        local_origin = spec["schema_version"] >= 2 and acquisition.get("origin") == "local"
        if local_origin:
            if bucket is not None or object_path is not None:
                raise RunError("Local source metadata must not claim a Supabase bucket or object path.")
        else:
            text_value(bucket, "source bucket", identifier=True)
            text_value(object_path, "source object_path")
        sources.append({"source_id": source_id, "title": source.get("title"),
                        "sha256": checksum, "bytes": size, "cache_path": reference,
                        "bucket": bucket, "object_path": object_path,
                        "storage_uri": None if local_origin else "supabase://{}/{}".format(bucket, object_path)})
    snapshots = {}
    assets = []

    def add_asset(kind, name, version, content, suffix, destination=None):
        destination = destination or "snapshots/{}/{}{}".format(kind, len(assets), suffix)
        snapshots[destination] = content
        assets.append({"kind": kind, "name": name, "version": version, "path": destination,
                       "sha256": digest_bytes(content), "bytes": len(content)})
        return assets[-1]

    add_asset("spec", "run_spec", str(spec["schema_version"]), spec_bytes, ".json", "snapshots/spec.json")
    add_asset("manifest", "source_manifest", str(manifest.get("schema_version", "unknown")), manifest_bytes, ".json",
              "snapshots/manifest.json")
    # Always archive the code implementing this contract, including dirty edits.
    code_paths = [Path(__file__).resolve(), ROOT / "storage.py"]
    if spec["schema_version"] == 2:
        code_paths.extend(ROOT / name for name in ("discover.py", "dataset_readers.py", "taxonomy.py", "evidence_confidence.py", "requirements-discovery.txt"))
    if spec["schema_version"] == 3:
        code_paths.extend(ROOT / name for name in ("papers.py", "paper_reader.py", "paper_records.py", "paper_api.py",
                                                  "evidence_confidence.py", "taxonomy.py", "requirements-papers.txt"))
    if spec["schema_version"] in (4, 6):
        code_paths.extend(ROOT / name for name in ("apply_taxonomy.py", "dataset_model.py", "dataset_store.py", "dataset_store.sql", "taxonomy.py", "evidence_confidence.py"))
        code_paths.append(ROOT / "taxonomy_merge.py")
    if spec["schema_version"] == 6:
        code_paths.extend(ROOT / name for name in ("mixed_application.py", "tabular_application.py", "dataset_readers.py",
                                                  "requirements-discovery.txt", "mixed_dataset_store.sql"))
    if spec["schema_version"] == 5:
        code_paths.extend(ROOT / name for name in ("merge_taxonomies.py", "taxonomy_merge.py", "taxonomy.py", "evidence_confidence.py"))
    if spec["schema_version"] == 7:
        code_paths.extend(ROOT / name for name in ("seed_discovery.py", "seed_reconciliation.py", "seed_domains.py", "taxonomy_store.py",
                                                  "taxonomy.py", "taxonomy_merge.py", "evidence_confidence.py"))
    if spec["schema_version"] in (2, 3, 4, 6):
        code_paths.append(ROOT / "outcome_comparability.py")
    if spec["schema_version"] in (4, 6):
        code_paths.extend(ROOT / name for name in ("seed_reconciliation.py", "seed_domains.py"))
    if spec["schema_version"] in (8, 9):
        code_paths.extend(ROOT / name for name in ("analysis_dataset.py", "analysis_model.py", "analysis_config.py", "analysis_aggregation.py",
            "dataset_model.py", "dataset_store.py", "analysis_store.py", "analysis_dataset_store.sql", "analysis_dataset_chunks.sql", "outcome_comparability.py", "tabular_application.py", "dataset_readers.py",
            "taxonomy.py", "taxonomy_merge.py", "seed_reconciliation.py", "seed_domains.py", "evidence_confidence.py"))
    if spec["schema_version"] == 9:
        code_paths.extend(ROOT / name for name in ("assess.py", "assessment_model.py", "assessment_metrics.py"))
    if spec["schema_version"] == 10:
        code_paths.extend(ROOT / name for name in ("synthesis.py", "synthesis_config.py", "synthesis_metrics.py",
            "synthesis_review.py", "assessment_metrics.py", "assessment_model.py", "assess.py", "analysis_config.py",
            "taxonomy.py", "paper_api.py", "paper_records.py", "paper_reader.py", "evidence_confidence.py",
            "outcome_comparability.py"))
        if "readiness" in spec["synthesis"]:
            code_paths.extend(ROOT / name for name in ("study_evidence.py", "research_policy.py", "reference_check.py"))
    for reference in spec["code"]["files"]:
        path = local_file(base, reference)
        if path not in code_paths:
            code_paths.append(path)
    for path in code_paths:
        add_asset("code", path.name, spec["code"]["version"], path.read_bytes(), path.suffix)
    for prompt in spec["prompts"]:
        content = local_file(base, prompt["path"]).read_bytes()
        if not content.strip():
            raise RunError("Prompt files must not be empty.")
        no_credentials(content.decode("utf-8"))
        add_asset("prompts", prompt["name"], prompt["version"], content, ".txt")
    if spec["taxonomy"] is not None:
        reference = spec["taxonomy"]
        content = local_file(base, reference["path"]).read_bytes()
        taxonomy = parse_json(content)
        if digest_bytes(content) != reference["sha256"]:
            raise RunError("Taxonomy does not match the pinned SHA-256 hash.")
        allowed = {"finalized"}
        if spec["schema_version"] in (4, 6):
            from taxonomy import validate_taxonomy
            validate_taxonomy(taxonomy)
            if spec["application"]["taxonomy_policy"] == "allow_provisional":
                allowed.add("candidate")
        if not isinstance(taxonomy, dict) or taxonomy.get("status") not in allowed or taxonomy.get("version") != reference["version"]:
            raise RunError("Application requires a finalized taxonomy with the pinned version unless explicitly allowing a provisional candidate.")
        add_asset("taxonomy", "taxonomy", reference["version"], content, ".json")
    dependencies = "Python standard library only"
    if spec["schema_version"] in (2, 3):
        from taxonomy import validate_taxonomy
        reference = spec["discovery" if spec["schema_version"] == 2 else "paper_discovery"]["base_taxonomy"]
        content = local_file(base, reference["path"]).read_bytes()
        base_taxonomy = validate_taxonomy(parse_json(content))
        if digest_bytes(content) != reference["sha256"] or base_taxonomy["version"] != reference["version"]:
            raise RunError("Base taxonomy does not match its pinned hash and version.")
        add_asset("base_taxonomy", "base_taxonomy", reference["version"], content, ".json")
        dependencies = {}
        if spec["schema_version"] == 2 and any(reader["format"] == "florida_xls" for reader in spec["discovery"]["readers"].values()):
            try:
                dependencies["xlrd"] = importlib.metadata.version("xlrd")
            except importlib.metadata.PackageNotFoundError:
                raise RunError("Install requirements-discovery.txt in your Python environment to read legacy Excel.") from None
            if dependencies["xlrd"] != "2.0.2":
                raise RunError("Use the pinned xlrd==2.0.2 from requirements-discovery.txt.")
        if spec["schema_version"] == 3:
            for package in ("pdfplumber", "pdfminer.six", "Pillow", "pypdfium2", "charset-normalizer", "cryptography", "cffi", "pycparser"):
                try:
                    dependencies[package] = importlib.metadata.version(package)
                except importlib.metadata.PackageNotFoundError:
                    raise RunError("Install requirements-papers.txt in your Python environment.") from None
            if dependencies["pdfplumber"] != "0.11.9":
                raise RunError("Use the pinned pdfplumber==0.11.9 from requirements-papers.txt.")
    definition = {"spec": spec, "sources": sources, "assets": assets,
                  "runtime": {"python": platform.python_version(), "implementation": platform.python_implementation(),
                              "platform": sys.platform, "dependencies": dependencies}}
    if spec["schema_version"] == 4:
        application_inputs, covered = [], set()
        selected = {s["source_id"]: s for s in sources}
        for reference in spec["application"]["evidence_runs"]:
            directory = (base / reference["path"]).resolve()
            if not directory.is_dir():
                raise RunError("A pinned discovery run directory is missing.")
            with locked(directory / ".lock"):
                upstream, state = load_run(directory)
                verify_files(directory, upstream, state)
                upstream_spec = upstream["definition"]["spec"]
                if upstream["fingerprint"] != reference["fingerprint"] or state["status"] != "completed" or upstream_spec["schema_version"] != 3 or upstream_spec["mode"] != "discovery":
                    raise RunError("Paper application requires completed v3 discovery runs with matching fingerprints.")
                chosen = {}
                for output in state["outputs"]:
                    if output["name"] in {"paper_evidence", "source_mappings"}:
                        chosen[(output["name"], Path(output["path"]).name)] = output
                output_assets = []
                for (role, filename), output in sorted(chosen.items()):
                    content = contained_file(directory, output["path"]).read_bytes()
                    data = parse_json(content)
                    if role == "paper_evidence":
                        source_id = data.get("source_id")
                        if source_id not in selected:
                            continue
                        if source_id in covered or data.get("source_sha256") != selected[source_id]["sha256"]:
                            raise RunError("A source has duplicate accepted extractions or mismatched evidence hashes.")
                        covered.add(source_id)
                    add_asset("evidence", filename, upstream["run_id"], content, ".json")
                    output_assets.append({"role": role, "path": assets[-1]["path"], "sha256": assets[-1]["sha256"]})
                if sum(a["role"] == "source_mappings" for a in output_assets) != 1:
                    raise RunError("A paper discovery run must supply one current source-mapping artifact.")
                add_asset("upstream_lock", upstream["run_id"], "1", (directory / "run.lock.json").read_bytes(), ".json")
                application_inputs.append({"run_id": upstream["run_id"], "fingerprint": upstream["fingerprint"], "outputs": output_assets})
        if covered != set(selected):
            raise RunError("Pinned discovery evidence does not cover the selected application sources.")
        definition["application_inputs"] = application_inputs
    if spec["schema_version"] == 5:
        from taxonomy_merge import freeze_inputs, validate_review
        reference = spec["reconciliation"]["review"]
        if reference is not None:
            content = local_file(base, reference["path"]).read_bytes()
            if digest_bytes(content) != reference["sha256"]:
                raise RunError("Merge review does not match its pinned SHA-256.")
            validate_review(parse_json(content))
            add_asset("merge_review", "review", "1", content, ".json")
        definition["reconciliation_inputs"] = freeze_inputs(spec, base, sources, add_asset)
    if spec["schema_version"] == 6:
        from mixed_application import freeze_inputs
        definition["application_inputs"] = freeze_inputs(spec, base, sources, add_asset)
        definition["runtime"]["dependencies"] = {"xlrd": importlib.metadata.version("xlrd")} if any(
            r["format"] == "florida_xls" for b in definition["application_inputs"] for r in b.get("readers", {}).values()) else {}
    if spec["schema_version"] == 7:
        from seed_reconciliation import freeze_inputs
        frozen = freeze_inputs(spec, base, sources, add_asset)
        definition["seed_inputs"] = frozen["inputs"]
        definition["seed_binding"] = frozen["binding"]
    if spec["schema_version"] == 8:
        from analysis_config import freeze_inputs
        definition["analysis_inputs"] = freeze_inputs(spec, base, sources, add_asset)
    if spec["schema_version"] == 9:
        from analysis_config import freeze_inputs
        definition["assessment_inputs"] = freeze_inputs(spec, base, sources, add_asset)
    if spec["schema_version"] == 10:
        from synthesis_config import freeze_inputs
        definition["synthesis_inputs"] = freeze_inputs(spec, base, sources, add_asset)
    fingerprint = digest_bytes(canonical(definition))
    lock = {"schema_version": SCHEMA_VERSION, "run_id": spec["mode"] + "-" + fingerprint[:24],
            "fingerprint": fingerprint, "definition": definition}
    return lock, snapshots, data_root


def check_file(path, record, label):
    if file_hash(path) != (record["sha256"], record["bytes"]):
        raise RunError(label + " failed its SHA-256/size check.")


def load_run(run_dir):
    """Check the immutable contract and snapshots; raw files are checked separately."""
    run_dir = Path(run_dir).resolve()
    lock = read_json(run_dir / "run.lock.json")
    if not isinstance(lock, dict) or lock.get("schema_version") != SCHEMA_VERSION:
        raise RunError("Unsupported or invalid run lock.")
    definition = lock["definition"]
    fingerprint = digest_bytes(canonical(definition))
    spec = validate_spec(definition["spec"])
    if lock.get("fingerprint") != fingerprint or lock.get("run_id") != spec["mode"] + "-" + fingerprint[:24]:
        raise RunError("The immutable run lock has changed.")
    for asset in definition["assets"]:
        check_file(contained_file(run_dir, asset["path"]), asset, "Frozen " + asset["kind"])
    if read_json(run_dir / "snapshots/spec.json") != spec:
        raise RunError("The frozen spec does not match the run lock.")
    state = read_json(run_dir / "state.json")
    if not isinstance(state, dict) or state.get("run_id") != lock["run_id"] or state.get("status") not in TRANSITIONS:
        raise RunError("Invalid run state.")
    if not isinstance(state.get("outputs"), list) or not isinstance(state.get("events"), list):
        raise RunError("Invalid run output records or event history.")
    return lock, state


def verify_files(run_dir, lock, state, data_root=None):
    root = Path(data_root) if data_root is not None else Path(read_json(Path(run_dir) / "locations.json")["data_root"])
    for source in lock["definition"]["sources"]:
        check_file(contained_file(root, source["cache_path"]), source, "Source " + source["source_id"])
    declared = {item["name"] for item in lock["definition"]["spec"]["outputs"]}
    for output in state["outputs"]:
        if output["name"] not in declared or not output["path"].startswith("outputs/"):
            raise RunError("An output does not match the declared output contract.")
        check_file(contained_file(run_dir, output["path"]), output, "Output " + output["name"])


def summary(run_dir, lock, state):
    spec = lock["definition"]["spec"]
    return {"run_id": lock["run_id"], "run_dir": str(Path(run_dir).resolve()),
            "mode": spec["mode"], "status": state["status"], "attempts": state["attempts"],
            "source_ids": spec["inputs"]["source_ids"], "fingerprint": lock["fingerprint"],
            "execution_configured": not readiness(spec), "configuration_needed": readiness(spec),
            "expected_outputs": spec["outputs"], "outputs": state["outputs"], "events": state["events"]}


def create_run(spec_path, runs_dir=None):
    lock, snapshots, data_root = prepare(spec_path)
    root = Path(runs_dir if runs_dir is not None else ROOT / "runs").resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / lock["run_id"]
    with locked(root / ".registry.lock"):
        if destination.exists():
            with locked(destination / ".lock"):
                existing, state = load_run(destination)
                if existing != lock:
                    raise RunError("A different run already uses this run ID.")
                verify_files(destination, existing, state, data_root)
                atomic_json(destination / "locations.json", {"data_root": str(data_root)})
            result = summary(destination, existing, state)
            result["created"] = False
            return result
        stamp = now()
        state = {"schema_version": SCHEMA_VERSION, "run_id": lock["run_id"], "status": "prepared",
                 "attempts": 0, "created_at": stamp, "updated_at": stamp, "outputs": [],
                 "events": [{"at": stamp, "from": None, "to": "prepared", "message": "Inputs verified and frozen."}]}
        temporary = Path(tempfile.mkdtemp(prefix=".preparing-", dir=root))
        try:
            for reference, content in snapshots.items():
                path = temporary / reference
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            atomic_json(temporary / "run.lock.json", lock)
            atomic_json(temporary / "state.json", state)
            atomic_json(temporary / "locations.json", {"data_root": str(data_root)})
            (temporary / ".lock").touch()
            temporary.rename(destination)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)
    result = summary(destination, lock, state)
    result["created"] = True
    return result


def inspect_run(run_dir, verify=False, data_root=None):
    run_dir = Path(run_dir).resolve()
    with locked(run_dir / ".lock"):
        lock, state = load_run(run_dir)
        if verify:
            verify_files(run_dir, lock, state, data_root)
        result = summary(run_dir, lock, state)
        result["integrity"] = "snapshots_sources_and_outputs_verified" if verify else "snapshots_verified"
        return result


def transition(run_dir, target, message=""):
    run_dir = Path(run_dir).resolve()
    with locked(run_dir / ".lock"):
        lock, state = load_run(run_dir)
        current = state["status"]
        if target == current:
            return summary(run_dir, lock, state)
        if target not in TRANSITIONS[current]:
            raise RunError("Invalid status transition: {} -> {}.".format(current, target))
        if target == "failed":
            text_value(message, "Failure reason")
        else:
            verify_files(run_dir, lock, state)
        spec = lock["definition"]["spec"]
        if target == "running" and readiness(spec):
            raise RunError("Cannot start this prepared run: " + " ".join(readiness(spec)) +
                           " Update the editable spec and create a new frozen run.")
        if target == "completed":
            present = {output["name"] for output in state["outputs"]}
            missing = [output["name"] for output in spec["outputs"] if output["required"] and output["name"] not in present]
            if missing:
                raise RunError("Cannot complete; missing required outputs: " + ", ".join(missing) + ".")
        stamp = now()
        state["events"].append({"at": stamp, "from": current, "to": target, "message": message})
        state.update(status=target, updated_at=stamp)
        if target == "running":
            state["attempts"] += 1
        atomic_json(run_dir / "state.json", state)
        return summary(run_dir, lock, state)


def record_output(run_dir, name, source_path):
    run_dir = Path(run_dir).resolve()
    source_path = local_file(Path.cwd(), str(source_path))
    with locked(run_dir / ".lock"):
        lock, state = load_run(run_dir)
        if state["status"] != "running":
            raise RunError("Outputs can only be registered while the run is running.")
        verify_files(run_dir, lock, state)
        if name not in {output["name"] for output in lock["definition"]["spec"]["outputs"]}:
            raise RunError("Output name is not declared in the spec.")
        checksum, size = file_hash(source_path)
        for output in state["outputs"]:
            if output["name"] == name and output["sha256"] == checksum:
                return summary(run_dir, lock, state)
        filename = re.sub(r"[^A-Za-z0-9._-]", "_", source_path.name).strip(".")[:180] or "artifact"
        relative = "outputs/{}/{}/{}".format(name, checksum, filename)
        destination = run_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Copy to a temporary path so an interruption never leaves a partial artifact.
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            shutil.copyfile(source_path, temporary)
            if file_hash(temporary) != (checksum, size):
                raise RunError("The output changed while it was being copied.")
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        stamp = now()
        state["outputs"].append({"name": name, "path": relative, "sha256": checksum,
                                 "bytes": size, "recorded_at": stamp})
        state["updated_at"] = stamp
        atomic_json(run_dir / "state.json", state)
        return summary(run_dir, lock, state)


def parser():
    command = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = command.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate", help="Validate a spec and hash-check its local source files.")
    validate.add_argument("spec", type=Path)
    create = sub.add_parser("create", help="Freeze verified inputs; identical inputs reuse the existing run.")
    create.add_argument("spec", type=Path)
    create.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    for action in ("show", "verify"):
        entry = sub.add_parser(action, help="Show the run record." if action == "show" else "Verify frozen snapshots, raw files, and recorded outputs.")
        entry.add_argument("run", type=Path)
        if action == "verify":
            entry.add_argument("--data-root", type=Path, help="Use a relocated local raw-file cache.")
    status = sub.add_parser("status", help="Record a lifecycle transition; this does not execute pipeline work.")
    status.add_argument("run", type=Path)
    status.add_argument("status", choices=("running", "completed", "failed"))
    status.add_argument("--message", default="")
    output = sub.add_parser("record-output", help="Copy and hash an artifact under a declared output name.")
    output.add_argument("run", type=Path)
    output.add_argument("name")
    output.add_argument("file", type=Path)
    return command


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "validate":
            lock, _, _ = prepare(args.spec)
            spec = lock["definition"]["spec"]
            result = {"valid": True, "mode": spec["mode"], "run_id": lock["run_id"],
                      "source_ids": spec["inputs"]["source_ids"],
                      "verified_input_bytes": sum(s["bytes"] for s in lock["definition"]["sources"]),
                      "execution_configured": not readiness(spec), "configuration_needed": readiness(spec)}
        elif args.command == "create":
            result = create_run(args.spec, args.runs_dir)
        elif args.command in ("show", "verify"):
            result = inspect_run(args.run, args.command == "verify", getattr(args, "data_root", None))
        elif args.command == "status":
            result = transition(args.run, args.status, args.message)
        else:
            result = record_output(args.run, args.name, args.file)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (EvidenceError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Could not read or write the run; check the files and configuration."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
