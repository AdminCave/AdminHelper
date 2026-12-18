# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare the warnings of `cargo audit --json` with the allow list (audit.yml, cargo audit).

cargo audit fails on a vulnerability but only prints its warnings (unmaintained, unsound, yanked),
so a new one went by unread. Here each warning needs a line in the allow list, and each line a
warning: a new warning or an entry whose warning is gone fails the step.

Allow list: one entry a line, `<key> <reason>`; `#` starts a comment. The key is the advisory id
(RUSTSEC-…) or, for a yanked crate, which has none, `yanked:<crate>@<version>`.

Usage: cargo_audit_warnings.py <audit.json> <allow list>
"""

import json
import sys


def keys(report: dict) -> dict[str, str]:
    """Each warning of the report under its allow-list key, with what to print for it."""
    found = {}
    for kind, warnings in (report.get("warnings") or {}).items():
        for warning in warnings:
            package = warning["package"]
            crate = f"{package['name']}@{package['version']}"
            advisory = warning.get("advisory")
            key = advisory["id"] if advisory else f"{kind}:{crate}"
            title = advisory["title"] if advisory else ""
            found[key] = f"{kind} {crate} {title}".rstrip()
    return found


def allowed(text: str) -> dict[str, str]:
    """The allow list as key → reason; a line with a key but no reason is refused."""
    entries = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        key, _, reason = line.partition(" ")
        if not reason.strip():
            raise ValueError(f"line {number}: {key} has no reason")
        if key in entries:
            raise ValueError(f"line {number}: {key} twice")
        entries[key] = reason.strip()
    return entries


def main(argv: list[str]) -> int:
    try:
        with open(argv[1], encoding="utf-8") as fh:
            report = json.load(fh)
        with open(argv[2], encoding="utf-8") as fh:
            allow = allowed(fh.read())
        found = keys(report)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as err:
        print(f"::error::cannot compare the cargo audit warnings: {err!r}")
        return 1
    new = sorted(set(found) - set(allow))
    gone = sorted(set(allow) - set(found))
    for key in new:
        print(f"::error::new warning {key}: {found[key]} (fix it, or add it with a reason)")
    for key in gone:
        print(f"::error::allow-list entry {key} has no warning any more (drop the line)")
    if new or gone:
        return 1
    print(f"{len(found)} warnings, each on the allow list")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
