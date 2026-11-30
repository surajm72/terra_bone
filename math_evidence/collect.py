#!/usr/bin/env python3
"""Collect original Algebra 1 evidence in the two private Supabase buckets.

Python 3.9+; no third-party dependencies. Run from any working directory:

  python3 /path/to/math_evidence/collect.py check
  python3 /path/to/math_evidence/collect.py test-upload --resumable
  python3 /path/to/math_evidence/collect.py fetch https://example.gov/data.csv \
      --kind dataset --title 'Algebra 1 results' --state Texas --year 2025
  python3 /path/to/math_evidence/collect.py upload /path/to/paper.pdf \
      --kind research --source-url https://example.edu/paper.pdf --title 'Study'

Raw files use content-derived paths. Each distinct source/citation gets a JSON
metadata file in the same bucket. A local catalog.jsonl records successful
collections. Downloads are cached in the Git-ignored downloads/ directory.
Repeated uploads never overwrite existing objects. Files larger than 6 MiB
use TUS chunks, recovering the server offset after interrupted requests.
An entirely stopped process can be rerun; it starts a new TUS session.
HTML landing pages are rejected unless --allow-html is explicitly supplied.
The uploader does not assess study quality or interpret dataset coverage.
"""

import argparse
import hashlib
import json
import mimetypes
import re
import sys
import tempfile
import unicodedata
import uuid
from datetime import datetime, timezone
from email.message import Message
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from storage import CHUNK_SIZE, ROOT, EvidenceError, Storage, StorageError, fingerprint, load_config


class HttpsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        require_source_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def require_source_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise EvidenceError("Use a direct HTTPS source URL without embedded credentials.")


def safe_filename(name):
    name = unquote(name).replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._")
    if not name:
        name = "source"
    return name[:180]


def download(url, secret, max_bytes, allow_html=False):
    require_source_url(url)
    if secret in url:
        raise EvidenceError("Refusing to include the configured secret key in a source URL.")
    folder = ROOT / "downloads"
    folder.mkdir(exist_ok=True)
    request = Request(url, headers={"User-Agent": "TerraBoneEvidence/1.0", "Accept-Encoding": "identity"})
    temporary = None
    try:
        # This is deliberately a separate client: source hosts receive no API key.
        with build_opener(HttpsRedirect).open(request, timeout=45) as response:
            final_url = response.geturl()
            require_source_url(final_url)
            if secret in final_url:
                raise EvidenceError("Refusing a source redirect containing the configured secret key.")
            media_type = response.headers.get_content_type()
            length = response.headers.get("Content-Length")
            declared_size = int(length) if length and length.isdigit() else None
            if declared_size is not None and declared_size > max_bytes:
                raise EvidenceError("The source exceeds --max-mb; no upload was attempted.")
            disposition = Message()
            disposition["Content-Disposition"] = response.headers.get("Content-Disposition", "")
            filename = safe_filename(disposition.get_filename() or urlsplit(final_url).path.rsplit("/", 1)[-1])
            total = 0
            with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as handle:
                temporary = Path(handle.name)
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    if total == 0 and not allow_html:
                        start = chunk[:512].lstrip().lower()
                        if media_type in {"text/html", "application/xhtml+xml"} or start.startswith((b"<!doctype html", b"<html")):
                            raise EvidenceError("The source returned an HTML page. Find the direct file URL or use --allow-html.")
                    total += len(chunk)
                    if total > max_bytes:
                        raise EvidenceError("The source exceeds --max-mb; no upload was attempted.")
                    handle.write(chunk)
            if declared_size is not None and total != declared_size:
                raise EvidenceError("The download was incomplete; no upload was attempted.")
            digest, _ = fingerprint(temporary, secret)
            destination = folder / digest / filename
            destination.parent.mkdir(exist_ok=True)
            temporary.replace(destination)
            temporary = None
            guessed = mimetypes.guess_type(filename)[0]
            if media_type in {"application/octet-stream", "text/plain"} and guessed:
                media_type = guessed
            return destination, {"resolved_url": final_url, "content_type": media_type,
                                 "retrieved_at": datetime.now(timezone.utc).isoformat(),
                                 "etag": response.headers.get("ETag"), "last_modified": response.headers.get("Last-Modified")}
    except HTTPError as exc:
        raise EvidenceError("Source download failed (HTTP {}).".format(exc.code)) from None
    except (URLError, OSError, HTTPException):
        raise EvidenceError("Source download failed; check the URL and network access.") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def collect(storage, source, args, download_info=None):
    digest, size = fingerprint(source, storage.secret)
    content_type = (download_info or {}).get("content_type") or mimetypes.guess_type(source.name)[0] or "application/octet-stream"
    # Use the checksum alone for the canonical raw path, so identical content
    # is stored only once per bucket even if filenames or source URLs differ.
    object_path = "raw/" + digest
    bucket = storage.bucket(args.kind)
    provenance = {"source_url": args.source_url, "title": args.title, "state": args.state,
                  "year": args.year, "citation": args.citation, "original_filename": source.name}
    require_source_url(args.source_url)
    if storage.secret in json.dumps(provenance):
        raise EvidenceError("Refusing to record metadata containing the configured secret key.")
    provenance_id = hashlib.sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()
    metadata_path = "metadata/{}/{}.json".format(digest, provenance_id)
    metadata = dict(provenance, schema_version=1, kind=args.kind, sha256=digest, bytes=size,
                    content_type=content_type, bucket=bucket, object_path=object_path,
                    recorded_at=datetime.now(timezone.utc).isoformat())
    metadata.update(download_info or {})
    payload = json.dumps(metadata, indent=2, sort_keys=True).encode() + b"\n"
    # Validate metadata before sending either file, not after the raw upload.
    if storage.secret.encode() in payload:
        raise EvidenceError("Refusing to record metadata containing the configured secret key.")
    raw_status = storage.put_file(bucket, object_path, source, content_type)
    metadata_status = storage.put_bytes(bucket, metadata_path, payload, "application/json")
    record = dict(metadata, metadata_path=metadata_path, raw_status=raw_status, metadata_status=metadata_status)
    with (ROOT / "catalog.jsonl").open("a", encoding="utf-8") as catalog:
        catalog.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def test_upload(storage, resumable=False):
    results = []
    # Only these unique temporary paths are ever deleted by the smoke test.
    with tempfile.TemporaryDirectory(prefix="evidence-check-") as directory:
        for kind, bucket in storage.buckets.items():
            large = resumable and kind == "dataset"
            suffix = ".bin" if large else ".txt"
            path = "_upload_checks/" + uuid.uuid4().hex + suffix
            source = Path(directory) / ("upload-test" + suffix)
            content = b"T" * (CHUNK_SIZE + 1) if large else b"TerraBone temporary upload verification.\n"
            source.write_bytes(content)
            fingerprint(source, storage.secret)
            attempted = False
            try:
                attempted = True
                status = storage.put_file(bucket, path, source, "application/octet-stream" if large else "text/plain")
                if status != "uploaded" or storage.download_bytes(bucket, path) != content:
                    raise EvidenceError("Upload verification failed for {}.".format(bucket))
                if storage.put_file(bucket, path, source, "application/octet-stream" if large else "text/plain") != "already_exists":
                    raise EvidenceError("Duplicate protection failed for {}.".format(bucket))
            finally:
                if attempted:
                    storage.remove_test_file(bucket, path)
            try:
                storage.download_bytes(bucket, path)
            except StorageError as exc:
                if not exc.missing:
                    raise
            else:
                raise EvidenceError("The temporary upload-check file was not removed.")
            results.append({"bucket": bucket, "upload": "verified", "download": "verified", "duplicates": "skipped",
                            "cleanup": "verified", "method": "resumable" if large else "standard", "bytes": len(content)})
    return results


