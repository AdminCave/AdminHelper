# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Which events run which jobs of ci.yml (R-1339, R-1340, R-1342).

The from-outside stack runs on pull requests as on main: no job of ci.yml skips itself by the
event that started the run. A merge queue starts the workflow with merge_group: its run, like a
push to main, is never cancelled or pushed out, and the public repo guard reads the commits the
group brings on top of main. Which suites a pull request runs, the job changes decides from its
paths (test_ci_changes.py); here the expressions that read its outputs.
"""

import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

_CI = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict:
    return yaml.safe_load(_CI.read_text(encoding="utf-8"))


def _triggers() -> dict:
    # YAML 1.1 reads the bare key on as true.
    return _workflow()[True]


def test_the_stack_job_runs_on_pull_requests():
    assert "pull_request" in _triggers()
    job = _workflow()["jobs"]["integration-stack"]
    assert "if" not in job
    assert job["steps"][-1]["run"] == "bash scripts/tests/integration_stack_test.sh"


def test_no_job_skips_itself_by_event():
    for name, job in _workflow()["jobs"].items():
        assert "github.event_name" not in str(job.get("if", "")), name


def test_a_merge_queue_starts_the_workflow():
    assert _triggers()["merge_group"] == {"types": ["checks_requested"]}


def _namespace(value):
    if isinstance(value, dict):
        return SimpleNamespace(**{k.replace("-", "_"): _namespace(v) for k, v in value.items()})
    return value


def _evaluate(value: str, cancelled: bool = False, **context):
    """Evaluates an expression of ci.yml: ==, !=, &&, ||, !cancelled(), contains, fromJSON, format.

    && and || return one of their operands, as Python's and and or do. A hyphen inside a name
    (needs.changes.outputs.server-legs) becomes an underscore, outside the quoted strings.
    """
    assert value.startswith("${{ ") and value.endswith(" }}"), value
    expression = value[4:-3]
    # Python's not binds looser than a comparison, the expressions' ! tighter: only in front of
    # cancelled(), followed by &&, do both read the same.
    assert "!" not in expression.replace("!=", "").replace("!cancelled() &&", ""), expression
    parts = re.split(r"('[^']*')", expression)
    for i in range(0, len(parts), 2):
        part = parts[i].replace("&&", " and ").replace("||", " or ")
        part = part.replace("!cancelled()", "not cancelled()")
        parts[i] = re.sub(r"(?<=\w)-(?=[A-Za-z_])", "_", part)
    names = {name: _namespace(item) for name, item in context.items()}
    names |= {
        "cancelled": lambda: cancelled,
        "contains": lambda search, item: item in search,
        "fromJSON": json.loads,
        "format": lambda text, *args: text.format(*args),
    }
    return eval("".join(parts), {"__builtins__": {}}, names)


_SHA = "c0ffee" * 6 + "c0ff"


@pytest.mark.parametrize(
    ("event", "ref", "group", "cancels"),
    [
        ("pull_request", "refs/pull/7/merge", "ci-refs/pull/7/merge", True),
        ("push", "refs/heads/main", f"ci-push-{_SHA}", False),
        ("merge_group", "refs/heads/gh-readonly-queue/main/pr-7", f"ci-merge_group-{_SHA}", False),
        ("workflow_dispatch", "refs/heads/feature/x", "ci-refs/heads/feature/x", False),
    ],
)
def test_only_a_pull_request_cancels_and_a_merge_group_has_a_group_of_its_own(
    event, ref, group, cancels
):
    concurrency = _workflow()["concurrency"]
    github = {"event_name": event, "ref": ref, "sha": _SHA}
    assert _evaluate(concurrency["group"], github=github) == group
    assert _evaluate(concurrency["cancel-in-progress"], github=github) is cancels


def _needs(**outputs: str) -> dict:
    return {"changes": {"outputs": {name.replace("_", "-"): v for name, v in outputs.items()}}}


@pytest.mark.parametrize(
    ("legs", "run"),
    [
        ('["3.14"]', ["3.14"]),
        ('["3.14","3.15"]', ["3.14", "3.15"]),
        # The job changes failed and left its outputs empty: both legs, as before R-1340.
        ("", ["3.14", "3.15"]),
    ],
)
def test_the_server_matrix_runs_the_legs_the_changes_name(legs, run):
    matrix = _workflow()["jobs"]["server"]["strategy"]["matrix"]["python-version"]
    assert _evaluate(matrix, needs=_needs(server_legs=legs)) == run


@pytest.mark.parametrize(
    ("server", "legs", "want"),
    [
        ("true", '["3.14"]', {"3.14": True, "3.15": False}),
        ("true", '["3.14","3.15"]', {"3.14": True, "3.15": True}),
        ("false", '["3.14"]', {"3.14": False, "3.15": False}),
        ("", "", {"3.14": True, "3.15": True}),
    ],
)
def test_server_result_checks_a_leg_only_when_the_server_job_ran_it(server, legs, want):
    result = _workflow()["jobs"]["server-result"]
    needs = _needs(server=server, server_legs=legs)
    for leg in result["strategy"]["matrix"]["python-version"]:
        context = {"needs": needs, "matrix": {"python-version": leg}}
        assert _evaluate(result["env"]["WANT"], **context) is want[leg], leg


@pytest.mark.parametrize(("lock", "want"), [("true", True), ("false", False), ("", True)])
def test_the_image_lock_gate_checks_its_shards_unless_the_changes_turned_them_off(lock, want):
    gate = _workflow()["jobs"]["python-lock-server-result"]
    assert _evaluate(gate["env"]["WANT"], needs=_needs(lock_server=lock)) is want


def _git(repo: Path, *args: str) -> str:
    run = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return run.stdout.strip()


# Stands in for review.sh in both trees: the guard wants --range in the base's copy, and the
# log names the copy and what it was asked.
_STUB = """#!/bin/bash
# reads --range
echo "$0 $*" >> "$GUARD_LOG"
echo "sec: clean"
"""


@pytest.fixture
def guard_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts" / "dev").mkdir(parents=True)
    (repo / "scripts" / "dev" / "review.sh").write_text(_STUB)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "change.txt").write_text("queued\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "the group")
    return repo


def _guard_step() -> str:
    job = _workflow()["jobs"]["public-repo-guard"]
    (step,) = (s for s in job["steps"] if s.get("name", "").startswith("review.sh sec over"))
    assert step["env"]["EVENT"] == "${{ github.event_name }}"
    return step["run"]


@pytest.mark.parametrize(
    ("event", "base_ref", "before", "base", "span"),
    [
        ("merge_group", "", "", "origin/main", "origin/main...{sha}"),
        ("pull_request", "main", "", "origin/main", "origin/main...{sha}"),
        ("push", "", "{main}", "{main}", "{main}..{sha}"),
        ("workflow_dispatch", "", "", "origin/main", "origin/main...{sha}"),
    ],
)
def test_the_guard_reads_what_the_event_brings_on_top_of_its_base(
    tmp_path, guard_repo, event, base_ref, before, base, span
):
    sha, main = _git(guard_repo, "rev-parse", "HEAD"), _git(guard_repo, "rev-parse", "origin/main")
    script, log, runner_temp = tmp_path / "step.sh", tmp_path / "guard.log", tmp_path / "runner"
    script.write_text(_guard_step(), encoding="utf-8")
    runner_temp.mkdir()
    run = subprocess.run(
        ["bash", "-e", str(script)],
        cwd=guard_repo,
        env={
            "PATH": "/usr/bin:/bin",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "EVENT": event,
            "BASE_REF": base_ref,
            "BEFORE": before.format(main=main),
            "SHA": sha,
            "RUNNER_TEMP": str(runner_temp),
            "GUARD_LOG": str(log),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, (run.stdout, run.stderr)
    want = f"sec --range {span.format(sha=sha, main=main)}"
    assert log.read_text().splitlines() == [
        f"{runner_temp}/base/scripts/dev/review.sh {want}",
        f"scripts/dev/review.sh {want}",
    ]
    assert _git(runner_temp / "base", "rev-parse", "HEAD") == _git(
        guard_repo, "rev-parse", base.format(main=main)
    )


def test_the_guard_fails_closed_on_a_push_without_before(tmp_path, guard_repo):
    script = tmp_path / "step.sh"
    script.write_text(_guard_step(), encoding="utf-8")
    run = subprocess.run(
        ["bash", "-e", str(script)],
        cwd=guard_repo,
        env={
            "PATH": "/usr/bin:/bin",
            "EVENT": "push",
            "BEFORE": "0" * 40,
            "SHA": _git(guard_repo, "rev-parse", "HEAD"),
            "RUNNER_TEMP": str(tmp_path),
            "GUARD_LOG": str(tmp_path / "guard.log"),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 1, (run.stdout, run.stderr)
    assert "push without a usable 'before'" in run.stdout
    assert not (tmp_path / "guard.log").exists()


# A registry that answers with a 502 now and then (R-2627): pull and build are tried twice.


def test_a_failed_image_build_runs_once_more_and_that_run_decides():
    steps = _workflow()["jobs"]["docker-build"]["steps"]
    builds = [s for s in steps if s.get("uses", "").startswith("docker/build-push-action@")]
    assert len(builds) == 2, builds
    first, second = builds
    assert first["continue-on-error"] is True and "if" not in first
    failed = f"steps.{first['id']}.outcome == 'failure'"
    assert second["if"] == failed
    assert "continue-on-error" not in second
    assert (second["uses"], second["with"]) == (first["uses"], first["with"])
    (pause,) = [s for s in steps if s.get("run", "").startswith("sleep")]
    assert pause["if"] == failed


@pytest.mark.parametrize("failures,rc", [(1, 0), (2, 1)])
def test_an_image_pull_is_tried_twice(tmp_path, failures, rc):
    (step,) = [
        s
        for s in _workflow()["jobs"]["server"]["steps"]
        if s.get("name") == "Pull the base images of the image tests"
    ]
    # The first pulls of every image fail that many times; sleep returns at once.
    stubs = f"""declare -A tried
