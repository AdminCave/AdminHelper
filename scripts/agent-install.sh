#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# agent-install.sh — one-command AdminHelper agent rollout for Debian/Ubuntu
# (apt) and Rocky/Alma/RHEL (dnf) hosts, against a running AdminHelper server.
#
#   curl -fsSL https://raw.githubusercontent.com/AdminCave/AdminHelper/main/scripts/agent-install.sh \
#     | sudo bash -s -- --server https://srm.example.com \
#         --server-id <id> --ca-fp <sha256>
#
# Without --token the script asks for the provisioning token on /dev/tty, hidden,
# so it stays out of the shell history and the one-liner. Unattended rollouts
# (Ansible, cloud-init) pass --token <provision-token> instead.
#
# Trust model (fail-closed at every step):
#   * Packages: the server's repo plane (:8445) is served over an UNVERIFIED
#     transport by design (a fresh host cannot know the internal CA yet) —
#     authenticity hangs on the repo's OpenPGP signature, like any distro
#     mirror. Of the keyring fetched from the server ONLY the key whose primary
#     fingerprint HARD-matches the pinned project key below (self-built repos
#     override with --gpg-fp) is installed; any other key in it is dropped.
#   * Server identity: with --ca-fp (value shown in the desktop's provisioning
#     tab) the agent verifies the internal CA IN the TLS handshake — the
#     one-time token never leaves this host unverified. Without it the agent
#     falls back to trust-on-first-use and prints the pinned fingerprint for an
#     out-of-band check. An agent too old for --ca-fp aborts a run that names one.
#   * Steady state: after a successful mTLS enrollment the repo TLS config is
#     flipped from "unverified transport" to pinning the enrolled internal CA
#     (/etc/adminhelper/identity/ca.crt; apt gets a public 0644 copy in
#     /etc/apt/adminhelper-ca.crt, the agent keeps it current) — future
#     `apt upgrade` / `dnf upgrade` verify both the transport AND the signature.
#
# Options:
#   --server URL      AdminHelper server URL (required, https)
#   --token T         one-time provision token; omitted but --server-id given ->
#                     read from /dev/tty (keeps the secret out of the one-liner)
#   --server-id ID    server entry ID (from the desktop's provisioning tab)
#   --ca-fp FP        SHA-256 fingerprint of the internal CA (desktop tab)
#   --gpg-fp FP       expected repo-signing-key fingerprint (default: project key)
#   --repo-port N     repo plane port (default 8445)
#   --from-github     install the latest release .deb from GitHub instead of the
#                     server repo (minisign-verified; apt hosts only)
#
# Without --token/--server-id the script only sets up the repo and installs or
# updates the package (no provisioning).

