#!/usr/bin/env python3
"""List every package the edge build installs, with the file and line.

pins/packages.yml is the one place the trimmed reposync reads its
package list from. This scanner finds the installs in the code so a
test can fail when one is missing from that file. It reads, and never
edits, payload/ks.cfg and the service VM kickstart templates.

Sources scanned:
- %packages sections and dnf/yum install commands in payload/ks.cfg
  and collections/edge_host/**/*.ks.j2
- ansible.builtin.dnf, ansible.builtin.yum and ansible.builtin.package
  tasks (and their short names) under collections/edge_host, except
  state absent or removed
- dnf/yum install commands in shell and command tasks there
- the MariaDB set in scripts/stage-mariadb.py, which fetch stages from
  the synced AppStream tree

A name that is a Jinja expression, a path or an .rpm file is reported
as indirect. pins/packages.yml must list each indirect source under
btb_packages_not_from_staged_repos with the reason.

Usage: package_sources.py [ROOT]   prints JSON lines
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

import yaml

MODULES = {
    "ansible.builtin.dnf",
    "ansible.builtin.yum",
    "ansible.builtin.package",
    "ansible.legacy.dnf",
    "ansible.legacy.package",
    "dnf",
    "yum",
    "package",
}
SHELL_MODULES = {
    "ansible.builtin.shell",
    "ansible.builtin.command",
    "shell",
    "command",
}
REMOVED = {"absent", "removed"}
INSTALL_CMD = re.compile(r"\b(?:dnf|yum)\b(?P<rest>[^\n;&|]*?)\binstall\b(?P<args>[^\n;&|)]*)")
SKIP_DIRS = {"tests", "reference", "syntax_stubs"}


def _is_indirect(name: str) -> bool:
    return "{{" in name or "/" in name or name.endswith(".rpm") or "*" in name


def _line_of(lines: list[str], needle: str, start: int = 0) -> int:
    for idx in range(start, len(lines)):
        if needle in lines[idx]:
            return idx + 1
    for idx, text in enumerate(lines):
        if needle in text:
            return idx + 1
    return 0


def _rel(path: Path, root: Path) -> str:
    return str(path.relative_to(root))


def _command_packages(text: str) -> list[str]:
    found = []
    for match in INSTALL_CMD.finditer(text):
        if "download" in match.group("rest"):
            continue
        args = match.group("args").replace("\\", " ")
        try:
            tokens = shlex.split(args, comments=True)
        except ValueError:
            tokens = args.split()
        for token in tokens:
            if token.startswith("-") or token in {"install", "||", "&&"}:
                continue
            if token.startswith("$"):
                found.append(token)
                continue
            found.append(token)
    return found


def scan_kickstart(path: Path, root: Path) -> list[dict]:
    out = []
    lines = path.read_text(encoding="utf-8").splitlines()
    in_packages = False
    for number, raw in enumerate(lines, 1):
        text = raw.strip()
        if text.startswith("%packages"):
            in_packages = True
            continue
        if in_packages:
            if text.startswith("%end"):
                in_packages = False
                continue
            if not text or text.startswith("#") or text.startswith("-"):
                continue
            out.append({"package": text.split()[0], "file": _rel(path, root),
                        "line": number, "kind": "kickstart-packages"})
            continue
        if text.startswith("#"):
            continue
        for pkg in _command_packages(raw):
            out.append({"package": pkg, "file": _rel(path, root),
                        "line": number, "kind": "kickstart-command"})
    return out


def _walk_tasks(node, found: list):
    if isinstance(node, list):
        for item in node:
            _walk_tasks(item, found)
        return
    if not isinstance(node, dict):
        return
    for key in ("block", "rescue", "always", "tasks", "pre_tasks", "post_tasks", "handlers"):
        if key in node:
            _walk_tasks(node[key], found)
    for module in MODULES:
        if module in node and isinstance(node[module], dict):
            args = node[module]
            if str(args.get("state", "present")) in REMOVED:
                continue
            names = args.get("name", args.get("pkg"))
            if isinstance(names, str):
                names = [names]
            for name in names or []:
                found.append(("module", str(name)))
    for module in SHELL_MODULES:
        if module in node:
            value = node[module]
            if isinstance(value, dict):
                value = value.get("cmd", "") or " ".join(map(str, value.get("argv", [])))
            for pkg in _command_packages(str(value)):
                found.append(("command", pkg))


def scan_yaml(path: Path, root: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    if not re.search(r"\b(dnf|yum|package)\b", text):
        return []
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return []
    found: list = []
    for doc in docs:
        _walk_tasks(doc, found)
    lines = text.splitlines()
    out = []
    for kind, name in found:
        number = _line_of(lines, name.strip("'\"")) if name else 0
        out.append({"package": name, "file": _rel(path, root), "line": number,
                    "kind": f"ansible-{kind}"})
    return out


def scan_mariadb(root: Path) -> list[dict]:
    path = root / "scripts" / "stage-mariadb.py"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    match = re.search(r"WANTED = \{(.*?)\}", text, re.S)
    if not match:
        return []
    start = text[: match.start()].count("\n") + 1
    out = []
    for offset, line in enumerate(match.group(1).splitlines()):
        name = line.strip().strip(",").strip('"')
        if name:
            out.append({"package": name, "file": "scripts/stage-mariadb.py",
                        "line": start + offset, "kind": "fetch-stage"})
    return out


def scan(root: Path) -> list[dict]:
    root = root.resolve()
    results = []
    results.extend(scan_kickstart(root / "payload" / "ks.cfg", root))
    edge = root / "collections" / "edge_host"
    for path in sorted(edge.rglob("*")):
        if not path.is_file() or SKIP_DIRS & set(path.relative_to(root).parts):
            continue
        if path.name.endswith(".ks.j2"):
            results.extend(scan_kickstart(path, root))
        elif path.suffix in {".yml", ".yaml"}:
            results.extend(scan_yaml(path, root))
    results.extend(scan_mariadb(root))
    for item in results:
        item["indirect"] = _is_indirect(item["package"])
    return results


def main() -> None:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    for item in scan(root):
        print(json.dumps(item, sort_keys=True))


if __name__ == "__main__":
    main()
