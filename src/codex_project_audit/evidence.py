"""Aggregate desktop log and provisioning evidence without exporting identifiers."""

import json
import re
import stat
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path


# Consume whole quoted fields so a URL appearing in an error message cannot
# masquerade as the request URL. Desktop logs use key=value pairs.
_FIELD = re.compile(r'(?<!\S)([\w.-]+)=("(?:[^"\\]|\\.)*(?:"|$)|[^\s"]+)')
_CLOUD_ID = re.compile(r"g-p-[A-Za-z0-9_-]+")
_ENDPOINT = re.compile(r"/gizmos/(g-p-[A-Za-z0-9_-]+)/conversations")
_MAX_RECORD_BYTES = 64 * 1024


def _files(root: Path, suffix: str, stats: dict) -> Iterator[Path]:
    """Walk the supplied tree, skipping links, special files and reparse points."""
    pending = [root]
    while pending:
        path = pending.pop()
        try:
            info = path.lstat()
            flags = getattr(info, "st_file_attributes", 0)
            if stat.S_ISLNK(info.st_mode) or flags & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            if stat.S_ISDIR(info.st_mode):
                pending.extend(path.iterdir())
            elif path == root:
                stats["errors"] += 1
            elif stat.S_ISREG(info.st_mode) and path.suffix.lower() == suffix:
                yield path
        except (OSError, ValueError):
            stats["errors"] += 1


def _utc_second(timestamp: str) -> str:
    if timestamp.endswith("Z"):
        timestamp = timestamp[:-1] + "+00:00"
    value = datetime.fromisoformat(timestamp)
    if value.tzinfo is None:
        raise ValueError("timestamp lacks a UTC offset")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _logs(root: Path) -> tuple[dict, set[str]]:
    stats = {"files_read": 0, "errors": 0, "conversation_404s": 0}
    cloud_ids: set[str] = set()
    first = last = None
    for path in _files(root, ".log", stats):
        try:
            with path.open(encoding="utf-8-sig", errors="replace") as stream:
                for line in stream:
                    if "/conversations" not in line or "404" not in line:
                        continue
                    tokens = [(k, v) for k, v in _FIELD.findall(line)
                              if k in {"method", "status", "url"}]
                    if len(tokens) != 3 or any(v.startswith('"') and not v.endswith('"')
                                               for _, v in tokens):
                        continue
                    fields = {k: v.strip('"') for k, v in tokens}
                    if fields.get("method", "").upper() != "GET" or fields.get("status") != "404":
                        continue
                    match = _ENDPOINT.fullmatch(fields.get("url", "").partition("?")[0])
                    if not match:
                        continue
                    stats["conversation_404s"] += 1
                    cloud_ids.add(match[1])
                    try:
                        when = _utc_second(line.split(maxsplit=1)[0])
                    except (ValueError, OverflowError):
                        stats["errors"] += 1
                        continue
                    first = min(first, when) if first else when
                    last = max(last, when) if last else when
            stats["files_read"] += 1
        except OSError:
            stats["errors"] += 1
    stats.update(
        distinct_cloud_projects=len(cloud_ids),
        first_404_utc=first,
        last_404_utc=last,
    )
    return stats, cloud_ids


def _provisioning(root: Path) -> tuple[dict, set[tuple[str, str]]]:
    stats = {"files_read": 0, "errors": 0, "retired_records": 0}
    cloud_ids: set[str] = set()
    local_ids: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for path in _files(root, ".json", stats):
        try:
            with path.open("rb") as stream:
                raw = stream.read(_MAX_RECORD_BYTES + 1)
            stats["files_read"] += 1
            if len(raw) > _MAX_RECORD_BYTES:
                raise ValueError("oversized record")
            item = json.loads(raw)
            if not isinstance(item, dict):
                raise ValueError("expected object")
            if item.get("state") != "retired":
                continue
            local, cloud = item.get("localProjectId"), item.get("projectId")
            if not isinstance(local, str) or not local.strip():
                raise ValueError("missing local project")
            if not isinstance(cloud, str) or not _CLOUD_ID.fullmatch(cloud):
                raise ValueError("missing cloud project")
            stats["retired_records"] += 1
            local_ids.add(local)
            cloud_ids.add(cloud)
            pairs.add((local, cloud))
        except (OSError, ValueError, RecursionError):
            stats["errors"] += 1
    stats.update(
        distinct_retired_local_projects=len(local_ids),
        distinct_retired_cloud_projects=len(cloud_ids),
    )
    return stats, pairs


def evidence_summary(
    log_dir: Path | None,
    provisioning_dir: Path | None,
    removed_local_ids: set[str] | None = None,
) -> dict:
    """Compare distinct cloud IDs in memory. None denotes an omitted input.

    Request counts include repeated failures. An invalid timestamp increments
    errors and is excluded from the time range only. Malformed provisioning
    records, including JSON files larger than 64 KiB, are skipped.
    """
    logs, failed = _logs(log_dir) if log_dir is not None else (None, set())
    records, pairs = (
        _provisioning(provisioning_dir) if provisioning_dir is not None else (None, set())
    )
    retired = {cloud for _, cloud in pairs}
    overlap = len(failed & retired) if logs is not None and records is not None else None
    match = correlated = None
    if records is not None and removed_local_ids is not None:
        match = len(removed_local_ids & {local for local, _ in pairs})
        if logs is not None:
            correlated = len(removed_local_ids & {local for local, cloud in pairs if cloud in failed})
    return {
        "logs": logs,
        "provisioning": records,
        "matched_retired_cloud_projects": overlap,
        "removed_with_retired_record": match,
        "removed_with_retired_record_and_list_404": correlated,
        "interpretation": "Overlap alone cannot establish causation or confirm cloud deletion.",
    }
