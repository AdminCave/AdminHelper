# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fail when the JUnit XML of a pytest run holds a skipped test (step "No test skipped" of ci.yml).

A test whose precondition is missing skips, and pytest stays green. The jobs that call this have
every precondition their suite knows (Postgres, Redis, the base images), so a skip there is a test
that no longer runs. An xfail counts too: pytest writes it as <skipped type="pytest.xfail">.
"""

import sys
import xml.etree.ElementTree as ET

try:
    cases = list(ET.parse(sys.argv[1]).iter("testcase"))
except (OSError, ET.ParseError) as err:
    print(f"::error::no readable JUnit XML from Run pytest: {err}")
    sys.exit(1)
skips = [(case, skip) for case in cases for skip in case.findall("skipped")]
for case, skip in skips:
    print(f"{case.get('classname')}::{case.get('name')}: {skip.get('message')}")
if skips:
    print(f"::error::{len(skips)} of {len(cases)} tests skipped in the leg that has what they need")
    sys.exit(1)
print(f"{len(cases)} tests, none skipped")
