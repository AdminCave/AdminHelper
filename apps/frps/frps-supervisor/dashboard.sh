#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# dashboard.sh — the proxy lists of the dashboard of frps, and the one key of a copy the
# supervisor reads.
# Sourced by frps-supervisor.sh, which sets the variables used here and describes the whole.

# top_value <toml> <key> — the value of a top-level key of a checked copy, a string without
# its quotes; empty without the key.
top_value() {
    KEY="$2" awk '
        /^\[/ { exit }
        index($0, ENVIRON["KEY"] " = ") == 1 {
            value = substr($0, length(ENVIRON["KEY"]) + 4)
            if (value ~ /^"/) value = substr(value, 2, length(value) - 2)
            print value
            exit
        }
    ' "$1" 2>/dev/null
}

# dashboard_port — the port of the dashboard of the frps that runs, as frps reads the number
# (+7500.0 is 7500); empty while frps does not run or current/ has no webServer.port.
dashboard_port() {
    [ -n "$FRPS_PID" ] || return 0
    top_value "$CURRENT/frps.toml" webServer.port | awk '
        { port = $0 + 0 }
        port == int(port) && port >= 1 && port <= 65535 { printf "%d\n", port }
    '
}

# fetch_proxies — the proxy lists of the dashboard, http://127.0.0.1:<port>/api/proxy/<type>
# for each of PROXY_TYPES, with webServer.user and webServer.password of current/frps.toml,
# which go to curl on stdin, never on a command line; curl runs as FRPS_FETCH_USER, and the
# supervisor opens the file it writes to. The requests run side by side, each for
# FRPS_READ_SECONDS at the most, and TERM or INT KILLs them at once (on_signal, kill_children:
# FETCH_PIDS serves the wait below alone), so that a dashboard that does not answer holds up a
# poll no longer than that. The answers are not parsed: the name and the mtime of a file are
# the supervisor's (keep_proxy).
fetch_proxies() {
    port=$(dashboard_port)
    if [ -z "$port" ]; then
        drop_proxies
        return
    fi
    user=$(top_value "$CURRENT/frps.toml" webServer.user)
    password=$(top_value "$CURRENT/frps.toml" webServer.password)
    for type in $PROXY_TYPES; do
        # -q first: no curlrc is read. No proxy from the environment gets the credentials.
        # su-exec execs curl: the child, $!, is curl itself, which on_signal ends.
        ${FRPS_FETCH_USER:+su-exec "$FRPS_FETCH_USER"} curl -q --config - --silent --fail \
            --noproxy '*' --max-time "$FRPS_READ_SECONDS" --max-filesize "$INPUT_MAX" \
            "http://127.0.0.1:$port/api/proxy/$type" \
            > "$FRPS_STATE_DIR/.proxy-$type.json.tmp" <<EOF &
user = "$user:$password"
EOF
        FETCH_PIDS="$FETCH_PIDS $!"
    done
    # shellcheck disable=SC2086 # one pid a word
    set -- $FETCH_PIDS
    for type in $PROXY_TYPES; do
        rc=0
        wait "$1" || rc=$?
        FETCH_PIDS=${FETCH_PIDS#" $1"}
        shift
        keep_proxy "$type" "$rc"
    done
}

# keep_proxy <type> <rc> — swaps the answer in as proxy-<type>.json, as write_status does
# (0644, the server reads it under another UID); after a failed request or with an answer
# larger than INPUT_MAX the file of the type goes instead.
keep_proxy() {
    tmp="$FRPS_STATE_DIR/.proxy-$1.json.tmp"
    if [ "$2" -eq 0 ] && [ "$(wc -c < "$tmp")" -le "$INPUT_MAX" ] \
        && chmod 0644 "$tmp" && mv -f "$tmp" "$FRPS_STATE_DIR/proxy-$1.json"; then
        return
    fi
    rm -f "$tmp" "$FRPS_STATE_DIR/proxy-$1.json"
}

# drop_proxies — removes the proxy lists, and what a request cut short left.
drop_proxies() {
    for type in $PROXY_TYPES; do
        rm -f "$FRPS_STATE_DIR/proxy-$type.json" "$FRPS_STATE_DIR/.proxy-$type.json.tmp"
    done
}
