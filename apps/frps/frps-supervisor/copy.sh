#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# copy.sh — the input of the supervisor and the copy frps runs from: reads within
# their limits, the check of the layout, the block of the plugin, next/ and current/.
# Sourced by frps-supervisor.sh, which sets the variables used here and describes the whole.

# Variables set here are read in the main script and the other parts.
# shellcheck disable=SC2034

is_hash() { printf '%s' "$1" | grep -Eqx '[0-9a-f]{64}'; }

# file_kind <file> — 0 for a regular file, 1 for none, 2 for a symlink or any other kind.
file_kind() {
    if [ -L "$1" ]; then return 2; fi
    [ -e "$1" ] || return 1
    [ -f "$1" ] || return 2
}

# Reads of a file below are bounded by FRPS_READ_SECONDS: one swapped for a FIFO after
# file_kind would block them for good.

# content_hash <file>... — one sha256 over the contents of the files, of each no more than
# take_input reads. A missing file counts too, and apart from that one that is no regular
# file or cannot be read.
content_hash() {
    for file in "$@"; do
        file_kind "$file"
        case $? in
        0)
            { timeout "$FRPS_READ_SECONDS" head -c $((INPUT_MAX + 1)) "$file" 2>/dev/null \
                || echo '!'; } | sha256sum
            ;;
        1) echo - ;;
        *) echo '!' ;;
        esac
    done | cut -d ' ' -f 1 | sha256sum | cut -d ' ' -f 1
}

# take_input <file> <copy> — copies an input file: 1 when it is missing, 2 when it is no
# regular file, cannot be read or is larger than INPUT_MAX. Of a larger one the copy gets a
# byte more than that, no matter how large it is.
take_input() {
    file_kind "$1" || return
    timeout "$FRPS_READ_SECONDS" head -c $((INPUT_MAX + 1)) "$1" > "$2" 2>/dev/null || return 2
    [ "$(wc -c < "$2")" -le "$INPUT_MAX" ] || return 2
}

input_hash() {
    content_hash "$FRPS_CONFIG" "$FRPS_PKI_DIR/frps.crt" "$FRPS_PKI_DIR/frps.key" "$FRPS_PKI_DIR/ca.crt"
}

# token_hash <toml> — a hash of the token line; the token itself stays in the file.
token_hash() { grep '^auth\.token = ' "$1" | sha256sum | cut -d ' ' -f 1; }

# check_config <toml> <tls dir> — prints the first rule the file breaks as a reason code, or
# none.
#
# Only the layout the server generates passes (config_generator.py), so that frps reads the
# file exactly as these line checks do: every line is empty, the one table [transport.tls], or
# `key = value` with true, false, a number or a one-line string without quotes, backslashes
# or braces; every key once per table, in any case; no control characters. At top level only
# the keys in TOP_KEYS, compared exactly, and bindPort among them; webServer.port neither 443
# nor bindPort nor vhostHTTPSPort nor FRP_BIND_PORT; webServer.user without a colon. Anything
# else is verify_failed. Then: at top level
# auth.method "token", a token of at least 16 characters and no other auth key, and a
# [transport.tls] table with nothing but force = true and the three files in <tls dir>.
check_config() {
    # NUL included, at which some awks split a line.
    if [ "$(tr -d '\n\040-\176\200-\377' < "$1" | wc -c)" -ne 0 ]; then
        echo verify_failed
        return
    fi
    PKI="$2" PUBLISHED="$FRP_BIND_PORT" TOP_KEYS="$TOP_KEYS" awk '
        BEGIN {
            n = split(ENVIRON["TOP_KEYS"], keys, " ")
            for (i = 1; i <= n; i++) top[keys[i]] = 1
        }
        $0 == "" { next }
        $0 == "[transport.tls]" {
            if (table != "") bad = 1
            table = $0
            next
        }
        index($0, "{") || index($0, "}") || index($0, "\\") ||
            $0 !~ /^[A-Za-z][A-Za-z0-9_.-]* = (true|false|[-+0-9.eE]+|"[^"]*")$/ {
            bad = 1
            next
        }
        {
            key = substr($0, 1, index($0, " = ") - 1)
            value = substr($0, length(key) + 4)
            if ((table, tolower(key)) in seen) bad = 1
            seen[table, tolower(key)] = 1
            if (table == "") {
                if (key == "auth.method") method = value
                else if (key == "auth.token") token = (value ~ /^"/ && length(value) - 2 >= 16)
                else if (key == "auth" || index(key, "auth.") == 1) other_auth = 1
                else if (!(key in top)) bad = 1
                if (key == "bindPort") bind_port = value
                if (key == "webServer.port") web_port = value
                if (key == "vhostHTTPSPort") vhost_port = value
                # fetch_proxies logs in with HTTP Basic auth, which ends the user at a colon.
                if (key == "webServer.user" && index(value, ":")) bad = 1
                next
            }
            pki = ENVIRON["PKI"]
            if (key == "force") forced = (value == "true")
            else if (key == "certFile") crt = (value == "\"" pki "/frps.crt\"")
            else if (key == "keyFile") pkey = (value == "\"" pki "/frps.key\"")
            else if (key == "trustedCaFile") ca = (value == "\"" pki "/ca.crt\"")
            else bad = 1
        }
        END {
            # Numbers, since frps reads +443.0 as 443 as well.
            if (bind_port == "") bad = 1
            published = ENVIRON["PUBLISHED"]
            if (web_port != "" && (web_port + 0 == 443 || web_port + 0 == bind_port + 0 ||
                (vhost_port != "" && web_port + 0 == vhost_port + 0) ||
                (published != "" && web_port + 0 == published + 0))) bad = 1
            if (bad) print "verify_failed"
            else if (method != "\"token\"" || !token || other_auth) print "token_invalid"
            else if (!forced) print "tls_not_forced"
            else if (!crt || !pkey || !ca) print "cert_paths"
            else print "none"
        }
    ' "$1"
}

