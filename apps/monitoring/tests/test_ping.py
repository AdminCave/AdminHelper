# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""PingChecker — RTT parsing + target hardening. The target is passed to a
subprocess argv, so _valid_target is a command-injection boundary:
anything but a bare hostname/IP must be refused BEFORE the subprocess runs. A
real ping needs the network, so the tests with a valid target fake the subprocess."""

import subprocess

import pytest

from app.checkers.ping import PingChecker, _parse_rtt


class TestParseRtt:
    @pytest.mark.parametrize(
        "out,want",
        [
            ("64 bytes from h: icmp_seq=1 ttl=64 time=0.043 ms", 0.043),
            ("rtt min/avg/max = 1/2/3 ms\n... time=12 ms", 12.0),
            ("time<1.5 ms", 1.5),  # the '<' form some pings emit
        ],
    )
    def test_extracts_first_rtt(self, out, want):
        assert _parse_rtt(out) == want

    @pytest.mark.parametrize("out", ["", "no timing here", "latency: none"])
    def test_returns_none_without_a_match(self, out):
        assert _parse_rtt(out) is None


def test_a_round_trip_of_zero_is_still_measured(monkeypatch):
    out = "64 bytes from h: icmp_seq=1 ttl=64 time=0.0 ms"
    monkeypatch.setattr(
        subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, out, "")
    )
    status, _message, metrics = PingChecker().run({"target": "127.0.0.1"})
    assert (status, metrics) == ("ok", {"ping_rtt_ms": 0.0})


class TestPingTargetHardening:
    def _status(self, target):
        # run() returns (status, message, metrics); a refused target never
        # reaches the subprocess and comes back "unknown".
        return PingChecker().run({"target": target, "timeout": 1})[0]

    def test_empty_target_is_unknown(self):
        assert self._status("") == "unknown"

    @pytest.mark.parametrize(
        "evil",
        [
            "x; rm -rf /",  # shell metacharacters
            "1.1.1.1/32",  # CIDR slash
            "host name",  # space
            "$(whoami)",  # command substitution
            "a" * 254,  # over the 253-char hostname limit
            "-f",  # an option of ping, not a host (R-2139)
            "--help",
            "-i0.2",
            ".host",  # a hostname starts with a letter or a digit
            "host\n",  # $ in match() takes the newline before the end
            "2001:db8::1%eth0",  # a zone index is no address of the target
            "2001:db8::zz",
        ],
    )
    def test_invalid_targets_refused_before_subprocess(self, evil):
        assert self._status(evil) == "unknown"

    @pytest.mark.parametrize("target", ["127.0.0.1", "10.0.0.1", "192.168.1.10"])
    def test_private_targets_are_allowed(self, target, monkeypatch):
        # Monitoring RFC1918 hosts is the product's core use case, so ping does
        # NOT apply the http checker's private/reserved block (admin-only
        # creation, reachability-only signal). Pinned so the guard is not
        # reintroduced by a copy-paste from http.py.
        import subprocess

        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            return subprocess.CompletedProcess(cmd, 0, "1 packets transmitted, 1 received", "")

        monkeypatch.setattr(subprocess, "run", fake_run)
        _status, msg, _ = PingChecker().run({"target": target})
        assert "SSRF" not in msg
        assert seen["cmd"][-1] == target  # the probe really ran against it


def _fake_ping(monkeypatch, stdout="1 packets transmitted, 1 received"):
    import subprocess

    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    return seen


@pytest.mark.parametrize("target", ["2001:db8::1", "::1", "fe80::1", "web-01.example.org"])
def test_hosts_and_ipv6_literals_reach_ping_after_the_end_of_its_options(target, monkeypatch):
    # R-2139: iputils ping takes an IPv6 literal itself; "--" keeps a target from
    # ever being read as an option.
    seen = _fake_ping(monkeypatch)

    status, _, _ = PingChecker().run({"target": target, "timeout": 1})

    assert status == "ok"
    assert seen["cmd"][-2:] == ["--", target]


def test_a_round_trip_of_zero_ms_is_a_metric(monkeypatch):
    # R-2139: 0.0 is a time ping measured, not a missing one.
    _fake_ping(monkeypatch, "64 bytes from 127.0.0.1: icmp_seq=1 ttl=64 time=0.0 ms")

    status, message, metrics = PingChecker().run({"target": "127.0.0.1", "timeout": 1})

    assert (status, message, metrics) == ("ok", "Reachable (0.0 ms)", {"ping_rtt_ms": 0.0})
