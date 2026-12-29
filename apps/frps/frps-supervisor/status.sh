#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# status.sh — the state, its events, the status file and the health check that reads it.
# Sourced by frps-supervisor.sh, which sets the variables used here and describes the whole.

# set_state <state> <reason>
set_state() {
    if [ "$1" != "$STATE" ] || [ "$2" != "$STATE_REASON" ]; then
        SINCE=$(now)
        log "state $1 ($2)"
    fi
    STATE=$1
    STATE_REASON=$2
}

# add_event <event> <reason> <tokenChanged: true|false> — the ring keeps the last 8, oldest first.
add_event() {
    SEQ=$((SEQ + 1))
    EVENTS=$(printf '%s\n{"seq":%d,"event":"%s","at":"%s","reason":"%s","tokenChanged":%s}\n' \
        "$EVENTS" "$SEQ" "$1" "$(now)" "$2" "$3" | sed '/^$/d' | tail -n 8)
}

json_hash() {
    if [ -n "$1" ]; then printf '"%s"' "$1"; else printf 'null'; fi
}

# write_status — temp file and rename in the same directory: a reader sees the old or the new
# file, never a part. 0644, since the server reads it under another UID.
write_status() {
    events=$(printf '%s\n' "$EVENTS" | awk 'NF { printf "%s%s", sep, $0; sep = "," }')
    tmp="$FRPS_STATE_DIR/.status.json.tmp"
    if printf '{"v":1,"boot":"%s","heartbeat":"%s","state":"%s","reason":"%s","since":"%s","appliedHash":%s,"rejectedHash":%s,"events":[%s]}\n' \
        "$BOOT" "$(now)" "$STATE" "$STATE_REASON" "$SINCE" \
        "$(json_hash "$APPLIED_HASH")" "$(json_hash "$REJECTED_HASH")" "$events" > "$tmp" \
        && chmod 0644 "$tmp" && mv -f "$tmp" "$STATUS"; then
        return
    fi
    log "cannot write $STATUS" >&2
}

# current_expired — whether the certificate frps runs with has expired since it was taken over.
current_expired() {
    [ -n "$FRPS_PID" ] && ! openssl x509 -checkend 0 -noout -in "$CURRENT/frps.crt" >/dev/null 2>&1
}

report() {
    if [ "$CRASHLOOP" = 1 ]; then
        set_state crashloop none
    elif [ "$CONFIG_STATE" = running ] && [ "$UNSTABLE" = 0 ] && current_expired; then
        # frps runs on: a renewed certificate in the input replaces the copy at the next poll.
        set_state degraded cert_expired
    elif [ "$UNSTABLE" = 1 ]; then
        if [ -n "$FRPS_PID" ] || [ -n "$RESTART_AT" ]; then
            set_state degraded input_unstable
        else
            set_state waiting input_unstable
        fi
    else
        set_state "$CONFIG_STATE" "$CONFIG_REASON"
    fi
    write_status
}

# health — the container's health check; reads the status file and nothing else. Every poll
# rewrites it, but a round may first wait FRPS_READ_SECONDS three times (fetch_proxies,
# plugin_answers and start_plugin), FRPS_STOP_SECONDS for frps to stop and FRPS_KILL_SECONDS for
# its processes to go. A heartbeat older than three polls and those waits means a supervisor
# that hangs or is gone. A round that also starts frps may check a plugin that hangs once more
# (start_frps); two of the three polls are there for that.
health() {
    state=$(sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' "$STATUS" 2>/dev/null)
    echo "${state:-no status}"
    case $state in
    waiting | running | stopped) ;;
    *) exit 1 ;;
    esac
    beat=$(sed -n 's/.*"heartbeat": *"\([0-9]\{4\}\)-\([0-9][0-9]\)-\([0-9][0-9]\)T\([0-9][0-9]\):\([0-9][0-9]\):\([0-9][0-9]\)Z".*/\1 \2 \3 \4 \5 \6/p' "$STATUS" 2>/dev/null)
    for seconds in "$FRPS_POLL_SECONDS" "$FRPS_READ_SECONDS" "$FRPS_STOP_SECONDS" "$FRPS_KILL_SECONDS"; do
        case $seconds in
        0* | *[!0-9]* | '') exit 1 ;;
        esac
    done
    limit=$((3 * FRPS_POLL_SECONDS + 3 * FRPS_READ_SECONDS + FRPS_STOP_SECONDS + FRPS_KILL_SECONDS))
    if [ -z "$beat" ] || [ $(($(epoch) - $(printf '%s\n' "$beat" | to_epoch))) -gt "$limit" ]; then
        echo "heartbeat older than $limit seconds"
        exit 1
    fi
    exit 0
}