docker() {{ tried[$2]=$((${{tried[$2]:-0}} + 1)); [ "${{tried[$2]}}" -gt {failures} ]; }}
sleep() {{ :; }}
"""
    run = subprocess.run(
        ["bash", "-e", "-c", stubs + step["run"]],
        cwd=_CI.parents[2],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == rc, (run.stdout, run.stderr)


# nightly.yml (R-1343): the deep checks the pull request CI leaves out.
_NIGHTLY = _CI.with_name("nightly.yml")


def _nightly() -> dict:
    return yaml.safe_load(_NIGHTLY.read_text(encoding="utf-8"))


def test_the_nightly_runs_once_a_day_by_hand_and_on_a_pull_request_that_changes_it_or_the_restore():
    triggers = _nightly()[True]
    assert set(triggers) == {"schedule", "workflow_dispatch", "pull_request"}
    (schedule,) = triggers["schedule"]
    assert re.fullmatch(r"\d+ \d+ \* \* \*", schedule["cron"]), schedule
    assert triggers["pull_request"] == {
        "paths": [
            ".github/workflows/nightly.yml",
            "scripts/backup.sh",
            "scripts/restore.sh",
            "scripts/pg-*.sh",
            "docker-compose*.yml",
            "scripts/tests/backup_restore_test.sh",
            "scripts/tests/lib_e2e_stack.sh",
        ]
    }


def test_the_nightly_reads_the_tree_and_no_secret():
    assert _nightly()["permissions"] == {"contents": "read"}
    assert "secrets." not in _NIGHTLY.read_text(encoding="utf-8")


def test_nothing_in_the_nightly_skips_itself_or_turns_a_failure_green():
    for name, job in _nightly()["jobs"].items():
        assert "if" not in job and "continue-on-error" not in job, name
        for step in job["steps"]:
            assert "if" not in step and "continue-on-error" not in step, (name, step)


def test_the_deep_fuzzing_is_the_ci_job_with_100_examples():
    ci = _workflow()["jobs"]["schemathesis"]
    deep = _nightly()["jobs"]["schemathesis"]
    assert ci["env"]["AH_SCHEMATHESIS_EXAMPLES"] == "0"
    assert deep["env"] == ci["env"] | {"AH_SCHEMATHESIS_EXAMPLES": "100"}
    assert deep["services"] == ci["services"]
    assert deep["runs-on"] == ci["runs-on"]
    (summary,) = (s for s in deep["steps"] if s.get("name") == "Name the commit and the budget")
    assert [s for s in deep["steps"] if s is not summary] == ci["steps"]
    assert deep["steps"].index(summary) < len(deep["steps"]) - 1


def test_the_deep_fuzzing_names_the_commit_and_the_budget_before_it_starts(tmp_path):
    (step,) = (
        s
        for s in _nightly()["jobs"]["schemathesis"]["steps"]
        if s.get("name") == "Name the commit and the budget"
    )
    summary = tmp_path / "summary.md"
    run = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={
            "PATH": "/usr/bin:/bin",
            "GITHUB_SHA": _SHA,
            "AH_SCHEMATHESIS_EXAMPLES": "100",
            "GITHUB_STEP_SUMMARY": str(summary),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, run.stderr
    text = summary.read_text()
    assert f"Commit `{_SHA}`, AH_SCHEMATHESIS_EXAMPLES=100" in text


def test_the_nightly_restore_runs_the_round_trip_where_a_skip_is_red():
    job = _nightly()["jobs"]["backup-restore"]
    # The step's exit is the job's: the script's 75 (a missing precondition) is red here.
    assert job["steps"][-1] == {
        "name": "Backup, total loss, restore",
        "run": "bash scripts/tests/backup_restore_test.sh",
    }


def test_the_windows_job_installs_with_agent_install_ps1_and_proves_each_path():
    # Kevin 2026-11-19: this job is the scenario run of the Windows installer (R-1578).
    job = _workflow()["jobs"]["agent-windows"]
    steps = {step.get("name"): step for step in job["steps"]}
    step = steps["agent-install.ps1 (refuse, install, update)"]
    run = step["run"]
    # Windows PowerShell 5.1, what an administrator has, not pwsh; red is red.
    assert step["shell"] == "powershell"
    assert "continue-on-error" not in step and "continue-on-error" not in job
    assert "Get-Content -Raw scripts\\agent-install.ps1" in run
    # Plain http only on the loopback address the script accepts it on.
    assert '$env:AH_DL_BASE = "http://127.0.0.1:8765"' in run
    for proof in (
        'Assert-Refused "tampered SHA256SUMS" "does not match SHA256SUMS"',
        # The reason is checked, so a download error does not pass for a refusal.
        'if (-not "$_".Contains($Expect)) { throw',
        # Run 44517506477: a tamper that changed nothing passed for a refusal test.
        'throw "the tampered SHA256SUMS equals the real one"',
        "& $install\n",
        "& $install -Version 0.0.0-ci",
    ):
        assert proof in run, proof
    # The release it serves carries the frpc the agent pins, checked against the pin.
    release = steps["Release for agent-install.ps1"]["run"]
    assert 'echo "${FRP_SHA256_WINDOWS_AMD64}  $RUNNER_TEMP/frpc.zip" | sha256sum -c -' in release


def test_no_step_of_the_windows_job_can_be_skipped_or_tolerated():
    # R-2290: the checks above read the text of a step; a step-level `if` (even `${{ false }}`)
    # or continue-on-error leaves that text in place while the step does not run or cannot fail
    # the job. Only the job itself is conditional (the changed paths).
    job = _workflow()["jobs"]["agent-windows"]
    skippable = [
        step.get("name") or step.get("uses")
        for step in job["steps"]
        if "if" in step or "continue-on-error" in step
    ]
    assert skippable == []


def test_the_windows_job_proves_frpc_runs_as_a_child_of_the_service():
    # R-1580: the installed service syncs a config with one tunnel and starts frpc.exe itself.
    job = _workflow()["jobs"]["agent-windows"]
    names = [step.get("name") for step in job["steps"]]
    steps = {step.get("name"): step for step in job["steps"]}
    install = "agent-install.ps1 (refuse, install, update)"
    setup = "Identity and frpc config for the sync"
    check = "frpc under the service (restart, stop, start, uninstall)"
    # It works on the service the installer left; the uninstall comes only after it.
    assert names.index(install) < names.index(setup) < names.index(check)
    assert "service uninstall" not in steps[install]["run"]
    prep = steps[setup]["run"]
    # The generator's form, or checkServerConfig refuses it; a tunnel, or the sync stops frpc.
    for line in (
        "'[transport.tls]' 'enable = true'",
        "'trustedCaFile = \"/etc/adminhelper/identity/ca.crt\"'",
        "'certFile = \"/etc/adminhelper/identity/agent.crt\"'",
        "'keyFile = \"/etc/adminhelper/identity/agent.key\"'",
        "'[[proxies]]'",
    ):
        assert line in prep, line
    # The hash the agent checks the delivered text against.
    assert '"$(sha256sum frpc.toml | cut -c1-64)"' in prep
    assert "subjectAltName=IP:127.0.0.1" in prep
    # The agent takes the sync server's leaf only from the access intermediate (verifyGatewayIssuer),
    # and the server, like the gateway, wants the agent's client certificate.
    assert 'issue access "AdminHelper Access Intermediate ci" root' in prep
    assert "issue server server access" in prep
    assert "ctx.verify_mode = ssl.CERT_REQUIRED" in prep
    step = steps[check]
    run = step["run"]
    assert step["shell"] == "powershell"
    assert "continue-on-error" not in step and "continue-on-error" not in job
    for proof in (
        '"ADMINHELPER_URL=https://127.0.0.1:8766"',
        # The child of the service process, not any frpc.exe on the runner.
        "$_.ParentProcessId -eq $Parent",
        # A function returns one process unrolled; .Count only counts it inside @() at the caller.
        "$kid = @(Get-FrpcOf $svcPid)",
        "$now = @(Get-FrpcOf $svcPid)",
        # The same process three times: a frpc in the restart backoff does not pass.
        "$now[0].ProcessId -ne $frpcPid",
        'Restart-Service AdminHelper-Agent\nAssert-FrpcChild "after the restart"',
        'Stop-Service AdminHelper-Agent\nAssert-NoFrpc "after Stop-Service"',
        'Start-Service AdminHelper-Agent\nAssert-FrpcChild "after Start-Service"',
        "service uninstall --purge",
        'Assert-NoFrpc "after the uninstall"',
    ):
        assert proof in run, proof


# Hardening after zizmor 1.32 (R-1556), over every workflow of the repo.
_WORKFLOWS = sorted(_CI.parent.glob("*.yml"))


def _steps():
    for path in _WORKFLOWS:
        for job_name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            for step in job.get("steps", []):
                yield f"{path.name}:{job_name}", step


def test_only_the_signing_step_of_the_release_sees_the_pkg_signing_key():
    """pkg is built from outside sources and frpc fetched in a job of their own that names no
    secret (R-1787): a job that names one gets its value on its runner. Whether the key is set is
    checked in a job of its own with nothing else in it. The release job installs nothing before
    it signs, checks the archive against the tool job's output and gives the key only to the
    step that signs."""
    jobs = yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"]
    check, tool, release = jobs["pkg-signing-key"], jobs["freebsd-pkg-tool"], jobs["release"]

    assert check["permissions"] == {}
    [only] = check["steps"]
    assert set(only) == {"name", "env", "run"}
    assert only["env"] == {"HAS_PKG_REPO_SIGNING_KEY": "${{ secrets.PKG_REPO_SIGNING_KEY != '' }}"}
    assert tool["needs"] == "pkg-signing-key"
    assert tool["permissions"] == {"contents": "read"}
    assert "secrets." not in str(tool) and "env" not in tool
    builder = next(
        s for s in tool["steps"] if s.get("name") == "Build the pkg tool and fetch the FreeBSD frpc"
    )
    assert '--bundle-libs "$RUNNER_TEMP/pkg-tool"' in builder["run"]
    assert "frp_${FRP_VERSION}_freebsd_amd64" in builder["run"]
    assert "sha256sum -c" in builder["run"]
    assert tool["outputs"] == {"sha256": "${{ steps.pack.outputs.sha256 }}"}
    pack = next(s for s in tool["steps"] if s.get("id") == "pack")
    assert "tar czf pkg-tool.tar.gz" in pack["run"] and "$GITHUB_OUTPUT" in pack["run"]

    assert "freebsd-pkg-tool" in release["needs"]
    assert "needs.freebsd-pkg-tool.result == 'success'" in release["if"]
    steps = release["steps"]
    holders = [
        s
        for s in steps
        if "PKG_REPO_SIGNING_KEY" in str(s.get("env") or {}) + str(s.get("with") or {})
    ]
    assert [s["name"] for s in holders] == [
        "Build signed FreeBSD pkg repo (agent + OPNsense plugin)"
    ]
    signer = holders[0]["run"]
    assert "build-pkg-tool.sh" not in signer and "curl " not in signer
    assert 'LD_LIBRARY_PATH="$RUNNER_TEMP/pkg-tool/lib"' in signer
    assert "$RUNNER_TEMP/pkg-tool/sbin" in signer and 'FRP_DIR="$RUNNER_TEMP/frp-freebsd"' in signer
    names = [s.get("name") for s in steps]
    # Nothing is installed before pkg signs, nor after: the other signing steps run in the image of
    # the job signing-tools (R-1836).
    assert [s for s in steps if "apt-get" in s.get("run", "")] == []
    take = steps[names.index("Take the pkg tool")]
    assert take["env"] == {"PKG_TOOL_SHA256": "${{ needs.freebsd-pkg-tool.outputs.sha256 }}"}
    run = take["run"]
    assert (
        run.index("sha256sum -c") < run.index("tar xzf")
        and "rmdir artifacts/freebsd-pkg-tool" in run
    )
    assert names.index("Take the pkg tool") < names.index("Flatten and checksum")
    assert names.index("Take the pkg tool") < names.index(holders[0]["name"])


_TREE_DIGEST = _CI.parents[2] / "scripts" / "release" / "tree-digest.sh"
_DIGESTED = {
    "desktop-linux": "dist",
    "agent": "dist",
    "desktop-windows": "dist",
    "image-pins": "pins",
}


def _tree_digest(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(_TREE_DIGEST), str(path)], capture_output=True, text=True, check=False
    )


def test_the_tree_digest_follows_names_and_bytes_and_refuses_an_empty_tree(tmp_path):
    tree = tmp_path / "a"
    (tree / "sub").mkdir(parents=True)
    (tree / "x.deb").write_bytes(b"deb")
    (tree / "sub" / "IMAGES").write_bytes(b"pins\n")
    first = _tree_digest(tree)
    assert first.returncode == 0, first.stderr
    digest = first.stdout.strip()
    assert re.fullmatch(r"[0-9a-f]{64}", digest)

    # The same files elsewhere give the same digest: the release job recomputes it over the
    # download, under another directory than the upload.
    copy = tmp_path / "b"
    (copy / "sub").mkdir(parents=True)
    (copy / "sub" / "IMAGES").write_bytes(b"pins\n")
    (copy / "x.deb").write_bytes(b"deb")
    assert _tree_digest(copy).stdout.strip() == digest

    (copy / "x.deb").write_bytes(b"deb!")
    assert _tree_digest(copy).stdout.strip() != digest
    (copy / "x.deb").write_bytes(b"deb")
    (copy / "x.deb").rename(copy / "y.deb")
    assert _tree_digest(copy).stdout.strip() != digest
    (copy / "y.deb").rename(copy / "x.deb")
    (copy / "extra").write_bytes(b"")
    assert _tree_digest(copy).stdout.strip() != digest

    empty = tmp_path / "empty"
    empty.mkdir()
    for refused in (empty, tmp_path / "missing"):
        run = _tree_digest(refused)
        assert run.returncode != 0 and run.stdout == "", refused


def test_the_tree_digest_refuses_a_path_its_list_cannot_hold(tmp_path):
    """One line per file is only unambiguous while no path holds a line break: a name could
    otherwise carry the lines of other files, and another tree would give the same digest."""
    honest = tmp_path / "honest"
    honest.mkdir()
    (honest / "agent.exe").write_bytes(b"A")
    (honest / "frpc.exe").write_bytes(b"F")
    assert _tree_digest(honest).returncode == 0
    f_sum = hashlib.sha256(b"F").hexdigest()
    forged = tmp_path / "forged"
    (forged / f"agent.exe\n{f_sum}  .").mkdir(parents=True)
    (forged / f"agent.exe\n{f_sum}  ." / "frpc.exe").write_bytes(b"A")
    for name in ("a\nb", "a\rb"):
        tree = tmp_path / f"t{len(name)}{ord(name[1])}"
        tree.mkdir()
        (tree / name).write_bytes(b"x")
        run = _tree_digest(tree)
        assert run.returncode != 0 and run.stdout == "", repr(name)
    run = _tree_digest(forged)
    assert run.returncode != 0 and run.stdout == "", run.stdout


def test_the_tree_digest_checks_line_breaks_with_values_set_outside_its_list():
    """Git Bash (Cygwin bash 5.3) reads $'\\r' inside a command substitution as an empty
    string: *$'\\r'* then matches every path, and the Windows job refused its own fixture
    (probe runs on the runner). The check uses variables set before the substitution."""
    text = _TREE_DIGEST.read_text()
    start = text.index('list="$(')
    end = text.index('done)"', start)
    assert "$'" not in text[start:end], text[start:end]
    assert "nl=$'\\n'" in text[:start] and "cr=$'\\r'" in text[:start]
    assert '*"$nl"* | *"$cr"*' in text[start:end]


def test_the_windows_job_computes_the_tree_digest_the_linux_side_does(tmp_path):
    """desktop-windows digests its upload under Git Bash (release.yml); agent-windows runs the
    same script there over a fixed tree and compares it with the digest Linux gives, which is
    this test running that step here."""
    steps = _workflow()["jobs"]["agent-windows"]["steps"]
    (step,) = [s for s in steps if s.get("name") == "Tree digest as the release computes it"]
    assert step["shell"] == "bash"
    assert "tr -d '\\r' < scripts/release/tree-digest.sh | bash -s --" in step["run"]
    expected = step["env"]["TREE_DIGEST_EXPECTED"]
    assert re.fullmatch(r"[0-9a-f]{64}", expected)
    root = _CI.parents[2]
    for value, ok in ((expected, True), ("0" * 64, False)):
        env = {
            **os.environ,
            "RUNNER_TEMP": str(tmp_path / value[:4]),
            "TREE_DIGEST_EXPECTED": value,
        }
        run = subprocess.run(
            ["bash", "-c", step["run"]],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (run.returncode == 0) is ok, run.stderr


def test_each_payload_job_reports_the_digest_of_what_it_uploads():
    """The release job signs what it downloads; each artifact it takes carries the digest its
    own job computed over the upload directory, so a replaced artifact fails the check (R-1839)."""
    jobs = yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"]
    for name, folder in _DIGESTED.items():
        job = jobs[name]
        # The best-effort Windows job reports through a step after its upload (R-1871).
        reporter = "report" if name == "desktop-windows" else "digest"
        assert job["outputs"] == {"sha256": f"${{{{ steps.{reporter}.outputs.sha256 }}}}"}, name
        steps = job["steps"]
        ids = [s.get("id") for s in steps]
        digest = steps[ids.index("digest")]
        assert f"tree-digest.sh | bash -s -- {folder})" in digest["run"] or (
            f'sum="$(bash scripts/release/tree-digest.sh {folder})"' in digest["run"]
        ), name
        # A failing digest must fail the step, not write an empty output.
        assert 'echo "sha256=$sum" >> "$GITHUB_OUTPUT"' in digest["run"], name
        assert "set -euo pipefail" in digest["run"], name
        [upload] = [
            i
            for i, s in enumerate(steps)
            if s.get("uses", "").startswith("actions/upload-artifact@")
            and s["with"]["name"] == name
        ]
        assert ids.index("digest") < upload, name
        assert steps[upload]["with"]["path"].rstrip("/").split("/")[0] == folder, name
    windows = jobs["desktop-windows"]["steps"]
    digest = next(s for s in windows if s.get("id") == "digest")
    # Best-effort job: the digest runs after a failed install check too, CRLF-safe, and only
    # when there is an MSI to vouch for.
    assert digest["if"] == "always()" and digest["shell"] == "bash"
    assert "tr -d '\\r' < scripts/release/tree-digest.sh" in digest["run"]
    assert "compgen -G 'dist/*'" in digest["run"]
    # A digest is reported only for an upload that exists, so a failed upload leaves the
    # output empty and the release skips the MSI instead of failing on its download.
    ids = [s.get("id") for s in windows]
    upload, report = windows[ids.index("upload")], windows[ids.index("report")]
    assert upload["with"]["name"] == "desktop-windows"
    assert ids.index("digest") < ids.index("upload") < ids.index("report")
    assert report["if"] == "${{ always() && steps.upload.outcome == 'success' }}"
    assert report["env"] == {"SUM": "${{ steps.digest.outputs.sha256 }}"}
    assert "${{" not in report["run"] and "set -euo pipefail" in report["run"]
    assert 'echo "sha256=$SUM" >> "$GITHUB_OUTPUT"' in report["run"]


def test_the_release_downloads_each_artifact_by_name_and_checks_it_before_it_signs():
    jobs = yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"]
    steps = jobs["release"]["steps"]
    downloads = [
        (i, s)
        for i, s in enumerate(steps)
        if s.get("uses", "").startswith("actions/download-artifact@")
    ]
    # No download without a name: it would take any artifact of the run, the MSI log included.
    assert all("name" in s["with"] for _, s in downloads)
    by_name = {s["with"]["name"]: (i, s) for i, s in downloads}
    assert set(by_name) == {*_DIGESTED, "freebsd-pkg-tool", "signing-tools"}
    # The signing tools image is no asset and lands outside artifacts/ (its own test).
    for name, (_, step) in by_name.items():
        if name != "signing-tools":
            assert step["with"]["path"] == f"artifacts/{name}", name
    assert (
        by_name["desktop-windows"][1]["if"] == "${{ needs.desktop-windows.outputs.sha256 != '' }}"
    )
    assert all("if" not in s for n, (_, s) in by_name.items() if n != "desktop-windows")

    names = [s.get("name") for s in steps]
    at = names.index("Check every artifact against the digest of its job")
    check = steps[at]
    assert check["env"] == {
        f"{name.upper().replace('-', '_')}_SHA256": f"${{{{ needs.{name}.outputs.sha256 }}}}"
        for name in _DIGESTED
    }
    run = check["run"]
    assert 'bash scripts/release/tree-digest.sh "artifacts/$1"' in run
    for name in ("desktop-linux", "agent", "image-pins"):
        assert f'\n{"check " + name} "$' in run, name
    # The best-effort MSI is checked whenever its job reported one.
    assert 'if [ -n "$DESKTOP_WINDOWS_SHA256" ]; then\n  check desktop-windows' in run
    assert max(i for i, _ in downloads) < at
    for later in (
        "Take the image pins",
        "Flatten and checksum",
        "Build signed FreeBSD pkg repo (agent + OPNsense plugin)",
        "Build signed Windows update set",
        "Build signed agent repo (apt + rpm)",
        "Sign SHA256SUMS (minisign)",
    ):
        assert at < names.index(later), later
    flatten = steps[names.index("Flatten and checksum")]["run"]
    assert "desktop-windows-msi-log" not in flatten and "-not -name '*.log'" in flatten


def test_the_digest_check_fails_on_a_replaced_artifact(tmp_path):
    # The check step itself, run on a download that differs from what the job reported.
    steps = yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"][
        "release"
    ]["steps"]
    run = next(
        s for s in steps if s.get("name") == "Check every artifact against the digest of its job"
    )["run"]
    for name in _DIGESTED:
        (tmp_path / "artifacts" / name).mkdir(parents=True)
        (tmp_path / "artifacts" / name / "f").write_bytes(name.encode())
    (tmp_path / "scripts" / "release").mkdir(parents=True)
    (tmp_path / "scripts" / "release" / "tree-digest.sh").write_bytes(_TREE_DIGEST.read_bytes())

    def digest(name: str) -> str:
        return _tree_digest(tmp_path / "artifacts" / name).stdout.strip()

    env = {f"{n.upper().replace('-', '_')}_SHA256": digest(n) for n in _DIGESTED}

    def check(**override: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-c", run],
            cwd=tmp_path,
            env={"PATH": "/usr/bin:/bin", **env, **override},
            capture_output=True,
            text=True,
            check=False,
        )

    ok = check()
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert ok.stdout.count("ok: ") == 4
    assert check(DESKTOP_WINDOWS_SHA256="").returncode == 0
    assert check(AGENT_SHA256="").returncode != 0
    (tmp_path / "artifacts" / "agent" / "f").write_bytes(b"replaced")
    bad = check()
    assert bad.returncode != 0 and "artifact agent" in bad.stdout


def test_flatten_refuses_to_replace_an_asset(tmp_path):
    # A job vouches only for its own upload: a file named like a bundle built in the release
    # job, or like a file of another artifact, must fail the draft instead of replacing it, and
    # the best-effort Windows job may add nothing but its MSI.
    steps = yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"][
        "release"
    ]["steps"]
    run = next(s for s in steps if s.get("name") == "Flatten and checksum")["run"]

    def flatten(files: dict[str, bytes]) -> subprocess.CompletedProcess:
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        (root / "release").mkdir(parents=True)
        (root / "release" / "adminhelper-runtime-v1.0.0.tar.gz").write_bytes(b"bundle")
        for rel, data in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        return subprocess.run(
            ["bash", "-c", run],
            cwd=root,
            env={**os.environ, "TMPDIR": str(root)},
            capture_output=True,
            text=True,
            check=False,
        )

    ok = flatten(
        {
            "artifacts/agent/adminhelper-agent_1.0.0_amd64.deb": b"deb",
            "artifacts/desktop-windows/AdminHelper_1.0.0_x64_en-US.msi": b"msi",
        }
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "adminhelper-agent_1.0.0_amd64.deb" in (ok.stdout)
    for refused in (
        {"artifacts/desktop-windows/adminhelper-runtime-v1.0.0.tar.gz": b"other"},
        {"artifacts/agent/sub/adminhelper-runtime-v1.0.0.tar.gz": b"other"},
        {"artifacts/agent/a.bin": b"1", "artifacts/desktop-linux/a.bin": b"2"},
        {"artifacts/desktop-windows/extra.exe": b"exe"},
    ):
        bad = flatten(refused)
        assert bad.returncode != 0, refused
    # find fails without artifacts/: the step must stop, not checksum an empty set (R-1870).
    root = tmp_path / "no-artifacts"
    (root / "release").mkdir(parents=True)
    missing = subprocess.run(
        ["bash", "-c", run],
        cwd=root,
        env={**os.environ, "TMPDIR": str(root)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing.returncode != 0, missing.stdout + missing.stderr
    assert not (root / "release" / "SHA256SUMS").exists()


def test_the_draft_gets_exactly_the_checksummed_assets(tmp_path):
    """files: release/* takes whatever lies in release/ (R-1873)."""
    steps = yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"][
        "release"
    ]["steps"]
    names = [s.get("name") for s in steps]
    check = names.index("Check the release assets against SHA256SUMS")
    assert names[check + 1] == "Create draft release"
    assert names[check - 1] == "Sign SHA256SUMS (minisign)"
    run = steps[check]["run"]

    def assets(change) -> subprocess.CompletedProcess:
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        release = root / "release"
        release.mkdir(parents=True)
        for name in ("adminhelper-agent_1.0.0_amd64.deb", "AdminHelper 1.0.0.msi"):
            (release / name).write_bytes(name.encode())
        subprocess.run("sha256sum * > SHA256SUMS", shell=True, cwd=release, check=True)
        (release / "SHA256SUMS.minisig").write_bytes(b"sig")
        change(release)
        return subprocess.run(
            ["bash", "-c", run],
            cwd=root,
            env={**os.environ, "TMPDIR": str(root)},
            capture_output=True,
            text=True,
            check=False,
        )

    ok = assets(lambda release: None)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    for change in (
        lambda release: (release / "late.txt").write_bytes(b"late"),
        lambda release: (release / "AdminHelper 1.0.0.msi").unlink(),
        lambda release: (release / "SHA256SUMS.minisig").unlink(),
        lambda release: (release / "adminhelper-agent_1.0.0_amd64.deb").write_bytes(b"other"),
        lambda release: (release / "sub").mkdir(),
    ):
        bad = assets(change)
        assert bad.returncode != 0, bad.stdout + bad.stderr


def test_the_pr_ci_runs_the_bundled_pkg_in_a_bare_pinned_ubuntu():
    # The release job installs nothing, so the bundle must carry every library pkg loads (R-1787).
    steps = _workflow()["jobs"]["pkg-repo"]["steps"]
    names = [s.get("name") for s in steps]
    probe = steps[names.index("Run the bundled pkg without its build dependencies")]["run"]
    assert '--bundle-libs "$HOME/pkg-tool"' in probe
    assert re.search(r"ubuntu:26\.04@sha256:[0-9a-f]{64}", probe)
    assert "LD_LIBRARY_PATH=/opt/pkg-tool/lib" in probe and "pkg --version" in probe
    assert names.index("Build pkg from source") < names.index(
        "Run the bundled pkg without its build dependencies"
    )


_SIGNING_TOOLS = _CI.parents[2] / "scripts" / "release" / "signing-tools.Dockerfile"
_BUILD_IMAGE = (
    "docker build -t adminhelper-signing-tools - < scripts/release/signing-tools.Dockerfile"
)
_CONFINED = "--network none --cap-drop ALL --security-opt no-new-privileges"
# The steps of the release job that sign in the image, and the keys each of them gets.
_SIGNED_IN_IMAGE = {
    "Build signed Windows update set": {"MINISIGN_SECRET_KEY"},
    "Build signed agent repo (apt + rpm)": {"REPO_GPG_PRIVATE_KEY"},
    "Sign SHA256SUMS (minisign)": {"MINISIGN_SECRET_KEY"},
}
# The script each signing step runs in the image, a file of the checkout (R-1874).
_SIGNING_SCRIPTS = {
    "Build signed Windows update set": "sign-windows-update-set.sh",
    "Build signed agent repo (apt + rpm)": "sign-agent-repo.sh",
    "Sign SHA256SUMS (minisign)": "sign-sha256sums.sh",
}


def _release_jobs() -> dict:
    return yaml.safe_load(_CI.with_name("release.yml").read_text(encoding="utf-8"))["jobs"]


def test_the_signing_tools_image_is_built_without_a_secret_and_checked_before_it_loads():
    """The job that holds the signing keys installs nothing (R-1836): its tools come as an image
    from a job that names no secret, and the archive must match that job's SHA-256 before docker
    loads it."""
    jobs = _release_jobs()
    job = jobs["signing-tools"]
    assert job["permissions"] == {"contents": "read"}
    assert "secrets." not in yaml.safe_dump(job), job
    assert job["outputs"] == {"sha256": "${{ steps.pack.outputs.sha256 }}"}
    # release.yml restores no cache (R-1288): cache_settings.sh checks build-push-action steps
    # only, a docker build in a run: step fails the ops job.
    (build,) = [
        s for s in job["steps"] if s.get("uses", "").startswith("docker/build-push-action@")
    ]
    assert build["with"] == {
        "context": "${{ runner.temp }}/empty",
        "file": "scripts/release/signing-tools.Dockerfile",
        "tags": "adminhelper-signing-tools",
        "load": True,
        "push": False,
        "no-cache": True,
    }
    pack = next(s for s in job["steps"] if s.get("id") == "pack")["run"]
    assert "docker build" not in pack
    assert job["steps"].index(build) < [s.get("id") for s in job["steps"]].index("pack")
    assert pack.index("docker save -o image/signing-tools.tar") < pack.index("$GITHUB_OUTPUT")
    (upload,) = [
        s for s in job["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")
    ]
    assert upload["with"]["name"] == "signing-tools"
    assert upload["with"]["path"] == "image/signing-tools.tar"

    release = jobs["release"]
    assert "signing-tools" in release["needs"]
    assert "needs.signing-tools.result == 'success'" in release["if"]
    steps = release["steps"]
    names = [s.get("name") for s in steps]
    (download,) = [s for s in steps if (s.get("with") or {}).get("name") == "signing-tools"]
    # Outside artifacts/: "Flatten and checksum" would publish the image as an asset.
    assert download["with"]["path"] == "${{ runner.temp }}/signing-tools"
    take = steps[names.index("Take the signing tools image")]
    assert take["env"] == {"SIGNING_TOOLS_SHA256": "${{ needs.signing-tools.outputs.sha256 }}"}
    run = take["run"]
    assert '[ -n "$SIGNING_TOOLS_SHA256" ]' in run
    assert run.index("sha256sum -c") < run.index("docker load")
    assert names.index("Take the signing tools image") < min(map(names.index, _SIGNED_IN_IMAGE))
    assert [s.get("name") for s in steps if "apt-get" in s.get("run", "")] == []


def test_the_release_signs_in_the_image_without_network_and_hands_each_key_only_to_its_step():
    steps = _release_jobs()["release"]["steps"]
    for secret in ("MINISIGN_SECRET_KEY", "REPO_GPG_PRIVATE_KEY"):
        holders = {s["name"] for s in steps if secret in yaml.safe_dump(s)}
        assert holders == {n for n, keys in _SIGNED_IN_IMAGE.items() if secret in keys}, secret
    for name, keys in _SIGNED_IN_IMAGE.items():
        step = next(s for s in steps if s.get("name") == name)
        assert set(step["env"]) == keys, name
        head = step["run"]
        script = _SIGNING_SCRIPTS[name]
        # One container running the step's script from the checkout: the loaded image only,
        # no stdin, no network, no capabilities, no setuid, the runner's user, and each key
        # only as a variable of its own.
        assert head.count("docker run") == 1, name
        assert f"docker run --rm --pull never {_CONFINED}" in head, name
        assert " -i " not in head and "bash -s" not in head and "<<" not in head, name
        assert '--user "$(id -u):$(id -g)" -e HOME=/tmp' in head, name
        # The scripts it runs, the apps they call and the repository's git directory read-only:
        # a signing step cannot change the code a later one runs, nor the git config that
        # git commands on the host read after it (R-1901).
        assert (
            '-v "$GITHUB_WORKSPACE:/work" -v "$GITHUB_WORKSPACE/scripts:/work/scripts:ro" \\\n'
            '  -v "$GITHUB_WORKSPACE/apps:/work/apps:ro" -v "$GITHUB_WORKSPACE/.git:/work/.git:ro" -w /work adminhelper-signing-tools \\\n'
        ) in head, name
        assert head.rstrip().endswith(f"bash scripts/release/{script}"), name
        body = (_CI.parents[2] / "scripts" / "release" / script).read_text(encoding="utf-8")
        for key in keys:
            assert f"-e {key} " in head, name
            # The empty-key check runs outside, before the container starts.
            assert head.index(f'[ -z "${{{key}:-}}" ]') < head.index("docker run"), name
        assert body.startswith("#!/usr/bin/env bash\n"), name
        # REUSE-IgnoreStart
        assert "SPDX-License-Identifier: GPL-3.0-or-later" in body, name
        # REUSE-IgnoreEnd
        code = [line for line in body.splitlines() if line and not line.startswith("#")]
        assert code[0] == "set -euo pipefail", name
        assert "docker" not in body and "sudo" not in body, name
        # A key file only below a fresh mktemp directory, which is in the container's /tmp.
        assert 'KEYDIR="$(mktemp -d)"' in body or 'GNUPGHOME="$(mktemp -d)"' in body, name
        assert "> minisign.key" not in body, name


def test_the_pr_ci_signs_in_the_same_image_under_the_same_flags():
    """A tool missing from the image fails on the PR, not at the tag (R-1836)."""
    dockerfile = _SIGNING_TOOLS.read_text(encoding="utf-8")
    (base,) = re.findall(r"^FROM (\S+)$", dockerfile, re.MULTILINE)
    assert re.fullmatch(r"ubuntu:26\.04@sha256:[0-9a-f]{64}", base), base
    for package in ("minisign", "dpkg-dev", "apt-utils", "createrepo-c", "rpm", "gnupg"):
        assert re.search(rf"\s{re.escape(package)}\s", dockerfile), package
    steps = _workflow()["jobs"]["pkg-repo"]["steps"]
    names = [s.get("name") for s in steps]
    # The same pinned Ubuntu the bundled pkg is proven in.
    assert base in steps[names.index("Run the bundled pkg without its build dependencies")]["run"]
    sign = steps[names.index("Sign in the signing tools image, as the release does")]["run"]
    assert _BUILD_IMAGE in sign and f"docker run --rm {_CONFINED}" in sign
    assert '--user "$(id -u):$(id -g)" -e HOME=/tmp -e AH_REPO_TEST_NATIVE=1' in sign
    assert (
        "bash scripts/tests/repo_build_test.sh && bash scripts/tests/windows_update_set_test.sh"
    ) in sign


def _image_install(tmp_path: Path, failing_updates: int) -> tuple[subprocess.CompletedProcess, str]:
    """The RUN of signing-tools.Dockerfile under stubs: apt-get update fails its first
    failing_updates calls, as with an unreachable archive; sleep and rm only log."""
    lines = _SIGNING_TOOLS.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("RUN "))
    run = []
    for line in lines[start:]:
        run.append(line.removesuffix("\\"))
        if not line.endswith("\\"):
            break
    # Docker joins the continued lines into one shell line.
    script = " ".join(run).removeprefix("RUN ")
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir(parents=True)
    stubs = {
        "apt-get": (
            'echo "apt-get $*" >> "$LOG"\n'
            'case " $* " in *" update "*)\n'
            '  n=$(($(cat "$COUNT" 2>/dev/null || echo 0) + 1)); echo "$n" > "$COUNT"\n'
            '  [ "$n" -gt "$FAILING" ] || exit 100 ;;\n'
            "esac\n"
        ),
        "sleep": 'echo "sleep $*" >> "$LOG"\n',
        "rm": 'echo "rm $*" >> "$LOG"\n',
    }
    for name, body in stubs.items():
        (bin_dir / name).write_text("#!/bin/sh\n" + body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    done = subprocess.run(
        # -f: the rm stub logs the glob instead of the host's apt lists.
        ["sh", "-f", "-c", script],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "LOG": str(log),
            "COUNT": str(tmp_path / "count"),
            "FAILING": str(failing_updates),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done, log.read_text(encoding="utf-8") if log.exists() else ""


def test_the_signing_tools_image_retries_the_whole_apt_run_after_an_outage(tmp_path):
    """An unreachable archive left apt-get update with warnings and exit 0, and install found no
    package (R-1891): update must fail on a missing index, and update plus install run again."""
    done, calls = _image_install(tmp_path / "flaky", failing_updates=2)
    assert done.returncode == 0, done.stdout + done.stderr
    updates = [c for c in calls.splitlines() if c.startswith("apt-get") and " update" in c]
    installs = [c for c in calls.splitlines() if c.startswith("apt-get") and " install " in c]
    assert len(updates) == 3 and len(installs) == 1, calls
    assert all("--error-on=any" in c for c in updates), calls
    sleeps = [c for c in calls.splitlines() if c.startswith("sleep")]
    assert len(sleeps) == 2, calls
    assert calls.rstrip().splitlines()[-1] == "rm -rf /var/lib/apt/lists/*", calls

    done, calls = _image_install(tmp_path / "down", failing_updates=99)
    assert done.returncode != 0, calls
    assert sum(1 for c in calls.splitlines() if " update" in c) == 4, calls
    assert " install " not in calls, calls


def test_every_workflow_is_seen():
    assert {p.name for p in _WORKFLOWS} >= {
        "ci.yml",
        "audit.yml",
        "docker.yml",
        "nightly.yml",
        "release.yml",
    }


def test_no_checkout_leaves_the_token_in_the_git_config():
    checkouts = [
        (where, s) for where, s in _steps() if s.get("uses", "").startswith("actions/checkout@")
    ]
    assert checkouts
    for where, step in checkouts:
        assert (step.get("with") or {}).get("persist-credentials") is False, where


_CONTEXTS = "github|env|vars|job|jobs|steps|runner|secrets|strategy|matrix|needs|inputs"


def _run_contexts(run: str) -> list[tuple[str, set[str]]]:
    """Each ${{ }} in a run: script with the contexts it reads; string literals do not count."""
    found = []
    for expr in re.findall(r"\$\{\{(.*?)\}\}", run, re.DOTALL):
        code = re.sub(r"'(?:[^']|'')*'", "''", expr)
        names = re.findall(rf"(?<![\w.-])({_CONTEXTS})(?![\w-])", code, re.IGNORECASE)
        found.append((expr, {n.lower() for n in names}))
    return found


def test_run_contexts_sees_every_context_of_an_expression():
    run = (
        "echo ${{ matrix.os }}\n"
        "echo ${{ matrix.x || github.head_ref }}\n"
        "echo ${{\n  github.base_ref\n}}\n"
        "echo ${{ format('matrix.{0}', env.X) }}\n"
        "echo ${{ 1 }}\n"
        "echo ${{ matrix.os || toJSON(github) }}\n"
        "echo ${{ (github).head_ref }}\n"
        "echo ${{ matrix.os || GITHUB.head_ref }}\n"
    )
    assert [ctx for _, ctx in _run_contexts(run)] == [
        {"matrix"},
        {"matrix", "github"},
        {"github"},
        {"env"},
        set(),
        {"matrix", "github"},
        {"github"},
        {"matrix", "github"},
    ]


def test_no_run_block_expands_a_context_other_than_the_matrix():
    # A template in run: is pasted into the script before the shell sees it; a branch name
    # (github.base_ref, github.head_ref) could carry shell code. Such values go through env:.
    for where, step in _steps():
        for expr, contexts in _run_contexts(step.get("run", "")):
            assert contexts == {"matrix"}, (where, expr)


def test_docker_grants_package_and_oidc_writes_only_to_the_jobs_that_need_them():
    docker = yaml.safe_load(_CI.with_name("docker.yml").read_text(encoding="utf-8"))
    assert docker["permissions"] == {"contents": "read"}
    assert docker["jobs"]["build"]["permissions"] == {
        "contents": "read",
        "packages": "write",
        "id-token": "write",
    }


# Stands in for cosign: each subcommand fails as often as <SUBCOMMAND>_FAILS says, with the
# error GitHub's token endpoint gave on main@8f1d8a607 (R-1902), then succeeds. Logs each call.
_COSIGN_STUB = """#!/bin/bash
echo "cosign $1" >> "$STUB_LOG"
count="$STUB_DIR/$1.count"
n=$(( $(cat "$count" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$count"
fails="${1^^}_FAILS"
if [ "$n" -le "${!fails:-0}" ]; then
  echo "Error: identity token request to provider github-actions failed with status 503" >&2
  exit 1
fi
"""
_SLEEP_STUB = '#!/bin/bash\necho "sleep $*" >> "$STUB_LOG"\n'


def _run_sign_step(tmp_path: Path, sign_fails: int = 0, verify_fails: int = 0):
    docker = yaml.safe_load(_CI.with_name("docker.yml").read_text(encoding="utf-8"))
    (step,) = (
        s for s in docker["jobs"]["build"]["steps"] if s.get("name") == "Sign the image (keyless)"
    )
    script, bin_dir, log = tmp_path / "step.sh", tmp_path / "bin", tmp_path / "calls.log"
    script.write_text(step["run"].replace("${{ matrix.image }}", "monitoring"), encoding="utf-8")
    bin_dir.mkdir()
    for name, body in (("cosign", _COSIGN_STUB), ("sleep", _SLEEP_STUB)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    run = subprocess.run(
        ["bash", "-e", str(script)],
        env={
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "DIGEST": "sha256:" + "0" * 64,
            "OWNER": "AdminCave",
            "GITHUB_WORKFLOW_REF": "AdminCave/AdminHelper/.github/workflows/docker.yml@refs/heads/main",
            "STUB_DIR": str(bin_dir),
            "STUB_LOG": str(log),
            "SIGN_FAILS": str(sign_fails),
            "VERIFY_FAILS": str(verify_fails),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    return run, log.read_text().splitlines() if log.exists() else []


def test_the_signing_step_rides_out_one_refusal_of_the_token_endpoint(tmp_path):
    # cosign retries its OIDC token request only on a transport error: one 503 of GitHub's token
    # endpoint ended the step and left two images of main@8f1d8a607 unsigned (R-1902).
    run, calls = _run_sign_step(tmp_path, sign_fails=1)
    assert run.returncode == 0, (calls, run.stderr)
    assert calls == ["cosign sign", "sleep 30", "cosign sign", "cosign verify"]
    assert "cosign sign failed (attempt 1 of 4), retrying in 30 s" in run.stderr


def test_a_failed_check_of_the_fresh_signature_is_retried_without_signing_again(tmp_path):
    run, calls = _run_sign_step(tmp_path, verify_fails=1)
    assert run.returncode == 0, (calls, run.stderr)
    assert calls == ["cosign sign", "cosign verify", "sleep 30", "cosign verify"]


@pytest.mark.parametrize(
    ("fails", "calls_before"),
    [({"sign_fails": 4}, []), ({"verify_fails": 4}, ["cosign sign"])],
)
def test_the_signing_step_fails_after_the_fourth_attempt(tmp_path, fails, calls_before):
    run, calls = _run_sign_step(tmp_path, **fails)
    assert run.returncode != 0, calls
    command = "cosign sign" if "sign_fails" in fails else "cosign verify"
    assert calls == calls_before + [
        command,
        "sleep 30",
        command,
        "sleep 60",
        command,
        "sleep 90",
        command,
    ]


@pytest.mark.parametrize("name", ["audit.yml", "docker.yml", "release.yml"])
def test_every_job_has_a_timeout_below_the_github_default(name):
    # Without one a hung step holds the runner for GitHub's 360 minutes (R-1799).
    jobs = yaml.safe_load(_CI.with_name(name).read_text(encoding="utf-8"))["jobs"]
    missing = [
        job_name for job_name, job in jobs.items() if not 0 < job.get("timeout-minutes", 0) < 360
    ]
    assert not missing


_DOWNLOAD_FLAGS = (
    "--retry ",
    "--retry-all-errors ",
    "--connect-timeout ",
    "--speed-time 30 ",
    "--speed-limit 1024 ",
)


def _curl_calls(script: str) -> list[str]:
    # A call wrapped with a trailing backslash is one command: its flags may sit on any line.
    joined = re.sub(r"\\\n\s*", " ", script)
    # Chained calls on one line are separate commands: the second must carry its own flags.
    segments = [part for line in joined.splitlines() for part in re.split(r"&&|\|\||;|\|", line)]
    return [part for part in segments if re.search(r"(^|[\s$(])curl(\s|$)", part)]


def _curl_calls_missing_flags(script: str) -> list[str]:
    return [
        call
        for call in _curl_calls(script)
        if not all(flag in f"{call} " for flag in _DOWNLOAD_FLAGS)
    ]


def test_the_download_check_follows_wrapped_curl_calls_and_catches_a_bare_one():
    wrapped = (
        "curl -fsSL --retry 5 --retry-all-errors \\\n  --connect-timeout 30 --speed-time 30 \\\n"
        "  --speed-limit 1024 -o x u"
    )
    assert _curl_calls(wrapped) != [] and _curl_calls_missing_flags(wrapped) == []
    assert len(_curl_calls_missing_flags("echo hi\ncurl")) == 1
    assert len(_curl_calls_missing_flags("curl -fsSL --retry 5 -o x u")) == 1
    only_status_retry = (
        "curl -fsSL --retry 5 --connect-timeout 30 --speed-time 30 --speed-limit 1024 -o x u"
    )
    assert len(_curl_calls_missing_flags(only_status_retry)) == 1
    chained = (
        "curl -fsSL --retry 5 --retry-all-errors --connect-timeout 30 --speed-time 30"
        " --speed-limit 1024 -o x u && curl v"
    )
    assert len(_curl_calls(chained)) == 2 and len(_curl_calls_missing_flags(chained)) == 1


def test_every_download_of_the_release_retries():
    # One GitHub Releases blip must not fail a tag's release run (R-1799), and a download that
    # stalls aborts after 30 s below 1 KiB/s instead of holding the job until its timeout (R-1801).
    # Plain --retry repeats only a timeout and 408/429/5xx: a release asset that once answered
    # 618 failed a merge-queue run outright, so every download retries any error (R-1912).
    for name in ("release.yml", "ci.yml"):
        workflow = yaml.safe_load(_CI.with_name(name).read_text(encoding="utf-8"))
        runs = [
            step.get("run", "")
            for job in workflow["jobs"].values()
            for step in job.get("steps", [])
        ]
        assert [call for run in runs for call in _curl_calls(run)], name
        assert [call for run in runs for call in _curl_calls_missing_flags(run)] == [], name


def _comment_above(lines: list[str], step_name: str) -> str:
    at = lines.index(f"      - name: {step_name}")
    block = []
    for line in reversed(lines[:at]):
        if not line.lstrip().startswith("#"):
            break
        block.append(line)
    return " ".join(reversed(block))


def test_each_release_step_carries_its_own_comment():
    # The Windows update set step landed between the agent repo's comment and its step, so the
    # repo step read as uncommented and the Windows step carried both blocks (R-1678).
    lines = _CI.with_name("release.yml").read_text(encoding="utf-8").splitlines()
    repo = _comment_above(lines, "Build signed agent repo (apt + rpm)")
    windows = _comment_above(lines, "Build signed Windows update set")
    assert "The agent package repo" in repo and "Windows" not in repo
    assert "The Windows agent updates itself" in windows and "agent package repo" not in windows


def test_no_windows_job_needs_unzip():
    """The Windows image of the runners ships no unzip since 2026-12-10 (R-2446): exit 127."""
    for path in _WORKFLOWS:
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            if "windows" not in str(job.get("runs-on", "")):
                continue
            for step in job.get("steps", []):
                lines = step.get("run", "").splitlines()
                code = "\n".join(line for line in lines if not line.lstrip().startswith("#"))
                assert not re.search(r"(^|[\s;&|(])unzip\s", code), (
                    f"{path.name}:{name}: {step.get('name')}"
                )


_ROOT = _CI.parents[2]
_ALLOW = _ROOT / "apps" / "desktop" / "src-tauri" / ".cargo" / "audit-warnings.txt"
_WARNINGS_SCRIPT = _ROOT / ".github" / "scripts" / "cargo_audit_warnings.py"


def _audit_report(*warnings: tuple[str, str, str | None]) -> dict:
    """A cargo audit --json report with (kind, crate, advisory id or None) as its warnings."""
    out: dict[str, list] = {}
    for kind, crate, advisory in warnings:
        entry = {
            "kind": kind,
            "package": {"name": crate, "version": "1.0.0"},
            "advisory": {"id": advisory, "title": f"{crate} title"} if advisory else None,
        }
        out.setdefault(kind, []).append(entry)
    return {"vulnerabilities": {"found": False, "count": 0, "list": []}, "warnings": out}


def _compare(tmp_path: Path, report: dict | str, allow: str) -> subprocess.CompletedProcess:
    audit = tmp_path / "audit.json"
    audit.write_text(report if isinstance(report, str) else json.dumps(report), encoding="utf-8")
    allow_file = tmp_path / "allow.txt"
    allow_file.write_text(allow, encoding="utf-8")
    return subprocess.run(
        ["python3", str(_WARNINGS_SCRIPT), str(audit), str(allow_file)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_the_cargo_audit_warnings_pass_when_each_has_its_line_and_each_line_its_warning(tmp_path):
    report = _audit_report(("unsound", "heapless", "RUSTSEC-2026-0574"), ("yanked", "serde", None))
    allow = "# comment\nRUSTSEC-2026-0574 via winscard  # trailing\n\nyanked:serde@1.0.0 pinned\n"
    run = _compare(tmp_path, report, allow)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "2 warnings, each on the allow list" in run.stdout


def test_a_new_cargo_audit_warning_fails_and_is_named(tmp_path):
    report = _audit_report(
        ("unmaintained", "chrono", "RUSTSEC-2026-0543"), ("yanked", "ecdsa", None)
    )
    run = _compare(tmp_path, report, "RUSTSEC-2026-0543 direct dependency\n")
    assert run.returncode == 1, run.stdout + run.stderr
    assert "::error::new warning yanked:ecdsa@1.0.0: yanked ecdsa@1.0.0" in run.stdout, run.stdout


def test_an_allow_list_line_without_its_warning_fails_and_is_named(tmp_path):
    report = _audit_report(("unmaintained", "chrono", "RUSTSEC-2026-0543"))
    allow = "RUSTSEC-2026-0543 direct dependency\nRUSTSEC-2024-0429 glib 0.18\n"
    run = _compare(tmp_path, report, allow)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "::error::allow-list entry RUSTSEC-2024-0429 has no warning any more" in run.stdout


@pytest.mark.parametrize(
    ("report", "allow"),
    [
        ("", "RUSTSEC-2026-0543 reason\n"),
        ('{"warnings": {"unsound": [{"advisory": null}]}}', ""),
        (
            json.dumps(_audit_report(("unmaintained", "chrono", "RUSTSEC-2026-0543"))),
            "RUSTSEC-2026-0543\n",
        ),
        (
            json.dumps(_audit_report(("unmaintained", "chrono", "RUSTSEC-2026-0543"))),
            "RUSTSEC-2026-0543 a\nRUSTSEC-2026-0543 b\n",
        ),
    ],
    ids=["no-json", "no-package", "no-reason", "twice"],
)
def test_the_cargo_audit_comparison_fails_closed_on_input_it_cannot_read(tmp_path, report, allow):
    run = _compare(tmp_path, report, allow)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "::error::cannot compare the cargo audit warnings" in run.stdout, run.stdout


def test_the_repo_allow_list_reads_and_gives_each_entry_a_reason(tmp_path):
    keys = [
        line.split("#", 1)[0].split()[0]
        for line in _ALLOW.read_text(encoding="utf-8").splitlines()
        if line.split("#", 1)[0].strip()
    ]
    assert keys, "empty allow list"
    report = _audit_report(*(("unsound", f"crate{n}", key) for n, key in enumerate(keys)))
    run = _compare(tmp_path, report, _ALLOW.read_text(encoding="utf-8"))
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_rust_audit_compares_its_warnings_after_the_vulnerability_check():
    audit = yaml.safe_load((_CI.parent / "audit.yml").read_text(encoding="utf-8"))
    steps = audit["jobs"]["rust"]["steps"]
    names = [step.get("name") for step in steps]
    check = steps[names.index("Audit Cargo.lock") + 1]
    assert check["name"] == "Warnings against the allow list", names
    assert check["working-directory"] == "apps/desktop/src-tauri"
    assert "if" not in check and "continue-on-error" not in check, check
    lines = [line.strip() for line in check["run"].splitlines() if line.strip()]
    json_out = '"$RUNNER_TEMP/cargo-audit.json"'
    assert lines == [
        f"cargo audit --no-fetch --json > {json_out}",
        f"python3 ../../../.github/scripts/cargo_audit_warnings.py {json_out} "
        ".cargo/audit-warnings.txt",
    ], lines
    # The paths of the step, read from its working directory, are the files of this test.
    work = _ROOT / check["working-directory"]
    assert (work / "../../../.github/scripts/cargo_audit_warnings.py").resolve() == _WARNINGS_SCRIPT
    assert (work / ".cargo/audit-warnings.txt").resolve() == _ALLOW


def _audit_workflow():
    return yaml.safe_load((_CI.parent / "audit.yml").read_text(encoding="utf-8"))


def test_the_dependency_audit_runs_on_each_pr_that_changes_what_it_reads():
    audit = _audit_workflow()
    # PyYAML reads the bare key `on` as the boolean True.
    triggers = audit[True]
    assert {"schedule", "workflow_dispatch", "pull_request"} <= set(triggers), triggers
    paths = set(triggers["pull_request"]["paths"])
    read = {".github/workflows/audit.yml"}
    for job in audit["jobs"].values():
        for step in job["steps"]:
            run, work = step.get("run", ""), step.get("working-directory")
            read.update(re.findall(r"pip-audit -r (\S+)", run))
            if "npm audit" in run:
                read.add(f"{work}/package-lock.json")
            if "cargo audit" in run:
                read.add(f"{work}/Cargo.lock")
                read.add(f"{work}/.cargo/audit.toml")
            if "govulncheck ./..." in run:
                read.update({f"{work}/go.mod", f"{work}/go.sum"})
            for rel in re.findall(r"(\S*\.github/scripts/\S+\.py|\.cargo/\S+\.txt)", run):
                read.add(os.path.normpath(f"{work or '.'}/{rel}"))
    assert len(read) > 10, read
    assert read <= paths, sorted(read - paths)
    missing = sorted(p for p in paths if not (_ROOT / p).is_file())
    assert not missing, missing


def test_govulncheck_scans_each_goos_and_fails_if_one_of_them_does(tmp_path):
    step = next(
        s for s in _audit_workflow()["jobs"]["go"]["steps"] if s.get("name") == "Audit module"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    seen = tmp_path / "seen"
    stub = bin_dir / "govulncheck"
    stub.write_text(
        f'#!/bin/sh\necho "$GOOS $*" >> {seen}\n[ "$GOOS" != windows ]\n', encoding="utf-8"
    )
    stub.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]], env=env, capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 1, done
    assert seen.read_text(encoding="utf-8").split("\n")[:3] == [
        "linux ./...",
        "windows ./...",
        "freebsd ./...",
    ]
    stub.write_text(f'#!/bin/sh\necho "$GOOS" >> {seen}\n', encoding="utf-8")
    assert subprocess.run(["bash", "-e", "-c", step["run"]], env=env, timeout=30).returncode == 0


def test_the_image_scan_covers_each_published_image_weekly_with_a_pinned_scanner():
    audit = _audit_workflow()
    job = audit["jobs"]["images"]
    docker = yaml.safe_load((_CI.parent / "docker.yml").read_text(encoding="utf-8"))
    assert (
        job["strategy"]["matrix"]["include"]
        == (docker["jobs"]["build"]["strategy"]["matrix"]["include"])
    )
    # Not on the lockfile PRs of the other jobs: five image builds per PR.
    assert job["if"] == "${{ github.event_name != 'pull_request' }}"
    assert {"schedule", "workflow_dispatch"} <= set(audit[True])
    env = job["env"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", env["TRIVY_VERSION"]), env
    assert re.fullmatch(r"[0-9a-f]{64}", env["TRIVY_SHA256"]), env
    steps = {step.get("name"): step for step in job["steps"]}
    install = steps["Install trivy"]["run"]
    assert 'echo "${TRIVY_SHA256}  $RUNNER_TEMP/trivy.tar.gz" | sha256sum -c -' in install
    assert "/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-64bit" in install
    scan = steps["Scan image"]["run"].split()
    for flag in ("--exit-code", "--severity", "--ignore-unfixed"):
        assert flag in scan, scan
    assert scan[scan.index("--exit-code") + 1] == "1"
    assert scan[scan.index("--severity") + 1] == "HIGH,CRITICAL"
    # Matrix values reach the shell as variables, never spliced into the script.
    for step in job["steps"]:
        assert "${{" not in step.get("run", ""), step
        assert "continue-on-error" not in step, step


# R-2107, R-2232: one Rust version for every job, and no build that rewrites Cargo.lock.
_DESKTOP_RS = _CI.parents[2] / "apps" / "desktop" / "src-tauri"
_CARGO_BUILDS = re.compile(r"\bcargo (?:clippy|test|build|check|tauri build)\b")


def _toolchain_channel() -> str:
    import tomllib

    return tomllib.loads((_DESKTOP_RS / "rust-toolchain.toml").read_text(encoding="utf-8"))[
        "toolchain"
    ]["channel"]


def test_the_rust_toolchain_is_one_pinned_version():
    channel = _toolchain_channel()
    assert re.fullmatch(r"\d+\.\d+\.\d+", channel), channel
    import tomllib

    manifest = tomllib.loads((_DESKTOP_RS / "Cargo.toml").read_text(encoding="utf-8"))
    assert channel.startswith(manifest["package"]["rust-version"] + "."), manifest["package"]


def test_every_rust_job_installs_the_pinned_toolchain():
    channel = _toolchain_channel()
    seen = []
    for where, step in _steps():
        if str(step.get("uses", "")).startswith("dtolnay/rust-toolchain@"):
            seen.append(where)
            assert step.get("with", {}).get("toolchain") == channel, where
    # ci.yml: rust, rust-windows, tauri-build-smoke, rdp-embedded; release.yml: two desktop
    # builds; audit.yml: cargo audit.
    assert len(seen) == 7, seen


def test_no_cargo_build_of_a_workflow_may_rewrite_the_lock():
    found = []
    for where, step in _steps():
        for line in str(step.get("run", "")).splitlines():
            if _CARGO_BUILDS.search(line):
                found.append(where)
                assert "--locked" in line.split(), (where, line)
    assert len(found) >= 5, found


# R-2235: the script tests in CI and on a test box run one pytest, never one below what the
# components themselves require.
def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def test_the_script_tests_pin_one_pytest_at_or_above_every_floor():
    root = _CI.parents[2]
    ci = [
        step["run"]
        for _, step in _steps()
        if step.get("name") == "Install pytest" and "run" in step
    ]
    assert len(ci) == 1, ci
    ci_pin = re.fullmatch(r"pip install pytest==(\d+\.\d+\.\d+)", ci[0].strip())
    assert ci_pin, ci[0]
    box = re.search(
        r'^PYTEST_VERSION="\$\{AH_PYTEST_VERSION:-(\d+\.\d+\.\d+)\}"$',
        (root / "scripts" / "vm" / "bootstrap_linux.sh").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert box, "bootstrap_linux.sh: PYTEST_VERSION"
    assert ci_pin[1] == box[1], (ci_pin[1], box[1])
    floors = {}
    for req in sorted(root.glob("apps/*/requirements-dev.txt")):
        floor = re.search(
            r"^pytest>=(\d+\.\d+\.\d+)", req.read_text(encoding="utf-8"), re.MULTILINE
        )
        assert floor, req
        floors[req.parent.name] = floor[1]
    assert len(floors) >= 3, floors
    for name, floor in floors.items():
        assert _version(ci_pin[1]) >= _version(floor), (name, floor, ci_pin[1])


