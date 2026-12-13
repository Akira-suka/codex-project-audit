"""Generate a pair of entirely synthetic, offline Codex project snapshots."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID


def fake_id(number: int) -> str:
    return str(UUID(int=number, version=4))


ROOTS = {
    "Harbor": ["/synthetic/harbor"],
    "Orbit": ["/synthetic/orbit", "/synthetic/second-root"],
    "Tessera": ["/synthetic/tessera"],
}
LOCAL = {name: fake_id(i) for i, name in enumerate(ROOTS, 1)}
SERVER = {name: fake_id(i) for i, name in enumerate(ROOTS, 11)}
CLOUD = {"Orbit": "g-p-" + "a" * 32, "Tessera": "g-p-" + "b" * 32}
STABLE, FIRST, SECOND, LEGACY, GHOST, UNASSIGNED, CHILD = map(fake_id, range(21, 28))
LOST = {FIRST: "Orbit", SECOND: "Orbit", LEGACY: "Tessera", GHOST: "Tessera"}


def write_snapshot(folder: Path, *, after: bool) -> None:
    folder.mkdir()
    active = ["Harbor"] if after else list(ROOTS)
    assignments = {STABLE: "Harbor"}
    if not after:
        assignments.update(LOST)

    # Keep the same five user threads and one subagent in both snapshots.
    # LEGACY has only a desktop assignment. GHOST has no indexed conversation.
    orbit = None if after else SERVER["Orbit"]
    threads = [
        (STABLE, ROOTS["Harbor"][0], SERVER["Harbor"], "user", 0),
        (FIRST, ROOTS["Orbit"][0], orbit, "user", 0),
        (SECOND, ROOTS["Orbit"][1], orbit, "user", 0),
        (LEGACY, ROOTS["Tessera"][0], None, "user", 0),
        (UNASSIGNED, "/synthetic/scratch", None, "user", 0),
        (CHILD, ROOTS["Orbit"][0], orbit, "subagent", 0),
    ]
    with closing(sqlite3.connect(folder / "state_5.sqlite")) as db, db:
        db.executescript("""
            CREATE TABLE projects (
                id TEXT PRIMARY KEY, name TEXT, position INTEGER, metadata TEXT
            );
            CREATE TABLE project_roots (
                project_id TEXT, path TEXT, position INTEGER,
                PRIMARY KEY (project_id, position)
            );
            CREATE TABLE threads (
                id TEXT PRIMARY KEY, cwd TEXT, project_id TEXT,
                thread_source TEXT, archived INTEGER
            );
            CREATE TABLE project_idempotency_keys (key TEXT PRIMARY KEY, project_id TEXT);
        """)
        for pos, name in enumerate(active):
            db.execute("INSERT INTO projects VALUES (?, ?, ?, '{}')", (SERVER[name], name, pos))
            db.executemany(
                "INSERT INTO project_roots VALUES (?, ?, ?)",
                [(SERVER[name], path, i) for i, path in enumerate(ROOTS[name])],
            )
        db.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?)", threads)
        # Historic ID mappings survive even when the corresponding project is gone.
        db.executemany(
            "INSERT INTO project_idempotency_keys VALUES (?, ?)",
            [(LOCAL[name], SERVER[name]) for name in ROOTS],
        )

    settings = {
        "local-projects": {
            LOCAL[name]: {"id": LOCAL[name], "name": name, "rootPaths": ROOTS[name]}
            for name in active
        },
        "thread-project-assignments": {
            tid: {"projectKind": "local", "projectId": LOCAL[name]}
            for tid, name in assignments.items()
        },
        "projectless-thread-ids": [UNASSIGNED, *LOST] if after else [UNASSIGNED],
        "app-server-project-id-by-legacy-project-id-by-host": {
            "local:/synthetic/home": {LOCAL[name]: SERVER[name] for name in ROOTS}
        },
    }
    for name in active:
        if name in CLOUD:
            settings["local-projects"][LOCAL[name]]["chatGptBacking"] = {"projectId": CLOUD[name]}
    with closing(sqlite3.connect(folder / ".codex-global-state.sqlite")) as db, db:
        db.execute("CREATE TABLE settings (scope TEXT, key TEXT, value TEXT, PRIMARY KEY (scope, key))")
        db.executemany(
            "INSERT INTO settings VALUES ('global', ?, ?)",
            [(key, json.dumps(value)) for key, value in settings.items()],
        )
    with closing(sqlite3.connect(folder / "thread_history_1.sqlite")) as db, db:
        db.execute("CREATE TABLE thread_items (thread_id TEXT, item_id TEXT)")
        db.executemany(
            "INSERT INTO thread_items VALUES (?, ?)",
            [(row[0], fake_id(i)) for i, row in enumerate(threads, 31)],
        )


def write_evidence(folder: Path) -> None:
    provisioning = folder / "project-chatgpt-provisioning"
    provisioning.mkdir()
    # Two records for the first project must count as one retired project.
    for i, name in enumerate(("Orbit", "Orbit", "Tessera"), 1):
        record = {"localProjectId": LOCAL[name], "projectId": CLOUD[name], "state": "retired"}
        (provisioning / f"record-{i}.json").write_text(json.dumps(record), encoding="utf-8")

    requests = [
        ("Orbit", "get", 404, "conversations?limit=5"),
        ("Tessera", "get", 404, "conversations?limit=10"),
        ("Orbit", "get", 404, "conversations?limit=5"),
        ("Orbit", "get", 200, "conversations"),
        ("Orbit", "head", 404, "conversations"),
        ("Tessera", "get", 404, "settings"),
    ]
    logs = folder / "logs"
    logs.mkdir()
    with (logs / "demo.log").open("x", encoding="utf-8", newline="\n") as stream:
        for second, (name, method, status, endpoint) in enumerate(requests, 1):
            stream.write(
                f"2000-01-01T00:00:{second:02d}.000Z info [electron-message-handler] "
                f"method={method} status={status} url=/gizmos/{CLOUD[name]}/{endpoint}\n"
            )


def generate(dest: Path) -> None:
    """Create a fresh fixture tree. Never reuse an existing output directory."""
    dest.mkdir(parents=True, exist_ok=False)
    write_snapshot(dest / "before", after=False)
    write_snapshot(dest / "after", after=True)
    write_evidence(dest / "after")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, help="new directory to create")
    try:
        generate(parser.parse_args().dest)
    except FileExistsError:
        parser.error("Destination already exists. Choose a new directory.")
    print("Created synthetic before/ and after/ snapshots.")
