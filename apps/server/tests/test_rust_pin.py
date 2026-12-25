# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""rust_pin.py: the weekly audit turns red once stable Rust is newer than our pin (R-2529)."""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / ".github" / "scripts" / "rust_pin.py"
_PIN = "apps/desktop/src-tauri/rust-toolchain.toml"


def _run(tmp_path, pin, channel):
    toolchain = tmp_path / "rust-toolchain.toml"
    toolchain.write_text(pin, encoding="utf-8")
    manifest = tmp_path / "channel.toml"
    manifest.write_text(channel, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(_SCRIPT), str(toolchain), str(manifest)],
        capture_output=True,
        text=True,
        check=False,
    )


def _pin(version):
    return f'[toolchain]\nchannel = "{version}"\n'


def _channel(version):
    return (
        'manifest-version = "2"\n[pkg.cargo]\nversion = "9.9.9 (x)"\n'
        f'[pkg.rust]\nversion = "{version}"\n'
    )


@pytest.mark.parametrize(
    ("pin", "stable", "rc"),
    [
        ("1.100.1", "1.100.1 (4fe83d837 2026-12-01)", 0),
        ("1.101.0", "1.100.1 (4fe83d837 2026-12-01)", 0),
        ("1.100.1", "1.100.2 (4fe83d837 2026-12-01)", 1),
        ("1.99.0", "1.100.0 (4fe83d837 2026-12-01)", 1),
        ("stable", "1.100.1 (4fe83d837 2026-12-01)", 2),
        ("1.100", "1.100.1 (4fe83d837 2026-12-01)", 2),
        ("1.100.1", "nightly", 2),
    ],
)
def test_the_pin_is_compared_with_the_stable_release(tmp_path, pin, stable, rc):
    done = _run(tmp_path, _pin(pin), _channel(stable))
    assert done.returncode == rc, done.stdout + done.stderr
    assert ("::error::" in done.stdout) == (rc != 0)


@pytest.mark.parametrize("channel", ["", "<html>not found</html>", "[pkg.rust]\n"])
def test_an_unreadable_channel_is_an_error_not_a_pass(tmp_path, channel):
    assert _run(tmp_path, _pin("1.100.1"), channel).returncode == 2


def test_the_audit_compares_our_pin_weekly_and_not_on_a_pull_request(tmp_path):
    text = (_ROOT / ".github" / "workflows" / "audit.yml").read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["rust"]["steps"]
    step = next(s for s in steps if s.get("name") == "Rust pin against the stable release")
    assert step["if"] == "${{ !cancelled() && github.event_name != 'pull_request' }}"
    assert "continue-on-error" not in step and "working-directory" not in step
    assert f'rust_pin.py {_PIN} "$RUNNER_TEMP/channel.toml"' in step["run"]
    done = _run(tmp_path, (_ROOT / _PIN).read_text(encoding="utf-8"), _channel("0.0.1 (x)"))
    assert done.returncode == 0, done.stdout