# The whole script is one function, called on the last line: piped from curl, bash
# runs nothing of a download cut short (R-2226).
main() {
set -euo pipefail

_TMPROOT="$(mktemp -d)"
# REPO_BOOTSTRAPPED=1 while this run holds an enrolled host in the bootstrap repo stance
# (a provisioning run fetches the index that way, write_repo_tls). Whatever ends the
# run before it pins again (a failed provision, a missing token, a failed package
# install, a signal), the EXIT trap gives the host the stance of its CA back.
REPO_BOOTSTRAPPED=0
trap 'rm -rf "$_TMPROOT"; [ "$REPO_BOOTSTRAPPED" != 1 ] || [ ! -f "$IDENTITY_CA" ] || write_repo_tls' EXIT

# The AdminCave release repo-signing key (OpenPGP fingerprint) — the published
# value from docs/admin/agent-deployment.html. Key rotation must update both.
GPG_FP_DEFAULT="912E1EC637F49C978EAD47DF926B404297E9DC1C"
# minisign public key for --from-github release verification. MUST stay in sync
# with scripts/install.sh and scripts/update.sh (same key, three pin sites).
MINISIGN_PUBKEY="RWTU2kEztd3UWTF8HW26S8MWWiTUe6oz38I7rTBBSOvmQ3SHmszo6llJ"
REPO="AdminCave/AdminHelper"
API_BASE="${AH_API_BASE:-https://api.github.com}"
DL_BASE="${AH_DL_BASE:-https://github.com}"

# System paths — overridable for the hermetic sandbox test only (AH_*).
KEYRING_DIR="${AH_KEYRING_DIR:-/usr/share/keyrings}"
APT_SOURCES_DIR="${AH_APT_SOURCES_DIR:-/etc/apt/sources.list.d}"
APT_CONF_DIR="${AH_APT_CONF_DIR:-/etc/apt/apt.conf.d}"
YUM_REPO_DIR="${AH_YUM_REPO_DIR:-/etc/yum.repos.d}"
RPM_KEY_DIR="${AH_RPM_KEY_DIR:-/etc/pki/rpm-gpg}"
IDENTITY_CA="${AH_IDENTITY_CA:-/etc/adminhelper/identity/ca.crt}"
# apt reads CAInfo as the unprivileged _apt user, which cannot enter the 0700
# /etc/adminhelper; the agent rewrites this copy on every identity store (R-0810).
REPO_CA="${AH_REPO_CA:-/etc/apt/adminhelper-ca.crt}"

SERVER_URL=""
TOKEN=""
SERVER_ID=""
CA_FP=""
GPG_FP="$GPG_FP_DEFAULT"
REPO_PORT=8445
FROM_GITHUB=0

log()  { echo "[agent-install] $*"; }
warn() { echo "[agent-install] WARNING: $*" >&2; }
die()  { echo "[agent-install] ERROR: $*" >&2; exit 1; }

# A fresh Debian/Ubuntu host runs unattended-upgrades right after boot, so the
# very first apt call of an install often races it. Without this the run died on
# "Could not get lock /var/lib/apt/lists/lock" — reported as a repo/TLS problem,
# which sent people looking in entirely the wrong place. Waits for all four
# apt/dpkg locks; on timeout it proceeds so a stuck lock cannot hang the install
# forever (apt then produces its own, accurate error).
# Covers the dpkg locks only: `apt-get update` takes /var/lib/apt/lists/lock, for
# which apt has no timeout knob (verified in apt-pkg/update.cc) — that one is
# handled by wait_apt_lock plus the retry around the update below. Unknown -o
# options are ignored by older apt (verified), so this is safe on oldstable.
APT_LOCK_OPTS="-o DPkg::Lock::Timeout=300"

wait_apt_lock() {
    # APT_LOCK_OPTS below is the primary mechanism — apt blocks on the lock itself
    # and needs no extra binary. This loop is the add-on that also covers the dpkg
    # locks and produces a readable log line; it needs `fuser` (package psmisc,
    # Priority: optional), which minimal images may lack.
    if ! command -v fuser >/dev/null 2>&1; then
        warn "fuser not found (psmisc) — relying on apt's own lock timeout only."
        return 0
    fi
    local locks="/var/lib/dpkg/lock-frontend /var/lib/dpkg/lock /var/lib/apt/lists/lock /var/cache/apt/archives/lock"
    local l held waited=0
    while [ "$waited" -lt 300 ]; do
        held=0
        for l in $locks; do
            [ -e "$l" ] || continue
            fuser "$l" >/dev/null 2>&1 && { held=1; break; }
        done
        [ "$held" = 0 ] && return 0
        [ "$waited" = 0 ] && log "waiting for another apt/dpkg process to finish ..."
        sleep 5; waited=$((waited + 5))
    done
    warn "apt/dpkg lock still held after 5 min — continuing anyway."
}

while [ $# -gt 0 ]; do
    case "$1" in
        --server) SERVER_URL="${2:?}"; shift ;;
        --token) TOKEN="${2:?}"; shift ;;
        --server-id) SERVER_ID="${2:?}"; shift ;;
        --ca-fp) CA_FP="${2:?}"; shift ;;
        --gpg-fp) GPG_FP="${2:?}"; shift ;;
        --repo-port) REPO_PORT="${2:?}"; shift ;;
        --from-github) FROM_GITHUB=1 ;;
        -h|--help) sed -n '6,/^$/p' "$0"; exit 0 ;;
        *) die "unknown option: $1" ;;
    esac
    shift
done

[ -n "$SERVER_URL" ] || die "--server is required (https://...)"
case "$SERVER_URL" in
    https://*) ;;
    *) die "--server must be an https:// URL" ;;
esac
[ -z "$TOKEN" ] || [ -n "$SERVER_ID" ] || die "--token requires --server-id"
if [ "$(id -u)" != 0 ] && [ "${AH_ALLOW_NONROOT:-0}" != 1 ]; then
    die "must run as root (sudo) — it writes package sources and installs packages"
fi
# The repo, the release .deb and the .rpm carry amd64 builds only (R-2228): stop
# before a source, a keyring or a package lands on a host that cannot run them.
_arch=$(uname -m)
[ "$_arch" = x86_64 ] \
    || die "this host is $_arch; the AdminHelper agent is built for x86_64 (amd64) only. Nothing was changed."

