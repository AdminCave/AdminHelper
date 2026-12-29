#!/bin/sh
# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# frps-supervisor.sh — runs frps only from a configuration that passed every check, and takes
# over changes to it.
#
#   frps-supervisor.sh          supervise frps (the image's entrypoint)
#   frps-supervisor.sh health   exit 0 while the state is waiting, running or stopped
#
# The supervisor runs as root, frps as FRPS_USER, its plugin frps-policy (see below) as
# FRPS_POLICY_USER and the requests to its dashboard and to the plugin as FRPS_FETCH_USER, each
# through su-exec (empty: as the supervisor, for tests without root; root refuses that). frps
# then holds no capability and owns no file it runs from. After every
# end of frps, before a new copy is swapped in and before every start, the supervisor KILLs
# every process of FRPS_USER, so that nothing frps forked outlives it; should one be left,
# frps does not start and no copy is left (waiting, processes_left).
#
# The input, frps.toml from the server and the TLS material from the ca-issuer, lives in
# volumes other containers write. Only regular files of at most 1 MiB are read from there,
# each within FRPS_READ_SECONDS; a symlink, any other kind of file or a larger one is invalid
# (input_unreadable), as is one that cannot be read. A candidate is copied into next/ of the
# supervisor's own working directory (FRPS_ACTIVE_DIR, mounted by frps alone), checked there
# while only the supervisor may read it, its TLS paths pointed at current/, and swapped in as
# current/, which frps reads and cannot write and no other user reads (FRPS_ACTIVE_DIR 0711,
# current/ 0750, its files 0640, all the supervisor's and in the group of FRPS_USER, which root
# is in). A current/ left from an earlier run gets these modes at the start, whatever it had.
# frps always runs from current/, so a half-written or invalid input never reaches it.
# At the start, and after that whenever the input has changed and then stayed the same for two
# polls in a row (FRPS_POLL_SECONDS apart, one second while a start of frps is due; a file
# still being written is not taken for a new one):
#
#   valid                        frps (re)starts from the new current/      running
#   invalid, current/ exists     frps runs on from the last valid current/  degraded
#   invalid, no current/         nothing starts                             waiting
#   frps.toml missing or empty   frps stops, current/ is removed            stopped
#     (and no current/ to remove)                                           waiting
#
# An input that keeps changing for FRPS_UNSTABLE_SECONDS is not taken over: input_unstable,
# degraded while frps runs, waiting while it does not, until the input stays the same.
#
# Every start of frps, a restart after it exited included, first compares current/ with the
# copy the supervisor took over (a sha256 over frps.toml and the PEM files, kept in memory;
# a copy found at the start counts as taken over then), and checks current/frps.toml again
# (check_config, on the copy without the block of the plugin, which has to be the one stage
# appends: check_copy). A copy that changed (event copy_changed) or fails, one an earlier
# version left without the block included, starts nothing and is removed; before a restart the
# input is then taken over anew as at the start, so frps starts from a fresh copy of a valid
# input, and an invalid one leaves the state as without a valid copy.
#
# frps asks the plugin frps-policy about every login of a client, every proxy it registers and
# every new user connection to a proxy (ops Login, NewProxy and NewUserConn) and admits none the
# plugin refuses, nor any while the plugin fails to answer. stage appends a
# fixed [[httpPlugins]] block to the copy after check_config, which refuses one in the input,
# and before frps verify. The plugin serves on 127.0.0.1 at FRPS_POLICY_PORT, or at the next
# port up that bindPort, vhostHTTPSPort and webServer.port of the copy leave free
# (plugin_port), and reads FRPS_POLICY, the file the server writes next to frps.toml. Before
# every start of frps the supervisor sees to it that the plugin serves at the port of the copy
# (check_plugin): started as FRPS_POLICY_USER, it has FRPS_READ_SECONDS to answer on /healthz,
# and frps starts either way. frps waits for the plugin's answer within the loop that reads
# the client, so every poll asks /healthz again, within FRPS_READ_SECONDS; a plugin that does
# not answer is KILLed and started anew, with a log line. The plugin runs until the supervisor
# ends. FRPS_POLICY_USER shares the UID neither of FRPS_USER, so kill_left never hits the
# plugin, nor of FRPS_FETCH_USER, who holds the credentials of the dashboard.
#
# Events: started (frps started where none ran from a current/: at the start, or after
# waiting or stopped), applied (a change restarted frps; tokenChanged compares hashes of the
# token line), rejected (once per rejected input, and once per series of changes that made
# the input unstable), stopped, crashed (once per crash loop), copy_changed, start_refused
# (processes of FRPS_USER left).
# A valid input equal to the one frps runs from restarts nothing.
#
# frps exiting on its own is started again from current/ after 2, 4, 8 … FRPS_BACKOFF_MAX
# seconds; the third exit within FRPS_CRASH_WINDOW seconds makes the state crashloop, until
# frps has run that long again. TERM or INT KILL every child of the supervisor but frps (the
# plugin, the pause between polls, the requests to the dashboard and to the plugin), stop frps
# (KILL after FRPS_STOP_SECONDS) and end the supervisor with 0, with no child of it left.
#
# The state goes to $FRPS_STATE_DIR/status.json, rewritten at every poll as a heartbeat; its
# format is the contract the server reads, apps/server/app/modules/frp/supervisor_status.py.
# While frps runs from a valid copy, every poll checks the certificate of current/: once it has
# expired the state is degraded (cert_expired), and frps runs on until a renewed input replaces
# the copy. The health check fails when the state is none of waiting, running and stopped, or
# when the heartbeat is older than three polls and the deadlines of one round (health).
# Log lines carry codes and paths, never the token.
#
# The server's tunnel status view (GET /api/frp/status) cannot reach the dashboard of frps,
# which sits in a network of its own. So, after the status, every poll fetches the proxy lists
# of the dashboard over loopback while frps runs from a current/ with a webServer.port, and
# puts each answer as frps gave it into $FRPS_STATE_DIR/proxy-<type>.json (fetch_proxies);
# a failed request or an answer over 1 MiB removes the file of its type, frps not running or
# no webServer.port all of them. curl runs as FRPS_FETCH_USER (default frps-fetch, a user the
# image creates for it alone), whose UID is neither root nor that of FRPS_USER and who is not
# in the group of FRPS_USER: it holds no capability, reads nothing of current/, and kill_left,
# which KILLs the processes of FRPS_USER, never hits a request under way. The supervisor opens
# the file each answer goes to, so FRPS_FETCH_USER writes nothing in $FRPS_STATE_DIR.

