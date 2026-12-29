#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# process.sh — frps and its plugin as processes: start, stop, the KILL of what frps left,
# the restart after a growing delay.
# Sourced by frps-supervisor.sh, which sets the variables used here and describes the whole.

# Variables set here are read in the main script and the other parts.
# shellcheck disable=SC2034

# start_frps — starts frps from current/ as FRPS_USER, as long as current/ is still the copy
# the supervisor took over (COPY_HASH), current/frps.toml passes check_copy and no process of
# FRPS_USER is left (kill_left), once the plugin serves at the port of the copy or had its
# time (check_plugin). A copy that changed (event copy_changed) or fails starts nothing and is
# removed (drop_copy), and start_frps returns 1; with processes left, 2 (refuse_start).
start_frps() {
    copy_port=""
    file_kind "$CURRENT/frps.toml"
    case $? in
    0) check_copy ;;
    1) reason=config_missing ;;
    *) reason=input_unreadable ;;
    esac
    if [ "$(copy_hash)" != "$COPY_HASH" ]; then
        log "frps not started, the copy in $CURRENT changed since it was taken over and goes"
        add_event copy_changed none false
    elif [ "$reason" != none ]; then
        log "frps not started, the copy in $CURRENT fails the check and goes: $reason"
    elif ! kill_left; then
        refuse_start
        return 2
    else
        check_plugin "$copy_port"
        if [ -n "$FRPS_USER" ]; then
            su-exec "$FRPS_USER" "$FRPS_BIN" -c "$CURRENT/frps.toml" &
        else
            "$FRPS_BIN" -c "$CURRENT/frps.toml" &
        fi
        FRPS_PID=$!
        STARTED_AT=$(epoch)
        log "frps started from $CURRENT (pid $FRPS_PID)"
        return 0
    fi
    drop_copy "$reason"
    return 1
}

# drop_copy <reason> — removes current/; the state is set as an invalid input without a valid
# copy would (waiting).
drop_copy() {
    rm -rf "$CURRENT" || die "cannot remove $CURRENT"
    APPLIED_HASH=""
    COPY_HASH=""
    end_series
    set_config waiting "$1"
}

# refuse_start — processes of FRPS_USER are left: frps does not start, and no copy is left for
# them to read (event start_refused), until the input changes or the container starts anew.
refuse_start() {
    log "frps not started, processes of $FRPS_USER are left; the copy in $CURRENT goes"
    rm -rf "$NEXT"
    drop_copy processes_left
    add_event start_refused processes_left false
}

# stop_frps — TERM, KILL after FRPS_STOP_SECONDS; either way frps is waited for.
stop_frps() {
    [ -n "${FRPS_PID:-}" ] || return 0
    kill -TERM "$FRPS_PID" 2>/dev/null
    waited=0
    # The shell reaps an ended child while it runs the next foreground command, the sleep;
    # kill -0 fails from then on.
    while kill -0 "$FRPS_PID" 2>/dev/null; do
        if [ "$waited" -ge "$FRPS_STOP_SECONDS" ]; then
            log "frps did not stop within ${FRPS_STOP_SECONDS}s, killing it"
            kill -KILL "$FRPS_PID" 2>/dev/null
            break
        fi
        sleep 1
        waited=$((waited + 1))
    done
    wait "$FRPS_PID" 2>/dev/null
    kill_left
    log "frps stopped"
    FRPS_PID=""
}

# start_plugin <port> — starts the plugin at 127.0.0.1:<port> as FRPS_POLICY_USER and waits
# FRPS_READ_SECONDS at the most for it to answer.
start_plugin() {
    # su-exec execs the plugin: the child, $!, is the plugin itself.
    ${FRPS_POLICY_USER:+su-exec "$FRPS_POLICY_USER"} "$FRPS_POLICY_BIN" \
        -listen "127.0.0.1:$1" -path "$POLICY_PATH" -policy "$FRPS_POLICY" &
    PLUGIN_PID=$!
    PLUGIN_PORT=$1
    log "frps-policy started on 127.0.0.1:$1 (pid $PLUGIN_PID)"
    ready_by=$(($(epoch) + FRPS_READ_SECONDS))
    until plugin_answers; do
        if ! kill -0 "$PLUGIN_PID" 2>/dev/null || [ "$(epoch)" -ge "$ready_by" ]; then
            log "frps-policy does not answer on 127.0.0.1:$1"
            return
        fi
        sleep 0.1
    done
}

# plugin_answers — GET /healthz of the plugin, as FRPS_FETCH_USER, within FRPS_READ_SECONDS;
# in the background, so that TERM or INT ends the request at once (on_signal).
plugin_answers() {
    ${FRPS_FETCH_USER:+su-exec "$FRPS_FETCH_USER"} curl -q --silent --fail --noproxy '*' \
        --max-time "$FRPS_READ_SECONDS" --output /dev/null \
        "http://127.0.0.1:$PLUGIN_PORT/healthz" &
    wait "$!"
}

