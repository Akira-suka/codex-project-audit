"""Exercise the public CLI against generated, disposable data."""

import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path

from codex_project_audit.cli import main
from examples.generate_demo import CLOUD, FIRST, LOCAL, SERVER, generate


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "private-空 格 #42"
        generate(self.root)
        self.before = self.root / "before"
        self.after = self.root / "after"
        self.evidence = [
            "--logs", self.after / "logs",
            "--provisioning", self.after / "project-chatgpt-provisioning",
        ]

    def invoke(self, *flags):
        args = [str(arg) for arg in (self.before, self.after, *flags)]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(args)
            except SystemExit as exc:
                code = exc.code
        output = out.getvalue() + err.getvalue()
        for token in ["private-", "Traceback", "/synthetic", FIRST, "Orbit",
                      *LOCAL.values(), *CLOUD.values(), *SERVER.values()]:
            self.assertNotIn(token, output)
        return code, out.getvalue(), err.getvalue()

    def test_combined_report_counts_distinct_joins(self):
        code, out, err = self.invoke("--json", *self.evidence)
        self.assertEqual((code, err), (0, ""))
        report = json.loads(out)
        golden = Path(__file__).resolve().parents[1] / "examples" / "report.json"
        self.assertEqual(report, json.loads(golden.read_text(encoding="utf-8")))
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["transitions"]["detached"], 3)
        self.assertEqual(report["evidence"]["removed_with_retired_record_and_list_404"], 2)
        self.assertEqual(report["evidence"]["logs"]["conversation_404s"], 3)

    def test_equal_cardinalities_do_not_imply_matching_projects(self):
        for f in (self.after / "project-chatgpt-provisioning").glob("*.json"):
            row = json.loads(f.read_text(encoding="utf-8"))
            row["localProjectId"] = "another-" + row["localProjectId"]
            f.write_text(json.dumps(row), encoding="utf-8")
        code, out, _ = self.invoke("--json", *self.evidence)
        self.assertEqual(code, 0)
        stats = json.loads(out)["evidence"]
        self.assertEqual(stats["matched_retired_cloud_projects"], 2)
        self.assertEqual(stats["removed_with_retired_record_and_list_404"], 0)

    def test_fail_on_detach_is_opt_in(self):
        code, out, err = self.invoke("--fail-on-detach", *self.evidence)
        self.assertEqual(code, 1)
        self.assertIn("| Detached | 3 |", out)
        self.assertFalse(err)
        self.after = self.before
        self.assertEqual(self.invoke("--fail-on-detach")[0], 0)

    def test_partial_evidence_takes_precedence(self):
        code, out, err = self.invoke("--logs", self.root / "missing", "--fail-on-detach", "--json")
        self.assertEqual(code, 2)
        self.assertIn("incomplete", err)
        self.assertEqual(json.loads(out)["evidence"]["logs"]["errors"], 1)

    def test_missing_file_cannot_be_created(self):
        path = self.after / "state_5.sqlite"
        path.unlink()
        self.assertEqual(self.invoke()[0], 2)
        self.assertFalse(path.exists())

    def test_rejects_corrupt_database(self):
        (self.after / "state_5.sqlite").write_bytes(b"private-corrupt")
        self.assertEqual(self.invoke()[0], 2)

    def test_bad_metadata_cannot_reach_output(self):
        with closing(sqlite3.connect(self.after / ".codex-global-state.sqlite")) as db, db:
            db.execute("UPDATE settings SET value='private-raw-data'")
        code, out, err = self.invoke("--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Audit stopped", err)

    def test_wal_and_journal_require_standalone_backup(self):
        for suffix in ("-wal", "-journal"):
            with self.subTest(suffix=suffix):
                path = self.before / ("state_5.sqlite" + suffix)
                path.write_bytes(b"pending")
                self.assertEqual(self.invoke()[0], 2)
                self.assertEqual(path.read_bytes(), b"pending")
                path.unlink()

    def test_unknown_argument_does_not_echo_paths(self):
        self.assertEqual(self.invoke("--private-flag")[0], 2)

    def test_generator_refuses_existing_directory(self):
        with self.assertRaises(FileExistsError):
            generate(self.root)


if __name__ == "__main__":
    unittest.main()
