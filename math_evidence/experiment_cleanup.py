"""Reviewed cleanup plans, recoverable quarantine and restricted stored cleanup."""

import copy
import fcntl
import os
import shutil
from contextlib import ExitStack
from pathlib import Path

import runs
from dataset_model import validate_dataset
from experiment_catalog import (DATASET_ID, OPERATION_ID, RUN_ID, checked_root, find, inventory, need, scan_local)
from storage import EvidenceError


LOCK_NAMES = {".lock", ".execution.lock"}


def tree_state(path):
    """Hash content and relative paths without following symlinks or using mtimes."""
    path = Path(path)
    need(path.is_dir() and not path.is_symlink(), "A managed run must be a real directory.")
    entries, total = [], 0
    for base, dirs, files in os.walk(path, followlinks=False):
        for name in sorted(dirs + files):
            if name in LOCK_NAMES:
                continue
            target = Path(base) / name
            relative = str(target.relative_to(path))
            if target.is_symlink():
                entries.append([relative, "symlink", os.readlink(target)])
            elif target.is_dir():
                entries.append([relative, "directory"])
            else:
                need(target.is_file(), "Unsupported special file in a managed run.")
                sha, size = runs.file_hash(target)
                total += size
                entries.append([relative, sha, size])
    entries.sort(key=lambda e: e[0])
    return {"tree_sha256": runs.digest_bytes(runs.canonical(entries)), "bytes": total,
            "files": sum(e[1] not in {"directory", "symlink"} for e in entries)}


def plan_identity(plan):
    return "cleanup-" + runs.digest_bytes(runs.canonical({k: v for k, v in plan.items() if k not in {"operation_id", "created_at"}}))


def validate_plan(plan, root):
    need(isinstance(plan, dict) and set(plan) == {"schema_version", "created_at", "operation_id", "runs_root",
        "selection", "local", "stored", "blockers", "warnings"}, "Invalid cleanup plan fields.")
    need(plan["schema_version"] == 1 and plan["operation_id"] == plan_identity(plan), "Cleanup plan was edited or has an invalid identity.")
    need(plan["runs_root"] == str(checked_root(root)), "Apply a cleanup plan only to its original runs root.")
    need(OPERATION_ID.fullmatch(plan["operation_id"]), "Invalid cleanup operation identity.")
    need(set(plan["local"]) == {"runs", "pointers"} and isinstance(plan["local"]["runs"], list) and
         isinstance(plan["local"]["pointers"], list), "Invalid local cleanup targets.")
    ids = []
    for entry in plan["local"]["runs"]:
        need(set(entry) == {"id", "fingerprint", "status", "produced_taxonomies", "tree_sha256", "bytes", "files"} and
             RUN_ID.fullmatch(entry["id"]) and runs.SHA256.fullmatch(entry["fingerprint"]) and
             runs.SHA256.fullmatch(entry["tree_sha256"]) and entry["status"] in {"prepared", "failed", "completed", "running"} and
             type(entry["bytes"]) is int and entry["bytes"] >= 0 and type(entry["files"]) is int and entry["files"] >= 0 and
             isinstance(entry["produced_taxonomies"], list) and all(runs.SHA256.fullmatch(s) for s in entry["produced_taxonomies"]),
             "Invalid or unsafe run cleanup target.")
        ids.append(entry["id"])
    need(len(ids) == len(set(ids)), "Duplicate cleanup run targets.")
    for pointer in plan["local"]["pointers"]:
        need(set(pointer) == {"name", "sha256", "bytes"} and Path(pointer["name"]).name == pointer["name"] and
             pointer["name"].endswith(".json") and not pointer["name"].startswith(".") and
             runs.SHA256.fullmatch(pointer["sha256"]) and type(pointer["bytes"]) is int and pointer["bytes"] >= 0,
             "Invalid pointer cleanup target.")
    if plan["stored"] is not None:
        remote = plan["stored"]
        need(set(remote) == {"project_url", "dataset_ids", "taxonomy_sha256", "expected"} and
             isinstance(remote["project_url"], str) and remote["project_url"].startswith("https://") and
             isinstance(remote["dataset_ids"], list) and all(DATASET_ID.fullmatch(v) for v in remote["dataset_ids"]) and
             isinstance(remote["taxonomy_sha256"], list) and all(runs.SHA256.fullmatch(v) for v in remote["taxonomy_sha256"]),
             "Invalid stored cleanup targets.")
        need({r["id"] for r in remote["expected"]["datasets"]} == set(remote["dataset_ids"]) or
             bool(remote["expected"]["missing_datasets"]), "Stored preview dataset targets disagree.")
        need({r["id"] for r in remote["expected"]["taxonomies"]} == set(remote["taxonomy_sha256"]) or
             bool(remote["expected"]["missing_taxonomies"]), "Stored preview taxonomy targets disagree.")
    return plan


