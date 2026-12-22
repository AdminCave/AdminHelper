#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# agent_package_license_test.sh - frpc in the agent packages is Apache-2.0 (R-1985): the
# license text in third_party/frp/ is the unmodified one of the pinned frp release, the .deb
# built by apps/agent/build-deb.sh carries it and a DEP-5 copyright naming frpc, and the rpm
# spec declares both licenses and installs the text with %license. The .deb is built from a
# copy of the packaging files in a temp dir, so the checkout stays untouched; the rpm itself
# is built and installed by the multibox scenario (--rpm), here only its spec is read.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
command -v dpkg-deb >/dev/null || { echo "SKIP: dpkg-deb missing"; exit 75; }

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
fail=0
ok()  { echo "  ok: $*"; }
bad() { echo "  FAIL: $*"; fail=1; }

# The text of fatedier/frp v0.72.0 (LICENSE); a frp bump that changes it changes this pin.
want=c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08
got="$(sha256sum "$ROOT/third_party/frp/LICENSE" | cut -d' ' -f1)"
[ "$got" = "$want" ] && ok "third_party/frp/LICENSE is the frp v0.72.0 text" \
    || bad "third_party/frp/LICENSE sha256 $got, want $want"

# --- .deb ---------------------------------------------------------------------
mkdir -p "$T/repo/apps/agent/bin" "$T/repo/third_party/frp"
cp -r "$ROOT/apps/agent/deb" "$ROOT/apps/agent/systemd" "$T/repo/apps/agent/"
cp "$ROOT/apps/agent/build-deb.sh" "$ROOT/apps/agent/build-common.sh" "$T/repo/apps/agent/"
cp "$ROOT/third_party/frp/LICENSE" "$T/repo/third_party/frp/"
printf 'agent\n' > "$T/repo/apps/agent/bin/adminhelper-agent"
printf 'frpc\n' > "$T/repo/frpc"
rc=0; VERSION=0.0.0 bash "$T/repo/apps/agent/build-deb.sh" > "$T/deb.log" 2>&1 || rc=$?
deb="$T/repo/adminhelper-agent_0.0.0_amd64.deb"
if [ "$rc" -eq 0 ] && [ -f "$deb" ]; then
    ok "build-deb.sh builds"
    dpkg-deb -x "$deb" "$T/x"
    doc="$T/x/usr/share/doc/adminhelper-agent"
    cmp -s "$doc/frpc-LICENSE" "$ROOT/third_party/frp/LICENSE" \
        && ok "the .deb carries the frp license text" || bad "no or a different frpc-LICENSE in the .deb"
    if [ -f "$doc/copyright" ]; then
        head -1 "$doc/copyright" | grep -qx 'Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/' \
            && ok "copyright is DEP-5" || bad "copyright lacks the DEP-5 Format line"
        n="$(awk '/^Files: usr\/bin\/frpc$/{f=1;next} /^Files:/{f=0} f && /^License: Apache-2.0$/' "$doc/copyright" | grep -c .)"
        [ "$n" = 1 ] && ok "copyright names usr/bin/frpc as Apache-2.0" || bad "copyright: no Apache-2.0 paragraph for usr/bin/frpc"
    else
        bad "no /usr/share/doc/adminhelper-agent/copyright in the .deb"
    fi
    [ -f "$T/x/usr/bin/frpc" ] && ok "frpc is still in the .deb" || bad "frpc missing from the .deb"
else
    bad "build-deb.sh rc=$rc: $(tail -5 "$T/deb.log")"
fi

# --- rpm spec -----------------------------------------------------------------
spec="$ROOT/apps/agent/rpm/adminhelper-agent.spec"
n="$(grep -cxE 'License:[[:space:]]+GPL-3\.0-or-later AND Apache-2\.0' "$spec")"
[ "$n" = 1 ] && ok "spec License names both licenses" || bad "spec License is not 'GPL-3.0-or-later AND Apache-2.0'"
n="$(sed -n '/^%files$/,/^%post$/p' "$spec" | grep -cx '%license frpc-LICENSE')"
[ "$n" = 1 ] && ok "spec installs frpc-LICENSE with %license" || bad "no '%license frpc-LICENSE' in %files"
n="$(grep -c 'cp third_party/frp/LICENSE "${SRCDIR}/frpc-LICENSE"' "$ROOT/apps/agent/build-rpm.sh")"
[ "$n" = 1 ] && ok "build-rpm.sh puts the text into the source tree" || bad "build-rpm.sh does not copy third_party/frp/LICENSE"

# --- Windows release asset ----------------------------------------------------
n="$(grep -cxE '[[:space:]]+cp third_party/frp/LICENSE dist/frpc-windows-x86_64\.LICENSE\.txt' "$ROOT/.github/workflows/release.yml")"
[ "$n" = 1 ] && ok "release.yml publishes the text beside frpc for Windows" || bad "release.yml does not copy third_party/frp/LICENSE to dist/frpc-windows-x86_64.LICENSE.txt"

[ "$fail" -eq 0 ] && echo "agent_package_license_test: PASS" || echo "agent_package_license_test: FAIL"
exit "$fail"
