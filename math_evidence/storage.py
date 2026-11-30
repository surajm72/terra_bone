"""Private Supabase Storage client; uses only the Python standard library."""

import base64
import hashlib
import json
import os
import re
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(__file__).resolve().parent
CHUNK_SIZE = 6 * 1024 * 1024


class EvidenceError(Exception):
    """A message safe to print without exposing credentials."""


class StorageError(EvidenceError):
    def __init__(self, status, code):
        self.status = status
        self.code = str(code)
        # Do not print the server's response body, request, headers, or key.
        super().__init__("Supabase request failed (HTTP {}, {}).".format(status, code))

    @property
    def duplicate(self):
        # A bare 409 can also mean a TUS offset mismatch; do not call that a duplicate.
        return self.code.lower() in {"duplicate", "resourcealreadyexists"}

    @property
    def missing(self):
        return self.status == 404 or self.code.lower() in {"nosuchkey", "notfound", "not_found", "404"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the Supabase key to a redirect destination.
        return None


def load_config(env_path=None):
    values = {}
    path = Path(env_path) if env_path else ROOT / ".env"
    if path.exists():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            name, separator, value = line.partition("=")
            if not separator or not re.fullmatch(r"[A-Z_][A-Z0-9_]*", name.strip()):
                raise EvidenceError("Invalid configuration on line {}.".format(number))
            value = value.strip()
            if value[:1] in {"'", '"'}:
                if len(value) < 2 or value[-1] != value[0]:
                    raise EvidenceError("Unclosed configuration quote on line {}.".format(number))
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].rstrip()
            values[name.strip()] = value
    for name in ("SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_DATASETS_BUCKET", "SUPABASE_RESEARCH_BUCKET"):
        if name in os.environ:
            values[name] = os.environ[name]
        if not values.get(name):
            raise EvidenceError("Set {} in math_evidence/.env.".format(name))
    return values


def fingerprint(path, secret):
    """Hash original bytes and reject accidental credential uploads."""
    path = Path(path).resolve()
    if not path.is_file() or path.name.startswith(".env"):
        raise EvidenceError("Choose a dataset or paper file, not a configuration file.")
    digest = hashlib.sha256()
    marker = secret.encode("utf-8")
    tail = b""
    size = 0
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            if marker in tail + block:
                raise EvidenceError("Refusing to upload a file containing the configured secret key.")
            tail = (tail + block)[-len(marker):]
            digest.update(block)
            size += len(block)
    if size == 0:
        raise EvidenceError("The source file is empty.")
    return digest.hexdigest(), size