def recipe_warnings(selected):
    warnings = []
    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for child in value.values():
                yield from strings(child)
        elif isinstance(value, list):
            for child in value:
                yield from strings(child)
    for path in sorted((runs.ROOT / "run_specs").glob("*.json")):
        if path.is_symlink():
            continue
        try:
            ids = {mid for text in strings(runs.read_json(path)) for mid in selected if mid in text}
            if ids:
                warnings.append({"kind": "pinned_recipe", "path": str(path), "run_ids": sorted(ids)})
        except (EvidenceError, OSError):
            warnings.append({"kind": "unreadable_recipe", "path": str(path)})
    return warnings


def make_plan(root, selection, store=None):
    root = checked_root(root)
    need(isinstance(selection, dict) and set(selection) == {"location", "run_ids", "dataset_ids", "taxonomies", "failed", "all", "include_dependents"},
         "Invalid cleanup selection.")
    location = selection["location"]
    catalog = inventory(root, location, store)
    need(location == "local" or catalog["storage"]["available"],
         catalog["storage"]["error"] or "Stored inventory is unavailable.")
    local = location in {"local", "all"}
    remote = location in {"stored", "all"}
    need(local or not selection["run_ids"] and not selection["failed"], "Run/failed selectors require a local location.")
    run_rows = {r["id"]: r for r in catalog["runs"]}
    selected = set(selection["run_ids"])
    need(all(isinstance(v, str) and RUN_ID.fullmatch(v) for v in selected), "Select full local run IDs.")
    datasets, taxes, tax_local = set(), set(), set()
    for mid in selected:
        need(mid in run_rows, "A selected local run was not found.")
    if selection["all"]:
        selected.update(run_rows)
        if remote:
            datasets.update(r["id"] for r in catalog["datasets"] if r["stored"])
            taxes.update(r["id"] for r in catalog["taxonomies"] if r["stored"])
    if selection["failed"]:
        selected.update(r["id"] for r in run_rows.values() if r["status"] == "failed")
    for did in selection["dataset_ids"]:
        _, row = find(catalog, did, "datasets")
        if local:
            selected.update(c["run_id"] for c in row["local_copies"])
        if remote and row["stored"]:
            datasets.add(row["id"])
    for identifier in selection["taxonomies"]:
        _, row = find(catalog, identifier, "taxonomies")
        if local:
            tax_local.add(row["id"])
            selected.update(c["run_id"] for c in row["local_copies"] if not c["embedded"])
        if remote and row["stored"]:
            taxes.add(row["id"])
    changed = True
    while changed:
        before = (set(selected), set(datasets), set(taxes))
        if location == "all":
            owned = {sha for mid in selected for sha in run_rows[mid]["produced_taxonomies"]}
            datasets.update(r["id"] for r in catalog["datasets"] if r["stored"] and r["stored"]["application_run_id"] in selected)
            taxes.update(r["id"] for r in catalog["taxonomies"] if r["stored"] and r["id"] in owned)
        if selection["include_dependents"]:
            selected.update(r["id"] for r in run_rows.values() if set(r["dependencies"]) & selected)
            selected.update(c["run_id"] for r in catalog["taxonomies"] if r["id"] in tax_local for c in r["local_copies"])
            if remote:
                datasets.update(did for r in catalog["taxonomies"] if r["id"] in taxes and r["stored"] for did in r["stored"]["dataset_ids"])
        changed = before != (selected, datasets, taxes)
    blockers = []
    if selected:
        blockers.extend({"kind": "unreadable_local_run", **p} for p in catalog["problems"])
    for row in run_rows.values():
        if row["id"] not in selected and set(row["dependencies"]) & selected:
            blockers.append({"kind": "retained_run_dependency", "run_id": row["id"],
                             "depends_on": sorted(set(row["dependencies"]) & selected)})
        if row["id"] in selected:
            if row["status"] == "running":
                blockers.append({"kind": "running_run", "run_id": row["id"]})
            if row["problems"]:
                blockers.append({"kind": "changed_local_artifact", "run_id": row["id"], "problems": row["problems"]})
    for tax in catalog["taxonomies"]:
        if tax["id"] in tax_local:
            for item_copy in tax["local_copies"]:
                if item_copy["run_id"] not in selected:
                    blockers.append({"kind": "retained_embedded_taxonomy", "run_id": item_copy["run_id"], "taxonomy_sha256": tax["id"]})
    for mid in selected:
        path = root / mid
        for row in run_rows.values():
            for raw in row["raw_source_paths"]:
                source = Path(raw)
                if path == source or path in source.parents:
                    blockers.append({"kind": "raw_source_inside_run", "run_id": mid, "source_run": row["id"]})
    entries = [{"id": mid, "fingerprint": run_rows[mid]["fingerprint"], "status": run_rows[mid]["status"],
                "produced_taxonomies": run_rows[mid]["produced_taxonomies"], **tree_state(root / mid)}
               for mid in sorted(selected)]
    pointers = []
    for path in sorted(root.glob("*.json")) if root.exists() else []:
        if path.is_symlink():
            continue
        try:
            data = runs.read_json(path)
            if isinstance(data, dict) and data.get("run_id") in selected and {"run_dir", "outputs", "status"} <= set(data) and Path(data["run_dir"]).resolve() == root / data["run_id"]:
                need(not any(str(path.resolve()) in r["raw_source_paths"] for r in run_rows.values()), "A pointer receipt is also a raw source.")
                sha, size = runs.file_hash(path)
                pointers.append({"name": path.name, "sha256": sha, "bytes": size})
        except (EvidenceError, OSError, TypeError):
            pass
    stored = None
    if datasets or taxes:
        if store is None:
            from experiment_store import ExperimentStore
            store = ExperimentStore()
        expected = store.preview(datasets, taxes)
        blockers.extend({"kind": "stored_taxonomy_reference", **b} for b in expected["blockers"])
        blockers.extend({"kind": "missing_stored_dataset", "id": v} for v in expected["missing_datasets"])
        blockers.extend({"kind": "missing_stored_taxonomy", "id": v} for v in expected["missing_taxonomies"])
        stored = {"project_url": store.client.base, "dataset_ids": sorted(datasets), "taxonomy_sha256": sorted(taxes), "expected": expected}
    need(entries or stored, "No matching generated experiments were selected.")
    body = {"schema_version": 1, "runs_root": str(root), "selection": copy.deepcopy(selection),
            "local": {"runs": entries, "pointers": pointers}, "stored": stored, "blockers": blockers,
            "warnings": recipe_warnings(selected)}
    return {**body, "created_at": runs.now(), "operation_id": plan_identity(body)}


