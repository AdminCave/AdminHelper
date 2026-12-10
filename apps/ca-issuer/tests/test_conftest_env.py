# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The suite's hermetic environment (tests/conftest.py): it clears every variable the app
reads, so a value on the box can not steer a test, and that list stays whole."""

import os
import re
import subprocess
import sys
from pathlib import Path

from tests import conftest

_COMPONENT = Path(__file__).resolve().parents[1]
# The app's own knobs; the ones conftest sets itself (CA_DATA_DIR, CA_ROOT_PASSPHRASE,
# CA_ALLOW_MEMORY_STORE) are no ambient risk.
_SET_BY_CONFTEST = {"CA_DATA_DIR", "CA_ROOT_PASSPHRASE", "CA_ALLOW_MEMORY_STORE"}


def _variables_the_app_reads() -> set[str]:
    names: set[str] = set()
    for source in (_COMPONENT / "app").glob("*.py"):
        names |= set(re.findall(r'os\.environ\.get\(\s*"([A-Z_]+)"', source.read_text()))
        names |= set(re.findall(r'os\.getenv\(\s*"([A-Z_]+)"', source.read_text()))
    return names


def test_the_cleared_list_covers_every_variable_the_app_reads():
    read = _variables_the_app_reads()
    assert read, "the scan found no variable at all, so it proves nothing"

    assert read - _SET_BY_CONFTEST - set(conftest._AMBIENT_VARS) == set()


def test_the_cleared_list_names_no_variable_the_app_ignores():
    assert set(conftest._AMBIENT_VARS) - _variables_the_app_reads() == set()


def test_a_poisoned_box_environment_is_cleared_on_import():
    poisoned = {name: "poison" for name in conftest._AMBIENT_VARS}
    poisoned["DATABASE_URL"] = "postgresql://poison:poison@poison.invalid/poison"
    poisoned["CA_DATA_DIR"] = "/poison"
    probe = (
        "import os; from tests import conftest as c; "
        "print(sorted(n for n in c._AMBIENT_VARS if n in os.environ)); "
        "print(c._POSTGRES_URL); print(os.environ['CA_DATA_DIR'])"
    )

    out = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=_COMPONENT,
        env={"PATH": os.environ["PATH"], **poisoned},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    assert out[0] == "[]"
    # Read before it is cleared: the database tests still find a Postgres on the box.
    assert "poison.invalid" in out[1]
    assert out[2] != "/poison"