set -u
export LC_ALL=C
umask 077

FRPS_CONFIG="${FRPS_CONFIG:-/etc/frp/frps.toml}"
FRPS_PKI_DIR="${FRPS_PKI_DIR:-/etc/frp-pki}"
FRPS_ACTIVE_DIR="${FRPS_ACTIVE_DIR:-/var/lib/frps-active}"
FRPS_STATE_DIR="${FRPS_STATE_DIR:-/var/lib/frps-state}"
FRPS_BIN="${FRPS_BIN:-frps}"
# Set but empty switches su-exec off.
FRPS_USER="${FRPS_USER-frps}"
# The user the requests to the dashboard run as (fetch_proxies); set but empty switches su-exec
# off for them.
FRPS_FETCH_USER="${FRPS_FETCH_USER-frps-fetch}"
# The plugin, the policy it reads, the user it runs as (set but empty switches su-exec off for
# it) and the port it serves at unless the copy's ports take it (plugin_port).
FRPS_POLICY_BIN="${FRPS_POLICY_BIN:-frps-policy}"
FRPS_POLICY="${FRPS_POLICY:-${FRPS_CONFIG%/*}/frps-policy.json}"
FRPS_POLICY_USER="${FRPS_POLICY_USER-frps-policy}"
FRPS_POLICY_PORT="${FRPS_POLICY_PORT:-7480}"
# Whole seconds, as POSIX sleep takes them.
FRPS_POLL_SECONDS="${FRPS_POLL_SECONDS:-5}"
FRPS_BACKOFF_MAX="${FRPS_BACKOFF_MAX:-60}"
FRPS_STOP_SECONDS="${FRPS_STOP_SECONDS:-10}"
FRPS_CRASH_WINDOW="${FRPS_CRASH_WINDOW:-60}"
FRPS_READ_SECONDS="${FRPS_READ_SECONDS:-5}"
# Seconds rather than polls: polls come one second apart while a start of frps is due.
FRPS_UNSTABLE_SECONDS="${FRPS_UNSTABLE_SECONDS:-30}"
# How long KILL goes on to processes of FRPS_USER that do not end (kill_left).
FRPS_KILL_SECONDS="${FRPS_KILL_SECONDS:-5}"
# Where kill_left finds the processes; for tests only.
FRPS_PROC_ROOT="${FRPS_PROC_ROOT:-/proc}"
# The host port compose publishes for frps; webServer.port must not take it.
FRP_BIND_PORT="${FRP_BIND_PORT:-}"