# host[:port] -> bare host (brackets kept for IPv6); the repo plane has its own port.
HOST="$SERVER_URL"
HOST="${HOST#https://}"
HOST="${HOST%%/*}"
case "$HOST" in
    \[*\]*) HOST="${HOST%%]*}]" ;;  # [::1]:8443 -> [::1]
    *) HOST="${HOST%%:*}" ;;
esac
[ -n "$HOST" ] || die "could not derive a host from $SERVER_URL"
REPO_BASE="${AH_REPO_BASE:-https://${HOST}:${REPO_PORT}}"

# Package manager: AH_PKG_MGR override (tests), else auto-detect.
PKG_MGR="${AH_PKG_MGR:-}"
if [ -z "$PKG_MGR" ]; then
    if command -v apt-get >/dev/null 2>&1; then PKG_MGR=apt
    elif command -v dnf >/dev/null 2>&1; then PKG_MGR=dnf
    else die "neither apt-get nor dnf found — unsupported distribution"
    fi
fi

ensure_gpg() {
    command -v gpg >/dev/null 2>&1 && return 0
    log "gpg not present — installing it from the distro repo..."
    case "$PKG_MGR" in
        apt) wait_apt_lock; apt-get update -qq >/dev/null 2>&1 || true
             # shellcheck disable=SC2086  # word splitting of the -o pair is intended
             apt-get install -y $APT_LOCK_OPTS gnupg >/dev/null ;;
        dnf) dnf install -y gnupg2 >/dev/null ;;
    esac
    command -v gpg >/dev/null 2>&1 || die "gpg is required for the keyring fingerprint check"
}

# primary_fprs HOME FILE — one line per primary key in FILE: the fingerprint of
# the first fpr record after its pub record, "?" if none follows. A designated
# revoker (rvk) stands between the two and carries the revoker's fingerprint in
# its own field, so it is passed over; any other record ends the search.
primary_fprs() {
    local listing
    listing=$(gpg --homedir "$1" --batch --no-autostart --show-keys --with-colons "$2" 2>/dev/null) || true
    awk -F: 'p && $1 == "rvk" {next} p {print ($1 == "fpr" ? toupper($10) : "?"); p = 0} $1 == "pub" {p = 1} END {if (p) print "?"}' <<<"$listing"
}