def save_plan(path, plan):
    path = Path(path)
    if path.exists():
        prior = runs.read_json(path)
        validate_plan(prior, plan["runs_root"])
        need(prior.get("operation_id") == plan["operation_id"], "Plan file already contains another preview; choose a new output path.")
        return prior
    runs.atomic_json(path, plan)
    return plan


def trash_directory(root, operation_id, create=False):
    root = checked_root(root)
    need(isinstance(operation_id, str) and OPERATION_ID.fullmatch(operation_id), "Invalid cleanup operation ID.")
    base, directory = root / ".trash", root / ".trash" / operation_id
    need(not base.is_symlink() and not directory.is_symlink(), "Trash must stay inside the managed runs directory.")
    if create:
        base.mkdir(mode=0o700, exist_ok=True)
        directory.mkdir(mode=0o700, exist_ok=True)
    need(directory.is_dir() and directory.resolve().parent == base.resolve(), "Cleanup operation was not found.")
    need(all(not (directory / name).is_symlink() for name in ("local", "remote", "pointers")),
         "Cleanup compartments cannot be symlinks.")
    return directory


def write_journal(directory, journal):
    journal["updated_at"] = runs.now()
    runs.atomic_json(directory / "manifest.json", journal)


def read_journal(directory, root):
    need(not (directory / "manifest.json").is_symlink(), "Cleanup journals cannot be symlinks.")
    journal = runs.read_json(directory / "manifest.json")
    validate_plan(journal["plan"], root)
    need(journal["operation_id"] == journal["plan"]["operation_id"] == directory.name, "Cleanup journal identity mismatch.")
    return journal


