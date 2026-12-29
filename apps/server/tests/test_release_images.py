# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The pipeline builds, publishes and awaits every image the stack pulls from ghcr, frps among
them.

ci.yml builds each image on every pull request (job docker-build), docker.yml publishes the same
matrix, and release.yml offers a draft release only once every published image of the tag is on
ghcr and signed by docker.yml for the tag, since install.sh and update.sh pin them by the digest
the release writes into the runtime bundle. docker-compose.yml pulls exactly those
images from ghcr. The draft is a pre-release, and "latest" of every image moves only when the
release turns stable and is the latest release: then docker.yml points it at the image the tag
push built, once the signature that push made checks out.

The frps image builds on the frps image of the FRP release that ci.yml and release.yml pin as
FRP_VERSION; the lockstep job frp-consistency compares that base with the other pins. The server
job of ci.yml pulls the bases of the frps image (that one and the Go image its plugin builds on)
along with those of the gateway and of the Python images and the frpc image the live test of the
plugin pins, so the tests that run an image run there instead of skipping, and in that leg a step
reads the JUnit XML of pytest and fails on any test that skipped. The ops-scripts job shellchecks
the supervisor as the POSIX sh the image runs it with.

The Playwright job of ci.yml installs Chromium alone, the one browser its suite runs, and gives
the install a deadline of its own below that of the job.

The CA-Issuer jobs of ci.yml hand the database of a Postgres service to the issuer's Postgres
tests, which skip without one.

The steps are run, where they can be, as Actions runs a step without a shell of its own
(`bash -e`), on copies of the files they read or with stubs for docker, cosign, gh, npx and
pytest.
"""

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import yaml

from .test_frps_policy_live import FRPC_IMAGE
from .test_frps_supervisor import _bases
from .test_images_exec_only import _base

_ROOT = Path(__file__).resolve().parents[3]
_WORKFLOWS = _ROOT / ".github" / "workflows"
_FRPS_DOCKERFILE = "apps/frps/Dockerfile"
_GATEWAY_DOCKERFILE = "apps/gateway/Dockerfile"
_SUPERVISOR = "apps/frps/frps-supervisor.sh"
_GHCR = re.compile(r"ghcr\.io/admincave/adminhelper/([a-z-]+):")
# snowdreamtech tags newer releases only as <version>-alpine or <version>-debian (no plain 0.72.0).
_FRPS_BASE = re.compile(
    r"^FROM (snowdreamtech/frps:(\d+\.\d+\.\d+)(?:-alpine)?@sha256:[0-9a-f]{64})$", re.MULTILINE
)
# What the lockstep step of frp-consistency reads.
_PINNED = (
    ".github/workflows/ci.yml",
    ".github/workflows/release.yml",
    _FRPS_DOCKERFILE,
    "scripts/vm/bootstrap_linux.sh",
    "scripts/tests/freebsd_box.sh",
    "THIRD_PARTY_LICENSES.md",
    "apps/agent/internal/frpc/frpcpin.go",
    # Not a pin: the step runs it for the tauri-cli pins.
    ".github/scripts/tauri_cli_pins.sh",
)
_PULL_STEP = "Pull the base images of the image tests"
_SKIP_STEP = "No test skipped"
_PLAYWRIGHT_STEP = "Install Playwright browsers"
_LATEST_STEP = "Point latest at the signed images of the release"
_SIGN_STEP = "Sign the image (keyless)"
_REPO = "ghcr.io/admincave/adminhelper"
_ISSUER = "https://token.actions.githubusercontent.com"
_GH_LATEST = "gh api repos/AdminCave/AdminHelper/releases/latest --jq .tag_name"
# docker answers `buildx imagetools inspect` from a registry of files, one per reference holding
# its digest; `buildx imagetools create` gives the new reference the digest of its source (a
# carbon copy) or, with STUB_REWRAP set, another one, and fails for the image STUB_CREATE_FAIL.
# cosign signs any reference, and verifies a signature only for the identity STUB_SIGNER and
# the issuer of GitHub Actions, and finds none on the image STUB_UNSIGNED. gh answers that STUB_LATEST is the latest
# release. Every stub logs every call.
_DOCKER_STUB = """#!/bin/sh
echo "docker $*" >> "$STUB_LOG"
ref_file() { echo "$STUB_REGISTRY/$(echo "$1" | tr /:@ ___)"; }
[ "$1 $2" = "buildx imagetools" ] || exit 2
case "$3" in
  inspect)
    [ -f "$(ref_file "$4")" ] || { echo "ERROR: $4: not found" >&2; exit 1; }
    printf '{"digest": "%s"}\\n' "$(cat "$(ref_file "$4")")" ;;
  create)
    [ "$4" = --tag ] || exit 2
    [ "${6%@*}" != "${STUB_CREATE_FAIL:-}" ] || { echo "ERROR: $5: push failed" >&2; exit 1; }
    digest="${6#*@}"
    [ -z "${STUB_REWRAP:-}" ] || digest="sha256:rewrapped"
    echo "$digest" > "$(ref_file "$5")" ;;
  *) exit 2 ;;