def parser():
    command = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = command.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="Verify authenticated access and show bucket privacy.")
    smoke = sub.add_parser("test-upload", help="Upload, read back, and remove unique temporary files in both buckets.")
    smoke.add_argument("--resumable", action="store_true", help="Use a 6 MiB + 1 byte dataset test to exercise TUS uploads.")
    for action in ("fetch", "upload"):
        entry = sub.add_parser(action, help="Download and upload a direct URL." if action == "fetch" else "Upload an existing local file.")
        entry.add_argument("source", help="Direct HTTPS file URL." if action == "fetch" else "Path to an original dataset or paper.")
        entry.add_argument("--kind", choices=("dataset", "research"), required=True)
        entry.add_argument("--title", required=True, help="Dataset or paper title.")
        entry.add_argument("--source-url", required=action == "upload", help="Original source URL; defaults to the fetched URL.")
        entry.add_argument("--state", help="Geographic coverage, if known (e.g. Texas or National).")
        entry.add_argument("--year", help="Coverage year or range, if known (e.g. 2024-2025).")
        entry.add_argument("--citation", help="Publication citation, if available.")
        if action == "fetch":
            entry.add_argument("--max-mb", type=int, default=2048, help="Maximum download size in MiB (default 2048).")
            entry.add_argument("--allow-html", action="store_true", help="Allow an HTML research document to be archived.")
    return command


def main():
    args = parser().parse_args()
    try:
        storage = Storage(load_config())
        if args.command == "check":
            result = storage.check()
        elif args.command == "test-upload":
            result = test_upload(storage, args.resumable)
        elif args.command == "fetch":
            if args.max_mb < 1:
                raise EvidenceError("--max-mb must be positive.")
            args.source_url = args.source_url or args.source
            source, info = download(args.source, storage.secret, args.max_mb * 1024 * 1024, args.allow_html)
            result = collect(storage, source, args, info)
        else:
            result = collect(storage, Path(args.source).expanduser().resolve(), args)
        print(json.dumps(result, indent=2))
        return 0
    except (EvidenceError, OSError, ValueError, KeyError, StopIteration) as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else "Could not complete the operation; check the source file and configuration."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
