#!/usr/bin/env python3
"""Validate the awesome-zero-dep-security list against its own counts and the fleet index.

Checks (all offline unless --fleet is given, and even then it only reads a local file):

1. Header counts: ``> N security tools built in the open ... (the searchable index covers
   all M fleet repos)`` must equal the number of unique tools listed and, with ``--fleet``,
   the number of repos in security-fleet's ``data.json``.
2. No duplicate tool rows (the same repository must appear in exactly one category).
3. Every tool row links to ``https://github.com/xuange-hu/<name>`` (flagship rows may be
   bold) and has a non-empty description cell; every linked repo must exist in the fleet
   index when ``--fleet`` is supplied.
4. Every ``##`` heading except ``Contents`` has a matching entry in ``Contents`` and every
   anchor in ``Contents`` resolves to a heading (GitHub slug rules).

Usage:
    python tools/check_list.py [--fleet path/to/security-fleet/data.json] [--fix]
    --fix rewrites only the two header counts; duplicates must be fixed by hand.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"

HEADER_RE = re.compile(
    r"^> (\d+) security tools built in the open by \[@xuange-hu\]\(https://github\.com/xuange-hu\) "
    r"\(the searchable index covers all (\d+) fleet repos\)"
)
ROW_RE = re.compile(r"^\|\s*(\*{0,2})\[([^\]]+)\]\((https://github\.com/xuange-hu/([A-Za-z0-9._-]+))\)\1\s*\|(.*)\|")
CONTENTS_RE = re.compile(r"^- \[([^\]]+)\]\(#([^)]+)\)\s*$")
# Standard trailing sections that an awesome list does not repeat in Contents.
OPTIONAL_CONTENTS_HEADINGS = {"Contributing", "License"}


def github_slug(title: str) -> str:
    slug = title.strip().lower()
    slug = re.sub(r"[^\w\- ]", "", slug, flags=re.UNICODE)
    slug = slug.replace(" ", "-")
    return slug


def parse(text: str):
    lines = text.splitlines()
    header = None
    section = None
    entries = []
    headings = []
    contents = []
    for number, line in enumerate(lines, start=1):
        match = HEADER_RE.match(line)
        if match:
            header = (number, int(match.group(1)), int(match.group(2)))
        if line.startswith("## "):
            section = line[3:].strip()
            headings.append((number, section))
            continue
        contents_match = CONTENTS_RE.match(line)
        if contents_match:
            contents.append((number, contents_match.group(1), contents_match.group(2)))
            continue
        row = ROW_RE.match(line)
        if row and section and section != "Contents":
            bold, label, url, name, rest = row.groups()
            desc = rest.strip()
            entries.append(
                {
                    "line": number,
                    "section": section,
                    "name": name,
                    "label": label,
                    "url": url,
                    "bold": bool(bold),
                    "desc": desc,
                }
            )
    return header, entries, headings, contents


def validate(text: str, fleet_names=None):
    problems = []
    header, entries, headings, contents = parse(text)
    if header is None:
        problems.append("README.md: header line with tool/fleet counts not found")
    names = [entry["name"] for entry in entries]
    seen = {}
    for entry in entries:
        if entry["name"] in seen:
            problems.append(
                f"README.md:{entry['line']}: duplicate tool '{entry['name']}' "
                f"(first listed on line {seen[entry['name']]}, section '{entry['section']}')"
            )
        else:
            seen[entry["name"]] = entry["line"]
        if entry["label"] != entry["name"]:
            problems.append(
                f"README.md:{entry['line']}: link text '{entry['label']}' does not match repository '{entry['name']}'"
            )
        if not entry["desc"]:
            problems.append(f"README.md:{entry['line']}: '{entry['name']}' has an empty description cell")
        if entry["bold"] and entry["section"] != "Start here (flagships)":
            problems.append(f"README.md:{entry['line']}: bold tool row outside the flagships section")

    unique = len(seen)
    if header is not None:
        line, tool_count, fleet_count = header
        if tool_count != unique:
            problems.append(
                f"README.md:{line}: header says {tool_count} security tools, but {unique} unique tools are listed "
                f"({len(entries)} rows)"
            )
        if fleet_names is not None and fleet_count != len(fleet_names):
            problems.append(
                f"README.md:{line}: header says the index covers all {fleet_count} fleet repos, "
                f"but data.json has {len(fleet_names)}"
            )
    if fleet_names is not None:
        unknown = sorted(set(names) - set(fleet_names))
        if unknown:
            problems.append(f"README.md: tools not present in security-fleet data.json: {unknown}")

    # Contents <-> headings
    heading_slugs = OrderedDict((github_slug(title), title) for _, title in headings if title != "Contents")
    contents_slugs = OrderedDict((anchor, title) for _, title, anchor in contents)
    for anchor, title in contents_slugs.items():
        if anchor not in heading_slugs:
            problems.append(f"README.md: Contents entry '{title}' points to missing anchor '#{anchor}'")
    for slug, title in heading_slugs.items():
        if title in OPTIONAL_CONTENTS_HEADINGS:
            continue
        if slug not in contents_slugs:
            problems.append(f"README.md: heading '## {title}' is missing from Contents")
    return problems, unique, len(entries), header


def fix(text: str, unique: int, fleet_count: int | None) -> str:
    def repl(match):
        tools = str(unique)
        fleet = str(fleet_count) if fleet_count is not None else match.group(2)
        return match.group(0).replace(f"> {match.group(1)} security", f"> {tools} security", 1).replace(
            f"all {match.group(2)} fleet", f"all {fleet} fleet", 1
        )

    return HEADER_RE.sub(repl, text, count=1)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate the awesome list against its counts and the fleet index.")
    parser.add_argument("--fleet", help="path to security-fleet data.json (cross-repo check)")
    parser.add_argument("--fix", action="store_true", help="update the header tool/fleet counts in place")
    args = parser.parse_args(argv)

    text = README.read_text(encoding="utf-8")
    fleet_names = None
    if args.fleet:
        fleet_data = json.loads(Path(args.fleet).read_text(encoding="utf-8"))
        if not isinstance(fleet_data, list):
            print(f"fleet index {args.fleet} is not a JSON list", file=sys.stderr)
            return 2
        fleet_names = [tool["name"] for tool in fleet_data]

    problems, unique, rows, header = validate(text, fleet_names)
    if args.fix:
        fleet_count = len(fleet_names) if fleet_names is not None else None
        updated = fix(text, unique, fleet_count)
        if updated != text:
            README.write_text(updated, encoding="utf-8", newline="\n")
            print(f"updated header counts: {unique} tools, {fleet_count if fleet_count is not None else 'existing'} fleet repos")
            text = updated
        problems, unique, rows, header = validate(text, fleet_names)

    if problems:
        print(f"list drift: {len(problems)} problem(s):")
        for problem in problems:
            print("  - " + problem)
        return 1
    print(f"ok: {unique} unique tools ({rows} rows), {len(fleet_names) if fleet_names is not None else '?'} fleet repos, contents anchors valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