esac
"""
_COSIGN_STUB = """#!/bin/sh
echo "cosign $*" >> "$STUB_LOG"
[ "$1 $2" != "sign --yes" ] || exit 0
[ "$1" = verify ] || exit 2
shift
while [ $# -gt 0 ]; do
  case "$1" in
    --certificate-identity) identity="$2"; shift 2 ;;
    --certificate-oidc-issuer) issuer="$2"; shift 2 ;;
    -*) exit 2 ;;
    *) ref="$1"; shift ;;
  esac
done
[ "${identity:-}" = "$STUB_SIGNER" ] && [ "${issuer:-}" = "$STUB_ISSUER" ] \\
  && [ "${ref%@*}" != "${STUB_UNSIGNED:-}" ] \\
  || { echo "Error: no matching signatures" >&2; exit 1; }
echo '[{"critical": {}}]'
"""
_GH_STUB = '#!/bin/sh\necho "gh $*" >> "$STUB_LOG"\necho "$STUB_LATEST"\n'
# The sign step pauses between its attempts; sleep only logs, so a test never waits them out.
_SLEEP_STUB = '#!/bin/sh\necho "sleep $*" >> "$STUB_LOG"\n'


def _workflow(name: str) -> dict:
    return yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))


def _step(workflow: str, job: str, name: str) -> dict:
    steps = [step for step in _workflow(workflow)["jobs"][job]["steps"] if step.get("name") == name]
    assert len(steps) == 1, (workflow, job, name)
    return steps[0]


def _matrix(workflow: str, job: str) -> list[dict]:
    return _workflow(workflow)["jobs"][job]["strategy"]["matrix"]["include"]


def _published() -> set[str]:
    return {entry["image"] for entry in _matrix("docker.yml", "build")}


def _frps_base() -> re.Match:
    base = _FRPS_BASE.search((_ROOT / _FRPS_DOCKERFILE).read_text(encoding="utf-8"))
    assert base, f"{_FRPS_DOCKERFILE}: FROM snowdreamtech/frps:<version>[-alpine]@sha256:<digest>"
    return base


def _run_step(
    step: dict, tmp_path: Path, cwd: Path, path: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    script = tmp_path / "step.sh"
    script.write_text(step["run"], encoding="utf-8")
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=cwd,
        env={"PATH": path, **(env or {})},
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_ci_builds_every_image_docker_yml_publishes_frps_among_them():
    built = _matrix("ci.yml", "docker-build")
    assert built == _matrix("docker.yml", "build")
    assert {"image": "frps", "context": ".", "dockerfile": _FRPS_DOCKERFILE} in built


def _pin_pairs() -> list[tuple[str, str]]:
    """The (env key, image) pairs image-pins.sh resolves and writes into IMAGES."""
    script = (_ROOT / "scripts" / "release" / "image-pins.sh").read_text(encoding="utf-8")
    loop = re.search(r"^for pair in ([A-Z_a-z: \\\n-]+?); do$", script, re.MULTILINE)
    assert loop, "image-pins.sh: no `for pair in ...; do` loop"
    return [tuple(pair.split(":")) for pair in loop[1].replace("\\", " ").split()]


def test_the_release_pins_every_published_image_before_the_bundle():
    jobs = _workflow("release.yml")["jobs"]
    pins = [step.get("name") for step in jobs["image-pins"]["steps"]]
    pin = "Pin the signed tag images by digest"
    assert pins.index("Install cosign") < pins.index(pin), pins
    assert (
        'scripts/release/image-pins.sh "${GITHUB_REF_NAME}" pins/IMAGES'
        in _step("release.yml", "image-pins", pin)["run"]
    )
    # Between the two only the digest the release job checks the download against (R-1839).
    assert pins[pins.index(pin) + 1] == "Digest of the upload", pins
    upload = jobs["image-pins"]["steps"][pins.index(pin) + 2]
    assert upload["uses"].startswith("actions/upload-artifact@"), upload
    assert upload["with"] == {
        "name": "image-pins",
        "path": "pins/IMAGES",
        "if-no-files-found": "error",
    }
    # The release job waits for the pins and builds the bundle only with them.
    assert "image-pins" in jobs["release"]["needs"]
    assert "needs.image-pins.result == 'success'" in jobs["release"]["if"]
    names = [step.get("name") for step in jobs["release"]["steps"]]
    take = "Take the image pins"
    assert (
        names.index(take)
        < names.index("Build runtime bundle")
        < names.index("Create draft release")
    )
    assert "Install cosign" not in names and "Set up Buildx" not in names, names
    # IMAGES under MANIFEST.sha256, so under the minisign signature of SHA256SUMS.
    bundle = _step("release.yml", "release", "Build runtime bundle")["run"]
    assert "find docker-compose.yml .env.example IMAGES scripts -type f" in bundle, bundle
    pairs = _pin_pairs()
    images = [image for _, image in pairs]
    assert len(images) == len(set(images)), images
    assert set(images) == _published()
    compose = (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for key, image in pairs:
        assert f"${{{key}:-ghcr.io/admincave/adminhelper/{image}:latest}}" in compose, (key, image)


def _owners(archive: Path) -> set[tuple[int, int, str, str]]:
    with tarfile.open(archive) as tar:
        return {(m.uid, m.gid, m.uname, m.gname) for m in tar.getmembers()}


# R-2445: root unpacks both archives on the host; a builder's id would stay on the files.
def test_the_release_archives_carry_no_owner_of_the_builder(tmp_path):
    assert os.getuid() != 0, "as root the archive shows 0:0 without the options as well"
    work = tmp_path / "work"
    (work / "stage").mkdir(parents=True)
    (work / "stage" / "IMAGES").write_text("SERVER_IMAGE=x\n", encoding="utf-8")
    for name in ("docker-compose.yml", ".env.example"):
        shutil.copy(_ROOT / name, work / name)
    (work / "scripts").mkdir()
    for script in (_ROOT / "scripts").glob("*.sh"):
        shutil.copy(script, work / "scripts" / script.name)
    step = _step("release.yml", "release", "Build runtime bundle")
    done = _run_step(step, tmp_path, work, os.environ["PATH"], {"GITHUB_REF_NAME": "v9.9.9"})
    assert done.returncode == 0, done.stderr
    release = work / "release"
    assert _owners(release / "adminhelper-runtime-v9.9.9.tar.gz") == {(0, 0, "", "")}

    # The script around it needs the signing key; its tar line runs alone.
    text = (_ROOT / "scripts" / "release" / "sign-agent-repo.sh").read_text(encoding="utf-8")
    pack = [line for line in text.splitlines() if line.startswith("tar czf ")]
    assert len(pack) == 1, pack
    (work / "repo" / "apt").mkdir(parents=True)
    done = _run_step({"run": pack[0]}, tmp_path, work, os.environ["PATH"], {"TAG": "v9.9.9"})
    assert done.returncode == 0, done.stderr
    assert _owners(release / "adminhelper-agent-repo-v9.9.9.tar.gz") == {(0, 0, "", "")}


def test_the_pin_job_runs_read_only_and_without_secrets():
    jobs = _workflow("release.yml")["jobs"]
    job = jobs["image-pins"]
    assert job["permissions"] == {"contents": "read"}
    assert "secrets." not in yaml.safe_dump(job), job
    # Polls as late as before the split: after the builds the release job waits for. The
    # pkg tool and the signing tools image are no image builds: the release job waits for them,
    # the pin job does not.
    others = ("image-pins", "freebsd-pkg-tool", "signing-tools")
    assert job["needs"] == [n for n in jobs["release"]["needs"] if n not in others]
    assert job["if"] == jobs["release"]["if"].replace(
        " && needs.image-pins.result == 'success'", ""
    ).replace(" && needs.freebsd-pkg-tool.result == 'success'", "").replace(
        " && needs.signing-tools.result == 'success'", ""
    )
    checkout = job["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["persist-credentials"] is False


def test_the_release_moves_the_pins_into_the_bundle_not_into_the_assets(tmp_path):
    step = _step("release.yml", "release", "Take the image pins")
    work = tmp_path / "work"
    (work / "artifacts" / "image-pins").mkdir(parents=True)
    (work / "artifacts" / "agent").mkdir()
    (work / "artifacts" / "image-pins" / "IMAGES").write_text("SERVER_IMAGE=x\n", encoding="utf-8")
    done = _run_step(step, tmp_path, work, os.environ["PATH"])
    assert done.returncode == 0, done.stderr
    assert (work / "stage" / "IMAGES").read_text(encoding="utf-8") == "SERVER_IMAGE=x\n"
    assert sorted(p.name for p in (work / "artifacts").iterdir()) == ["agent"]
    # Without the artifact the release stops here instead of building a bundle without pins.
    (work / "artifacts" / "image-pins").mkdir()
    (work / "stage" / "IMAGES").unlink()
    assert _run_step(step, tmp_path, work, os.environ["PATH"]).returncode != 0


_SIGNING_SECRETS = ("MINISIGN_SECRET_KEY", "REPO_GPG_PRIVATE_KEY", "PKG_REPO_SIGNING_KEY")


@pytest.mark.parametrize("workflow", sorted(p.name for p in _WORKFLOWS.glob("*.yml")))
def test_only_jobs_in_the_release_environment_see_a_signing_key(workflow):
    """The signing keys live in the environment release, whose rules Kevin keeps (R-1984)."""
    for name, job in _workflow(workflow)["jobs"].items():
        named = {key for key in _SIGNING_SECRETS if f"secrets.{key}" in yaml.safe_dump(job)}
        if named:
            assert job.get("environment") == "release", (workflow, name, sorted(named))


def test_the_release_jobs_with_a_signing_key_are_known():
    jobs = _workflow("release.yml")["jobs"]
    assert {name for name, job in jobs.items() if job.get("environment") == "release"} == {
        "pkg-signing-key",
        "release",
    }


def test_only_a_stable_release_moves_latest():
    docker = _workflow("docker.yml")
    # YAML 1.1 reads the key `on` as true.
    assert docker[True]["release"] == {"types": ["released"]}
    assert not _job_runs(docker["jobs"]["build"]["if"], "release", "refs/tags/v0.48.0")
    assert docker["jobs"]["latest"]["if"] == "${{ github.event_name == 'release' }}"
    meta = [step for step in docker["jobs"]["build"]["steps"] if step.get("id") == "meta"]
    assert len(meta) == 1 and meta[0]["with"]["flavor"].split() == ["latest=false"], meta
    draft = _step("release.yml", "release", "Create draft release")["with"]
    assert draft["draft"] is True and draft["prerelease"] is True, draft


def _job_runs(condition: str, event: str, ref: str) -> bool:
    """Evaluate a job's `if:` over github.event_name and github.ref; the subset these jobs use."""
    expr = condition.strip().removeprefix("${{").removesuffix("}}")
    expr = re.sub(r"startsWith\(github\.ref, '([^']*)'\)", r"ref.startswith('\1')", expr)
    expr = expr.replace("github.event_name", "event").replace("github.ref", "ref")
    expr = expr.replace("&&", " and ").replace("||", " or ")
    expr = re.sub(r"!(?!=)", " not ", expr)
    assert re.fullmatch(r"[\w\s'()./=!-]*", expr), expr
    return bool(eval(expr, {"__builtins__": {}}, {"event": event, "ref": ref}))


