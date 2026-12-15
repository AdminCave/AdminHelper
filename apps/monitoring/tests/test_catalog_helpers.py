# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The shared catalog fabrics keep the shape the copies in the catalog tests had."""

from functools import partial

from app.catalog.loader import load_catalog
from app.discovery import match_inventory

from ._catalog_helpers import T0, bind, block, unit

MODULE = load_catalog().modules["zammad"]


def test_a_block_is_an_inventory_without_partial_data_and_copies_its_lists():
    containers, units = [{"name": "c"}], [unit("a.service")]
    got = block(containers, units)
    assert got == {
        "ts": T0,
        "duration_ms": 900,
        "partial": False,
        "units": units,
        "sockets": [],
        "containers": containers,
        "markers": {},
        "ports": [],
    }
    assert got["containers"] is not containers and got["units"] is not units
    assert block() == block((), ())


def test_a_unit_is_running_when_active_and_dead_otherwise():
    assert unit("a.service") == {"name": "a.service", "state": "active", "sub": "running"}
    assert unit("a.service", "failed") == {"name": "a.service", "state": "failed", "sub": "dead"}


def _found(inventory):
    return {
        key: s
        for (mid, key), s in match_inventory(inventory, load_catalog()).items()
        if mid == "zammad"
    }


def test_bind_names_the_target_of_each_check_or_says_why_it_does_not_bind():
    containers = [
        {
            "id": "id-1",
            "name": "zammad-zammad-railsserver-1",
            "image": "ghcr.io/zammad/zammad:7.2.3-0000",
            "compose_project": "zammad",
            "compose_service": "zammad-railsserver",
            "state": "running",
            "health": "",
            "ports": [],
            "mounts": [],
        }
    ]
    got = partial(bind, MODULE, _found)(block(containers), "zammad")
    assert got["railsserver"] == ("zammad-zammad-railsserver-1", None)
    assert list(got) == [c.key for c in MODULE.checks]
    unbound = [v for v in got.values() if v[0] is None]
    assert unbound and all(why for _, why in unbound)
