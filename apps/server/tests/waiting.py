# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The upper bound of every wait of a test on a condition (`.claude/rules/testing.md`, "Fristen").

A short fixed bound is the most common cause of recurring flakes under load; a test that
waits on an event or a thread polls in short steps and gives up only after this many seconds.
A test whose subject is the deadline itself keeps a short one and says so in a comment.
"""

WAIT = 30