@pytest.mark.parametrize(
    ("event", "ref", "runs"),
    [
        ("push", "refs/heads/main", True),
        ("push", "refs/tags/v0.48.0", True),
        ("workflow_dispatch", "refs/heads/main", True),
        ("workflow_dispatch", "refs/tags/v0.48.0", True),
        ("workflow_dispatch", "refs/heads/feature/x", False),
        ("workflow_dispatch", "refs/heads/latest", False),
        ("workflow_dispatch", "refs/tags/latest", False),
        ("release", "refs/tags/v0.48.0", False),
    ],
)
def test_a_manual_image_build_runs_only_for_main_or_a_release_tag(event, ref, runs):
    """By hand, docker.yml pushes images only for main or a v* tag, never under a branch name (R-2109)."""
    assert _job_runs(_workflow("docker.yml")["jobs"]["build"]["if"], event, ref) is runs


def _ref_file(registry: Path, ref: str) -> Path:
    return registry / ref.translate(str.maketrans("/:@", "___"))


def _digest(image: str) -> str:
    return "sha256:" + hashlib.sha256(image.encode()).hexdigest()


def _signer(tag: str) -> str:
    """The identity job build of docker.yml signs with on the push of tag: Fulcio puts the
    job_workflow_ref of the GitHub token into the certificate."""
    return f"https://github.com/AdminCave/AdminHelper/.github/workflows/docker.yml@refs/tags/{tag}"


