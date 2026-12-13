"""Regression model based on counts only. No exported customer records."""

from dataclasses import replace
from unittest import TestCase

from codex_project_audit.compare import compare
from codex_project_audit.snapshot import Snapshot, Thread


def model(phase: str) -> Snapshot:
    # Distribute invented members round-robin, independently of the real layout.
    active = phase != "retired"
    generation = "second" if phase == "relinked" else "first"
    aliases = {}
    roots = set()
    links = {}
    threads = {}
    free = {f"unassigned-{i}" for i in range(14)}
    for i in range(12 if active else 6):
        prefix = "stable" if i < 6 else generation
        key = f"{prefix}-desktop-{i}"
        aliases[key] = f"{prefix}-server-{i}"
        roots.add((aliases[key], f"root-{i}"))
        if i == 7:
            roots.add((aliases[key], "extra-root"))
    for i in range(69):
        tid = f"conversation-{i}"
        affected = i >= 26
        prefix = generation if affected else "stable"
        pid = f"{prefix}-desktop-{i % 6 + (6 if affected else 0)}"
        if affected and not active:
            free.add(tid)
        else:
            links[tid] = pid
        if i >= 65:
            continue  # Four metadata-only entries.
        cwd = "temporary" if i == 30 and not active else f"folder-{i % 6}"
        kind = "agent_created_thread" if i == 50 else "user"
        threads[tid] = Thread(aliases.get(pid) if affected else None, cwd, kind, False)
    return Snapshot(set(aliases), set(aliases.values()), roots, links, free,
                    threads, None, aliases)


class IncidentTests(TestCase):
    def test_same_counts_as_observed_recurrence(self):
        report = compare(model("original"), model("retired"))
        self.assertEqual(report["removed"]["desktop_assignments"], 43)
        self.assertEqual(report["removed"]["root_links"], 7)
        self.assertEqual(report["removed"]["assignments_without_row_in_either_snapshot"], 4)
        self.assertEqual(report["transitions"]["detached"], 39)
        self.assertEqual(report["transitions"]["unchanged"], 26)
        self.assertEqual(report["detached_evidence"]["cwd_changed"], 1)
        self.assertEqual(report["detached_evidence"]["explicitly_projectless"], 39)

    def test_new_ids_at_same_paths_are_reassignments(self):
        report = compare(model("original"), model("relinked"))
        self.assertEqual(report["removed"]["server_project_ids"], 6)
        self.assertEqual(report["transitions"]["reassigned"], 39)
        self.assertEqual(report["transitions"]["detached"], 0)

    def test_server_assignment_backfill_is_not_reassignment(self):
        old, new = model("original"), model("original")
        new.threads = {t: replace(row, project=new.aliases[new.links[t]])
                       for t, row in new.threads.items()}
        report = compare(old, new)
        self.assertEqual(report["transitions"]["unchanged"], 65)
        self.assertEqual(report["transitions"]["reassigned"], 0)
        self.assertEqual(report["transitions"]["detached"], 0)