def current_run_path(root, directory, mid):
    active, quarantined = root / mid, directory / "local" / mid
    need(not active.is_symlink() and not quarantined.is_symlink(), "Run paths cannot be symlinks.")
    need(active.exists() != quarantined.exists(), "A run is missing or exists in both active inventory and trash.")
    return active if active.exists() else quarantined


def lock_run(stack, path):
    for name in (".execution.lock", ".lock"):
        target = path / name
        need(not target.is_symlink(), "Run lock paths cannot be symlinks.")
        handle = stack.enter_context(target.open("a"))
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise EvidenceError("A selected run is active or busy; retry after it finishes.") from None


def backup_file(directory, record):
    need(record["kind"] in {"dataset", "taxonomy"} and isinstance(record["path"], str), "Invalid backup record.")
    path = runs.contained_file(directory, record["path"])
    need(not path.is_symlink() and path.parent == directory / "remote", "Backup path escapes its operation.")
    runs.check_file(path, record, "Cleanup backup")
    return path


def make_backups(directory, journal, store):
    remote = journal["plan"]["stored"]
    if remote is None:
        return
    folder = directory / "remote"
    need(not folder.is_symlink(), "Backup directories cannot be symlinks.")
    folder.mkdir(mode=0o700, exist_ok=True)
    targets = [("dataset", row["id"], row) for row in remote["expected"]["datasets"]]
    targets += [("taxonomy", row["id"], row) for row in remote["expected"]["taxonomies"]]
    for kind, identifier, expected in targets:
        existing = next((b for b in journal["backups"] if b["kind"] == kind and b["id"] == identifier), None)
        if existing:
            backup_file(directory, existing)
            continue
        path = folder / (kind + "-" + identifier + ".json")
        need(not path.is_symlink(), "Backup files cannot be symlinks.")
        if kind == "dataset":
            data = store.load(identifier)
            validate_dataset(data)
            need(data["dataset_id"] == identifier and data["fingerprint"] == expected["fingerprint"] and
                 data["taxonomy"]["sha256"] == expected["taxonomy_sha256"] and len(data["records"]) == expected["record_count"],
                 "Stored dataset changed before its backup was verified.")
        else:
            data = store.taxonomy_backup(identifier)
            need(data["sha256"] == identifier and data["version"] == expected["version"] and data["taxonomy_id"] == expected["taxonomy_id"],
                 "Stored taxonomy changed before backup.")
        if path.exists():
            need(runs.canonical(runs.read_json(path)) == runs.canonical(data), "Unregistered backup differs from the stored content.")
        else:
            runs.atomic_json(path, data)
        sha, size = runs.file_hash(path)
        journal["backups"].append({"kind": kind, "id": identifier, "path": str(path.relative_to(directory)), "sha256": sha, "bytes": size})
        write_journal(directory, journal)