NEXT="$FRPS_ACTIVE_DIR/next"
CURRENT="$FRPS_ACTIVE_DIR/current"
PREV="$FRPS_ACTIVE_DIR/prev"
STATUS="$FRPS_STATE_DIR/status.json"
PEMS="frps.crt frps.key ca.crt"
# Bytes, the most of an input file and of an answer of the dashboard; the server's frps.toml
# and the PEM files are a few KiB.
INPUT_MAX=1048576
# The proxy types the server's status view lists (status_router.py).
PROXY_TYPES="stcp https tcp udp"
# The only top-level keys frps gets: those config_generator.py writes, then a few for
# extra_config (frps 0.72.0 field names, none of them a listener).
TOP_KEYS="bindPort vhostHTTPSPort subDomainHost maxPortsPerClient detailedErrorsToClient
    webServer.addr webServer.port webServer.user webServer.password auth.method auth.token
    transport.maxPoolCount transport.tcpMux transport.tcpMuxKeepaliveInterval
    transport.heartbeatTimeout transport.tcpKeepalive userConnTimeout log.level log.maxDays"
# The path the plugin answers frps at, and the lines of the block stage appends (plugin_block).
POLICY_PATH=/handler
PLUGIN_LINES=6

log() { echo "[frps-supervisor] $*"; }

die() {
    log "error: $*" >&2
    stop_frps
    stop_plugin
    exit 1
}

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# epoch — seconds since 1970, computed from fields every date prints rather than from %s.
epoch() {
    date -u '+%Y %m %d %H %M %S' | to_epoch
}

# to_epoch — seconds since 1970 of the UTC time "Y m d H M S" on stdin.
to_epoch() {
    awk '{
        y = $1; m = $2
        if (m <= 2) { y--; m += 12 }
        days = 365 * y + int(y / 4) - int(y / 100) + int(y / 400) + int((153 * (m - 3) + 2) / 5) + $3
        print (days - 719469) * 86400 + $4 * 3600 + $5 * 60 + $6
    }'
}

# The functions, by task; next to this file in the tree and in the image. A part that is missing
# ends the shell here.
PARTS="$(dirname "$0")/frps-supervisor"
# shellcheck source=apps/frps/frps-supervisor/copy.sh
. "$PARTS/copy.sh"
# shellcheck source=apps/frps/frps-supervisor/process.sh
. "$PARTS/process.sh"
# shellcheck source=apps/frps/frps-supervisor/status.sh
. "$PARTS/status.sh"
# shellcheck source=apps/frps/frps-supervisor/dashboard.sh
. "$PARTS/dashboard.sh"

# set_config <state> <reason> — the state as the input makes it; a crash loop shows over it.
set_config() {
    CONFIG_STATE=$1
    CONFIG_REASON=$2
}

