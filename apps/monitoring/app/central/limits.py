# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Restraint toward the targets of central checks (R-1224, concept §3.13 item 5).

At most MAX_PARALLEL central runs at a time, at least ADDRESS_SPACING_S between two
connections to one address, and at least MAIL_SPACING_S between two SMTP/IMAP
connections to one address and port, over all checks. A run that cannot keep to
this is skipped and the check keeps its state: a missing data point is better than
a target that blocks us (postscreen) or slows down. Checks refused a mail turn queue
for the next one, so that one check cannot take every turn from another (R-1959).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

MAX_PARALLEL = 4
# Waits are short and bounded: a waiting run holds one of the scheduler's shared
# pool threads, which the other checks need.
SLOT_WAIT_S = 10.0
ADDRESS_SPACING_S = 2.0
SPACING_WAIT_S = 10.0
MAIL_SPACING_S = 15 * 60.0
# An interval job fires a little early or late (pool wait, DNS); without the slack a
# check whose interval equals the spacing would be skipped every other run.
MAIL_SPACING_SLACK_S = 30.0
# The targets (address and port) one check may queue for: a run asks for up to three (the
# addresses of its host, tls.MAX_ADDRESSES). Past the limit the one asked for longest ago goes.
MAX_MAIL_TARGETS = 4

SKIPPED_SPACING_MESSAGE = "skipped: minimum spacing"
SKIPPED_BUSY_MESSAGE = "skipped: too many central checks at once"


class RunSkipped(Exception):
    """A central run left out to keep to the limits; the check keeps its state.

    The message (one of the SKIPPED_* above) is noted in the check's message.
    """


class Limits:
    """The per-process bookkeeping; `clock` and `sleep` are injectable for tests."""

    def __init__(
        self,
        *,
        max_parallel: int = MAX_PARALLEL,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._slots = threading.BoundedSemaphore(max_parallel)
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_start: dict[str, float] = {}
        self._last_mail: dict[tuple[str, int], float] = {}
        # Per address and port: the checks that asked, each with its rank (whether it
        # measured, and when it last did or was first refused) and its next run.
        self._mail_queue: dict[tuple[str, int], dict[str, tuple[tuple[bool, float], float]]] = {}

    @contextmanager
    def slot(self, timeout: float = SLOT_WAIT_S) -> Iterator[bool]:
        """Holds one of the parallel slots; yields False when none freed up within `timeout`."""
        acquired = self._slots.acquire(timeout=timeout)
        try:
            yield acquired
        finally:
            if acquired:
                self._slots.release()

    def address_turn(self, address: str) -> bool:
        """Waits until `address` may be contacted; False (no wait) when that is over SPACING_WAIT_S away.

        The next start is reserved before the wait, so runs queued on one address
        go one after the other instead of all at once when the wait ends.
        """
        with self._lock:
            now = self._clock()
            self._prune(now)
            start = max(now, self._next_start.get(address, now))
            if start - now > SPACING_WAIT_S:
                return False
            self._next_start[address] = start + ADDRESS_SPACING_S
        if start > now:
            self._sleep(start - now)
        return True

    def mail_turn(
        self,
        address: str,
        port: int,
        check_id: str | None = None,
        interval_s: float = MAIL_SPACING_S,
    ) -> bool:
        """True and recorded when no SMTP/IMAP connection to `address`:`port` is in the last
        MAIL_SPACING_S and no check that waited longer asks again within the spacing.

        Each `check_id`, run every `interval_s`, is kept with its next run: a free turn is
        held for a check that has not measured longer (never measured first) and comes
        before the next turn is free again, else it goes to the caller. A check of 1h would
        otherwise lose every turn to one of 15 minutes a few minutes ahead of it. A caller
        without an id yields to every check due within the spacing.
        """
        key = (address, port)
        with self._lock:
            now = self._clock()
            self._prune(now)
            last = self._last_mail.get(key)
            free = last is None or now - last >= MAIL_SPACING_S - MAIL_SPACING_SLACK_S
            queue = self._mail_queue.setdefault(key, {})
            rank = queue[check_id][0] if check_id in queue else (False, now)
            if check_id is None:
                rank = (True, now)
            ahead = any(
                other_rank < rank and due < now + MAIL_SPACING_S
                for other, (other_rank, due) in queue.items()
                if other != check_id
            )
            granted = free and not ahead
            if granted:
                self._last_mail[key] = now
                rank = (True, now)
            if check_id is not None:
                queue[check_id] = (rank, now + interval_s)
                self._bound_targets(check_id, key)
            elif not queue:
                del self._mail_queue[key]
            return granted

    def _bound_targets(self, check_id: str, current: tuple[str, int]) -> None:
        """Leaves `check_id` queued for `current` and the MAX_MAIL_TARGETS - 1 targets it asked
        for last. All its entries carry the same interval, unless that changed, so the
        earliest next run is the oldest request."""
        others = [k for k, q in self._mail_queue.items() if check_id in q and k != current]
        others.sort(key=lambda k: self._mail_queue[k][check_id][1])
        for key in others[: max(0, len(others) - (MAX_MAIL_TARGETS - 1))]:
            del self._mail_queue[key][check_id]
            if not self._mail_queue[key]:
                del self._mail_queue[key]

    def _prune(self, now: float) -> None:
        # Entries that no longer hold anything back go, so the tables stay as small
        # as the set of targets contacted lately.
        for address in [a for a, start in self._next_start.items() if start <= now]:
            del self._next_start[address]
        for key in [k for k, last in self._last_mail.items() if now - last >= MAIL_SPACING_S]:
            del self._last_mail[key]
        # A check that missed its next run by a spacing is gone (deleted, disabled, its
        # interval changed): it holds nothing back any more.
        for key, queue in list(self._mail_queue.items()):
            for check_id in [c for c, (_, due) in queue.items() if now - due >= MAIL_SPACING_S]:
                del queue[check_id]
            if not queue:
                del self._mail_queue[key]


LIMITS = Limits()
