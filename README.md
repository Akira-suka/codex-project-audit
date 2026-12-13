# Codex Project Audit

[![Tests](https://github.com/Akira-suka/codex-project-audit/actions/workflows/test.yml/badge.svg)](https://github.com/Akira-suka/codex-project-audit/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Which conversations actually lost their project?** Compare two offline Codex Desktop snapshots. The tool reconciles desktop assignments with local app-server records, checks for surviving history items and produces an aggregate Markdown or JSON report.

A Windows incident motivated this project. **43 assignment entries disappeared, but only 39 had matching thread rows.** Four IDs were already absent from the conversation index. See the [incident analysis and suggested regression cases](docs/incident.md) and [upstream discussion](https://github.com/openai/codex/issues/67678).

This is an independent, read-only tool. It runs locally with Python 3.10+ and the standard library. It has no repair mode, network client or telemetry.

## Try it with synthetic data

Run from the checkout. This example creates a new `demo` directory and needs no Codex installation or account.

```sh
python examples/generate_demo.py demo
python audit.py demo/before demo/after --logs demo/after/logs --provisioning demo/after/project-chatgpt-provisioning
```

| Synthetic result | Count | Why it matters |
| --- | ---: | --- |
| Removed local projects | 2 | One project had two roots |
| Removed desktop assignments | 4 | One ID had no thread row in either snapshot |
| Detached conversations | 3 | One was assigned only in the desktop metadata |
| Detached conversations with later history items | 3 | The index still points to conversation history |
| Removed projects matching retirement records and list failures | 2 | Duplicate provisioning files count once per project |

The fixture reproduces the **data transition**. It never deletes a real project or simulates a working cloud service. [Sample JSON](examples/report.json) shows the full result.

## Check your own snapshots

Keep the copies outside this checkout. Use two trusted, consistent **standalone SQLite backups** from the same installation and local profile. Work on offline copies only. An active database may change during a read. Copying a database without its pending journal can silently lose recent writes.

Each directory should contain the files below. The reader targets the schema observed in Windows desktop package `26.1209.5187.0`. Internal schemas can change.

| File | Purpose |
| --- | --- |
| `.codex-global-state.sqlite` | Local projects, assignment map, projectless IDs and local-to-server ID mapping |
| `state_5.sqlite` | Local project rows, roots, thread IDs, assignment, source, archive flag and working directory |
| `thread_history_1.sqlite` (optional) | Checks for at least one item per thread using only the thread ID column |

```sh
python audit.py BEFORE AFTER
python audit.py BEFORE AFTER --json --fail-on-detach
python audit.py BEFORE AFTER --logs LOG_FOLDER --provisioning BINDING_FOLDER
```

The first two arguments are directories. The two optional evidence directories are explicit inputs. Use a narrow window of copied desktop logs and a copy of the project provisioning directory. The scanner looks for GET failures on the project conversation-list route and deduplicates retired records. A match requires the actual local-to-cloud pair. Equal counts alone do not establish a match.

For an installed command, run `python -m pip install .` and use `codex-project-audit` in place of `python audit.py`.

### Interpret the result

- **Detached** requires an eligible thread in both snapshots with a resolved local assignment before and no assignment after. A missing server assignment alone is insufficient. Desktop-only and server-only assignments both count.
- **Reassigned** means the resolved local project ID changed. Missing rows, newly archived or excluded rows, nonlocal transfers and conflicting evidence have separate outcomes. No project is inferred from a path.
- **History present** means at least one item exists. An omitted history database gives `null` in JSON. This check cannot confirm full transcript integrity.
- **Scope** covers non-archived `user` and `agent_created_thread` rows. Child agents and review threads are excluded. Server means the **local** Codex app server. The reader expects one local host map.
- **Exit status** is 0 on a completed comparison, 1 with `--fail-on-detach` and at least one detachment, or 2 for input errors. Incomplete optional evidence returns 2 with partial counts. Check the error fields before interpreting a zero.

### Privacy and limits

The report omits project names, paths, conversation titles, messages, identifiers and raw log text. It may include UTC timestamps to the second when logs are supplied. Review counts and times before posting them. **Never attach databases, raw logs, provisioning files or account data to a public issue.**

SQLite opens in [read-only immutable mode](https://www.sqlite.org/uri.html) with query-only enabled. Nonempty WAL and rollback journals are rejected. This cannot detect a missing sidecar or snapshots taken from different points in time. The tool expects trusted input. It does not inspect credentials or contact any cloud API.

## Development

```sh
python -m pip install .
python -m unittest discover -s tests -v
```

The [test workflow](.github/workflows/test.yml) exercises the installed CLI and synthetic fixtures on Windows, Linux and macOS. Contributions should use synthetic data exclusively. See [MIT license](LICENSE).