# take_over <start|change> — checks the input and acts on the outcome (see the table above).
take_over() {
    HANDLED=$INPUT
    stage
    case $REASON in
    none)
        if [ "$1" = change ] && [ "$CANDIDATE_HASH" = "$APPLIED_HASH" ] \
            && { [ -n "$FRPS_PID" ] || [ -n "$RESTART_AT" ]; }; then
            rm -rf "$NEXT"
        else
            event=started
            token_changed=false
            if [ "$1" = change ] && [ -d "$CURRENT" ]; then
                event=applied
                if [ "$(token_hash "$CURRENT/frps.toml")" != "$(token_hash "$NEXT/frps.toml")" ]; then
                    token_changed=true
                fi
                log "configuration changed, restarting frps"
            fi
            stop_frps
            # Nothing of FRPS_USER may see the new copy before the new frps does.
            if ! kill_left; then
                refuse_start
                REJECTED_HASH=""
                return
            fi
            activate || die "cannot swap $NEXT in as $CURRENT"
            APPLIED_HASH=$CANDIDATE_HASH
            end_series
            start_frps || return
            add_event "$event" none "$token_changed"
        fi
        REJECTED_HASH=""
        set_config running none
        ;;
    config_missing)
        rm -rf "$NEXT"
        REJECTED_HASH=""
        if [ -d "$CURRENT" ]; then
            stop_frps
            end_series
            rm -rf "$CURRENT" || die "cannot remove $CURRENT"
            APPLIED_HASH=""
            COPY_HASH=""
            set_config stopped config_missing
            add_event stopped config_missing false
        elif [ "$CONFIG_STATE" != stopped ]; then
            set_config waiting config_missing
        fi
        ;;
    *)
        rm -rf "$NEXT"
        log "configuration rejected: $REASON"
        started=0
        if [ -d "$CURRENT" ] && [ -z "$FRPS_PID" ] && [ -z "$RESTART_AT" ]; then
            start_frps || started=$?
        fi
        if [ "$started" -eq 0 ] && [ -d "$CURRENT" ]; then
            set_config degraded "$REASON"
            if [ "$CANDIDATE_HASH" != "$REJECTED_HASH" ]; then
                add_event rejected "$REASON" false
            fi
        elif [ "$started" -ne 2 ]; then
            # 2: refuse_start has set the state, processes_left.
            set_config waiting "$REASON"
        fi
        REJECTED_HASH=$CANDIDATE_HASH
        ;;
    esac
}

# poll — one round of the loop. An input that differs from the one the last poll saw is only
# noted; the next poll that finds it unchanged takes it over. CHANGING_SINCE: when the polls
# began to see the input change, logged once; after FRPS_UNSTABLE_SECONDS of that the input
# counts as unstable, with one rejected event for the series.
poll() {
    check_frps
    check_plugin
    INPUT=$(input_hash)
    if [ "$INPUT" != "$SEEN" ]; then
        SEEN=$INPUT
        t=$(epoch)
        if [ -z "$CHANGING_SINCE" ]; then
            CHANGING_SINCE=$t
            log "input changed, taking it over once it stays the same"
        elif [ "$UNSTABLE" = 0 ] && [ $((t - CHANGING_SINCE)) -ge "$FRPS_UNSTABLE_SECONDS" ]; then
            UNSTABLE=1
            add_event rejected input_unstable false
        fi
    else
        CHANGING_SINCE=""
        UNSTABLE=0
        if [ "$INPUT" != "$HANDLED" ]; then
            take_over change
        fi
    fi
    restart_due
    report
    fetch_proxies
}

# pause <seconds> — a sleep that TERM and INT cut short: a trapped signal ends wait at once.
pause() {
    sleep "$1" &
    wait "$!"
}