def apply_plan(root, plan, store=None):
    root = checked_root(root)
    validate_plan(plan, root)
    need(not plan["blockers"], "Cleanup is blocked by retained dependencies or invalid targets; inspect the plan.")
    root.mkdir(parents=True, exist_ok=True)
    need(not (root / ".registry.lock").is_symlink(), "Registry locks cannot be symlinks.")
    with runs.locked(root / ".registry.lock"), ExitStack() as stack:
        directory = root / ".trash" / plan["operation_id"]
        need(not (root / ".trash").is_symlink() and not directory.is_symlink(), "Invalid cleanup trash location.")
        existing = directory.exists()
        if existing:
            directory = trash_directory(root, plan["operation_id"])
            journal = read_journal(directory, root)
            need(journal["plan"]["operation_id"] == plan["operation_id"], "Cleanup journal identity mismatch.")
            validate_plan(journal["plan"], root)
            need(journal["state"] not in {"restored", "partially_restored", "purged"}, "This operation was restored/purged; create a fresh cleanup plan.")
            if journal["state"] == "completed":
                return {**journal, "reused_operation": True}
        for entry in plan["local"]["runs"]:
            path = current_run_path(root, directory, entry["id"]) if existing else root / entry["id"]
            lock_run(stack, path)
            need(tree_state(path) == {k: entry[k] for k in ("tree_sha256", "bytes", "files")}, "Local run content changed; create a new cleanup plan.")
        if plan["stored"]:
            if store is None:
                from experiment_store import ExperimentStore
                store = ExperimentStore()
            need(store.client.base == plan["stored"]["project_url"], "The configured Supabase project differs from the cleanup plan.")
        if not existing:
            fresh = make_plan(root, plan["selection"], store)
            need(fresh["operation_id"] == plan["operation_id"], "Cleanup preview is stale; create a new plan.")
            directory = trash_directory(root, plan["operation_id"], create=True)
            journal = {"schema_version": 1, "operation_id": plan["operation_id"], "plan": plan,
                       "state": "preparing", "created_at": runs.now(), "backups": [], "remote_receipt": None,
                       "restored_locations": []}
            write_journal(directory, journal)
        else:
            # A resumed operation must not break newly retained local consumers.
            current = scan_local(root)
            selected = {e["id"] for e in plan["local"]["runs"]}
            hashes = {s for e in plan["local"]["runs"] for s in e["produced_taxonomies"]}
            need(not current["problems"], "A local run became unreadable during cleanup.")
            need(not any(r["id"] not in selected and (set(r["upstream_run_ids"]) & selected or set(r["taxonomy_inputs"]) & hashes)
                         for r in current["runs"]), "A newly retained run depends on this cleanup; restore and make a new plan.")
        try:
            make_backups(directory, journal, store)
            for entry in plan["local"]["runs"]:
                need(tree_state(current_run_path(root, directory, entry["id"])) ==
                     {k: entry[k] for k in ("tree_sha256", "bytes", "files")}, "Run content changed during backup; cleanup stopped.")
            local = directory / "local"
            need(not local.is_symlink(), "Invalid local quarantine path.")
            local.mkdir(mode=0o700, exist_ok=True)
            for entry in plan["local"]["runs"]:
                path = current_run_path(root, directory, entry["id"])
                if path.parent == root:
                    path.rename(local / entry["id"])
            pointers = directory / "pointers"
            need(not pointers.is_symlink(), "Invalid pointer quarantine path.")
            pointers.mkdir(mode=0o700, exist_ok=True)
            for item in plan["local"]["pointers"]:
                path, dest = root / item["name"], pointers / item["name"]
                need(Path(item["name"]).name == item["name"], "Invalid pointer filename.")
                need(not path.is_symlink() and not dest.is_symlink(), "Pointer receipts cannot be symlinks.")
                if path.exists():
                    need(not dest.exists() and runs.file_hash(path) == (item["sha256"], item["bytes"]),
                         "A generated pointer changed during cleanup.")
                    path.rename(dest)
                else:
                    need(dest.exists() and runs.file_hash(dest) == (item["sha256"], item["bytes"]), "A pointer receipt is missing.")
            journal["state"] = "local_quarantined"
            write_journal(directory, journal)
            if plan["stored"]:
                journal["state"] = "remote_pending"
                write_journal(directory, journal)
                remote = plan["stored"]
                receipt = store.cleanup(plan["operation_id"], remote["dataset_ids"], remote["taxonomy_sha256"], remote["expected"])
                need(receipt.get("operation_id") == plan["operation_id"] and receipt.get("executed") is True,
                     "Stored cleanup did not return the expected operation receipt.")
                journal["remote_receipt"] = receipt
                now = store.catalog()
                journal["stored_absence_verified"] = not (
                    set(remote["dataset_ids"]) & {d["id"] for d in now["datasets"]} or
                    set(remote["taxonomy_sha256"]) & {t["id"] for t in now["taxonomies"]})
            journal["state"] = "completed"
            write_journal(directory, journal)
            return journal
        except Exception as exc:
            journal["last_error"] = str(exc) if isinstance(exc, EvidenceError) else "Local cleanup/backup I/O failed."
            write_journal(directory, journal)
            raise EvidenceError(journal["last_error"] + " Backups/quarantine are retained; resume the same plan or restore " + plan["operation_id"] + ".") from None


def list_trash(root):
    root = checked_root(root)
    base = root / ".trash"
    need(not base.is_symlink(), "Trash cannot be a symlink.")
    result = []
    if not base.exists():
        return result
    for path in sorted(base.iterdir()):
        if not OPERATION_ID.fullmatch(path.name) or path.is_symlink():
            continue
        try:
            j = read_journal(path, root)
            result.append({"operation_id": path.name, "state": j["state"], "created_at": j["created_at"],
                "local_runs": len(j["plan"]["local"]["runs"]), "backups": len(j["backups"]) if j["state"] != "purged" else 0,
                "backup_bytes": sum(b["bytes"] for b in j["backups"]) if j["state"] != "purged" else 0})
        except (EvidenceError, OSError, KeyError, TypeError):
            result.append({"operation_id": path.name, "state": "unreadable"})
    return result