def _stubs(tmp_path: Path) -> str:
    """docker, cosign, gh and sleep as stubs in front of the PATH."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, body in (
        ("docker", _DOCKER_STUB),
        ("cosign", _COSIGN_STUB),
        ("gh", _GH_STUB),
        ("sleep", _SLEEP_STUB),
    ):
        (stubs / name).write_text(body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return f"{stubs}:{os.environ['PATH']}"


def _sign(
    tmp_path: Path, image: str, tag: str = "v1.2.3", **env: str
) -> tuple[subprocess.CompletedProcess, list[str]]:
    """The sign step of job build for image on the push of tag, with the job_workflow_ref
    GitHub gives that run; the run and the logged calls."""
    step = dict(_step("docker.yml", "build", _SIGN_STEP))
    assert step["run"].count("${{ matrix.image }}") == 1, step["run"]
    step["run"] = step["run"].replace("${{ matrix.image }}", image)
    log = tmp_path / "calls.log"
    log.touch()
    context = {
        "DIGEST": _digest(image),
        "GITHUB_WORKFLOW_REF": f"AdminCave/AdminHelper/.github/workflows/docker.yml@refs/tags/{tag}",
        "OWNER": "AdminCave",
        "STUB_ISSUER": _ISSUER,
        "STUB_LOG": str(log),
        "STUB_SIGNER": _signer(tag),
    }
    result = _run_step(step, tmp_path, tmp_path, _stubs(tmp_path), {**context, **env})
    return result, log.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("image", sorted(_published()))
def test_the_push_signs_the_digest_and_verifies_it_as_latest_will(tmp_path, image):
    result, calls = _sign(tmp_path, image)
    assert result.returncode == 0, result.stdout + result.stderr
    ref = f"{_REPO}/{image}@{_digest(image)}"
    # The identity is the one the job latest checks at the release of the same tag.
    assert calls == [
        f"cosign sign --yes {ref}",
        f"cosign verify --certificate-identity {_signer('v1.2.3')} "
        f"--certificate-oidc-issuer {_ISSUER} {ref}",
    ], calls


def test_the_push_fails_when_its_signature_does_not_verify(tmp_path):
    result, calls = _sign(tmp_path, "server", STUB_UNSIGNED=f"{_REPO}/server")
    assert result.returncode != 0, result.stdout + result.stderr
    assert "no matching signatures" in result.stderr, result.stderr
    # Every attempt checks the one signature; a failed check does not sign again.
    assert [" ".join(call.split()[:2]) for call in calls] == [
        "cosign sign",
        "cosign verify",
        "sleep 30",
        "cosign verify",
        "sleep 60",
        "cosign verify",
        "sleep 90",
        "cosign verify",
    ], calls


def _latest(
    tmp_path: Path, present: set[str], tag: str = "v1.2.3", **env: str
) -> tuple[subprocess.CompletedProcess, Path, list[str]]:
    """The latest step of docker.yml for the release of tag, the latest release, with the
    images present of its version on the stub registry, signed by the push of tag; the run,
    the registry and the logged calls."""
    path = _stubs(tmp_path)
    registry = tmp_path / "registry"
    registry.mkdir()
    for image in present:
        ref = f"{_REPO}/{image}:{tag.removeprefix('v')}"
        _ref_file(registry, ref).write_text(_digest(image) + "\n")
    log = tmp_path / "calls.log"
    log.touch()
    context = {
        "GITHUB_REF_NAME": tag,
        "GITHUB_REPOSITORY": "AdminCave/AdminHelper",
        "OWNER": "AdminCave",
        "STUB_ISSUER": _ISSUER,
        "STUB_LATEST": tag,
        "STUB_LOG": str(log),
        "STUB_REGISTRY": str(registry),
        "STUB_SIGNER": _signer(tag),
    }
    step = _step("docker.yml", "latest", _LATEST_STEP)
    result = _run_step(step, tmp_path, tmp_path, path, {**context, **env})
    return result, registry, log.read_text(encoding="utf-8").splitlines()


def _creates(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("docker buildx imagetools create ")]


def _moved(registry: Path) -> list[str]:
    return sorted(file.name for file in registry.iterdir() if file.name.endswith("_latest"))


def test_latest_points_every_published_image_at_the_signed_image_of_the_release(tmp_path):
    result, registry, calls = _latest(tmp_path, _published())
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls[0] == _GH_LATEST, calls

    verify = f"cosign verify --certificate-identity {_signer('v1.2.3')} --certificate-oidc-issuer"
    for image in _published():
        latest, source = f"{_REPO}/{image}:latest", f"{_REPO}/{image}@{_digest(image)}"
        assert _ref_file(registry, latest).read_text().strip() == _digest(image)
        assert f"{verify} {_ISSUER} {source}" in calls, calls
        assert f"docker buildx imagetools create --tag {latest} {source}" in calls, calls
    assert len(_moved(registry)) == len(_published()), _moved(registry)
    # The signature of the tag push hangs on the digest; this run signs nothing.
    assert [call for call in calls if call.startswith("cosign ")] == [
        call for call in calls if call.startswith("cosign verify ")
    ], calls

    # Every signature checked before the first create, every create before the first look at
    # where latest points.
    def at(found: list[str]) -> list[int]:
        return [calls.index(call) for call in found]

    verified = at([call for call in calls if call.startswith("cosign verify ")])
    rechecked = at([call for call in calls if " inspect " in call and ":latest " in call])
    assert len(rechecked) == len(_published()), calls
    assert max(verified) < min(at(_creates(calls))), calls
    assert max(at(_creates(calls))) < min(rechecked), calls


# Each image in turn: the last one the step resolves proves that it resolves all before it
# moves any.
@pytest.mark.parametrize("missing", sorted(_published()))
def test_latest_moves_nothing_while_an_image_of_the_release_is_missing(tmp_path, missing):
    result, registry, calls = _latest(tmp_path, _published() - {missing})
    assert result.returncode != 0, result.stdout + result.stderr
    assert f"{missing}:1.2.3 not found on ghcr" in result.stdout, result.stdout

    assert not _creates(calls), calls
    assert not _moved(registry)


@pytest.mark.parametrize("unsigned", sorted(_published()))
def test_latest_moves_nothing_while_an_image_lacks_the_signature_of_the_tag_push(
    tmp_path, unsigned
):
    result, registry, calls = _latest(tmp_path, _published(), STUB_UNSIGNED=f"{_REPO}/{unsigned}")
    assert result.returncode != 0, result.stdout + result.stderr
    expected = f"{unsigned}:1.2.3 ({_digest(unsigned)}) has no valid signature of"
    assert expected in result.stdout, result.stdout

    assert not _creates(calls), calls
    assert not _moved(registry)


def test_latest_stays_when_an_older_release_turns_stable(tmp_path):
    result, registry, calls = _latest(tmp_path, _published(), STUB_LATEST="v1.2.4")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "the latest release is v1.2.4, not v1.2.3" in result.stdout, result.stdout

    assert calls == [_GH_LATEST], calls
    assert not _moved(registry)


# Present, signed by the push of the tag and the latest release: only the version stops it.
@pytest.mark.parametrize("tag", ["v1.2.3-beta.1", "v1.2", "v1.2.3.4"])
def test_latest_moves_nothing_for_a_tag_that_is_not_a_plain_version(tmp_path, tag):
    result, registry, calls = _latest(tmp_path, _published(), tag=tag)
    assert result.returncode != 0, result.stdout + result.stderr
    assert f"tag {tag} is not vX.Y.Z" in result.stdout, result.stdout

    assert not _creates(calls), calls
    assert not _moved(registry)


def test_latest_says_rerun_when_a_retag_fails_midway(tmp_path):
    result, _, _ = _latest(tmp_path, _published(), STUB_CREATE_FAIL=f"{_REPO}/gateway")
    assert result.returncode != 0, result.stdout + result.stderr
    assert "gateway:latest not moved" in result.stdout, result.stdout
    assert "rerun the job" in result.stdout, result.stdout


def test_latest_says_rerun_when_the_retag_changes_the_digest(tmp_path):
    result, _, calls = _latest(tmp_path, _published(), STUB_REWRAP="1")
    assert result.returncode != 0, result.stdout + result.stderr
    assert "latest is sha256:rewrapped" in result.stdout, result.stdout
    assert "rerun the job" in result.stdout, result.stdout
    assert len(_creates(calls)) == len(_published()), calls


def test_the_latest_job_verifies_with_no_oidc_token():
    docker = _workflow("docker.yml")
    assert docker["jobs"]["latest"]["permissions"] == {"contents": "read", "packages": "write"}
    step = _step("docker.yml", "latest", _LATEST_STEP)
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}", step["env"]
    # Where the identity of _signer comes from: job build signs on the push of a tag v*.
    assert docker[True]["push"]["tags"] == ["v*"]
    assert "cosign sign" in _step("docker.yml", "build", _SIGN_STEP)["run"]


def test_compose_pulls_from_ghcr_exactly_the_published_images():
    compose = yaml.safe_load((_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    images = [service.get("image", "") for service in compose["services"].values()]
    assert {found[1] for image in images if (found := _GHCR.search(image))} == _published()


def test_the_frps_image_builds_on_the_frp_version_the_workflows_pin():
    version = _frps_base()[2]
    assert _workflow("ci.yml")["env"]["FRP_VERSION"] == version
    assert _workflow("release.yml")["env"]["FRP_VERSION"] == version


def _lockstep(
    tmp_path: Path, dockerfile: str | None = None, licences: str | None = None
) -> subprocess.CompletedProcess:
    """The pin comparison of frp-consistency on a copy of the files it reads, nothing else; the
    copy of the Dockerfile or of the licence list replaced if given."""
    tree = tmp_path / "tree"
    for name in _PINNED:
        target = tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((_ROOT / name).read_bytes())
    if dockerfile is not None:
        (tree / _FRPS_DOCKERFILE).write_text(dockerfile, encoding="utf-8")
    if licences is not None:
        (tree / "THIRD_PARTY_LICENSES.md").write_text(licences, encoding="utf-8")
    step = _step("ci.yml", "frp-consistency", "Compare the FRP_VERSION pins")
    return _run_step(step, tmp_path, tree, os.environ["PATH"])


def test_the_lockstep_job_reads_the_frp_version_of_the_frps_image(tmp_path):
    result = _lockstep(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{_FRPS_DOCKERFILE}={_frps_base()[2]}" in result.stdout.split(), result.stdout


def test_the_lockstep_job_fails_when_the_frps_image_moves_alone(tmp_path):
    base = _frps_base()
    dockerfile = (_ROOT / _FRPS_DOCKERFILE).read_text(encoding="utf-8")
    moved = dockerfile.replace(base[1], base[1].replace(f":{base[2]}", ":0.0.1", 1))
    assert moved != dockerfile

    result = _lockstep(tmp_path, moved)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "FRP_VERSION drift" in result.stdout, result.stdout + result.stderr


# R-2543: the licence list names the frpc we ship; a list without the row counts as drift too.
@pytest.mark.parametrize("row", ["| frp (`frpc`) | 0.0.1 |", "| frpc | {version} |"])
def test_the_lockstep_job_fails_when_the_licence_list_stays_behind(tmp_path, row):
    version = _frps_base()[2]
    licences = (_ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
    stale = licences.replace(f"| frp (`frpc`) | {version} |", row.format(version=version))
    assert stale != licences

    result = _lockstep(tmp_path, licences=stale)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "FRP_VERSION drift" in result.stdout, result.stdout + result.stderr


def _gateway_base() -> str:
    """The base image of the gateway, the first FROM of its Dockerfile, as the tests that run
    the gateway image look it up."""
    dockerfile = (_ROOT / _GATEWAY_DOCKERFILE).read_text(encoding="utf-8")
    base = re.search(r"^FROM (\S+)$", dockerfile, re.MULTILINE)
    assert base, f"{_GATEWAY_DOCKERFILE}: FROM <image>"
    return base[1]


def test_the_server_job_pulls_the_base_of_every_image_test_before_the_tests(tmp_path):
    job = _workflow("ci.yml")["jobs"]["server"]
    steps = [step.get("name") for step in job["steps"]]
    assert steps.index(_PULL_STEP) < steps.index("Run pytest"), steps
    step = _step("ci.yml", "server", _PULL_STEP)
    # One leg pulls, and that leg is in the matrix.
    assert step.get("if") == "matrix.python-version == '3.14'", step
    assert "3.14" in job["strategy"]["matrix"]["python-version"], job["strategy"]
    # docker as a stub that prints what it was asked to do, one line a call.
    stub = tmp_path / "bin" / "docker"
    stub.parent.mkdir()
    stub.write_text('#!/bin/sh\necho "$@"\n', encoding="utf-8")
    stub.chmod(0o755)

    path = f"{stub.parent}:{os.environ['PATH']}"
    pull = _run_step(step, tmp_path, _ROOT, path)
    assert pull.returncode == 0, pull.stdout + pull.stderr
    # The references the image tests look up before they build or start a container, each
    # pulled once: those of frps (the Go stage of its plugin among them), the last stage of the
    # Python images, the gateway and the frpc the live test of the plugin runs.
    bases = [*_bases(), _base(), _gateway_base(), FRPC_IMAGE]
    assert sorted(pull.stdout.splitlines()) == sorted(f"pull {base}" for base in bases)


def _junit(tmp_path: Path, tests: str) -> Path:
    """The JUnit XML pytest itself writes for tests, a test module named test_case."""
    module = tmp_path / "junit-case" / "test_case.py"
    module.parent.mkdir()
    module.write_text(tests, encoding="utf-8")
    xml = tmp_path / "junit-case.xml"
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"],
        cwd=module.parent,
        # The XML comes from pytest's own junitxml; the plugins of this venv add nothing to it.
        env={"PATH": os.environ["PATH"], "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return xml


# pytest logs its arguments, one a line, and copies STUB_JUNIT, if set, where --junitxml= asks.
# The same stub answers `python -m pytest`: it drops the -m pytest first.
_PYTEST_STUB = """#!/bin/sh
[ "$1 $2" != "-m pytest" ] || shift 2
printf '%s\\n' "$@" > "$STUB_LOG"
for arg in "$@"; do
  case "$arg" in
    --junitxml=*) [ -z "${STUB_JUNIT:-}" ] || cp "$STUB_JUNIT" "${arg#*=}" ;;
  esac
