#!/usr/bin/env python3
"""Download selected originals, upload with provenance, and verify stored bytes.

Usage: python3 math_evidence/acquire_batch.py math_evidence/batches/001/selection.json
Receipts are appended after each successful, verified acquisition so a batch can
be resumed. This script does not extract variables or estimate causal effects.
"""

import argparse
import hashlib
import json
from pathlib import Path

from collect import collect, download
from storage import EvidenceError, Storage, load_config


def run(selection_path):
    selection_path = Path(selection_path).resolve()
    selection = json.loads(selection_path.read_text())
    receipts_path = selection_path.parent / "receipts.jsonl"
    receipts = {}
    if receipts_path.exists():
        receipts = {r["source_id"]: r for r in map(json.loads, receipts_path.read_text().splitlines())}
    storage = Storage(load_config())
    errors = []
    for source in selection["sources"]:
        source_id = source["id"]
        if source_id in receipts:
            print(json.dumps({"id": source_id, "status": "previously_verified"}), flush=True)
            continue
        if not source.get("download_url"):
            continue
        try:
            print(json.dumps({"id": source_id, "status": "downloading"}), flush=True)
            if source.get("archive_members"):
                from remote_zip import selected_zip
                local, info = selected_zip(source)
            else:
                local, info = download(source["download_url"], storage.secret, source.get("max_mb", 512) * 1024 * 1024)
            if source["kind"] == "research" and b"%PDF-" not in local.read_bytes()[:1024]:
                raise EvidenceError("The source did not return a PDF original.")
            args = argparse.Namespace(kind=source["kind"], title=source["title"],
                source_url=source["download_url"], state=source.get("geography"),
                year=str(source.get("coverage_years") or source.get("publication_year") or ""),
                citation=source.get("citation"))
            record = collect(storage, local, args, info)
            remote = storage.download_bytes(record["bucket"], record["object_path"])
            if hashlib.sha256(remote).hexdigest() != record["sha256"]:
                raise EvidenceError("The stored original failed SHA-256 verification.")
            del remote
            remote_metadata = json.loads(storage.download_bytes(record["bucket"], record["metadata_path"]))
            if remote_metadata["sha256"] != record["sha256"] or remote_metadata["source_url"] != record["source_url"]:
                raise EvidenceError("The stored provenance failed verification.")
            receipt = dict(record, source_id=source_id, local_path=str(local),
                           storage_uri="supabase://" + record["bucket"] + "/" + record["object_path"],
                           raw_sha256_verified=True, metadata_verified=True)
            with receipts_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(receipt, sort_keys=True) + "\n")
            print(json.dumps({"id": source_id, "status": "uploaded_and_verified", "bytes": record["bytes"]}), flush=True)
        except (EvidenceError, OSError, ValueError) as exc:
            message = str(exc) if isinstance(exc, EvidenceError) else type(exc).__name__
            errors.append({"id": source_id, "error": message})
            print(json.dumps({"id": source_id, "status": "failed", "error": message}), flush=True)
    (selection_path.parent / "acquisition_errors.json").write_text(json.dumps(errors, indent=2) + "\n")
    return 1 if errors else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("selection")
    raise SystemExit(run(parser.parse_args().selection))