def restore(root, operation_id, location="all", store=None):
    root = checked_root(root)
    need(location in {"local", "stored", "all"}, "Choose local, stored or all restore locations.")
    directory = trash_directory(root, operation_id)
    need(not (root / ".registry.lock").is_symlink(), "Registry locks cannot be symlinks.")
    with runs.locked(root / ".registry.lock"):
        journal = read_journal(directory, root)
        plan = validate_plan(journal["plan"], root)
        need(journal["state"] != "purged", "This operation's backups were permanently purged.")
        local = location in {"local", "all"}
        remote = location in {"stored", "all"} and plan["stored"] is not None
        # Preflight every local collision before any restore mutation.
        if local and "local" not in journal["restored_locations"]:
            for entry in plan["local"]["runs"]:
                active, saved = root / entry["id"], directory / "local" / entry["id"]
                need(not active.is_symlink() and not saved.is_symlink(), "Restore paths cannot be symlinks.")
                need(active.exists() != saved.exists(), "Restore would overwrite a run, or its backup is missing.")
                target = active if active.exists() else saved
                need(tree_state(target) == {k: entry[k] for k in ("tree_sha256", "bytes", "files")},
                     "A run or quarantine changed; restore requires its original content.")
            for item in plan["local"]["pointers"]:
                active, saved = root / item["name"], directory / "pointers" / item["name"]
                need(not active.is_symlink() and not saved.is_symlink(), "Restore pointers cannot be symlinks.")
                need(active.exists() != saved.exists(), "Restore would overwrite a generated pointer.")
                need(runs.file_hash(active if active.exists() else saved) == (item["sha256"], item["bytes"]), "A pointer receipt changed.")
        if remote and "stored" not in journal["restored_locations"]:
            if store is None:
                from experiment_store import ExperimentStore
                store = ExperimentStore()
            need(store.client.base == plan["stored"]["project_url"], "Restore targets a different Supabase project.")
            files = [(b, backup_file(directory, b)) for b in journal["backups"]]
            if journal["state"] in {"completed", "remote_pending", "partially_restored"}:
                expected = {("dataset", d) for d in plan["stored"]["dataset_ids"]} | {("taxonomy", t) for t in plan["stored"]["taxonomy_sha256"]}
                need({(b["kind"], b["id"]) for b, _ in files} == expected, "Remote restore needs every verified backup.")
            for b, path in files:
                if b["kind"] == "taxonomy":
                    store.restore_taxonomy(runs.read_json(path))
            for b, path in files:
                if b["kind"] == "dataset":
                    store.publish(validate_dataset(runs.read_json(path)))
            journal["restored_locations"].append("stored")
            write_journal(directory, journal)
        if local and "local" not in journal["restored_locations"]:
            for entry in plan["local"]["runs"]:
                saved = directory / "local" / entry["id"]
                if saved.exists():
                    saved.rename(root / entry["id"])
            for item in plan["local"]["pointers"]:
                saved = directory / "pointers" / item["name"]
                if saved.exists():
                    saved.rename(root / item["name"])
            journal["restored_locations"].append("local")
        wanted = ({"local"} if plan["local"]["runs"] or plan["local"]["pointers"] else set()) | ({"stored"} if plan["stored"] else set())
        journal["state"] = "restored" if wanted <= set(journal["restored_locations"]) else "partially_restored"
        write_journal(directory, journal)
        return journal


def purge(root, operation_id):
    root = checked_root(root)
    directory = trash_directory(root, operation_id)
    need(not (root / ".registry.lock").is_symlink(), "Registry locks cannot be symlinks.")
    with runs.locked(root / ".registry.lock"):
        journal = read_journal(directory, root)
        validate_plan(journal["plan"], root)
        need(journal["state"] in {"completed", "restored", "partially_restored", "purged"},
             "Resolve an interrupted cleanup before purging its recovery data.")
        current = scan_local(root)
        need(not current["problems"], "Repair unreadable retained run metadata before purging.")
        need(not any(directory == Path(p) or directory in Path(p).parents for row in current["runs"] for p in row["raw_source_paths"]),
             "A retained run uses a trash file as a raw source; preserve it before purging.")
        for name in ("local", "remote", "pointers"):
            path = directory / name
            need(not path.is_symlink(), "Purge paths cannot be symlinks.")
            if path.exists():
                shutil.rmtree(path)
        journal["state"] = "purged"
        write_journal(directory, journal)
        return journal