# pem_intact <file> — the first certificate parses and no PEM block in the file is cut short.
pem_intact() {
    openssl x509 -noout -in "$1" >/dev/null 2>&1 &&
        openssl crl2pkcs7 -nocrl -certfile "$1" -out /dev/null >/dev/null 2>&1
}

# point_at_current <toml> — rewrites the three TLS paths of a checked file to current/.
point_at_current() {
    CUR="$CURRENT" awk '
        /^\[/ { table = $0 }
        table == "[transport.tls]" {
            cur = ENVIRON["CUR"]
            if (index($0, "certFile = ") == 1) $0 = "certFile = \"" cur "/frps.crt\""
            if (index($0, "keyFile = ") == 1) $0 = "keyFile = \"" cur "/frps.key\""
            if (index($0, "trustedCaFile = ") == 1) $0 = "trustedCaFile = \"" cur "/ca.crt\""
        }
        { print }
    ' "$1" > "$1.new" && mv -f "$1.new" "$1"
}

# plugin_port <toml> — FRPS_POLICY_PORT, or the next port up that none of bindPort,
# vhostHTTPSPort and webServer.port of a checked copy takes, as frps reads the numbers.
plugin_port() {
    BIND=$(top_value "$1" bindPort) VHOST=$(top_value "$1" vhostHTTPSPort) \
        WEB=$(top_value "$1" webServer.port) PORT=$FRPS_POLICY_PORT awk 'BEGIN {
        port = ENVIRON["PORT"] + 0
        while (port == ENVIRON["BIND"] + 0 || port == ENVIRON["VHOST"] + 0 ||
            port == ENVIRON["WEB"] + 0) port++
        print port
    }'
}

# plugin_block <port> — the block stage appends to a checked copy (PLUGIN_LINES lines): frps
# asks the plugin at 127.0.0.1:<port> about every login, every new proxy and every new user
# connection.
plugin_block() {
    printf '\n[[httpPlugins]]\nname = "frps-policy"\naddr = "127.0.0.1:%s"\npath = "%s"\nops = ["Login", "NewProxy", "NewUserConn"]\n' \
        "$1" "$POLICY_PATH"
}

# check_copy — check_config on current/frps.toml without its last PLUGIN_LINES lines, provided
# they are the block stage appends for the ports of the rest; anything else is verify_failed.
# Sets reason, and copy_port, the port of the plugin in the copy (empty unless it passes).
check_copy() {
    rest="$FRPS_ACTIVE_DIR/check.toml"
    reason=verify_failed
    copy_port=""
    if ! lines=$(awk 'END { print NR }' "$CURRENT/frps.toml" 2>/dev/null); then
        reason=input_unreadable
        return
    fi
    if [ "$lines" -ge "$PLUGIN_LINES" ] \
        && head -n $((lines - PLUGIN_LINES)) "$CURRENT/frps.toml" > "$rest" 2>/dev/null; then
        block_port=$(plugin_port "$rest")
        if { cat "$rest" && plugin_block "$block_port"; } | cmp -s - "$CURRENT/frps.toml"; then
            reason=$(check_config "$rest" "$CURRENT" 2>/dev/null) || reason=input_unreadable
            if [ "$reason" = none ]; then copy_port=$block_port; fi
        fi
    fi
    rm -f "$rest"
}

