#!/usr/bin/env python3
"""Service-only, idempotent Supabase dataset imports and verified round trips."""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

import runs
from dataset_model import validate_dataset
from storage import EvidenceError, Storage, load_config


class DatasetStore:
    TABLES = {"math_datasets", "math_dataset_records", "math_taxonomy_versions", "math_analysis_chunks"}
    RPCS = {"rpc/math_store_dataset", "rpc/math_begin_analysis_dataset", "rpc/math_stage_analysis_chunk", "rpc/math_finish_analysis_dataset"}

    def __init__(self, config=None):
        self.client = Storage(config if config is not None else load_config())

    def request(self, resource, payload=None, parameters=None):
        if resource not in self.TABLES | self.RPCS:
            raise EvidenceError("Unsupported dataset storage endpoint.")
        if (payload is not None) != (resource in self.RPCS):
            raise EvidenceError("Dataset tables are read-only through this client; mutations use allowlisted RPCs.")
        body = runs.canonical(payload) if payload is not None else None
        if body is not None and len(body) > 32 * 1024 * 1024:
            raise EvidenceError("Dataset exceeds the bounded import size; use an explicit larger import design.")
        url = self.client.base + "/rest/v1/" + resource
        if parameters:
            url += "?" + urlencode(parameters)
        request = Request(url, data=body, headers={"apikey": self.client.secret, "Content-Type": "application/json",
                          "User-Agent": "TerraBoneDataset/1.0"}, method="POST" if body is not None else "GET")
        try:
            with self.client.opener.open(request, timeout=120) as response:
                return runs.parse_json(response.read())
        except HTTPError as exc:
            code = "provider_error"
            try:
                value = runs.parse_json(exc.read(65536)).get("code")
                if isinstance(value, str) and re.fullmatch(r"(?:[0-9A-Z]{5}|PGRST[0-9]{3})", value):
                    code = value
            except (EvidenceError, AttributeError):
                pass
            raise EvidenceError("Dataset storage failed (HTTP {}, {}). Apply dataset_store.sql if the storage schema is absent.".format(exc.code, code)) from None
        except (URLError, OSError, TimeoutError):
            raise EvidenceError("Dataset storage request failed or timed out. A repeat import is idempotent; verify the stored dataset before retrying.") from None

    def load(self, dataset_id):
        if not isinstance(dataset_id, str) or not re.fullmatch(r"dataset-[a-f0-9]{24}", dataset_id):
            raise EvidenceError("Invalid dataset ID.")
        rows = self.request("math_datasets", parameters={"select": "metadata", "id": "eq." + dataset_id})
        if len(rows) != 1:
            raise EvidenceError("The stored dataset was not found uniquely.")
        dataset = rows[0]["metadata"]
        analysis_storage = dataset.pop("analysis_storage", None)
        if analysis_storage is not None:
            from analysis_store import hydrate
            hydrate(self, dataset, analysis_storage)
        taxonomy = self.request("math_taxonomy_versions", parameters={"select": "document", "sha256": "eq." + dataset["taxonomy"]["sha256"]})
        if len(taxonomy) != 1:
            raise EvidenceError("The stored taxonomy was not found uniquely.")
        dataset["taxonomy"]["document"] = taxonomy[0]["document"]
        records, offset = [], 0
        while True:
            page = self.request("math_dataset_records", parameters={"select": "id,kind,source_id,study_id,finding_id,variable_id,payload",
                "dataset_id": "eq." + dataset_id, "order": "ordinal.asc", "limit": "500", "offset": str(offset)})
            records.extend(page)
            if len(page) < 500:
                break
            offset += 500
            if offset > sum(dataset["record_counts"].values()):
                raise EvidenceError("Stored dataset pagination exceeded its declared record count.")
        dataset["records"] = records
        return validate_dataset(dataset)

    def publish(self, dataset):
        validate_dataset(dataset)
        if dataset["schema_version"] == 3:
            from analysis_store import publish as publish_analysis
            receipt = publish_analysis(self, dataset)
        else:
            receipt = self.request("rpc/math_store_dataset", {"p_dataset": dataset})
        restored = self.load(dataset["dataset_id"])
        if runs.canonical(restored) != runs.canonical(dataset):
            raise EvidenceError("Stored dataset failed its exact content round-trip check.")
        return {**receipt, "fingerprint": dataset["fingerprint"], "round_trip_verified": True,
                "project_url": self.client.base, "taxonomy_version": dataset["taxonomy"]["version"]}


def publish(path, store=None, receipt_path=None):
    dataset = validate_dataset(runs.read_json(path))
    receipt = (store or DatasetStore()).publish(dataset)
    runs.atomic_json(Path(receipt_path) if receipt_path else Path(path).with_suffix(".storage.json"), receipt)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(publish(args.dataset), indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc) if isinstance(exc, EvidenceError) else "Dataset storage failed; inspect local inputs and configuration."}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
