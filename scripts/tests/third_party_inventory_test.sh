#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# third_party_inventory_test.sh - gen-third-party-licenses.sh in a tree of its own with stub
# tools on PATH (R-2378): one inventory file per component, the skips it announces without a
# toolchain or node_modules, and a failing pip stops it.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
pass=0 fail=0
ok()  { echo "  ok   $*"; pass=$((pass + 1)); }
bad() { echo "  FAIL $*"; fail=$((fail + 1)); }

R="$T/repo"
mkdir -p "$R/scripts" "$R/apps/agent" "$R/apps/desktop/src-tauri" "$R/apps/desktop/ui/node_modules" \
    "$R/apps/web/node_modules" "$R/apps/desktop/e2e"
cp "$ROOT/scripts/gen-third-party-licenses.sh" "$R/scripts/"
for app in server monitoring ca-issuer; do
    mkdir -p "$R/apps/$app"
    echo 'x==1' > "$R/apps/$app/requirements.txt"
done

# The tools the script calls, and no others of the real ones: PATH holds only the stubs and
# links to the coreutils it needs.
BIN="$T/bin"; SYS="$T/sys"; mkdir -p "$BIN" "$SYS" "$T/gopath/bin" "$T/tmp"
for tool in bash env dirname mkdir mktemp rm wc grep cat chmod; do
    ln -s "$(command -v "$tool")" "$SYS/$tool"
done
stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" > "$1"; chmod +x "$1"; }
# python3 -m venv <dir>: a venv whose pip logs its arguments and whose pip-licenses prints two
# packages.
stub "$BIN/python3" 'dir="$3"; mkdir -p "$dir/bin"
printf "#!/usr/bin/env bash\necho \"\$@\" >> \"\$STUB_LOG/pip.log\"\ncase \"\$*\" in *\"\${STUB_PIP_FAIL:-no-such-call}\"*) exit 1 ;; esac\n" > "$dir/bin/pip"
printf "#!/usr/bin/env bash\nprintf \"Name,License\\\\na,MIT\\\\nb,MIT\\\\n\"\n" > "$dir/bin/pip-licenses"
chmod +x "$dir/bin/pip" "$dir/bin/pip-licenses"'
stub "$BIN/go" '[ "$1" = env ] && echo "$STUB_GOPATH"; echo "go $*" >> "$STUB_LOG/go.log"'
stub "$T/gopath/bin/go-licenses" 'echo "pkg-$GOOS,url,MIT"'
stub "$BIN/cargo" '[ "$*" = "license --json" ] && echo "[]" || echo "MIT (1)"'
stub "$BIN/cargo-license" 'exit 0'
stub "$BIN/npx" 'printf "{\n  \"a@1\": {\n    \"licenses\": \"MIT\"\n  }\n}\n"'

# run <out-dir> <path> [VAR=value…]
run() {
    local out="$1" path="$2"; shift 2
    env -i PATH="$path" TMPDIR="$T/tmp" STUB_LOG="$T" STUB_GOPATH="$T/gopath" "$@" \
        bash "$R/scripts/gen-third-party-licenses.sh" "$out" >"$T/out.log" 2>&1
}

echo "all toolchains"
rc=0; run "$T/inv" "$BIN:$SYS" || rc=$?
[ "$rc" -eq 0 ] && ok "runs through" || bad "rc=$rc $(cat "$T/out.log")"
for f in python-server.csv python-monitoring.csv python-ca-issuer.csv go-linux.csv go-windows.csv rust.json \
    js-desktop-ui.json js-web.json; do
    [ -s "$T/inv/$f" ] && ok "writes $f" || bad "missing or empty: $f"
done
grep -qF 'python/server -> 2 packages' "$T/out.log" && ok "counts the packages without the header" \
    || bad "count: $(cat "$T/out.log")"
grep -qF 'pkg-linux' "$T/inv/go-linux.csv" && grep -qF 'pkg-windows' "$T/inv/go-windows.csv" \
    && ok "one Go report per target OS" || bad "Go reports: $(cat "$T"/inv/go-*.csv)"
[ "$(cat "$T/go.log")" = "$(printf 'go install github.com/google/go-licenses@v1.6.0\ngo env GOPATH')" ] \
    && ok "installs the pinned go-licenses" || bad "go calls: $(cat "$T/go.log")"
grep -qF 'skip js/desktop/e2e (run npm ci first)' "$T/out.log" && [ ! -e "$T/inv/js-desktop-e2e.json" ] \
    && ok "an app without node_modules is named and skipped" || bad "e2e: $(cat "$T/out.log")"
# The whole log: the pinned tool and that app's requirements.txt per venv, and nothing else.
want="$(for app in server monitoring ca-issuer; do
    printf 'install -q --upgrade pip pip-licenses==6.0.2\ninstall -q -r %s\n' "$R/apps/$app/requirements.txt"
done)"
[ "$(cat "$T/pip.log")" = "$want" ] && ok "installs the shipped requirements only" \
    || bad "pip calls: $(cat "$T/pip.log")"
[ -z "$(ls -A "$T/tmp")" ] && ok "the throwaway venvs are removed" || bad "left: $(ls "$T/tmp")"

echo "no go, no cargo"
rm -f "$BIN/go" "$BIN/cargo" "$BIN/cargo-license"
rc=0; run "$T/inv2" "$BIN:$SYS" || rc=$?
[ "$rc" -eq 0 ] && grep -qF 'skip go (no toolchain)' "$T/out.log" && grep -qF 'skip rust (no cargo)' "$T/out.log" \
    && ok "a missing toolchain is named and skipped" || bad "rc=$rc $(cat "$T/out.log")"

echo "failing pip"
# Either of the two installs of a venv: the pinned tool, then the shipped requirements.
for call in pip-licenses==6.0.2 -r; do
    out="$T/inv3$call"
    rc=0; run "$out" "$BIN:$SYS" STUB_PIP_FAIL="$call" || rc=$?
    [ "$rc" -ne 0 ] && [ ! -e "$out/python-server.csv" ] && ok "a pip that fails on $call stops the run" \
        || bad "rc=$rc $(cat "$T/out.log")"
done

echo ""
echo "third_party_inventory_test: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
