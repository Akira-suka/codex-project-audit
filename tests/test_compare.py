"""Exercise assignment transitions against synthetic on-disk snapshots."""

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from codex_project_audit.compare import compare
from codex_project_audit.snapshot import read_snapshot
from examples.generate_demo import (
    CHILD, FIRST, GHOST, LEGACY, LOCAL, SECOND, SERVER, STABLE, UNASSIGNED, generate,
)


def edit(folder, sql, *params, database="state_5.sqlite"):
    with closing(sqlite3.connect(folder / database)) as db, db:
        db.execute(sql, params)


def edit_setting(folder, key, change):
    with closing(sqlite3.connect(folder / ".codex-global-state.sqlite")) as db, db:
        query = "SELECT value FROM settings WHERE scope='global' AND key=?"
        value = json.loads(db.execute(query, (key,)).fetchone()[0])
        change(value)
        db.execute("UPDATE settings SET value=? WHERE scope='global' AND key=?", (json.dumps(value), key))


class CompareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "synthetic samples"
        generate(self.root)
        self.before = self.root / "before"
        self.after = self.root / "after"

    def report(self):
        return compare(read_snapshot(self.before), read_snapshot(self.after))

    def test_distinguishes_removed_assignments_from_detached_threads(self):
        report = self.report()
        self.assertEqual(report["before"]["desktop_projects"], 3)
        self.assertEqual(report["after"]["desktop_projects"], 1)
        self.assertEqual(report["removed"], {
            "desktop_project_ids": 2,
            "server_project_ids": 2,
            "root_links": 3,
            "desktop_assignments": 4,
            "assignments_now_projectless": 4,
            "assignments_without_row_in_either_snapshot": 1,
        })
        self.assertEqual(report["transitions"], {
            "unchanged": 1, "detached": 3, "ambiguous": 0, "reassigned": 0,
            "missing_row": 0, "now_ineligible": 0,
        })
        self.assertEqual(report["detached_evidence"], {
            "original_server_project_absent": 3,
            "server_link_cleared": 2,
            "explicitly_projectless": 3,
            "cwd_changed": 0,
            "history_present_after": 3,
        })

    def test_legacy_only_and_server_only_are_both_counted_once(self):
        edit_setting(self.before, "thread-project-assignments", lambda links: links.pop(FIRST))
        edit_setting(self.after, "projectless-thread-ids", lambda ids: ids.remove(FIRST))
        before = read_snapshot(self.before)
        self.assertEqual(before.binding(LEGACY), (SERVER["Tessera"], False))
        self.assertEqual(before.binding(FIRST), (SERVER["Orbit"], False))
        report = compare(before, read_snapshot(self.after))
        self.assertEqual(report["transitions"]["detached"], 3)
        self.assertEqual(report["detached_evidence"]["explicitly_projectless"], 2)

    def test_previously_archived_threads_are_excluded(self):
        edit(self.before, "UPDATE threads SET archived=1 WHERE id=?", FIRST)
        counts = self.report()["transitions"]
        self.assertEqual(counts["detached"], 2)
        self.assertEqual(counts["now_ineligible"], 0)

    def test_nonlocal_transfer_is_not_detachment(self):
        edit_setting(self.after, "projectless-thread-ids", lambda ids: ids.remove(FIRST))
        edit_setting(self.after, "thread-project-assignments", lambda links: links.update({
            FIRST: {"projectKind": "chatgpt", "projectId": "private-other-project"}
        }))
        counts = self.report()["transitions"]
        self.assertEqual(counts["detached"], 2)
        self.assertEqual(counts["ambiguous"], 1)

    def test_newly_archived_threads_are_counted_separately(self):
        edit(self.after, "UPDATE threads SET archived=1 WHERE id=?", SECOND)
        counts = self.report()["transitions"]
        self.assertEqual(counts["now_ineligible"], 1)
        self.assertEqual(counts["detached"], 2)

    def test_subagent_excluded_but_agent_created_thread_eligible(self):
        self.assertEqual(self.report()["transitions"]["detached"], 3)
        for folder in (self.before, self.after):
            edit(folder, "UPDATE threads SET thread_source='agent_created_thread' WHERE id=?", CHILD)
        self.assertEqual(self.report()["transitions"]["detached"], 4)

    def test_disagreement_between_desktop_and_server_is_ambiguous(self):
        edit(self.before, "UPDATE threads SET project_id=? WHERE id=?", SERVER["Harbor"], FIRST)
        counts = self.report()["transitions"]
        self.assertEqual(counts["ambiguous"], 1)
        self.assertEqual(counts["detached"], 2)

    def test_projectless_flag_conflicting_with_assignment_is_ambiguous(self):
        edit(self.after, "UPDATE threads SET project_id=? WHERE id=?", SERVER["Harbor"], FIRST)
        counts = self.report()["transitions"]
        self.assertEqual(counts["ambiguous"], 1)
        self.assertEqual(counts["reassigned"], 0)
        self.assertEqual(counts["detached"], 2)

    def test_stale_reference_to_missing_project_is_ambiguous(self):
        edit(self.after, "UPDATE threads SET project_id=? WHERE id=?", SERVER["Orbit"], LEGACY)
        edit_setting(self.after, "projectless-thread-ids", lambda ids: ids.remove(LEGACY))
        counts = self.report()["transitions"]
        self.assertEqual(counts["ambiguous"], 1)
        self.assertEqual(counts["detached"], 2)

    def test_switch_to_surviving_project_is_reassignment(self):
        edit(self.after, "UPDATE threads SET project_id=? WHERE id=?", SERVER["Harbor"], FIRST)
        edit_setting(self.after, "projectless-thread-ids", lambda ids: ids.remove(FIRST))
        counts = self.report()["transitions"]
        self.assertEqual(counts["reassigned"], 1)
        self.assertEqual(counts["detached"], 2)
        self.assertEqual(counts["ambiguous"], 0)

    def test_cwd_change_alone_never_establishes_detachment(self):
        edit(self.after, "UPDATE threads SET cwd='/synthetic/moved' WHERE id IN (?, ?)", STABLE, UNASSIGNED)
        self.assertEqual(self.report()["detached_evidence"]["cwd_changed"], 0)
        edit(self.after, "UPDATE threads SET cwd='/synthetic/moved' WHERE id=?", FIRST)
        report = self.report()
        self.assertEqual(report["detached_evidence"]["cwd_changed"], 1)
        self.assertEqual(report["transitions"]["detached"], 3)
        self.assertEqual(report["transitions"]["unchanged"], 1)

    def test_missing_row_is_separate_from_assignment_only_id(self):
        edit(self.after, "DELETE FROM threads WHERE id=?", FIRST)
        report = self.report()
        self.assertEqual(report["removed"]["assignments_without_row_in_either_snapshot"], 1)
        self.assertEqual(report["transitions"]["missing_row"], 1)
        self.assertEqual(report["transitions"]["detached"], 2)
        self.assertEqual(report["detached_evidence"]["history_present_after"], 2)

    def test_history_counts_distinct_threads_and_can_be_unknown(self):
        history = "thread_history_1.sqlite"
        edit(self.after, "DELETE FROM thread_items WHERE thread_id=?", FIRST, database=history)
        edit(self.after, "INSERT INTO thread_items VALUES (?, 'extra')", SECOND, database=history)
        self.assertEqual(self.report()["detached_evidence"]["history_present_after"], 2)
        (self.after / history).unlink()
        report = self.report()
        self.assertIsNone(report["detached_evidence"]["history_present_after"])
        self.assertEqual(report["transitions"]["detached"], 3)

    def test_repeated_reads_leave_files_unchanged_and_suppress_identifiers(self):
        def manifest():
            return {
                p.relative_to(self.root): hashlib.sha256(p.read_bytes()).digest()
                for p in self.root.rglob("*") if p.is_file()
            }

        original = manifest()
        report = self.report()
        self.assertEqual(self.report(), report)
        self.assertEqual(manifest(), original)
        for value in ("Orbit", "/synthetic", LOCAL["Orbit"], SERVER["Orbit"], FIRST, GHOST):
            self.assertNotIn(value, json.dumps(report))


if __name__ == "__main__":
    unittest.main()
