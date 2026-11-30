"""Offline checks for credential isolation, provenance, and interrupted uploads."""

import argparse
import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import collect
from storage import CHUNK_SIZE, EvidenceError, NoRedirect, Storage, StorageError, fingerprint, load_config


SECRET = "sb_secret_" + "x" * 32
CONFIG = {"SUPABASE_URL": "https://abcdefghijklmnopqrst.supabase.co", "SUPABASE_SECRET_KEY": SECRET,
          "SUPABASE_DATASETS_BUCKET": "alg_datasets", "SUPABASE_RESEARCH_BUCKET": "alg_research"}


class SecurityTests(unittest.TestCase):
    def test_only_project_hosts_receive_credentials(self):
        client = Storage(CONFIG)
        for destination in ("https://attacker.example/storage/v1/object", "http://abcdefghijklmnopqrst.supabase.co/storage/v1/object",
                            "https://differentprojectaaaa.storage.supabase.co/storage/v1/object",
                            CONFIG["SUPABASE_URL"] + "/storage/v1/object?key=" + SECRET):
            with self.subTest(destination=destination.split("?")[0]):
                with self.assertRaises(EvidenceError), patch.object(client.opener, "open") as opened:
                    client._request("POST", destination)
                opened.assert_not_called()
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "redirect", {}, "https://attacker.example"))

    def test_server_errors_cannot_echo_secret(self):
        client = Storage(CONFIG)
        error = HTTPError(CONFIG["SUPABASE_URL"], 400, "Bad request", {},
                          io.BytesIO(json.dumps({"error": SECRET, "message": SECRET}).encode()))
        with patch.object(client.opener, "open", side_effect=error), self.assertRaises(EvidenceError) as caught:
            client._request("GET", "bucket/alg_datasets")
        self.assertNotIn(SECRET, str(caught.exception))

    def test_key_split_across_read_blocks_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "dataset.csv"
            source.write_bytes(b"A" * (1024 * 1024 - 4) + SECRET.encode())
            with self.assertRaises(EvidenceError):
                fingerprint(source, SECRET)

    def test_config_is_parsed_without_executing_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            config_file = Path(directory) / ".env"
            config_file.write_text("\n".join(name + "='" + value + "'" for name, value in CONFIG.items()) + "\nIGNORED=$(touch should_not_exist)\n")
            with patch.dict("os.environ", {}, clear=True):
                loaded = load_config(config_file)
            self.assertEqual(loaded["SUPABASE_SECRET_KEY"], SECRET)
            self.assertEqual(loaded["IGNORED"], "$(touch should_not_exist)")

    def test_deletion_is_limited_to_unique_smoke_test_paths(self):
        client = Storage(CONFIG)
        with self.assertRaises(EvidenceError), patch.object(client, "_request") as request:
            client.remove_test_file("alg_datasets", "raw/important-file.csv")
        request.assert_not_called()


