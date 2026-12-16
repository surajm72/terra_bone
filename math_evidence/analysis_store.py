"""Bounded, resumable storage for large analysis collections."""

import copy

import runs
from storage import EvidenceError


COLLECTIONS = ("cases", "units", "segments", "covariate_profiles", "design_profiles", "aggregation_jobs", "comparison_groups")
CHUNK_BYTES = 768 * 1024
CHUNK_ITEMS = 500


def upload_parts(dataset):
    if len(runs.canonical(dataset)) > 32 * 1024 * 1024:
        raise EvidenceError("Analysis dataset exceeds the bounded pilot size; use an explicit larger import design.")
    header = copy.deepcopy(dataset)
    arrays = {"records": header.pop("records")}
    arrays.update({name: header["analysis"].pop(name) for name in COLLECTIONS})
    if len(runs.canonical(header)) > 2 * 1024 * 1024:
        raise EvidenceError("Analysis header exceeds its bounded import size.")
    manifest, chunks = {}, []
    for name, values in arrays.items():
        manifest[name] = []
        current, size = [], 2

        def flush():
            nonlocal current, size
            if not current:
                return
            raw = runs.canonical(current)
            index = len(manifest[name])
            checksum = runs.digest_bytes(raw)
            manifest[name].append({"index": index, "sha256": checksum, "items": len(current)})
            chunks.append({"collection": name, "index": index, "sha256": checksum, "text": raw.decode("utf-8")})
            current, size = [], 2

        for value in values:
            item_size = len(runs.canonical(value))
            if item_size + 2 > CHUNK_BYTES:
                raise EvidenceError("One {} item exceeds the chunk bound; partition that artifact explicitly.".format(name))
            if current and (len(current) >= CHUNK_ITEMS or size + item_size + 1 > CHUNK_BYTES):
                flush()
            size += item_size + (1 if current else 0)
            current.append(value)
        flush()
    return header, manifest, chunks


def publish(store, dataset):
    header, manifest, chunks = upload_parts(dataset)
    receipt = store.request("rpc/math_begin_analysis_dataset", {"p_header": header, "p_manifest": manifest})
    if receipt.get("reused"):
        return {"dataset_id": dataset["dataset_id"], "reused": True, "record_count": len(dataset["records"]), "storage_format": "analysis_chunks_v1"}
    uploaded = {(r["collection"], r["index"], r["sha256"]) for r in receipt.get("uploaded", [])}
    for chunk in chunks:
        if (chunk["collection"], chunk["index"], chunk["sha256"]) in uploaded:
            continue
        store.request("rpc/math_stage_analysis_chunk", {"p_dataset_id": dataset["dataset_id"], "p_collection": chunk["collection"],
            "p_index": chunk["index"], "p_sha256": chunk["sha256"], "p_text": chunk["text"]})
    return {**store.request("rpc/math_finish_analysis_dataset", {"p_dataset_id": dataset["dataset_id"]}),
            "storage_format": "analysis_chunks_v1", "uploaded_chunks": len(chunks)}


def hydrate(store, dataset, storage):
    if set(storage) != {"version", "manifest"} or storage["version"] != 1 or set(storage["manifest"]) != set(COLLECTIONS):
        raise EvidenceError("Unsupported analysis storage manifest.")
    chunks, offset = [], 0
    expected = sum(len(v) for v in storage["manifest"].values())
    while True:
        page = store.request("math_analysis_chunks", parameters={"select": "collection,chunk_index,sha256,item_count,payload",
            "dataset_id": "eq." + dataset["dataset_id"], "order": "collection.asc,chunk_index.asc", "limit": "8", "offset": str(offset)})
        if not page:
            if offset != expected:
                raise EvidenceError("Analysis storage is missing registered chunks.")
            break
        chunks.extend(page)
        offset += len(page)
        if offset > expected:
            raise EvidenceError("Analysis storage contains unregistered chunks.")
        if len(page) < 8:
            break
    by_key = {(c["collection"], c["chunk_index"]): c for c in chunks}
    if len(chunks) != expected or len(by_key) != expected:
        raise EvidenceError("Analysis chunk inventory does not match its manifest.")
    for name, entries in storage["manifest"].items():
        values = []
        for index, entry in enumerate(entries):
            chunk = by_key.get((name, index))
            if (entry["index"] != index or chunk is None or chunk["sha256"] != entry["sha256"] or
                chunk["item_count"] != entry["items"] or len(chunk["payload"]) != entry["items"] or
                runs.digest_bytes(runs.canonical(chunk["payload"])) != entry["sha256"]):
                raise EvidenceError("Analysis chunk failed its identity, count or content check.")
            values.extend(chunk["payload"])
        dataset["analysis"][name] = values