# R-2230: the Windows code of the desktop backend is linted where it compiles.
def test_rust_windows_runs_clippy_before_the_tests():
    job = _workflow()["jobs"]["rust-windows"]
    runs = [str(step.get("run", "")).strip() for step in job["steps"]]
    clippy = "cargo clippy --locked --all-targets -- -D warnings"
    assert clippy in runs, runs
    assert runs.index(clippy) < runs.index("cargo test --locked"), runs
    toolchain = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("dtolnay/"))
    assert "clippy" in toolchain["with"].get("components", ""), toolchain


def _step(job: str, name: str) -> dict:
    return next(s for s in _workflow()["jobs"][job]["steps"] if s.get("name") == name)


# R-2231: staticcheck over the agent, merged over the three GOOS it builds for.
def test_the_agent_job_runs_a_pinned_staticcheck_merged_over_each_goos():
    step = _step("agent", "staticcheck")
    assert step["working-directory"] == "apps/agent"
    assert re.fullmatch(r"v\d+\.\d+\.\d+", step["env"]["STATICCHECK_VERSION"]), step["env"]
    run = step["run"]
    assert "honnef.co/go/tools/cmd/staticcheck@$STATICCHECK_VERSION" in run
    assert "for os in linux windows freebsd; do" in run
    assert '-f binary ./... > "$RUNNER_TEMP/staticcheck-$os.bin"' in run
    merge = run[run.index('"$sc" -merge') :]
    for goos in ("linux", "windows", "freebsd"):
        assert f"staticcheck-{goos}.bin" in merge, goos
    assert "|| true" not in run and "continue-on-error" not in step
    conf = (_CI.parents[2] / "apps" / "agent" / "staticcheck.conf").read_text(encoding="utf-8")
    assert re.search(r'^checks = \["inherit", "-ST1005"\]$', conf, re.MULTILINE), conf


