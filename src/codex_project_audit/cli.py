"""Render only aggregate counts, static labels and normalized timestamps."""

import argparse
import json
import sys
from pathlib import Path

from .compare import compare
from .evidence import evidence_summary
from .snapshot import SnapshotError, read_snapshot


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error can include a private path or malformed value.
        self.exit(2, "Invalid arguments. Run codex-project-audit --help.\n")


def _parser() -> argparse.ArgumentParser:
    p = Parser(prog="codex-project-audit", description=__doc__, allow_abbrev=False)
    p.add_argument("before", type=Path, help="earlier offline snapshot directory")
    p.add_argument("after", type=Path, help="later offline snapshot directory")
    p.add_argument("--logs", type=Path, help="optional directory of desktop .log files")
    p.add_argument("--provisioning", type=Path, help="optional directory of project binding records")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")
    p.add_argument("--fail-on-detach", action="store_true", help="exit 1 for any detached thread")
    return p


def _label(key: str) -> str:
    words = {"ids": "IDs", "cwd": "working directory", "utc": "UTC"}
    label = " ".join(words.get(word, word) for word in key.split("_"))
    return label[:1].upper() + label[1:]


def _table(title: str, data: dict) -> list[str]:
    rows = ["", f"| {title} | Count |", "| --- | ---: |"]
    rows.extend(f"| {_label(k)} | {v if v is not None else 'unknown'} |"
                for k, v in data.items())
    return rows


def _markdown(report: dict) -> str:
    lines = [
        "## Codex project audit",
        "",
        "| Measure | Before | After |",
        "| --- | ---: | ---: |",
    ]
    for key, number in report["before"].items():
        lines.append(f"| {_label(key)} | {number} | {report['after'][key]} |")
    lines += _table("Conversation transitions", report["transitions"])
    lines += _table("Removed associations", report["removed"])
    lines += _table("Evidence for detached threads", report["detached_evidence"])
    if "evidence" in report:
        info = report["evidence"]
        for group in ("logs", "provisioning"):
            if info[group]:
                totals = {k: v for k, v in info[group].items() if not k.endswith("_utc")}
                lines += _table(group.title(), totals)
        if info["logs"] and info["logs"]["first_404_utc"]:
            logs = info["logs"]
            lines += ["", f"List failures span {logs['first_404_utc']} to {logs['last_404_utc']}."]
        joined = {k: v for k, v in info.items() if isinstance(v, int)}
        if joined:
            lines += _table("Matching projects", joined)
        lines.extend(["", info["interpretation"]])
    lines.extend(["", "A missing assignment alone does not establish conversation loss."])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        before = read_snapshot(args.before)
        after = read_snapshot(args.after)
    except SnapshotError as exc:
        print(f"Audit stopped. {exc}", file=sys.stderr)
        return 2

    report = {"schema_version": 1, **compare(before, after)}
    partial = False
    if args.logs is not None or args.provisioning is not None:
        info = evidence_summary(args.logs, args.provisioning, before.desktop - after.desktop)
        partial = any(info[k] and info[k]["errors"] for k in ("logs", "provisioning"))
        report["evidence"] = info
    print(json.dumps(report, indent=2) if args.json else _markdown(report))
    if partial:
        print("Optional evidence incomplete. Check the error counts.", file=sys.stderr)
        return 2
    return 1 if args.fail_on_detach and report["transitions"]["detached"] else 0