# stage — copies the input into next/ and checks the copy, so what is checked is what runs.
# Sets REASON (none, or the code of the first failed check) and CANDIDATE_HASH (over the
# copied input; over the input as the poll saw it when a file of it cannot be read; empty
# without a frps.toml). A valid candidate is left in next/, ready for activate, with its TLS
# paths pointed at current/ and the block of the plugin appended.
stage() {
    CANDIDATE_HASH=""
    rm -rf "$NEXT"
    mkdir "$NEXT" || die "cannot create $NEXT"
    take_input "$FRPS_CONFIG" "$NEXT/frps.toml"
    case $? in
    0) REASON=none ;;
    1) REASON=config_missing ;;
    *) REASON=input_unreadable ;;
    esac
    if [ "$REASON" = none ] && [ ! -s "$NEXT/frps.toml" ]; then REASON=config_missing; fi
    if [ "$REASON" = none ]; then
        for pem in $PEMS; do
            take_input "$FRPS_PKI_DIR/$pem" "$NEXT/$pem"
            [ $? -lt 2 ] || REASON=input_unreadable
        done
    fi
    case $REASON in
    config_missing) return ;;
    input_unreadable)
        CANDIDATE_HASH=$INPUT
        return
        ;;
    esac
    CANDIDATE_HASH=$(content_hash "$NEXT/frps.toml" "$NEXT/frps.crt" "$NEXT/frps.key" "$NEXT/ca.crt")

    REASON=$(check_config "$NEXT/frps.toml" "$FRPS_PKI_DIR") || die "cannot read $NEXT/frps.toml"
    [ "$REASON" = none ] || return
    for pem in $PEMS; do
        if [ ! -s "$NEXT/$pem" ]; then
            REASON=cert_missing
            return
        fi
    done
    if ! pem_intact "$NEXT/frps.crt" || ! pem_intact "$NEXT/ca.crt"; then
        REASON=cert_missing
        return
    fi
    if ! openssl x509 -checkend 0 -noout -in "$NEXT/frps.crt" >/dev/null 2>&1; then
        REASON=cert_expired
        return
    fi
    leaf_key=$(openssl x509 -noout -pubkey -in "$NEXT/frps.crt" 2>/dev/null)
    own_key=$(openssl pkey -pubout -passin pass: -in "$NEXT/frps.key" 2>/dev/null)
    if [ -z "$own_key" ] || [ "$leaf_key" != "$own_key" ]; then
        REASON=cert_key_mismatch
        return
    fi
    point_at_current "$NEXT/frps.toml" || die "cannot rewrite $NEXT/frps.toml"
    # check_config passed no block of a plugin, so the copy has this one alone.
    plugin_block "$(plugin_port "$NEXT/frps.toml")" >> "$NEXT/frps.toml" \
        || die "cannot write $NEXT/frps.toml"
    # frps verify passes an empty file and missing certificates, hence the checks above. Its
    # output is dropped: an error message may quote a value from the file.
    if ! "$FRPS_BIN" verify -c "$NEXT/frps.toml" >/dev/null 2>&1; then
        REASON=verify_failed
        return
    fi
    printf '%s\n' "$CANDIDATE_HASH" > "$NEXT/applied.sha256" || die "cannot write $NEXT"
}

# activate — opens next/ to frps for reading and swaps it in as current/; COPY_HASH is then
# the hash of the copy frps runs from. Two renames: a crash between them leaves prev/, which
# recover renames back on the next start.
activate() {
    for file in frps.toml applied.sha256 $PEMS; do
        open_to_frps "$NEXT/$file" 0640 || return 1
    done
    open_to_frps "$NEXT" 0750 || return 1
    rm -rf "$PREV"
    if [ -d "$CURRENT" ]; then
        mv "$CURRENT" "$PREV" || return 1
    fi
    if ! mv "$NEXT" "$CURRENT"; then
        [ -d "$PREV" ] && mv "$PREV" "$CURRENT"
        return 1
    fi
    rm -rf "$PREV"
    COPY_HASH=$(copy_hash)
}

# open_to_frps <path> <mode> — gives a path of the copy to the group of FRPS_USER, then the
# mode: root and frps read it, no other user does. root changes the group without CAP_CHOWN,
# as a member of it (Dockerfile). With FRPS_USER empty, frps runs as the owner.
open_to_frps() {
    if [ -n "$FRPS_GID" ]; then chgrp "$FRPS_GID" "$1" || return 1; fi
    chmod "$2" "$1"
}

# copy_hash — the sha256 over the copy in current/, as content_hash makes it.
copy_hash() {
    content_hash "$CURRENT/frps.toml" "$CURRENT/frps.crt" "$CURRENT/frps.key" "$CURRENT/ca.crt"
}

recover() {
    if [ ! -d "$CURRENT" ] && [ -d "$PREV" ]; then
        mv "$PREV" "$CURRENT" || die "cannot restore $CURRENT"
    fi
    rm -rf "$PREV" "$NEXT" "$FRPS_ACTIVE_DIR/check.toml"
}

applied_hash_of_current() {
    stored=$(cat "$CURRENT/applied.sha256" 2>/dev/null)
    if is_hash "$stored"; then printf '%s' "$stored"; fi
}
