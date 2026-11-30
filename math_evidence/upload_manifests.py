#!/usr/bin/env python3
"""Store and verify immutable JSON/Markdown manifest snapshots in both buckets."""

import hashlib
import json
from datetime import datetime, timezone

from storage import ROOT, EvidenceError, Storage, load_config


def upload():
    storage = Storage(load_config())
    receipts = []
    for name, media_type in (("manifest.json", "application/json"), ("MANIFEST.md", "text/markdown; charset=utf-8")):
        content = (ROOT / name).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        object_path = "manifests/batch_001/{}/{}".format(digest, name)
        for bucket in storage.buckets.values():
            status = storage.put_bytes(bucket, object_path, content, media_type)
            remote = storage.download_bytes(bucket, object_path)
            if hashlib.sha256(remote).hexdigest() != digest:
                raise EvidenceError("Manifest snapshot verification failed.")
            receipts.append({"bucket": bucket, "object_path": object_path,
                             "storage_uri": "supabase://" + bucket + "/" + object_path,
                             "sha256": digest, "bytes": len(content), "status": status, "verified": True})
    result = {"uploaded_at": datetime.now(timezone.utc).isoformat(), "snapshots": receipts}
    (ROOT / "manifest_upload_receipts.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"verified_manifest_snapshots": len(receipts), "buckets": list(storage.buckets.values())}))


if __name__ == "__main__":
    upload()
