# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare the Rust pin of the desktop backend with the current stable release (audit.yml).

cargo audit reads crates, not the standard library, so a fix there reaches us only with a raise of
the pin (R-2529). Exit 0: the pin is the stable release or newer. 1: stable is newer. 2: one of the
two versions cannot be read.

Usage: rust_pin.py <rust-toolchain.toml> <channel-rust-stable.toml>
"""

import re
import sys
import tomllib


def _version(text: str) -> tuple[int, ...]:
    match = re.match(r"(\d+)\.(\d+)\.(\d+)(?= |$)", text)
    if not match:
        raise ValueError(f"no release version: {text!r}")
    return tuple(int(part) for part in match.groups())


def main(argv: list[str]) -> int:
    try:
        with open(argv[1], "rb") as fh:
            pin = tomllib.load(fh)["toolchain"]["channel"]
        with open(argv[2], "rb") as fh:
            stable = tomllib.load(fh)["pkg"]["rust"]["version"]
        behind = _version(pin) < _version(stable)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as err:
        print(f"::error::cannot compare the Rust pin: {err!r}")
        return 2
    print(f"pin {pin}, stable {stable}")
    if behind:
        print(f"::error::Rust {stable} is out, rust-toolchain.toml pins {pin}: raise the pin")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