class CollectionTests(unittest.TestCase):
    def test_valid_download_preserves_bytes_and_source_information(self):
        with tempfile.TemporaryDirectory() as directory:
            content = b"year,proficient\n2025,42\n"
            response = MagicMock()
            response.__enter__.return_value = response
            response.geturl.return_value = "https://downloads.example.gov/results.csv"
            response.headers = Message()
            response.headers["Content-Type"] = "application/octet-stream"
            response.headers["Content-Length"] = str(len(content))
            response.headers["Content-Disposition"] = 'attachment; filename="Algebra 1.csv"'
            response.headers["ETag"] = '"revision-1"'
            response.read.side_effect = [content, b""]
            opener = MagicMock()
            opener.open.return_value = response
            with patch.object(collect, "ROOT", Path(directory)), patch.object(collect, "build_opener", return_value=opener):
                source, info = collect.download("https://example.gov/download", SECRET, 1024)
                self.assertEqual(source.read_bytes(), content)
            self.assertEqual(source.name, "Algebra_1.csv")
            self.assertEqual(info["resolved_url"], "https://downloads.example.gov/results.csv")
            self.assertEqual(info["content_type"], "text/csv")
            self.assertEqual(info["etag"], '"revision-1"')
            self.assertIn("retrieved_at", info)

    def test_same_content_uses_same_path_and_keeps_each_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client = Storage(CONFIG)
            records = []
            with patch.object(collect, "ROOT", root), patch.object(client, "put_file", return_value="uploaded") as raw, \
                    patch.object(client, "put_bytes", return_value="uploaded") as metadata:
                for name, url in (("one.csv", "https://example.gov/one.csv"), ("two.csv", "https://example.gov/two.csv")):
                    source = root / name
                    source.write_bytes(b"year,proficient\n2025,42\n")
                    args = argparse.Namespace(kind="dataset", source_url=url, title="Results", state="National", year="2025", citation=None)
                    records.append(collect.collect(client, source, args, {"content_type": "text/csv", "retrieved_at": "2026-11-30T00:00:00+00:00"}))
                first_path, second_path = (call.args[1] for call in raw.call_args_list)
                self.assertEqual(first_path, second_path)
                self.assertNotEqual(records[0]["metadata_path"], records[1]["metadata_path"])
                stored = json.loads(metadata.call_args.args[2])
                self.assertEqual(stored["source_url"], "https://example.gov/two.csv")
                self.assertEqual(stored["bytes"], len(b"year,proficient\n2025,42\n"))
                self.assertNotIn(SECRET, (root / "catalog.jsonl").read_text())

    def test_html_landing_page_is_rejected_before_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            response = MagicMock()
            response.__enter__.return_value = response
            response.geturl.return_value = "https://example.gov/data.csv"
            response.headers = Message()
            response.headers["Content-Type"] = "text/html"
            response.read.side_effect = [b"<!doctype html><html>Sign in</html>", b""]
            opener = MagicMock()
            opener.open.return_value = response
            with patch.object(collect, "ROOT", Path(directory)), patch.object(collect, "build_opener", return_value=opener):
                with self.assertRaises(EvidenceError):
                    collect.download("https://example.gov/data.csv", SECRET, 1024)
            self.assertEqual(list((Path(directory) / "downloads").iterdir()), [])
            headers = opener.open.call_args.args[0].headers
            self.assertNotIn("Apikey", headers)
            self.assertNotIn("Authorization", headers)

    def test_truncated_download_is_not_archived(self):
        with tempfile.TemporaryDirectory() as directory:
            response = MagicMock()
            response.__enter__.return_value = response
            response.geturl.return_value = "https://example.gov/data.csv"
            response.headers = Message()
            response.headers["Content-Type"] = "text/csv"
            response.headers["Content-Length"] = "100"
            response.read.side_effect = [b"year,value\n", b""]
            opener = MagicMock()
            opener.open.return_value = response
            with patch.object(collect, "ROOT", Path(directory)), patch.object(collect, "build_opener", return_value=opener):
                with self.assertRaises(EvidenceError):
                    collect.download("https://example.gov/data.csv", SECRET, 1024)
            self.assertEqual(list((Path(directory) / "downloads").iterdir()), [])


class ResumableTests(unittest.TestCase):
    def test_untyped_existing_object_conflict_requires_matching_stored_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "large.bin"
            content = b"a" * (CHUNK_SIZE + 1)
            source.write_bytes(content)
            client = Storage(CONFIG)
            with patch.object(client, "_request", side_effect=StorageError(409, "409")), \
                    patch.object(client, "download_bytes", return_value=content):
                self.assertEqual(client.put_file("alg_datasets", "raw/hash", source, "application/octet-stream"), "already_exists")
            with patch.object(client, "_request", side_effect=StorageError(409, "409")), \
                    patch.object(client, "download_bytes", return_value=b"different"):
                with self.assertRaises(StorageError):
                    client.put_file("alg_datasets", "raw/hash", source, "application/octet-stream")

    def test_lost_chunk_response_recovers_server_offset(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "large.bin"
            source.write_bytes(b"a" * CHUNK_SIZE + b"tail!")
            client = Storage(CONFIG)
            responses = [(b"", {"Location": client.direct + "/storage/v1/upload/resumable/session"}),
                         EvidenceError("Response lost"), (b"", {"Upload-Offset": str(CHUNK_SIZE)}),
                         (b"", {"Upload-Offset": str(CHUNK_SIZE + 5)})]
            with patch.object(client, "_request", side_effect=responses) as request, patch("storage.time.sleep"):
                self.assertEqual(client.put_file("alg_datasets", "raw/hash", source, "application/octet-stream"), "uploaded")
            self.assertEqual([call.args[0] for call in request.call_args_list], ["POST", "PATCH", "HEAD", "PATCH"])
            self.assertEqual(request.call_args_list[-1].args[2], b"tail!")

    def test_offset_conflicts_are_not_mistaken_for_duplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "large.bin"
            source.write_bytes(b"a" * (CHUNK_SIZE + 1))
            client = Storage(CONFIG)
            responses = [(b"", {"Location": client.direct + "/storage/v1/upload/resumable/session"})]
            for _ in range(2):
                responses.extend([StorageError(409, "409"), (b"", {"Upload-Offset": "0"})])
            responses.extend([StorageError(409, "409"), StorageError(404, "NoSuchKey")])
            with patch.object(client, "_request", side_effect=responses), patch("storage.time.sleep"):
                with self.assertRaises(StorageError):
                    client.put_file("alg_datasets", "raw/hash", source, "application/octet-stream")


if __name__ == "__main__":
    unittest.main()
