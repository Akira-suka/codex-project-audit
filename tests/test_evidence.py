"""Synthetic offline fixtures for the redacted evidence summary."""

import json
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from codex_project_audit.evidence import evidence_summary


def request(project="g-p-hidden-A", ts="2026-05-01T00:00:02.500Z"):
    return (
        f"{ts} warning [electron-message-handler] sa_server_request_failed "
        f"method=get status=404 url=/gizmos/{project}/conversations?secret=hidden-query\n"
    )


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / "hidden-logs"
        self.records = self.root / "hidden-records"
        self.logs.mkdir()
        self.records.mkdir()

    def record(self, name, local="hidden-local", cloud="g-p-hidden-A", state="retired"):
        raw = {"localProjectId": local, "projectId": cloud, "state": state}
        (self.records / name).write_text(json.dumps(raw), encoding="utf-8")

    def test_distinct_keys_and_redaction(self):
        nested = self.logs / "archive"
        nested.mkdir()
        (nested / "hidden.log").write_text(request() * 2 + request("g-p-hidden-B"), encoding="utf-8")
        self.record("first.json")
        self.record("duplicate.json")
        self.record("second.json", local="hidden-other")
        self.record("third.json", local="hidden-extra", cloud="g-p-hidden-C")
        self.record("active.json", cloud="g-p-hidden-B", state="backed")
        report = evidence_summary(self.logs, self.records)
        self.assertEqual(report["logs"]["conversation_404s"], 3)
        self.assertEqual(report["logs"]["distinct_cloud_projects"], 2)
        self.assertEqual(report["provisioning"]["retired_records"], 4)
        self.assertEqual(report["provisioning"]["distinct_retired_local_projects"], 3)
        self.assertEqual(report["provisioning"]["distinct_retired_cloud_projects"], 2)
        self.assertEqual(report["matched_retired_cloud_projects"], 1)
        self.assertNotIn("hidden", json.dumps(report))
        self.assertIn("causation", report["interpretation"])

    def test_ignore_wrong_method_status_route_and_quoted_error(self):
        false_hits = [
            request().replace("method=get", "method=DELETE"),
            request().replace("status=404", "status=4040"),
            request().replace("status=404", "error=404"),
            request().replace("conversations?", "conversations/other?"),
            request().replace("/gizmos/", "/archive/gizmos/"),
            request().replace("url=", "url=/other?url="),
            'error="message method=get status=404 url=/gizmos/g-p-hidden-A/conversations?x=1 end"\n',
            'error="truncated method=get status=404 url=/gizmos/g-p-hidden-A/conversations\n',
            request().replace("status=404", "status=200 status=404"),
        ]
        (self.logs / "requests.log").write_text("".join(false_hits), encoding="utf-8")
        (self.logs / "ignore.txt").write_text(request(), encoding="utf-8")
        report = evidence_summary(self.logs, None)
        self.assertEqual(report["logs"]["conversation_404s"], 0)
        self.assertIsNone(report["logs"]["first_404_utc"])
        self.assertIsNone(report["logs"]["last_404_utc"])
        self.assertIsNone(report["matched_retired_cloud_projects"])

    def test_normalized_times_and_corrupt_timestamp(self):
        sample = request(ts="2026-05-01T08:00:01.123+08:00").replace("get", '"GET"')
        sample += request(ts="broken") + request() + request(ts="2026-05-01T00:00:00")
        (self.logs / "time.log").write_text(sample, encoding="utf-8-sig")
        result = evidence_summary(self.logs, None)["logs"]
        self.assertEqual(result["first_404_utc"], "2026-05-01T00:00:01Z")
        self.assertEqual(result["last_404_utc"], "2026-05-01T00:00:02Z")
        self.assertEqual(result["errors"], 2)
        self.assertEqual(result["conversation_404s"], 4)

    def test_malformed_records_do_not_contaminate_counts(self):
        for index, value in enumerate((b"{", b"\xff", b"[]", b" " * 65537)):
            (self.records / f"{index}.json").write_bytes(value)
        self.record("missing.json", local=None)
        self.record("invalid.json", cloud=[])
        self.record("ok.json")
        (self.records / "ignored.txt").write_text("{", encoding="utf-8")
        report = evidence_summary(None, self.records)
        self.assertIsNone(report["logs"])
        self.assertIsNone(report["matched_retired_cloud_projects"])
        self.assertEqual(report["provisioning"]["files_read"], 7)
        self.assertEqual(report["provisioning"]["errors"], 6)
        self.assertEqual(report["provisioning"]["retired_records"], 1)

    def test_missing_inputs_and_empty_trees(self):
        empty = evidence_summary(self.logs, self.records)
        self.assertEqual(empty["matched_retired_cloud_projects"], 0)
        self.assertIsNone(evidence_summary(None, None)["matched_retired_cloud_projects"])
        missing = evidence_summary(self.logs / "hidden", self.records / "missing")
        self.assertEqual(missing["logs"]["errors"], 1)
        self.assertEqual(missing["provisioning"]["errors"], 1)
        self.assertNotIn("hidden", json.dumps(missing))

    def test_skip_file_and_directory_symlinks(self):
        external = self.root / "source.log"
        external.write_text(request(), encoding="utf-8")
        try:
            (self.logs / "indirect.log").symlink_to(external)
            (self.logs / "cycle").symlink_to(self.root, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("symlinks unavailable")
        self.assertEqual(evidence_summary(self.logs, None)["logs"]["files_read"], 0)

    def test_windows_reparse_point_is_never_traversed(self):
        # Exercise junction handling even when the runner cannot create links.
        reparse = SimpleNamespace(
            st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        with patch.object(Path, "lstat", return_value=reparse):
            with patch.object(Path, "iterdir") as listing:
                result = evidence_summary(self.logs, None)
                listing.assert_not_called()
        self.assertEqual(result["logs"]["files_read"], 0)


if __name__ == "__main__":
    unittest.main()
