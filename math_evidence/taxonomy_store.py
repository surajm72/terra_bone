#!/usr/bin/env python3
"""Save an immutable taxonomy version without first building a dataset."""

import argparse
import json
import sys
from pathlib import Path

import runs
from experiment_store import ExperimentStore
from storage import EvidenceError
from taxonomy import validate_taxonomy


def publish(path, store=None):
    path = Path(path)
    raw = path.read_bytes()
    document = validate_taxonomy(runs.parse_json(raw))
    row = {"sha256": runs.digest_bytes(raw), "taxonomy_id": document["taxonomy_id"],
           "version": document["version"], "status": document["status"], "document": document}
    store = store or ExperimentStore()
    store.restore_taxonomy(row)
    restored = store.taxonomy_backup(row["sha256"])
    if any(restored[k] != v for k, v in row.items()):
        raise EvidenceError("Stored taxonomy failed its exact content round-trip check.")
    receipt = {k: row[k] for k in ("sha256", "taxonomy_id", "version", "status")}
    receipt.update(round_trip_verified=True, project_url=store.client.base)
    runs.atomic_json(path.with_suffix(".storage.json"), receipt)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("taxonomy", type=Path)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(publish(args.taxonomy), indent=2))
        return 0
    except (EvidenceError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