class Storage:
    def __init__(self, config):
        self.base = config["SUPABASE_URL"].rstrip("/")
        parsed = urlsplit(self.base)
        if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.port
                or parsed.path or parsed.query or parsed.fragment
                or not re.fullmatch(r"[a-z0-9]{20}\.supabase\.co", parsed.netloc)):
            raise EvidenceError("SUPABASE_URL must be your HTTPS project endpoint at <project-ref>.supabase.co.")
        self.secret = config["SUPABASE_SECRET_KEY"]
        if not re.fullmatch(r"sb_secret_[A-Za-z0-9_-]+", self.secret):
            raise EvidenceError("SUPABASE_SECRET_KEY must contain a current Supabase secret API key.")
        self.direct = "https://" + parsed.hostname.replace(".supabase.co", ".storage.supabase.co")
        self.buckets = {"dataset": config["SUPABASE_DATASETS_BUCKET"], "research": config["SUPABASE_RESEARCH_BUCKET"]}
        if len(set(self.buckets.values())) != 2 or any(not re.fullmatch(r"[A-Za-z0-9_-]+", b) for b in self.buckets.values()):
            raise EvidenceError("Configure two distinct bucket IDs using letters, digits, underscores or hyphens.")
        self.opener = build_opener(NoRedirect)

    def bucket(self, kind):
        if kind not in self.buckets:
            raise EvidenceError("Choose dataset or research.")
        return self.buckets[kind]

    def _object_path(self, bucket, path):
        if bucket not in self.buckets.values():
            raise EvidenceError("The destination is not a configured evidence bucket.")
        if not path or any(part in {"", ".", ".."} for part in path.split("/")) or "\\" in path:
            raise EvidenceError("Invalid storage object path.")
        return quote(bucket, safe="") + "/" + quote(path, safe="/")

    def _request(self, method, path, data=None, headers=None, retry=True):
        url = path if urlsplit(path).scheme else self.base + "/storage/v1/" + path
        parsed = urlsplit(url)
        allowed_hosts = {urlsplit(self.base).netloc, urlsplit(self.direct).netloc}
        if (parsed.scheme != "https" or parsed.netloc not in allowed_hosts
                or not parsed.path.startswith("/storage/v1/") or parsed.fragment or parsed.query):
            raise EvidenceError("Refusing to send credentials outside the configured Supabase project.")
        request_headers = {"apikey": self.secret, "User-Agent": "TerraBoneEvidence/1.0"}
        request_headers.update(headers or {})
        attempts = 3 if retry else 1
        for attempt in range(attempts):
            request = Request(url, data=data, method=method, headers=request_headers)
            try:
                with self.opener.open(request, timeout=45) as response:
                    return response.read(), dict(response.headers.items())
            except HTTPError as exc:
                try:
                    error = json.loads(exc.read(8192))
                    candidate = str(error.get("error") or error.get("code") or error.get("statusCode") or exc.code)
                    # Only surface known, non-sensitive server error categories.
                    code = candidate if candidate.lower() in {
                        "duplicate", "resourcealreadyexists", "409", "nosuchkey", "notfound", "not_found", "404",
                        "invalidjwt", "invalidapikey", "accessdenied", "entitytoolarge", "invalidmimeType".lower()
                    } else str(exc.code)
                except (ValueError, AttributeError):
                    code = str(exc.code)
                failure = StorageError(exc.code, code)
                transient = exc.code in {408, 429, 500, 502, 503, 504}
            except (URLError, OSError, HTTPException):
                failure = EvidenceError("Could not reach Supabase; check network access and retry.")
                transient = True
            if not transient or attempt == attempts - 1:
                raise failure from None
            time.sleep(2 ** attempt)

    def check(self):
        result = []
        for kind, bucket in self.buckets.items():
            payload, _ = self._request("GET", "bucket/" + quote(bucket, safe=""))
            info = json.loads(payload)
            result.append({"kind": kind, "bucket": bucket, "private": not info["public"],
                           "file_size_limit": info.get("file_size_limit"), "access": "verified"})
        return result

    def put_bytes(self, bucket, path, content, content_type):
        target = self._object_path(bucket, path)
        if self.secret.encode() in content:
            raise EvidenceError("Refusing to upload content containing the configured secret key.")
        try:
            self._request("POST", "object/" + target, content,
                          {"Content-Type": content_type, "x-upsert": "false"})
            return "uploaded"
        except StorageError as exc:
            if exc.duplicate:
                return "already_exists"
            raise

    def put_file(self, bucket, path, source, content_type):
        target = self._object_path(bucket, path)
        if source.stat().st_size <= CHUNK_SIZE:
            return self.put_bytes(bucket, path, source.read_bytes(), content_type)
        metadata = {"bucketName": bucket, "objectName": path, "contentType": content_type, "cacheControl": "3600"}
        encoded = ",".join(name + " " + base64.b64encode(value.encode()).decode() for name, value in metadata.items())
        tus = {"Tus-Resumable": "1.0.0"}
        try:
            _, response_headers = self._request("POST", self.direct + "/storage/v1/upload/resumable", b"",
                                                 dict(tus, **{"Upload-Length": str(source.stat().st_size),
                                                              "Upload-Metadata": encoded, "x-upsert": "false"}))
            location = next((v for k, v in response_headers.items() if k.lower() == "location"), None)
            if not location:
                raise EvidenceError("Supabase did not return a resumable upload location.")
            upload_url = urljoin(self.direct + "/storage/v1/upload/resumable", location)
            size, offset, failures = source.stat().st_size, 0, 0
            with source.open("rb") as handle:
                while offset < size:
                    handle.seek(offset)
                    chunk = handle.read(CHUNK_SIZE)
                    try:
                        _, patch_headers = self._request("PATCH", upload_url, chunk,
                            dict(tus, **{"Upload-Offset": str(offset), "Content-Type": "application/offset+octet-stream"}), retry=False)
                        new_offset = int(next(v for k, v in patch_headers.items() if k.lower() == "upload-offset"))
                        if new_offset != offset + len(chunk):
                            raise EvidenceError("Supabase returned an unexpected upload offset.")
                    except EvidenceError as exc:
                        if isinstance(exc, StorageError) and exc.status not in {408, 409, 423, 429, 500, 502, 503, 504}:
                            raise
                        failures += 1
                        if failures >= 3:
                            raise
                        time.sleep(failures)
                        _, head_headers = self._request("HEAD", upload_url, headers=tus)
                        new_offset = int(next(v for k, v in head_headers.items() if k.lower() == "upload-offset"))
                        if not offset <= new_offset <= size:
                            raise EvidenceError("Supabase returned an invalid resume offset.")
                    if new_offset > offset:
                        failures = 0
                    offset = new_offset
            return "uploaded"
        except StorageError as exc:
            if exc.duplicate:
                return "already_exists"
            # TUS sometimes reports an existing object as an untyped 409.
            # Verify the actual bytes before accepting that as a duplicate;
            # a 409 caused by an offset mismatch must remain an error.
            if exc.status == 409:
                try:
                    remote_hash = hashlib.sha256(self.download_bytes(bucket, path)).hexdigest()
                except EvidenceError:
                    raise exc from None
                if remote_hash == fingerprint(source, self.secret)[0]:
                    return "already_exists"
            raise

    def download_bytes(self, bucket, path):
        payload, _ = self._request("GET", "object/authenticated/" + self._object_path(bucket, path))
        return payload

    def remove_test_file(self, bucket, path):
        self._object_path(bucket, path)
        if not re.fullmatch(r"_upload_checks/[a-f0-9]{32}\.(txt|bin)", path):
            raise EvidenceError("Only temporary upload-check files may be removed by this tool.")
        self._request("DELETE", "object/" + quote(bucket, safe=""), json.dumps({"prefixes": [path]}).encode(),
                      {"Content-Type": "application/json"})