# kill_children — KILL to every child of the supervisor but frps (FRPS_PID), the plugin, the
# pause and the requests to the dashboard and to the plugin among them. The children are found
# by their PPid, not by the pids the supervisor keeps: the shell runs a trap once the command
# under way is done, so a signal right after `… &` comes before $! is kept. KILL, since a child
# just forked holds the trap of the shell until it has reset its traps, and a TERM in that time
# is lost (dash). From /proc, not FRPS_PROC_ROOT: it hits children of this shell alone, in the
# tests too.
kill_children() {
    for status in /proc/[0-9]*/status; do
        pid=${status%/status}
        pid=${pid##*/}
        [ "$pid" != "$FRPS_PID" ] || continue
        state=""
        ppid=""
        # A process that ended in the meantime has no file left to read.
        {
            while read -r key value _; do
                case $key in
                State:) state=$value ;;
                PPid:)
                    ppid=$value
                    break
                    ;;
                esac
            done < "$status"
        } 2>/dev/null
        if [ "$ppid" = "$$" ] && [ "$state" != Z ]; then kill -KILL "$pid" 2>/dev/null; fi
    done
}

on_signal() {
    trap '' TERM INT
    log "stopping"
    kill_children
    stop_frps
    wait
    drop_proxies
    exit 0
}

if [ "${1:-}" = health ]; then
    health
fi

# whole_seconds <name> <value> — anything else would make the loop spin or the shell's
# arithmetic fail (a leading 0 reads as octal).
whole_seconds() {
    case $2 in
    0* | *[!0-9]*) die "$1 must be a whole number of seconds above 0" ;;
    esac
}
whole_seconds FRPS_POLL_SECONDS "$FRPS_POLL_SECONDS"
whole_seconds FRPS_BACKOFF_MAX "$FRPS_BACKOFF_MAX"
whole_seconds FRPS_STOP_SECONDS "$FRPS_STOP_SECONDS"
whole_seconds FRPS_CRASH_WINDOW "$FRPS_CRASH_WINDOW"
whole_seconds FRPS_READ_SECONDS "$FRPS_READ_SECONDS"
whole_seconds FRPS_UNSTABLE_SECONDS "$FRPS_UNSTABLE_SECONDS"
whole_seconds FRPS_KILL_SECONDS "$FRPS_KILL_SECONDS"
# Unset or a port: anything else would compare as some other number.
case $FRP_BIND_PORT in
'') ;;
0* | *[!0-9]* | ??????*) die "FRP_BIND_PORT must be a port number" ;;
*) [ "$FRP_BIND_PORT" -le 65535 ] || die "FRP_BIND_PORT must be a port number" ;;
esac
FRPS_UID=""
FRPS_GID=""
if [ -n "$FRPS_USER" ]; then
    FRPS_UID=$(id -u "$FRPS_USER" 2>/dev/null) || die "FRPS_USER $FRPS_USER is no user"
    # kill_left would hit root's processes, the health check's among them.
    [ "$FRPS_UID" != 0 ] || die "FRPS_USER must not be root"
    FRPS_GID=$(id -g "$FRPS_USER" 2>/dev/null) || die "FRPS_USER $FRPS_USER has no group"
elif [ "$(id -u)" -eq 0 ]; then
    die "FRPS_USER must name the user frps runs as, not be empty under root"
fi
if [ -n "$FRPS_FETCH_USER" ]; then
    fetch_uid=$(id -u "$FRPS_FETCH_USER" 2>/dev/null) \
        || die "FRPS_FETCH_USER $FRPS_FETCH_USER is no user"
    [ "$fetch_uid" != 0 ] || die "FRPS_FETCH_USER must not be root"
    # kill_left would hit the requests under way.
    [ "$fetch_uid" != "$FRPS_UID" ] || die "FRPS_FETCH_USER must not share the UID of FRPS_USER"
    # The group of FRPS_USER reads the copy (open_to_frps).
    if [ -n "$FRPS_GID" ]; then
        fetch_gids=$(id -G "$FRPS_FETCH_USER" 2>/dev/null) \
            || die "FRPS_FETCH_USER $FRPS_FETCH_USER has no group"
        case " $fetch_gids " in
        *" $FRPS_GID "*) die "FRPS_FETCH_USER must not be in the group of FRPS_USER" ;;
        esac
    fi
