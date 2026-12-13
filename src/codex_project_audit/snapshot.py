"""Read documented inputs from a consistent, offline copy of the databases."""

import json
import sqlite3
import stat
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator


class SnapshotError(ValueError):
    """A fixed message safe to display without leaking filenames or identifiers."""


def _require(condition: object) -> None:
    if not condition:
        raise SnapshotError("Unsupported or inconsistent snapshot metadata.")


def _identifier(value: object) -> str:
    if isinstance(value, str) and value:
        return value
    raise SnapshotError("Invalid identifier in snapshot.")


def _inspect(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    flags = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or flags & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise SnapshotError("Linked snapshot entries are unsupported.")
    return info


@contextmanager
def database(path: Path) -> Iterator[sqlite3.Connection]:
    # immutable=1 avoids creating SHM files. It is unsafe on a changing DB.
    info = _inspect(path)
    if not info or not stat.S_ISREG(info.st_mode) or not info.st_size:
        raise SnapshotError("Required database missing, empty or not a regular file.")
    for suffix in ("-wal", "-journal"):
        extra = _inspect(path.with_name(path.name + suffix))
        if extra and (extra.st_size or not stat.S_ISREG(extra.st_mode)):
            raise SnapshotError("Unmerged SQLite journal. Use a standalone backup.")
    uri = path.absolute().as_uri() + "?mode=ro&immutable=1"
    db = sqlite3.connect(uri, uri=True)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        yield db
    finally:
        db.close()


def _setting(db: sqlite3.Connection, key: str, expected: type):
    rows = db.execute(
        "SELECT value FROM settings WHERE scope = 'global' AND key = ?", (key,)
    ).fetchall()
    _require(len(rows) == 1)
    data = json.loads(rows[0][0])
    _require(isinstance(data, expected))
    return data


@dataclass(frozen=True, repr=False)
class Thread:
    project: str | None
    cwd: str | None
    source: str | None
    archived: bool

    @property
    def eligible(self) -> bool:
        return self.source in {"user", "agent_created_thread"} and not self.archived


@dataclass(repr=False)
class Snapshot:
    desktop: set[str]
    projects: set[str]
    roots: set[tuple[str, str]]
    links: dict[str, str]
    projectless: set[str]
    threads: dict[str, Thread]
    history: set[str] | None
    aliases: dict[str, str]
    outside_local: set[str] = field(default_factory=set)

    def binding(self, tid: str) -> tuple[str | None, bool]:
        """Resolve a desktop assignment and a server assignment to one server ID."""
        if tid in self.outside_local:
            return None, True
        local = self.links.get(tid)
        server = self.threads[tid].project
        if local is not None and local not in self.aliases:
            return None, True
        mapped = self.aliases.get(local) if local else None
        different = bool(mapped and server and mapped != server)
        target = server or mapped
        ambiguous = different or bool(target and tid in self.projectless)
        if target and target not in self.projects:
            ambiguous = True
        if local and local not in self.desktop:
            ambiguous = True
        return target, ambiguous


def _read(folder: Path) -> Snapshot:
    info = _inspect(folder)
    _require(info and stat.S_ISDIR(info.st_mode))
    with database(folder / ".codex-global-state.sqlite") as db:
        desktop = set(_setting(db, "local-projects", dict))
        raw = _setting(db, "thread-project-assignments", dict)
        free = _setting(db, "projectless-thread-ids", list)
        host_map = _setting(db, "app-server-project-id-by-legacy-project-id-by-host", dict)
    local_maps = [val for host, val in host_map.items() if host.startswith("local:")]
    _require(len(local_maps) == 1 and isinstance(local_maps[0], dict))
    aliases = {_identifier(k): _identifier(v) for k, v in local_maps[0].items()}
    _require(all(k in aliases for k in desktop))
    links = {}
    outside_local = set()
    for tid, link in raw.items():
        _require(isinstance(link, dict) and isinstance(link.get("projectKind"), str))
        if link["projectKind"] == "local":
            links[_identifier(tid)] = _identifier(link.get("projectId"))
        else:
            outside_local.add(_identifier(tid))
    projectless = {_identifier(t) for t in free}
    with database(folder / "state_5.sqlite") as db:
        projects = {_identifier(pid) for (pid,) in db.execute("SELECT id FROM projects")}
        roots = {(_identifier(pid), _identifier(path)) for pid, path in db.execute(
            "SELECT project_id, path FROM project_roots"
        )}
        _require(all(pid in projects for pid, _ in roots))
        query = "SELECT id, project_id, cwd, thread_source, archived FROM threads"
        threads = {}
        for tid, pid, cwd, source, archived in db.execute(query):
            _require(archived in (0, 1))
            if pid is not None:
                _identifier(pid)
            threads[_identifier(tid)] = Thread(pid, cwd, source, bool(archived))
    history = None
    history_path = folder / "thread_history_1.sqlite"
    if _inspect(history_path):
        with database(history_path) as db:
            history = {t for (t,) in db.execute("SELECT DISTINCT thread_id FROM thread_items")}
    return Snapshot(desktop, projects, roots, links, projectless, threads, history, aliases,
                    outside_local)


def read_snapshot(folder: Path) -> Snapshot:
    try:
        return _read(folder)
    except SnapshotError:
        raise
    except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError, OverflowError):
        raise SnapshotError("Unreadable database or unsupported snapshot schema.") from None
