"""Set-based snapshot diff. No names, paths, IDs or free text leave this module."""

from .snapshot import Snapshot


def _counts(s: Snapshot) -> dict:
    return {
        "desktop_projects": len(s.desktop),
        "server_projects": len(s.projects),
        "root_links": len(s.roots),
        "desktop_assignments": len(s.links),
        "projectless_ids": len(s.projectless),
    }


def compare(before: Snapshot, after: Snapshot) -> dict:
    """Partition eligible threads by assignment transition.

    Missing rows, contradictory evidence, archived rows and assignment-only
    entries cannot establish a detached conversation.
    """
    gone = before.projects - after.projects
    removed = before.links.keys() - after.links.keys()
    both_missing = removed - before.threads.keys() - after.threads.keys()
    buckets = dict(
        unchanged=0, reassigned=0, detached=0, missing_row=0,
        now_ineligible=0, ambiguous=0,
    )
    detached: set[str] = set()
    lost_project = changed_cwd = server_cleared = 0
    for tid, row in before.threads.items():
        if not row.eligible or not (row.project or tid in before.links):
            continue
        original, conflict = before.binding(tid)
        if conflict:
            buckets["ambiguous"] += 1
            continue
        newer = after.threads.get(tid)
        if newer is None:
            buckets["missing_row"] += 1
            continue
        if not newer.eligible:
            buckets["now_ineligible"] += 1
            continue
        target, conflict = after.binding(tid)
        if conflict:
            buckets["ambiguous"] += 1
        elif original == target:
            buckets["unchanged"] += 1
        elif target:
            buckets["reassigned"] += 1
        else:
            buckets["detached"] += 1
            detached.add(tid)
            lost_project += original in gone
            changed_cwd += row.cwd != newer.cwd
            server_cleared += row.project is not None

    return {
        "before": _counts(before),
        "after": _counts(after),
        "removed": {
            "desktop_project_ids": len(before.desktop - after.desktop),
            "server_project_ids": len(gone),
            "root_links": len(before.roots - after.roots),
            "desktop_assignments": len(removed),
            "assignments_now_projectless": len(removed & after.projectless),
            "assignments_without_row_in_either_snapshot": len(both_missing),
        },
        "transitions": buckets,
        "detached_evidence": {
            "original_server_project_absent": lost_project,
            "server_link_cleared": server_cleared,
            "explicitly_projectless": len(detached & after.projectless),
            "cwd_changed": changed_cwd,
            "history_present_after": (
                None if after.history is None else len(detached & after.history)
            ),
        },
    }
