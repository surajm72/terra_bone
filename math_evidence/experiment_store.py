"""Restricted management RPC client; ordinary dataset imports keep their grants."""

from dataset_store import DatasetStore
from storage import EvidenceError
from taxonomy import validate_taxonomy


class ExperimentStore(DatasetStore):
    RPCS = DatasetStore.RPCS | {"rpc/math_evidence_catalog", "rpc/math_cleanup_evidence", "rpc/math_restore_taxonomy"}

    def catalog(self):
        result = self.request("rpc/math_evidence_catalog", {})
        if not isinstance(result, dict) or result.get("schema_version") != 1 or not all(isinstance(result.get(k), list) for k in ("datasets", "taxonomies")):
            raise EvidenceError("Unsupported stored experiment catalog.")
        return result

    def preview(self, dataset_ids, taxonomy_sha256):
        return self.request("rpc/math_cleanup_evidence", {
            "p_dataset_ids": sorted(dataset_ids), "p_taxonomy_sha256": sorted(taxonomy_sha256),
            "p_execute": False, "p_expected": None, "p_operation_id": None})

    def cleanup(self, operation_id, dataset_ids, taxonomy_sha256, expected):
        return self.request("rpc/math_cleanup_evidence", {
            "p_dataset_ids": sorted(dataset_ids), "p_taxonomy_sha256": sorted(taxonomy_sha256),
            "p_execute": True, "p_expected": expected, "p_operation_id": operation_id})

    def taxonomy_backup(self, sha256):
        rows = self.request("math_taxonomy_versions", parameters={"select": "sha256,taxonomy_id,version,status,document,created_at", "sha256": "eq." + sha256})
        if len(rows) != 1 or rows[0]["sha256"] != sha256:
            raise EvidenceError("A selected taxonomy is missing or ambiguous.")
        validate_taxonomy(rows[0]["document"])
        return rows[0]

    def restore_taxonomy(self, row):
        validate_taxonomy(row["document"])
        return self.request("rpc/math_restore_taxonomy", {"p_taxonomy": row})