# pinned_keyring IN OUT [GPG_OPTION...] — write to OUT only the key of IN whose
# PRIMARY fingerprint is GPG_FP, as gpg exports it from a throwaway keyring
# (options such as --armor go to that export). Only OUT is installed, so another
# key in the downloaded file is never trusted, wherever the pinned one stands.
# This IS the trust root for package authenticity; no such key means a wrong
# --gpg-fp, a stale doc value, or an active MITM — abort either way.
pinned_keyring() {
    local in="$1" out="$2" home="$_TMPROOT/gnupg" want got
    shift 2
    want=$(printf '%s' "$GPG_FP" | tr -d ': ' | tr 'a-f' 'A-F')
    # Hex only: the pin becomes a gpg argument below.
    case "$want" in *[!0123456789ABCDEF]*) want="" ;; esac
    [ ${#want} -eq 40 ] || die "--gpg-fp must be a 40-hex OpenPGP fingerprint"
    # --no-autostart: gpg would otherwise start a gpg-agent for this homedir.
    install -d -m 0700 "$home"
    gpg --homedir "$home" --batch --no-autostart --import "$in" >/dev/null 2>&1 \
        || die "downloaded keyring is not a readable OpenPGP key"
    # gpg --export with a subkey fingerprint hands out the whole primary key;
    # the check of the primary fingerprint below is what refuses it.
    gpg --homedir "$home" --batch --no-autostart "$@" --export "$want" > "$out" 2>/dev/null \
        || die "could not export the pinned repo key"
    got=$(primary_fprs "$home" "$out")
    if [ "$got" != "$want" ]; then
        got=$(primary_fprs "$home" "$in" | tr '\n' ' ')
        got="${got% }"
        die "repo keyring fingerprint mismatch — got ${got:-no key}, expected ${want}. Refusing (possible MITM or wrong --gpg-fp)."
    fi
    log "repo signing key verified: $want"
}

setup_repo_apt() {
    ensure_gpg
    # -k on purpose: transport to the certless repo plane is unverified during
    # bootstrap; the fingerprint check right below carries the authenticity.
    curl -fsSk --connect-timeout 10 "${REPO_BASE}/apt/adminhelper-archive-keyring.gpg" -o "$_TMPROOT/keyring.gpg" \
        || die "could not fetch the repo keyring from ${REPO_BASE}/apt/ (server without a signed repo? use --from-github or the release .deb)"
    pinned_keyring "$_TMPROOT/keyring.gpg" "$_TMPROOT/pinned.gpg"
    install -D -m 0644 "$_TMPROOT/pinned.gpg" "${KEYRING_DIR}/adminhelper-archive-keyring.gpg"

    install -d -m 0755 "$APT_SOURCES_DIR" "$APT_CONF_DIR"
    cat > "${APT_SOURCES_DIR}/adminhelper.sources" <<EOF
Types: deb
URIs: ${REPO_BASE}/apt
Suites: stable
Components: main
Architectures: amd64
Signed-By: ${KEYRING_DIR}/adminhelper-archive-keyring.gpg
EOF
    write_repo_tls "${SERVER_ID:+bootstrap}"
    log "apt source configured (${REPO_BASE}/apt, Signed-By pinned)."
    # Error-Mode=any: index fetch failures are mere warnings by default (exit 0),
    # which would let the run limp on and die confusingly at install time.
    wait_apt_lock
    # Retry, because the lists lock is the one apt cannot wait on and the one that
    # actually broke installs on freshly booted hosts. Without fuser present this
    # retry is the ONLY protection for it.
    _apt_update_ok=0
    for _try in 1 2 3; do
        # LC_ALL=C: the expiry check below reads apt's message, which is translated otherwise.
        # shellcheck disable=SC2086  # word splitting of the -o pair is intended
        if _apt_out=$(LC_ALL=C apt-get update -qq $APT_LOCK_OPTS -o APT::Update::Error-Mode=any 2>&1); then
            [ -z "$_apt_out" ] || printf '%s\n' "$_apt_out" >&2
            _apt_update_ok=1; break
        fi
        [ -z "$_apt_out" ] || printf '%s\n' "$_apt_out" >&2
        # The repo's Release file is valid for 180 days after the server's release build
        # (apps/agent/build-repo.sh, against freeze and replay); a retry cannot help (R-1982).
        _expired=$(grep -F "${REPO_BASE}/apt" <<<"$_apt_out" | grep -m1 -o 'is expired (invalid since [^)]*)' || true)
        [ -z "$_expired" ] \
            || die "the AdminHelper package repo on the server $_expired: its signature runs 180 days from the server's release build. Update the AdminHelper server (scripts/update.sh), then run this command again."
        [ "$_try" -lt 3 ] && { log "apt-get update failed (attempt $_try/3) — retrying in 15s"; sleep 15; wait_apt_lock; }
    done
    [ "$_apt_update_ok" = 1 ] \
        || die "apt-get update failed after 3 attempts — repo unreachable, TLS/GPG problem, or another apt process holds the lock"
    wait_apt_lock
    # shellcheck disable=SC2086  # word splitting of the -o pair is intended
    apt-get install -y $APT_LOCK_OPTS adminhelper-agent || die "apt-get install adminhelper-agent failed"
}

setup_repo_dnf() {
    ensure_gpg
    curl -fsSk --connect-timeout 10 "${REPO_BASE}/rpm/RPM-GPG-KEY-adminhelper" -o "$_TMPROOT/rpmkey.asc" \
        || die "could not fetch the repo key from ${REPO_BASE}/rpm/ (server without a signed repo?)"
    pinned_keyring "$_TMPROOT/rpmkey.asc" "$_TMPROOT/pinned.asc" --armor
    # gpgkey points at the LOCAL, fingerprint-verified file — never back at the
    # unverified transport.
    install -D -m 0644 "$_TMPROOT/pinned.asc" "${RPM_KEY_DIR}/RPM-GPG-KEY-adminhelper"

    install -d -m 0755 "$YUM_REPO_DIR"
    write_repo_tls "${SERVER_ID:+bootstrap}"
    log "dnf repo configured (${REPO_BASE}/rpm, gpgcheck+repo_gpgcheck)."
    dnf install -y adminhelper-agent || die "dnf install adminhelper-agent failed"
}

# write_repo_tls [bootstrap] writes the repo TLS stance by whether this host is enrolled:
# with the identity CA the repo pins it (hardened steady state), without it the
# bootstrap stance, where the GPG signature carries package authenticity. Every run
# decides here, so a later run on an enrolled host keeps the pinned stance. A
# provisioning run (--server-id) passes "bootstrap" before it enrolls: the CA on the
# host may belong to another server's PKI, which would fail the repo handshake before
# provision could replace it; that run pins after enrolling.
write_repo_tls() {
    case "$PKG_MGR" in
        apt)
            # Scope is the PLAIN host — apt does not match a host:port scope key here
            # (verified against a real apt: the port-qualified form is silently ignored
            # and the handshake still fails).
            [ ! -f "$IDENTITY_CA" ] || [ "${1:-}" != bootstrap ] || REPO_BOOTSTRAPPED=1
            if [ -f "$IDENTITY_CA" ] && [ "${1:-}" != bootstrap ]; then
                REPO_BOOTSTRAPPED=0
                install -D -m 0644 "$IDENTITY_CA" "$REPO_CA" || die "could not copy the internal CA to ${REPO_CA} for apt"
                cat > "${APT_CONF_DIR}/99adminhelper-ca" <<EOF
Acquire::https::${HOST}::CAInfo "${REPO_CA}";
EOF
            else
                cat > "${APT_CONF_DIR}/99adminhelper-ca" <<EOF
Acquire::https::${HOST}::Verify-Peer "false";
EOF
            fi
            ;;
        dnf)
            [ ! -f "$IDENTITY_CA" ] || [ "${1:-}" != bootstrap ] || REPO_BOOTSTRAPPED=1
            if [ -f "$IDENTITY_CA" ] && [ "${1:-}" != bootstrap ]; then
                REPO_BOOTSTRAPPED=0
                write_dnf_repo "sslcacert=${IDENTITY_CA}"
            else
                write_dnf_repo "sslverify=0"
            fi
            ;;
    esac
}