# R-2231: cargo deny over the desktop backend, a checked release binary and deny.toml.
def test_the_rust_job_runs_cargo_deny_from_a_checked_binary():
    step = _step("rust", "cargo deny")
    assert step["working-directory"] == "apps/desktop/src-tauri"
    env = step["env"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", env["CARGO_DENY_VERSION"]), env
    assert re.fullmatch(r"[0-9a-f]{64}", env["CARGO_DENY_SHA256"]), env
    lines = [line.strip() for line in step["run"].splitlines()]
    check = lines.index('echo "$CARGO_DENY_SHA256  $RUNNER_TEMP/$f.tar.gz" | sha256sum -c -')
    deny = lines.index('"$RUNNER_TEMP/$f/cargo-deny" --locked check')
    assert check < deny, lines
    assert "continue-on-error" not in step
    deny_toml = _CI.parents[2] / "apps" / "desktop" / "src-tauri" / "deny.toml"
    config = tomllib.loads(deny_toml.read_text(encoding="utf-8"))
    assert config["bans"]["multiple-versions"] == "warn"
    assert config["sources"]["unknown-git"] == "deny"
    assert config["sources"]["allow-git"] == ["https://github.com/AdminCave/IronRDP"]
    for entry in config["advisories"]["ignore"]:
        assert entry.get("reason"), entry


# R-2237, R-2563: the REUSE check runs in a job of every pull request, with a reuse whose lock pins
# it and all it pulls in by hash.
def test_reuse_lint_runs_pinned_in_python_lint():
    job = _workflow()["jobs"]["python-lint"]
    assert "if" not in job, job.get("if")
    runs = [str(step.get("run", "")).strip() for step in job["steps"]]
    assert "reuse lint" in runs, runs
    install = "pip install --only-binary :all: --require-hashes -r .github/requirements-reuse.txt"
    assert [run for run in runs if "install" in run and "ruff" not in run] == [install], runs
    assert runs.index(install) < runs.index("reuse lint"), runs

    source = (_ROOT / ".github" / "requirements-reuse.in").read_text(encoding="utf-8")
    pin = re.search(r"^reuse\[charset-normalizer\]==(\d+\.\d+\.\d+)$", source, re.MULTILINE)
    assert pin, source
    lock = (_ROOT / ".github" / "requirements-reuse.txt").read_text(encoding="utf-8")
    assert f"\nreuse=={pin[1]} \\\n" in lock and "\ncharset-normalizer==" in lock, lock
    # DEVELOPMENT.md installs the same version locally.
    assert f"reuse[charset-normalizer]=={pin[1]}" in (_ROOT / "DEVELOPMENT.md").read_text("utf-8")


def test_every_shell_script_carries_an_spdx_header_or_is_named_in_reuse_toml():
    root = _CI.parents[2]
    files = subprocess.run(
        ["git", "ls-files", "*.sh"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split()
    assert len(files) > 100, len(files)
    # REUSE-IgnoreStart
    bare = [
        name
        for name in files
        if "SPDX-License-Identifier:" not in (root / name).read_text(encoding="utf-8")
    ]
    # REUSE-IgnoreEnd
    assert bare == ["scripts/tests/run.sh", "scripts/vm/bootstrap_linux.sh"], bare


# R-2237: five scripts print their own comment head as --help; the SPDX block sits after it.
@pytest.mark.parametrize(
    ("script", "marker"),
    [
        ("backup.sh", None),
        ("diagnostics.sh", None),
        ("install.sh", None),
        ("update.sh", "Advanced overrides"),
        ("uninstall.sh", "uninstall.sh --rmi "),
    ],
)
def test_the_help_of_a_script_shows_its_head_without_the_licence_block(script, marker):
    root = _CI.parents[2]
    out = subprocess.run(
        ["bash", str(root / "scripts" / script), "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout
    assert len(out.splitlines()) >= 15, out
    assert "SPDX" not in out, out
    if marker:
        assert marker in out, out