done
"""


# Every job that runs a Python suite with all its preconditions at hand, and so may skip nothing.
_SKIP_GATED = (
    "server",
    "monitoring",
    "ca-issuer",
    "python-lock-monitoring",
    "python-lock-ca-issuer",
)


def _skip_gate(
    tmp_path: Path, junit: Path | None, job: str = "server"
) -> tuple[list[str], subprocess.CompletedProcess]:
    """Run pytest of job with pytest (and python -m pytest) as a stub that hands over junit, then
    the step that reads the JUnit XML, both on one runner, the step from the checkout as on the
    runner; the arguments pytest got and the run of the step."""
    (tmp_path / "bin").mkdir()
    for name in ("pytest", "python"):
        stub = tmp_path / "bin" / name
        stub.write_text(_PYTEST_STUB, encoding="utf-8")
        stub.chmod(0o755)
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    log = tmp_path / "pytest.args"
    env = {"RUNNER_TEMP": str(runner_temp), "STUB_LOG": str(log)}
    if junit is not None:
        env["STUB_JUNIT"] = str(junit)
    path = f"{stub.parent}:{os.environ['PATH']}"

    tests = _run_step(_step("ci.yml", job, "Run pytest"), tmp_path, tmp_path, path, env)
    assert tests.returncode == 0, tests.stdout + tests.stderr
    gate = _run_step(_step("ci.yml", job, _SKIP_STEP), tmp_path, _ROOT, path, env)
    return log.read_text(encoding="utf-8").splitlines(), gate


@pytest.mark.parametrize("job", _SKIP_GATED)
def test_the_skip_step_follows_pytest_and_always_runs_where_all_is_at_hand(job):
    steps = [step.get("name") for step in _workflow("ci.yml")["jobs"][job]["steps"]]
    assert steps.index(_SKIP_STEP) == steps.index("Run pytest") + 1, steps
    step = _step("ci.yml", job, _SKIP_STEP)
    # The server leg that pulls the base images (the 3.15 leg skips the image tests on
    # purpose); the other jobs have one leg, with its Postgres service, and gate it always.
    want = _step("ci.yml", "server", _PULL_STEP).get("if") if job == "server" else None
    assert step.get("if") == want, step
    assert "continue-on-error" not in step, step


def test_every_python_suite_job_of_the_pr_ci_has_the_skip_step():
    # A new job that runs a Python suite gets the gate or a reason here, not silence.
    jobs = _workflow("ci.yml")["jobs"]
    running = {
        name
        for name, job in jobs.items()
        for step in job.get("steps", [])
        if re.search(r"\bpytest\b", str(step.get("run", ""))) and step.get("name") == "Run pytest"
    }
    # python-lock-server pulls no base images, so the image tests skip there on purpose; its
    # shards run what the gated server leg runs.
    assert running == {*_SKIP_GATED, "python-lock-server"}, running


@pytest.mark.parametrize("job", _SKIP_GATED)
def test_the_skip_step_passes_a_run_that_skipped_nothing(tmp_path, job):
    junit = _junit(tmp_path, "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n")
    args, gate = _skip_gate(tmp_path, junit, job)
    assert gate.returncode == 0, gate.stdout + gate.stderr
    # The step found the XML, so it reads the path pytest writes, and that path is the
    # runner's temp directory, not the checkout. -rs names each skip in the log of pytest too.
    (xml,) = (arg.removeprefix("--junitxml=") for arg in args if arg.startswith("--junitxml="))
    assert Path(xml).parent == tmp_path / "runner-temp", args
    assert "-rs" in args, args


@pytest.mark.parametrize("job", _SKIP_GATED)
def test_the_skip_step_fails_on_a_skip_and_names_each_with_its_reason(tmp_path, job):
    junit = _junit(
        tmp_path,
        "import pytest\n\n\n"
        "@pytest.fixture\ndef box():\n    pytest.skip('no base image')\n\n\n"
        "def test_runs():\n    pass\n\n\n"
        "def test_in_a_box(box):\n    pass\n\n\n"
        "class TestGateway:\n"
        "    @pytest.mark.skip(reason='no nginx')\n"
        "    def test_starts(self):\n        pass\n",
    )
    _, gate = _skip_gate(tmp_path, junit, job)
    assert gate.returncode != 0, gate.stdout + gate.stderr
    lines = (gate.stdout + gate.stderr).splitlines()
    assert "test_case::test_in_a_box: no base image" in lines, lines
    assert "test_case.TestGateway::test_starts: no nginx" in lines, lines
    assert not [line for line in lines if "test_runs" in line], lines


@pytest.mark.parametrize(
    "xml", [None, "", '<testsuites name="pytest tests"><testsuite'], ids=["none", "empty", "cut"]
)
@pytest.mark.parametrize("job", _SKIP_GATED)
def test_the_skip_step_fails_without_a_readable_junit_xml(tmp_path, xml, job):
    junit = None
    if xml is not None:
        junit = tmp_path / "broken.xml"
        junit.write_text(xml, encoding="utf-8")
    _, gate = _skip_gate(tmp_path, junit, job)
    assert gate.returncode != 0, gate.stdout + gate.stderr
    assert "no readable JUnit XML" in gate.stdout + gate.stderr, gate.stdout + gate.stderr


def test_the_playwright_install_step_gives_up_before_the_job():
    job = _workflow("ci.yml")["jobs"]["frontend-e2e"]["timeout-minutes"]
    step = _step("ci.yml", "frontend-e2e", _PLAYWRIGHT_STEP).get("timeout-minutes")
    # Actions takes a positive whole number; a YAML bool would pass isinstance(int).
    assert type(step) is int and 0 < step < job, (step, job)


def test_the_playwright_job_installs_chromium_alone(tmp_path):
    # npx as a stub that prints what it was asked to do; sudo as one that logs its arguments
    # and swallows the apt drop-in the step pipes into it.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "npx").write_text('#!/bin/sh\necho "$@"\n', encoding="utf-8")
    sudo_log = tmp_path / "sudo.log"
    (bin_dir / "sudo").write_text(f'#!/bin/sh\necho "$@" >> {sudo_log}\ncat\n', encoding="utf-8")
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)

    step = _step("ci.yml", "frontend-e2e", _PLAYWRIGHT_STEP)
    path = f"{bin_dir}:{os.environ['PATH']}"
    install = _run_step(step, tmp_path, _ROOT / step["working-directory"], path)
    assert install.returncode == 0, install.stdout + install.stderr
    # Without a browser install-deps installs the system packages of every browser Playwright
    # knows; the projects of apps/web/playwright.config.ts all run Desktop Chrome.
    assert [line.split() for line in install.stdout.splitlines()] == [
        ["playwright", "install-deps", "chromium"],
        ["playwright", "install", "chromium"],
    ]
    assert sudo_log.read_text(encoding="utf-8").split() == [
        "tee",
        "/etc/apt/apt.conf.d/80-ci-retries",
    ]
    # install-deps runs dpkg, which the kill of retry.sh must never hit.
    (deps,) = (line for line in step["run"].splitlines() if "install-deps" in line)
    assert "retry.sh" not in deps, deps


@pytest.mark.parametrize("job", ["ca-issuer", "python-lock-ca-issuer"])
def test_the_ca_issuer_jobs_run_the_postgres_tests_against_a_service(job):
    spec = _workflow("ci.yml")["jobs"][job]
    env = spec.get("env", {})
    postgres = spec.get("services", {}).get("postgres")
    assert postgres and postgres["image"].startswith("postgres:"), spec.get("services")
    db = postgres["env"]
    (port,) = (mapping.split(":")[0] for mapping in postgres["ports"])
    # The fixture pg_engine of apps/ca-issuer/tests/test_db_token_store.py skips unless
    # AH_TEST_DB names a Postgres; this one is the database of the service.
    assert env.get("AH_TEST_DB") == (
        f"postgresql+psycopg://{db['POSTGRES_USER']}:{db['POSTGRES_PASSWORD']}"
        f"@localhost:{port}/{db['POSTGRES_DB']}"
    ), env
    # The rest of the suite stays on the in-memory token store: with a DATABASE_URL the
    # issuer would read its tokens from tables only the server's migrations create.
    assert "DATABASE_URL" not in env, env


def test_ci_shellchecks_the_frps_supervisor_as_posix_sh():
    run = _step("ci.yml", "ops-scripts", "shellcheck")["run"]
    calls = [
        shlex.split(line) for line in run.splitlines() if line.lstrip().startswith("shellcheck")
    ]
    supervisor = [call for call in calls if _SUPERVISOR in call]
    assert len(supervisor) == 1, run
    call = supervisor[0]
    # The parts it sources, by the glob the shell expands.
    assert "apps/frps/frps-supervisor/*.sh" in call, call
    assert "-s" in call and call[call.index("-s") + 1] == "sh", call


# R-2233: the BuildKit frontend runs inside the build like a base image, so it is pinned the same way.
_SYNTAX = re.compile(r"^#\s*syntax\s*=\s*(\S+)", re.IGNORECASE | re.MULTILINE)


def test_every_dockerfile_frontend_is_pinned_by_digest():
    files = subprocess.run(
        ["git", "ls-files", "*Dockerfile", "*.Dockerfile"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    seen = []
    for name in files:
        for ref in _SYNTAX.findall((_ROOT / name).read_text(encoding="utf-8")):
            seen.append(name)
            assert re.fullmatch(r"[\w./:-]+@sha256:[0-9a-f]{64}", ref), (name, ref)
    assert "Dockerfile" in seen, seen