# write_dnf_repo TLS_LINE — single source for the .repo body, so the bootstrap
# and the post-enroll hardened variant cannot drift apart.
write_dnf_repo() {
    cat > "${YUM_REPO_DIR}/adminhelper.repo" <<EOF
[adminhelper]
name=AdminHelper Agent
baseurl=${REPO_BASE}/rpm
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=file://${RPM_KEY_DIR}/RPM-GPG-KEY-adminhelper
$1
EOF
}

install_from_github() {
    [ "$PKG_MGR" = apt ] || die "--from-github supports apt hosts only (no reliable minisign package for dnf distros) — download the release .rpm manually instead"
    command -v minisign >/dev/null 2>&1 || {
        log "minisign not present — installing it from the distro repo..."
        wait_apt_lock; apt-get update -qq >/dev/null 2>&1 || true
        # shellcheck disable=SC2086  # word splitting of the -o pair is intended
        apt-get install -y $APT_LOCK_OPTS minisign >/dev/null || die "minisign is required to verify the release"
    }
    local tag ver deb
    tag=$(curl -fsSL --connect-timeout 10 "${API_BASE}/repos/${REPO}/releases/latest" | sed -n 's/.*"tag_name"[: ]*"\([^"]*\)".*/\1/p' | head -1)
    [ -n "$tag" ] || die "could not resolve the latest release"
    ver="${tag#v}"
    deb="adminhelper-agent_${ver}_amd64.deb"
    log "fetching ${deb} (release ${tag}) from GitHub..."
    curl -fsSL --connect-timeout 10 "${DL_BASE}/${REPO}/releases/download/${tag}/${deb}" -o "$_TMPROOT/$deb" || die "download failed: $deb"
    curl -fsSL --connect-timeout 10 "${DL_BASE}/${REPO}/releases/download/${tag}/SHA256SUMS" -o "$_TMPROOT/SHA256SUMS" || die "download failed: SHA256SUMS"
    curl -fsSL --connect-timeout 10 "${DL_BASE}/${REPO}/releases/download/${tag}/SHA256SUMS.minisig" -o "$_TMPROOT/SHA256SUMS.minisig" || die "download failed: SHA256SUMS.minisig"
    minisign -Vm "$_TMPROOT/SHA256SUMS" -P "$MINISIGN_PUBKEY" -x "$_TMPROOT/SHA256SUMS.minisig" >/dev/null \
        || die "SHA256SUMS signature verification FAILED — refusing the release"
    ( cd "$_TMPROOT" && grep " ${deb}\$" SHA256SUMS | sha256sum -c --quiet ) \
        || die "checksum mismatch for ${deb}"
    wait_apt_lock
    # shellcheck disable=SC2086  # word splitting of the -o pair is intended
    apt-get install -y $APT_LOCK_OPTS "$_TMPROOT/$deb" || die "package install failed"
}