# stop_plugin — KILL, then the plugin is waited for: it keeps no state worth a TERM.
stop_plugin() {
    [ -n "${PLUGIN_PID:-}" ] || return 0
    kill -KILL "$PLUGIN_PID" 2>/dev/null
    wait "$PLUGIN_PID" 2>/dev/null
    PLUGIN_PID=""
}

# check_plugin [port] — sees to it that the plugin serves at <port>, by default where it was
# started: one that does not answer there is KILLed and started anew, as is one at another
# port. Nothing before the first start of frps. A restart for no answer is a warning with the
# count since the supervisor started: until the plugin answers again frps refuses new proxies.
check_plugin() {
    wanted_port=${1:-$PLUGIN_PORT}
    [ -n "$wanted_port" ] || return 0
    if [ -n "$PLUGIN_PID" ] && [ "$wanted_port" = "$PLUGIN_PORT" ]; then
        plugin_answers && return 0
        PLUGIN_RESTARTS=$((PLUGIN_RESTARTS + 1))
        log "warning: frps-policy did not answer, restarting it (restart $PLUGIN_RESTARTS since the supervisor started)"
    fi
    stop_plugin
    start_plugin "$wanted_port"
}

# frps_left — the pids of the processes of FRPS_USER that have not ended (a zombie has), from
# FRPS_PROC_ROOT; never PID 1 or this shell.
frps_left() {
    for status in "$FRPS_PROC_ROOT"/[0-9]*/status; do
        pid=${status%/status}
        pid=${pid##*/}
        case $pid in 1 | "$$") continue ;; esac
        state=""
        uid=""
        # A process that ended in the meantime has no file left to read.
        {
            while read -r key value _; do
                case $key in
                State:) state=$value ;;
                Uid:)
                    uid=$value
                    break
                    ;;
                esac
            done < "$status"
        } 2>/dev/null
        if [ "$uid" = "$FRPS_UID" ] && [ "$state" != Z ]; then echo "$pid"; fi
    done
}

# kill_left — KILL to every process of FRPS_USER: one frps forked would outlive it and could
# read the copy of the next start. The supervisor sends it as root, so that none of them can
# fend it off, and to them alone. Again a tenth of a second later (busybox and GNU sleep take
# fractions) while one is left, for FRPS_KILL_SECONDS at the most; 1 if one is left then. The
# shell reaps those that fall to PID 1.
kill_left() {
    [ -n "$FRPS_USER" ] || return 0
    rounds=0
    deadline=$(($(epoch) + FRPS_KILL_SECONDS))
    while left=$(frps_left) && [ -n "$left" ]; do
        if [ "$rounds" -ge $((FRPS_KILL_SECONDS * 10)) ] || [ "$(epoch)" -ge "$deadline" ]; then
            log "processes of $FRPS_USER left: $(printf '%s' "$left" | tr '\n' ' ')"
            return 1
        fi
        # shellcheck disable=SC2086 # one pid a word
        kill -KILL $left 2>/dev/null
        rounds=$((rounds + 1))
        sleep 0.1
    done
    return 0
}

# end_series — forgets the exits of frps so far: the next one waits 2 s again.
end_series() {
    BACKOFF=0
    CRASHLOOP=0
    EXIT_1=""
    EXIT_2=""
    RESTART_AT=""
}

# check_frps — notices frps ending on its own and schedules its next start from current/.
check_frps() {
    [ -n "$FRPS_PID" ] || return 0
    if kill -0 "$FRPS_PID" 2>/dev/null; then
        if [ "$BACKOFF" -gt 0 ] && [ $(($(epoch) - STARTED_AT)) -ge "$FRPS_CRASH_WINDOW" ]; then
            log "frps has run for ${FRPS_CRASH_WINDOW}s again"
            end_series
        fi
        return 0
    fi
    wait "$FRPS_PID"
    rc=$?
    kill_left
    FRPS_PID=""
    t=$(epoch)
    if [ "$BACKOFF" -eq 0 ]; then BACKOFF=2; else BACKOFF=$((BACKOFF * 2)); fi
    if [ "$BACKOFF" -gt "$FRPS_BACKOFF_MAX" ]; then BACKOFF=$FRPS_BACKOFF_MAX; fi
    RESTART_AT=$((t + BACKOFF))
    log "frps exited ($rc), restarting it in ${BACKOFF}s"
    # EXIT_1 and EXIT_2: the two exits before this one.
    if [ "$CRASHLOOP" = 0 ] && [ -n "$EXIT_1" ] && [ $((t - EXIT_1)) -lt "$FRPS_CRASH_WINDOW" ]; then
        CRASHLOOP=1
        add_event crashed none false
    fi
    EXIT_1=$EXIT_2
    EXIT_2=$t
}

# restart_due — starts frps again once its delay is over. Should current/ fail its check and
# be gone, the input this poll saw is taken over at once, as at the start; should processes of
# FRPS_USER be left, nothing starts.
restart_due() {
    if [ -n "$RESTART_AT" ] && [ "$(epoch)" -ge "$RESTART_AT" ]; then
        RESTART_AT=""
        started=0
        start_frps || started=$?
        if [ "$started" -eq 1 ]; then take_over start; fi
    fi
}
