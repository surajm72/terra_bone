"""Preserve selected original ZIP members with byte-level provenance."""

import csv
import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, build_opener

from collect import HttpsRedirect, require_source_url
from storage import ROOT, EvidenceError


class RemoteZip(io.RawIOBase):
    def __init__(self, url):
        require_source_url(url)
        self.url, self.position = url, 0
        self.opener = build_opener(HttpsRedirect)
        with self.opener.open(Request(url, method="HEAD"), timeout=45) as response:
            self.size = int(response.headers["Content-Length"])
            self.resolved_url = response.geturl()
            self.etag = response.headers.get("ETag")
            self.last_modified = response.headers.get("Last-Modified")

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = offset if whence == 0 else self.position + offset if whence == 1 else self.size + offset
        if self.position < 0:
            raise EvidenceError("Invalid ZIP offset.")
        return self.position

    def read(self, count=-1):
        count = min(count if count >= 0 else self.size, self.size - self.position)
        if count <= 0:
            return b""
        request = Request(self.url, headers={"Range": "bytes={}-{}".format(self.position, self.position + count - 1)})
        if self.etag:
            request.add_header("If-Match", self.etag)
        elif self.last_modified:
            request.add_header("If-Unmodified-Since", self.last_modified)
        with self.opener.open(request, timeout=45) as response:
            if response.status != 206:
                raise EvidenceError("The archive host did not honor a byte-range request.")
            expected = "bytes {}-{}/{}".format(self.position, self.position + count - 1, self.size)
            if response.headers.get("Content-Range") != expected:
                raise EvidenceError("The archive host returned the wrong byte range.")
            content = response.read(count)
        if len(content) != count:
            raise EvidenceError("The archive download was truncated.")
        self.position += count
        return content


def selected_zip(source):
    folder = ROOT / "downloads" / source["id"]
    folder.mkdir(parents=True, exist_ok=True)
    bundle = folder / (source["id"] + "_original_tables.zip")
    metadata = {"artifact_origin": "lossless_repack_of_selected_original_zip_members",
                "source_archive_url": source["download_url"], "full_archive_acquired": False,
                "full_archive_sha256": None,
                "transformations": "ZIP packaging only. Original CSV bytes, rows, columns, and source sentinel values are preserved.",
                "retrieved_at": datetime.now(timezone.utc).isoformat(), "members": []}
    with RemoteZip(source["download_url"]) as remote, zipfile.ZipFile(remote) as archive, \
            zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        metadata.update(source_archive_bytes=remote.size, resolved_url=remote.resolved_url,
                        etag=remote.etag, last_modified=remote.last_modified,
                        source_archive_table_count=len([x for x in archive.infolist() if not x.is_dir()]))
        for name in source["archive_members"]:
            item = archive.getinfo(name)
            # ZipFile.read also validates the source archive's CRC32.
            content = archive.read(item)
            records = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""))
            columns = next(records)
            count = sum(1 for _ in records)
            metadata["members"].append({"archive_member": name, "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(), "source_crc32": "{:08x}".format(item.CRC),
                "zip_crc32_verified": True, "data_rows": count, "columns": columns})
            output.writestr(item.filename, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        output.writestr("PROVENANCE.json", json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    metadata["content_type"] = "application/zip"
    (folder / "PROVENANCE.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    return bundle, metadata