# install_smartmontools — the package only suggests it (R-1541): SMART needs
# physical disks, so only bare metal gets it. systemd-detect-virt prints "none"
# there (and exits 1); a missing tool or any other answer skips the install.
install_smartmontools() {
    local virt
    virt=$(systemd-detect-virt 2>/dev/null) || true
    if [ "$virt" != none ]; then
        log "smartmontools not installed: ${virt:-virtualization unknown} (the SMART check needs physical disks)."
        return 0
    fi
    # shellcheck disable=SC2086  # word splitting of the -o pair is intended
    case "$PKG_MGR" in
        apt) wait_apt_lock; apt-get install -y $APT_LOCK_OPTS smartmontools >/dev/null ;;
        dnf) dnf install -y smartmontools >/dev/null ;;
    esac || warn "could not install smartmontools — the SMART check reports it as not installed."
}

# ── 1) package ────────────────────────────────────────────────────────────────
if [ "$FROM_GITHUB" = 1 ]; then
    install_from_github
else
    case "$PKG_MGR" in
        apt) setup_repo_apt ;;
        dnf) setup_repo_dnf ;;
    esac
fi
log "adminhelper-agent installed: $(adminhelper-agent version 2>/dev/null || echo unknown)"
install_smartmontools

# ── 2) provision (optional) ──────────────────────────────────────────────────
if [ -z "$SERVER_ID" ]; then
    log "no --server-id given — package setup done, skipping provisioning."
    exit 0
fi

if [ -z "$TOKEN" ]; then
    # Read the one-time token from the controlling terminal so it needn't sit in
    # the pasted one-liner / shell history. Under `curl | bash` stdin is the
    # script pipe, so /dev/tty is the only interactive channel.
    if (exec </dev/tty) 2>/dev/null; then
        printf '[agent-install] provision token (input hidden): ' >&2
        read -r -s TOKEN </dev/tty
        echo >&2
    fi
    [ -n "$TOKEN" ] || die "--token missing and no interactive terminal to ask on"
fi

# Version skew: the server repo ships the server's agent version, which may
# predate a flag this script knows — ask its help once. Into a variable, not
# `| grep -q`: under pipefail an early-exiting grep can fail the probe via SIGPIPE.
PROV_HELP=$(adminhelper-agent provision --help 2>&1 || true)

if grep -q -- '--token-stdin' <<<"$PROV_HELP"; then
    TOKEN_STDIN=1
    PROV_ARGS=(--url "$SERVER_URL" --token-stdin --server-id "$SERVER_ID")
else
    TOKEN_STDIN=0
    warn "installed agent predates --token-stdin — the provision token is passed as a program argument (visible in the process list while it runs)."
    PROV_ARGS=(--url "$SERVER_URL" --token "$TOKEN" --server-id "$SERVER_ID")
fi
if [ -n "$CA_FP" ]; then
    if grep -q -- '--ca-fp' <<<"$PROV_HELP"; then
        PROV_ARGS+=(--ca-fp "$CA_FP")
        log "first contact will be VERIFIED against the CA fingerprint."
    else
        # A fingerprint was asked for: a first contact that does not check it would take
        # whatever answers as the server. The agent comes from the server's repo, so running
        # this script again installs the same one.
        die "installed agent predates --ca-fp and cannot check the CA fingerprint; update the AdminHelper server, which ships the agent, then run this command again (the token was not used)."
    fi
else
    warn "no --ca-fp given — first contact is trust-on-first-use; compare the printed fingerprint out-of-band."
    PROV_ARGS+=(--insecure)
fi
if [ "$TOKEN_STDIN" = 1 ]; then
    # printf is a builtin: no child process carries the token in its argv.
    printf '%s\n' "$TOKEN" | adminhelper-agent provision "${PROV_ARGS[@]}" || die "provisioning failed"
else
    adminhelper-agent provision "${PROV_ARGS[@]}" || die "provisioning failed"
fi

# ── 3) post-enroll hardening: pin the internal CA for future repo pulls ──────
if [ -f "$IDENTITY_CA" ]; then
    write_repo_tls
    log "repo TLS now pins the enrolled internal CA — hardened steady state."
else
    warn "no enrolled identity found (${IDENTITY_CA}) — repo transport stays unverified; package authenticity remains GPG-covered."
fi

log "done. Monitoring reports every ~5 minutes (systemd timer); check: systemctl status adminhelper-agent.timer"
}
main "$@"