elif [ "$(id -u)" -eq 0 ]; then
    die "FRPS_FETCH_USER must name the user the dashboard is asked as, not be empty under root"
fi
# A port up to 65532: plugin_port may go three ports up from it.
case $FRPS_POLICY_PORT in
0* | *[!0-9]* | ??????*) die "FRPS_POLICY_PORT must be a port number up to 65532" ;;
*) [ "$FRPS_POLICY_PORT" -le 65532 ] || die "FRPS_POLICY_PORT must be a port number up to 65532" ;;
esac
if [ -n "$FRPS_POLICY_USER" ]; then
    policy_uid=$(id -u "$FRPS_POLICY_USER" 2>/dev/null) \
        || die "FRPS_POLICY_USER $FRPS_POLICY_USER is no user"
    [ "$policy_uid" != 0 ] || die "FRPS_POLICY_USER must not be root"
    # kill_left would hit the plugin.
    [ "$policy_uid" != "$FRPS_UID" ] || die "FRPS_POLICY_USER must not share the UID of FRPS_USER"
    # The plugin reads what clients send through frps; it must not reach the requests that carry
    # the credentials of the dashboard.
    [ "$policy_uid" != "${fetch_uid:-}" ] \
        || die "FRPS_POLICY_USER must not share the UID of FRPS_FETCH_USER"
    if [ -n "$FRPS_GID" ]; then
        policy_gids=$(id -G "$FRPS_POLICY_USER" 2>/dev/null) \
            || die "FRPS_POLICY_USER $FRPS_POLICY_USER has no group"
        case " $policy_gids " in
        *" $FRPS_GID "*) die "FRPS_POLICY_USER must not be in the group of FRPS_USER" ;;
        esac
    fi
elif [ "$(id -u)" -eq 0 ]; then
    die "FRPS_POLICY_USER must name the user frps-policy runs as, not be empty under root"
fi

# frps passes through to current/ and lists nothing.
if ! { mkdir -p "$FRPS_ACTIVE_DIR" && chmod 0711 "$FRPS_ACTIVE_DIR"; }; then
    die "cannot set up $FRPS_ACTIVE_DIR"
fi
# The server and the scheduler read the status file under another UID.
if ! { mkdir -p "$FRPS_STATE_DIR" && chmod 0755 "$FRPS_STATE_DIR"; }; then
    log "cannot set up $FRPS_STATE_DIR" >&2
fi
recover
# frps may run from a copy an earlier run left (degraded), which activate never saw: it gets
# the same modes here, its content stays.
if [ -d "$CURRENT" ]; then
    open_to_frps "$CURRENT" 0750 || die "cannot set up $CURRENT"
    for file in frps.toml applied.sha256 $PEMS; do
        if [ -e "$CURRENT/$file" ]; then
            open_to_frps "$CURRENT/$file" 0640 || die "cannot set up $CURRENT"
        fi
    done
fi
# No frps runs yet: proxy lists of an earlier run go.
drop_proxies

BOOT=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
SEQ=0
EVENTS=""
STATE=""
STATE_REASON=none
SINCE=""
CONFIG_STATE=""
CONFIG_REASON=none
APPLIED_HASH=$(applied_hash_of_current)
# A copy left from an earlier run counts as taken over now.
COPY_HASH=""
if [ -d "$CURRENT" ]; then COPY_HASH=$(copy_hash); fi
REJECTED_HASH=""
FRPS_PID=""
STARTED_AT=0
PLUGIN_PID=""
PLUGIN_PORT=""
PLUGIN_RESTARTS=0
FETCH_PIDS=""
CHANGING_SINCE=""
UNSTABLE=0
end_series
trap on_signal TERM INT

INPUT=$(input_hash)
SEEN=$INPUT
take_over start
report

while :; do
    # While a start of frps is due, every second, so that its delay holds.
    if [ -n "$RESTART_AT" ]; then pause 1; else pause "$FRPS_POLL_SECONDS"; fi
    poll
done
