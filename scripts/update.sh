#!/usr/bin/env bash
#
# update.sh — release-bound update for an existing AdminHelper install.
#
# A release is a self-contained, versioned RUNTIME BUNDLE published as a GitHub
# release asset (adminhelper-runtime-vX.Y.Z.tar.gz: docker-compose.yml, .env.example,
# the ops scripts, a MANIFEST.sha256 and a VERSION marker). This script resolves a
# target release, downloads that one asset, verifies it against the release's
# SHA256SUMS, and swaps the runtime files into place atomically — so whatever a
# release changes (new/changed/removed scripts, a new compose) lands on the host.
# "Which files belong to release X" lives in the release, not in a list here.
#
# Modes:
#   ./scripts/update.sh                 move to the latest PUBLISHED release (skips
#                                       prereleases/drafts) if it is newer; refuses
#                                       a silent downgrade
#   ./scripts/update.sh --ref vX.Y.Z    pin to exactly that release (re-apply / down-
#                                       or upgrade explicitly)
#   ./scripts/update.sh --redeploy      no version move: just re-pull the pinned
#                                       images and recreate (self-heal)
#   ./scripts/update.sh --check         dry run: print installed vs. available, exit
#
# Flags: --skip-backup  --with-victoria  --no-rollback  --yes
#
# Safety: backs up first (data, incl. the CA crown jewel) and snapshots the current
# runtime files + .env before the swap; on a failed swap, .env migration, agent-repo
# refresh, image pull, or `docker compose up --wait` (recreate plus the health
# check of every service that has one), and on SIGINT, SIGTERM or SIGHUP (Ctrl-C,
# kill, a dropped SSH session) once the snapshot exists, it auto-rolls-back the
# runtime files + image pins and says "zurueckgerollt" only when the old state comes
# up healthy again (use --no-rollback to inspect the broken state). The image pins
# reach .env only after the pull. The updater updates
# ITSELF: if the release ships a newer update.sh it re-execs into it.
#
# Advanced overrides (mirrors / GitHub Enterprise / tests):
#   AH_API_BASE (default https://api.github.com), AH_DL_BASE (default https://github.com),
#   GITHUB_TOKEN (optional, raises the unauthenticated 60/h API rate limit).

set -euo pipefail

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

REPO="AdminCave/AdminHelper"
API_BASE="${AH_API_BASE:-https://api.github.com}"
DL_BASE="${AH_DL_BASE:-https://github.com}"
# minisign public key (the "RW..." line of minisign.pub) to verify the release
# SHA256SUMS signature — authenticity, not just transport integrity. Keep in
# sync with scripts/install.sh. Empty = not yet armed (warn + checksum-only);
# once set, a missing/invalid signature aborts the update.
MINISIGN_PUBKEY="RWTU2kEztd3UWTF8HW26S8MWWiTUe6oz38I7rTBBSOvmQ3SHmszo6llJ"

REF=""
REDEPLOY=0
CHECK=0
SKIP_BACKUP=0
NO_ROLLBACK=0
ASSUME_YES=0
BACKUP_ARGS=()

while [ $# -gt 0 ]; do
    case "$1" in
        --ref) REF="${2:?}"; shift ;;
        --redeploy) REDEPLOY=1 ;;
        --check) CHECK=1 ;;
        --skip-backup) SKIP_BACKUP=1 ;;
        --with-victoria) BACKUP_ARGS+=(--with-victoria) ;;
        --no-rollback) NO_ROLLBACK=1 ;;
        --yes|-y) ASSUME_YES=1 ;;
        -h|--help) sed -n '2,40p' "$0"; exit 0 ;;
        *) echo "Unbekannte Option: $1" >&2; exit 2 ;;
    esac
    shift
done

# Diagnostics go to stderr so functions can return a value on stdout via $(...).
# Run without a terminal (ssh host ./scripts/update.sh), a dropped connection ends
# the reader of stdout and stderr instead of sending SIGHUP. SIGPIPE is ignored, so
# the next write fails instead of ending the script wherever it is, mid-swap or
# mid-rollback included. A failed write counts as a dropped session (out_lost): the
# output moves to the log and the script sends itself SIGHUP, which ends it before
# the swap (nothing changed yet) and rolls back from the swap on (on_signal).
trap '' PIPE
HUP_LOG=""
hup_to_log() {
    [ -z "$HUP_LOG" ] || return 0
    HUP_LOG="backups/update-$(date -u +%Y%m%dT%H%M%SZ).log"
    ( umask 077; { [ -d backups ] || { [ -f docker-compose.yml ] && mkdir backups; }; } \
        && : >> "$HUP_LOG" ) && exec >> "$HUP_LOG" 2>&1
}
# In a $(...) subshell the signal goes to the script; the subshell then ends.
out_lost() { hup_to_log; printf '%s\n' "$1" >&2; kill -HUP $$; [ "$BASHPID" = "$$" ] || exit 1; }
say() { printf '%s\n' "$*" >&2 || out_lost "$*"; }
log() { say "[update] $*"; }
die() { say "FEHLER: $*"; exit 1; }
# One of update.sh, backup.sh and restore.sh at a time in an install dir (R-2098): a second
# run stops here, before it changes anything. A run one of them starts (update.sh calls
# backup.sh and re-execs itself) finds AH_OPS_LOCK set to this dir and the lock held, and
# goes on under it; set while nobody holds the lock, it takes the lock itself. fd 7: backup.sh
# uses 9 for its staging dir and 5 for its output dir, and the scripts use 3 and 4; another
# exec on 7 would drop it. Others may be able to write to the dir: the file is created with
# O_EXCL (set -C), which follows no link, opened by its name once, for reading, and must be
# the file under that name (lstat). The second open goes through the descriptor: flock on
# NFS wants one open for writing.
ops_lock_open() {
    local f=.adminhelper-ops.lock id
    [ -e "$f" ] || [ -L "$f" ] || ( umask 077; set -C; : >"$f" ) 2>/dev/null || true
    [ -f "$f" ] && [ ! -L "$f" ] && { exec 6<"$f"; } 2>/dev/null || return 1
    id=$(stat -L -c '%d %i' /dev/fd/6) && [ -n "$id" ] && [ "$id" = "$(stat -c '%d %i' -- "$f")" ] \
        && { exec 6>>/dev/fd/6; } 2>/dev/null
}
ops_lock() {
    command -v flock >/dev/null 2>&1 || die "flock (util-linux) is missing; nothing changed."
    ops_lock_open || die "cannot create or open .adminhelper-ops.lock (or it is a symlink); nothing changed."
    if flock -n 6; then
        exec 7>&6
        export AH_OPS_LOCK="$PWD"
    elif [ "${AH_OPS_LOCK:-}" != "$PWD" ]; then
        die "update.sh, backup.sh or restore.sh is already running in this directory (.adminhelper-ops.lock); nothing changed."
    fi
    exec 6>&-
}
# pg-backup runs as the image's postgres (docker-compose.yml: user "70:70", R-1841) and
# writes only to backups/pg/, which must exist for that uid first: compose would create it
# as root, 0755, and the service could not write there. A throwaway container of the
# postgres image makes it, so no root is needed here. A link in its place goes (its target
# stays), a file there is refused; with "move" it also moves the dumps an older pg-backup
# left in backups/ into it and makes every dump owner-only (R-1761). Inside backups/pg/,
# which pg-backup writes, owner and modes change through no link: chown -h, and the
# modes as the dump user, who can only change what it owns anyway (no lchmod on Linux).
PG_BACKUP_IDS=70:70
# shellcheck disable=SC2016 # expands in the container's sh
PG_DIR_SH='set -eu
b=$1 ids=$2 d=$1/pg
as_ids() { gosu "$ids" "$@"; }
if [ -L "$d" ]; then
    rm -f "$d"; echo "backups/pg was a link: replaced by a directory, its target untouched" >&2
fi
[ -e "$d" ] || mkdir "$d"
if [ -L "$d" ] || [ ! -d "$d" ]; then
    echo "backups/pg is a link or no directory" >&2; exit 3
fi
chown -h "$ids" "$d"; cd "$d"
# as the dump user by relative paths only: it may not search backups/ (0700, not its own)
as_ids chmod 0700 .
[ "$3" = move ] || exit 0
for f in "$b"/*.dump; do
    [ -f "$f" ] && [ ! -L "$f" ] || continue
    t="$d/${f##*/}"
    [ -e "$t" ] || [ -L "$t" ] || mv -n -T "$f" "$t"
done
find "$b" -maxdepth 1 -type f -name "*.dump" -exec chmod go= {} +
find "$d" -maxdepth 1 -type f -name "*.dump" -exec chown -h "$ids" {} +
as_ids find . -maxdepth 1 -type f -name "*.dump" -exec chmod go= {} +'
pg_dump_dir() {  # create | move
    local img
    img=$(docker compose config --images postgres 2>/dev/null) && [ -n "$img" ] || return 1
    docker run --rm --network none -v "$(pwd)/backups:/b" --entrypoint sh "$img" \
        -c "$PG_DIR_SH" sh /b "$PG_BACKUP_IDS" "$1" </dev/null
}

# >>> env check: update.sh and install.sh hold the same text, a test keeps it so
# 0 if every '${' in $1 that is not part of a '$$' starts a placeholder compose
# accepts: ${NAME}, or ${NAME followed by :- - :? ? :+ or + and a closing '}' on
# the same line, nested ones included. The classes are spelled out: under
# de_DE.UTF-8 a range like [A-Z] in =~ matches umlauts too, and compose takes ASCII
# names only.
env_template_ok() {
    local s="$1" open=0
    local name='^[_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ][_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789]*'
    while [ -n "$s" ]; do
        case $s in
            '$$'*) s=${s:2} ;;
            "\${"*)
                s=${s:2}
                [[ $s =~ $name ]] || return 1
                s=${s:${#BASH_REMATCH[0]}}
                case $s in
                    '}'*) s=${s:1} ;;
                    ':-'*|':?'*|':+'*) open=$((open + 1)); s=${s:2} ;;
                    '-'*|'?'*|'+'*) open=$((open + 1)); s=${s:1} ;;
                    *) return 1 ;;
                esac ;;
            '}'*) [ "$open" -eq 0 ] || open=$((open - 1)); s=${s:1} ;;
            $'\n'*) [ "$open" -eq 0 ] || return 1; s=${s:1} ;;
            *) s=${s:1} ;;
        esac
    done
    [ "$open" -eq 0 ]
}

# 0 if compose quotes a part of the value $1 in a message of its own: a $NAME or
# ${NAME} with NAME not set ("The \"NAME\" variable is not set", on every call,
# and the value loses that part) or a ${NAME?WORD} / ${NAME:?WORD} that fails
# (the call ends with WORD). In a password such a '$' is a typo, not a template.
# Evaluated like compose: a default, an alternative and a WORD only where they
# take effect. A name counts as compose finds it: in the environment first (set or
# empty, above any line of the file), then in the keys of the lines above
# (ENV_SEEN); a later key does not count. A value that holds a template may be
# empty: for ':' that counts as empty and as set alike.
env_value_quoted_by_compose() {
    TPL_S="$1"; TPL_I=0; TPL_LEAK=0
    env_tpl_walk 1 0
    [ "$TPL_LEAK" -eq 1 ]
}
# Leaves in ENV_STATE what compose finds for the name $1: set, empty, tpl (a value
# with a template, maybe empty) or unset.
env_var_state() {
    local v
    if v=$(printenv "$1"); then
        if [ -n "$v" ]; then ENV_STATE='set'; else ENV_STATE='empty'; fi
    elif [ -n "${ENV_SEEN[$1]+x}" ]; then
        ENV_STATE=${ENV_SEEN[$1]}
    else
        ENV_STATE='unset'
    fi
}
# Walks TPL_S from TPL_I; $1 = 1 where compose evaluates the text, $2 = 1 inside a
# ${...}, which ends at its '}'. Sets TPL_LEAK. env_template_ok has passed the text.
env_tpl_walk() {
    local on="$1" m st op colon
    local name='^[_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ][_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789]*'
    while [ "$TPL_I" -lt "${#TPL_S}" ]; do
        case ${TPL_S:TPL_I:2} in
            '}'*) TPL_I=$((TPL_I + 1)); [ "$2" -eq 0 ] || return 0 ;;
            '$$') TPL_I=$((TPL_I + 2)) ;;
            "\${")
                TPL_I=$((TPL_I + 2))
                [[ ${TPL_S:TPL_I} =~ $name ]] || continue
                m=${BASH_REMATCH[0]}; TPL_I=$((TPL_I + ${#m}))
                env_var_state "$m"; st=$ENV_STATE
                op=${TPL_S:TPL_I:1}; colon=0
                if [ "$op" = : ]; then colon=1; TPL_I=$((TPL_I + 1)); op=${TPL_S:TPL_I:1}; fi
                TPL_I=$((TPL_I + 1))
                case $op in
                    '}') [ "$on$st" != 1unset ] || TPL_LEAK=1 ;;
                    -) if [ "$st" = unset ] || { [ "$colon" -eq 1 ] && [ "$st" != set ]; }; then
                           env_tpl_walk "$on" 1; else env_tpl_walk 0 1; fi ;;
                    +) if [ "$st" = unset ] || { [ "$colon" -eq 1 ] && [ "$st" = empty ]; }; then
                           env_tpl_walk 0 1; else env_tpl_walk "$on" 1; fi ;;
                    '?') if [ "$st" = unset ] || { [ "$colon" -eq 1 ] && [ "$st" != set ]; }; then
                             [ "$on" -eq 0 ] || TPL_LEAK=1
                         fi
                         env_tpl_walk 0 1 ;;
                esac ;;
            '$'*)
                TPL_I=$((TPL_I + 1))
                [[ ${TPL_S:TPL_I} =~ $name ]] || continue
                m=${BASH_REMATCH[0]}; TPL_I=$((TPL_I + ${#m}))
                env_var_state "$m"
                [ "$on$ENV_STATE" != 1unset ] || TPL_LEAK=1 ;;
            *) TPL_I=$((TPL_I + 1)) ;;
        esac
    done
}

# A quoted value as compose reads it: $2 is the text after the opening quote $1. A
# backslash escapes the next character, and in double quotes \$ is a literal '$'
# (passed on as '$$'). Leaves the text up to the closing quote in QUOTED and the
# text after it in QUOTED_REST; returns 1 if $2 holds no closing quote.
read_quoted() {
    local q="$1" s="$2" c i=0
    QUOTED=""
    while [ "$i" -lt "${#s}" ]; do
        c=${s:i:1}
        if [ "$c" = "$q" ]; then QUOTED_REST=${s:i+1}; return 0; fi
        if [ "$c" = "\\" ]; then
            i=$((i + 1)); c=${s:i:1}
            case $c in
                '$') c='$$' ;;
                "\\"|"$q") ;;
                *) c="\\$c" ;;
            esac
        fi
        QUOTED+=$c; i=$((i + 1))
    done
    return 1
}

# Leaves $1 in TRIMMED without the white space compose skips in front of it: in
# front of a value (and after "export ") compose-go's isSpace, the ASCII blanks,
# U+0085 and U+00A0; in front of a statement ($2 = statement) Go's
# unicode.IsSpace, also U+1680, U+2000-U+200A, U+2028, U+2029, U+202F, U+205F and
# U+3000. Spelled out in UTF-8 bytes, so the caller's locale does not decide.
trim_blanks() {
    local s="$1" b blanks=(' ' $'\t' $'\v' $'\f' $'\r' $'\xc2\x85' $'\xc2\xa0')
    [ "$2" != statement ] || blanks+=($'\xe1\x9a\x80' $'\xe2\x80\x80' $'\xe2\x80\x81' $'\xe2\x80\x82'
        $'\xe2\x80\x83' $'\xe2\x80\x84' $'\xe2\x80\x85' $'\xe2\x80\x86' $'\xe2\x80\x87' $'\xe2\x80\x88'
        $'\xe2\x80\x89' $'\xe2\x80\x8a' $'\xe2\x80\xa8' $'\xe2\x80\xa9' $'\xe2\x80\xaf' $'\xe2\x81\x9f'
        $'\xe3\x80\x80')
    while :; do
        for b in "${blanks[@]}"; do
            case $s in "$b"*) s=${s#"$b"}; continue 2 ;; esac
        done
        break
    done
    TRIMMED=$s
}

# 0 if $1, the text in front of '=' or ':' or a line without either, is a key
# compose takes (compose-go dotenv, locateKeyName): letters, digits and _ . - [ ];
# blanks are skipped, but a space between two of its characters is an error ("key
# cannot contain a space"), and so is a key of blanks only or none ("key cannot be
# empty"). Compose before v5.8.0 (compose-go v2.17.0) took an empty key, and took
# the last line of .env without a line break and without '=' or ':' as a value;
# this check follows v5.8.0, which reads that line as a key. Letters and
# digits beyond ASCII are told by [[:alpha:]] and [[:digit:]] under C.UTF-8, whose
# classes come close to Go's unicode.IsLetter and IsNumber (a '²' is a number to
# Go only). Without a UTF-8 locale such a character passes: better compose stop an
# update than this check stop one that compose would run.
env_key_ok() {
    local k="$1" c n i=0 seen=0 gap=0 utf8=0 probe=$'\xc3\x84'
    local LC_ALL=C.UTF-8 2>/dev/null
    [ "${#probe}" -ne 1 ] || utf8=1
    while [ "$i" -lt "${#k}" ]; do
        c=${k:i:1}; i=$((i + 1))
        case $c in
            ' ') [ "$seen" -eq 0 ] || gap=1; continue ;;
            $'\t'|$'\v'|$'\f'|$'\r') continue ;;
            []_.[-]|[0123456789]|[abcdefghijklmnopqrstuvwxyz]|[ABCDEFGHIJKLMNOPQRSTUVWXYZ]) ;;
            *)
                printf -v n '%d' "'$c"
                [ "$n" -ge 128 ] || return 1
                [ "$utf8" -eq 1 ] || { seen=1; continue; }
                # U+0085 and U+00A0 are blanks to compose.
                case $n in 133|160) continue ;; esac
                [[ $c == [[:alpha:][:digit:]] ]] || return 1 ;;
        esac
        [ "$gap" -eq 0 ] || return 1
        seen=1
    done
    [ "$seen" -eq 1 ]
}

# compose reads the values in .env as templates, and a '${' that starts no valid
# placeholder ends EVERY compose call (pull, up, exec, config) with "Invalid
# template"; so do a quote that never closes and a key compose does not take
# (env_key_ok), text after a closing quote included. Checked before the first call,
# so such a .env stops the script before it changes anything (update.sh: before
# backup, swap and re-pin). Reads .env as compose does: a BOM at its start drops,
# blank and '#' lines drop, "export " may lead, '=' or ':' separates, a line without
# either is a key without a value; a quoted value runs to its closing quote, over
# several lines if need be, and is literal in single quotes, and the text after that
# quote is read as a line of its own; an unquoted value ends at " #". The message
# names only a line number, never a key, a value or the line: a secret pasted by
# mistake reads as a key once it holds '=' or ':', and compose's own message quotes
# them all. For a value it is the line its entry starts in.
check_env_templates() {
    local line key name val lit more q rest n=0 start QUOTED QUOTED_REST TRIMMED
    local ENV_STATE TPL_S TPL_I TPL_LEAK
    local -A ENV_SEEN=()
    [ -f .env ] || return 0
    while :; do
        IFS= read -r line || [ -n "$line" ] || break
        n=$((n + 1)); name=""; start=$n
        [ "$n" -gt 1 ] || line=${line#$'\xef\xbb\xbf'}
        # One assignment per pass: after a closing quote, compose reads on.
        while [ -n "$line" ]; do
            trim_blanks "$line" statement; line=$TRIMMED
            case $line in ''|'#'*) break ;; esac
            # compose's ^export\s+: RE2's \s is ASCII only and without \v.
            case $line in
                export[$' \t\f\r']*) trim_blanks "${line#export}" value; line=$TRIMMED ;;
            esac
            key=${line%%[=:]*}
            if ! env_key_ok "$key"; then
                [ -z "$name" ] || die ".env: the value starting in line ${start} has text after its closing quote that docker compose reads as a key and rejects, which makes every compose call fail. Write a quote inside the value as \\\" or \\', or remove the text. Aborting (nothing changed)."
                die ".env: the entry in line ${n} has a key docker compose rejects (allowed: letters, digits and _ . - [ ], no blank, not empty), which makes every compose call fail. Fix the key or comment the line out with '#'. Aborting (nothing changed)."
            fi
            [ "$key" != "$line" ] || break
            key=${key%"${key##*[![:space:]]}"}
            # Without a UTF-8 locale a key of blanks beyond ASCII passes env_key_ok and is
            # empty once trimmed; it must not become an array index.
            [ -n "$key" ] || die ".env: the entry in line ${n} has a key docker compose rejects (allowed: letters, digits and _ . - [ ], no blank, not empty), which makes every compose call fail. Fix the key or comment the line out with '#'. Aborting (nothing changed)."
            name=${name:-$key}
            trim_blanks "${line#*[=:]}" value; val=$TRIMMED
            rest=""
            case $val in
                "'"*|'"'*)
                    # The lines up to the closing quote are part of this value, not
                    # keys of their own.
                    q=${val:0:1}; val=${val:1}
                    until read_quoted "$q" "$val"; do
                        IFS= read -r more || {
                            [ -n "$more" ] || die ".env: the value starting in line ${start} has a quote that is never closed, which makes every compose call fail. Close the quote. Aborting (nothing changed)."
                        }
                        n=$((n + 1)); val+=$'\n'$more
                    done
                    rest=$QUOTED_REST
                    lit=$QUOTED
                    if [ "$q" = '"' ]; then val=$QUOTED; lit=""; else val=""; fi ;;
                *) val=${val%% #*}; lit="" ;;
            esac
            env_template_ok "$val" \
                || die ".env: the value starting in line ${start} holds a '\${' that starts no valid placeholder, which makes every compose call fail with 'Invalid template'. Write '\$' as '\$\$' or put the value in single quotes. Aborting (nothing changed)."
            ! env_value_quoted_by_compose "$val" \
                || die ".env: the value starting in line ${start} holds a '\$' that docker compose reads as a variable that is not set (\$NAME, \${NAME} or \${NAME?...}): compose drops that part of the value or stops, and quotes it in its messages. Write '\$' as '\$\$' or put the value in single quotes. Aborting (nothing changed)."
            # A value in single quotes is literal; one with a template may be empty.
            if [ -n "$val" ]; then
                case ${val//\$\$/} in *'$'*) ENV_SEEN[$key]='tpl' ;; *) ENV_SEEN[$key]='set' ;; esac
            elif [ -n "$lit" ]; then ENV_SEEN[$key]='set'
            else ENV_SEEN[$key]='empty'
            fi
            line=$rest
        done
    done < .env
}
# <<< env check

# --- Preflight --------------------------------------------------------------
[ -f docker-compose.yml ] || die "aus dem Install-Verzeichnis ausfuehren (docker-compose.yml fehlt)."
# The services run as UID 10001 (app) and Postgres as UID/GID 70: a host account that has
# one of these IDs reaches the data of the containers. The install directory is closed to
# others (at most 0750, the owner stays who installs), and such an account is named, not refused.
# Tighten only: g-w,o-rwx turns 0755/0775 into 0750 and leaves a stricter 0700 alone.
close_install_dir() {
    chmod g-w,o-rwx . 2>/dev/null \
        || say "WARNING: could not close $(pwd) to other accounts; they may read the install directory."
    return 0
}
warn_host_uids() {
    command -v getent >/dev/null 2>&1 || return 0
    local uid name
    for uid in 10001 70; do
        # getent ends with 2 for no such account; under pipefail that must not end the run.
        name=$(getent passwd "$uid" 2>/dev/null | cut -d: -f1) || name=""
        [ -z "$name" ] || say "WARNING: host account '$name' has UID $uid, which a container uses; it can read the data of the services (see docs/admin/betrieb.html)."
    done
    return 0
}
# Before R-1979 the bundle was unpacked keeping the owners recorded in the archive: a root
# install left the directory, scripts/ and their files to a foreign UID, and update.sh keeps
# directories (repo/ by inode for the bind mount). Whoever owns them can swap what root runs
# next; name them with the fix, but do not chown: an install by a non-root account is valid.
warn_foreign_owner() {
    local me paths=() p uid foreign=()
    me=$(id -u)
    for p in . scripts repo docker-compose.yml .env.example scripts/*; do
        [ -e "$p" ] && paths+=("$p")
    done
    while read -r uid p; do
        [ "$uid" = 0 ] || [ "$uid" = "$me" ] || [ "$uid" = "${SUDO_UID:-}" ] || foreign+=("$p")
    done < <(stat -c '%u %n' -- "${paths[@]}" 2>/dev/null || true)
    [ "${#foreign[@]}" = 0 ] && return 0
    say "WARNING: ${#foreign[@]} path(s) of the install directory belong to another account (${foreign[*]:0:5}); it can change what update and backup run."
    say "         Fix: chown $(id -u):$(id -g) ${foreign[*]}"
    return 0
}
warn_host_uids
warn_foreign_owner
check_env_templates
command -v docker >/dev/null 2>&1 || die "docker fehlt."
docker compose version >/dev/null 2>&1 || die "'docker compose' fehlt."
compose_up_help=$(docker compose up --help 2>&1 || true)
{ grep -qE -- '--wait([[:space:]]|$)' <<<"$compose_up_help" && grep -q -- '--wait-timeout' <<<"$compose_up_help"; } \
    || die "docker compose $(docker compose version --short 2>/dev/null || echo '?') lacks 'up --wait' and '--wait-timeout' (Compose v2.17 or newer) — nothing changed."
command -v curl >/dev/null 2>&1 || die "curl fehlt."
# After the checks that stop with "nothing changed"; --check changes nothing, the mode included.
[ "$CHECK" = 1 ] || ops_lock
[ "$CHECK" = 1 ] || close_install_dir

# Set or replace KEY=value in .env (idempotent), un-commenting if needed. Returns 1,
# with .env unchanged, if the new file cannot be written.
upsert_env() {
    local key="$1" value="$2" tmp
    # Reject a value with newlines: it would inject extra .env lines (3.79).
    case $value in
        *[$'\n\r']*) die "ungueltiger Wert fuer ${key} (Zeilenumbruch)." ;;
    esac
    # Delete any existing (possibly commented) line for the key, then append the
    # literal value. No sed replacement, so |, & or \1 in the value aren't
    # interpreted (3.79). grep -v exits 1 when it filters every line, which is
    # fine; 2 is an error (a write error too). The copy sits next to .env (mktemp:
    # 0600, same file system, so mv is a rename) and replaces it only once both
    # steps worked: a full disk must not leave a cut-down .env in its place.
    # LC_ALL=C grep -a, on every read of .env: grep takes a file with a NUL byte or
    # a byte the caller's locale cannot decode for binary and leaves lines out,
    # which would drop them from .env or hide its SERVER_IMAGE. mv -f, here, in the
    # swap and in both rollbacks: without it, mv asks before it replaces a file it
    # may not write when stdin is a terminal, and waits for an answer that a
    # wrapper collecting the output never shows.
    tmp=$(mktemp "${PWD}/.env.ah-XXXXXX") || return 1
    ENV_TMPS+=("$tmp")
    { { LC_ALL=C grep -a -vE "^#?[[:space:]]*${key}=" .env || [ $? -eq 1 ]; } > "$tmp" \
        && printf '%s=%s\n' "$key" "$value" >> "$tmp" \
        && mv -f "$tmp" .env; } \
        || { rm -f "$tmp"; return 1; }
}

# Currently installed version = the tag pinned on SERVER_IMAGE in .env (X.Y.Z, also
# in front of a digest: :X.Y.Z@sha256:…), or "unknown" for a floating tag (:latest/:main) where a
# semver compare is moot. Of two lines the last one, as compose takes it.
installed_version() {
    local tag=""
    [ -f .env ] && tag=$(LC_ALL=C grep -a -E '^SERVER_IMAGE=' .env | tail -n 1 | sed -e 's/@.*//' -e 's/.*://')
    case "$tag" in
        [0-9]*.[0-9]*.[0-9]*) printf '%s' "$tag" ;;
        *) printf 'unknown' ;;
    esac
}

# The installed state as messages name it: the version, or else what follows the
# image name in SERVER_IMAGE (a floating ":main", a digest "@sha256:…"; without a
# tag or without the line ":latest", the default), never "unknown".
installed_label() {
    local ver ref="" tag
    ver=$(installed_version)
    if [ "$ver" != unknown ]; then printf '%s' "$ver"; return 0; fi
    [ -f .env ] && ref=$(LC_ALL=C grep -a -E '^SERVER_IMAGE=' .env | tail -n 1)
    ref="${ref#SERVER_IMAGE=}"; ref="${ref##*/}"
    tag="${ref#"${ref%%[:@]*}"}"
    printf '%s' "${tag:-:latest}"
}

# Valid-Until of the installed agent repo: apt refuses it after that date on every
# agent host, and only the repo of a newer release moves the date (R-1982). Named on
# every run that installs no release, with a warning from 30 days before it on.
agent_repo_note() {
    local rel=repo/apt/dists/stable/Release until epoch now days left
    [ -f "$rel" ] || return 0
    until=$(LC_ALL=C sed -n 's/^Valid-Until: *//p' "$rel" | head -1) || until=""
    [ -n "$until" ] || return 0
    epoch=$(LC_ALL=C date -u -d "$until" +%s 2>/dev/null) || { log "Agent repo valid until: ${until}"; return 0; }
    now=$(date -u +%s); days=$(( (epoch - now) / 86400 ))
    left="${days} days"; [ "$days" -ne 0 ] || left="less than a day"
    if [ "$epoch" -le "$now" ]; then
        log "WARNING: the agent repo expired on ${until}: apt update fails on every agent host. Install a newer release (./scripts/update.sh); its repo is valid for 180 days from its build."
    elif [ "$days" -lt 30 ]; then
        log "WARNING: the agent repo expires in ${left} (${until}): after that apt update fails on every agent host. Install a newer release before then (./scripts/update.sh); its repo is valid for 180 days from its build."
    else
        log "Agent repo valid until: ${until} (${days} days left)"
    fi
}

# Resolve the latest published, non-prerelease, non-draft release tag via the API.
# (releases/latest excludes prereleases and drafts by definition.) No jq on hosts.
gh_curl() {
    # Add an optional GITHUB_TOKEN as an Authorization header via a curl config on
    # stdin (--config -), never argv: on a multi-user host argv is readable from ps /
    # /proc/<pid>/cmdline while the request runs, and stdin keeps it off disk too (3.86).
    if [ -n "${GITHUB_TOKEN:-}" ]; then
        printf 'header = "Authorization: Bearer %s"\n' "$GITHUB_TOKEN" | curl --config - "$@"
    else
        curl "$@"
    fi
}

resolve_latest_tag() {
    local json tag
    json=$(gh_curl -fsSL -H "Accept: application/vnd.github+json" \
        "${API_BASE}/repos/${REPO}/releases/latest" 2>/dev/null) \
        || die "Konnte das neueste Release nicht abfragen (Netz/Rate-Limit?). Nutze --ref vX.Y.Z."
    tag=$(printf '%s' "$json" | grep -o '"tag_name":[[:space:]]*"[^"]*"' | head -1 | sed -E 's/.*"([^"]*)"$/\1/')
    [ -n "$tag" ] || die "Kein tag_name in der Release-Antwort gefunden."
    printf '%s' "$tag"
}

# True if $1 (version) is strictly greater than $2, via `sort -V`.
semver_gt() {
    [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" = "$1" ]
}

# Verify the SHA256SUMS minisign signature against the pinned public key. Unset
# MINISIGN_PUBKEY = not yet armed -> warn + checksum-only (no regression). Once
# armed, a missing minisign binary or a bad/absent signature aborts. Fail closed.
# Writes only to stderr (fetch_bundle returns the extract dir on stdout).
verify_sums_signature() {
    local tmp="$1" dl="$2"
    if [ -z "$MINISIGN_PUBKEY" ]; then
        log "WARNUNG: Release-Signatur nicht konfiguriert — nur Transport-Integritaet (Checksumme)."
        return 0
    fi
    # Don't silently sudo apt-get install minisign — abort with a clear instruction
    # rather than escalating + touching the host's package set unasked (3.78).
    command -v minisign >/dev/null 2>&1 \
        || die "minisign fehlt — Signatur nicht pruefbar. Bitte installieren (z.B. 'sudo apt-get install minisign' bzw. das Paket der Distribution) und erneut ausfuehren."
    curl -fsSL --retry 3 -o "${tmp}/SHA256SUMS.minisig" "${dl}/SHA256SUMS.minisig" \
        || die "Release-Signatur (SHA256SUMS.minisig) fehlt."
    minisign -Vm "${tmp}/SHA256SUMS" -P "$MINISIGN_PUBKEY" -x "${tmp}/SHA256SUMS.minisig" >/dev/null 2>&1 \
        || die "Release-Signatur ungueltig — Abbruch (moegliche Manipulation)."
    log "Release-Signatur verifiziert (minisign)."
}

# >>> image pins: update.sh and install.sh hold the same text, a test keeps it so
# Prints the pins of a runtime bundle's IMAGES file $1 for version $2 (R-0460): one
# KEY=ghcr.io/admincave/adminhelper/<image>:<version>@sha256:<64 hex> line per
# image, in a fixed order. Returns 1 with the reason on stderr for anything else:
# the file is under the bundle's signature, so a present but odd file stops the run
# instead of falling back to the movable tag. The hex class is spelled out, under
# de_DE.UTF-8 a range matches more than ASCII.
image_pins() {
    local file="$1" ver="$2" pair key img line digest n out=""
    n=$(LC_ALL=C grep -a -c '' "$file") || n=0
    [ "$n" = 5 ] || { echo "IMAGES: ${n} lines, want 5" >&2; return 1; }
    for pair in SERVER_IMAGE:server GATEWAY_IMAGE:gateway FRPS_IMAGE:frps \
                CA_ISSUER_IMAGE:ca-issuer MONITORING_IMAGE:monitoring; do
        key="${pair%%:*}"; img="${pair#*:}"
        line=$(LC_ALL=C grep -a -m1 "^${key}=" "$file") \
            || { echo "IMAGES: no ${key} line" >&2; return 1; }
        digest="${line#"${key}=ghcr.io/admincave/adminhelper/${img}:${ver}@sha256:"}"
        case $digest in
            "$line"|*[!0123456789abcdef]*) digest="" ;;
        esac
        [ "${#digest}" = 64 ] \
            || { echo "IMAGES: ${key} is no digest pin of ghcr.io/admincave/adminhelper/${img}:${ver}" >&2; return 1; }
        out+="${line}"$'\n'
    done
    printf '%s' "$out"
}
# <<< image pins

# Download the runtime bundle for TAG into $1, verify against SHA256SUMS + the
# in-bundle MANIFEST.sha256, and assert the bundle's VERSION matches TAG. Echoes
# the extract dir on success.
fetch_bundle() {
    local tag="$1" tmp="$2" asset dl expected ver
    asset="adminhelper-runtime-${tag}.tar.gz"
    dl="${DL_BASE}/${REPO}/releases/download/${tag}"
    log "Lade Runtime-Bundle ${asset} ..."
    curl -fsSL --retry 3 --retry-connrefused -o "${tmp}/${asset}" "${dl}/${asset}" \
        || die "Bundle ${asset} nicht ladbar (Release veroeffentlicht? Tag korrekt?)."
    curl -fsSL --retry 3 -o "${tmp}/SHA256SUMS" "${dl}/SHA256SUMS" \
        || die "SHA256SUMS fuer ${tag} nicht ladbar."
    verify_sums_signature "$tmp" "$dl"
    # --fail catches HTTP errors but NOT a truncated 200 — the checksum does.
    expected=$(awk -v a="$asset" '$2==a {print $1; exit}' "${tmp}/SHA256SUMS")
    [ -n "$expected" ] || die "Keine Checksumme fuer ${asset} in SHA256SUMS."
    echo "${expected}  ${tmp}/${asset}" | sha256sum -c - >/dev/null 2>&1 \
        || die "Checksumme des Bundles stimmt nicht — Abbruch (nichts veraendert)."
    mkdir -p "${tmp}/extract"
    tar xzf "${tmp}/${asset}" -C "${tmp}/extract" --no-same-owner
    ( cd "${tmp}/extract" && sha256sum -c MANIFEST.sha256 >/dev/null 2>&1 ) \
        || die "Manifest-Verifikation des Bundles fehlgeschlagen."
    ver=$(cat "${tmp}/extract/VERSION" 2>/dev/null || true)
    [ "$ver" = "$tag" ] || die "Bundle-Version (${ver:-?}) passt nicht zum Ziel (${tag})."
    [ ! -e "${tmp}/extract/IMAGES" ] || image_pins "${tmp}/extract/IMAGES" "${tag#v}" >/dev/null \
        || die "the IMAGES file of the bundle is invalid; aborted, nothing changed."
    printf '%s' "${tmp}/extract"
}

# Refresh the host ./repo (the gateway's apt/rpm repo mount) from this release's
# agent-repo asset. Best-effort: a release WITHOUT the asset (signing key not
# configured, or a pre-repo release) leaves ./repo untouched and never fails the
# update — but an asset that IS present and cannot be fetched, verified (tampering)
# or unpacked returns 1, and the caller rolls the update back. The caller tests the
# status, which turns set -e off in here: every step that can fail returns 1 itself,
# except on purpose a missing asset (404/000) or checksum line (skip, return 0) and
# the clean-up before the copy (find -delete), which may leave files behind.
# Reuses the already-downloaded, signature-verified ${tmp}/SHA256SUMS. Updates the
# tree IN PLACE (keeps the dir inode) so the gateway's live bind mount stays valid.
update_agent_repo() {
    local tag="$1" tmp="$2" asset dl expected
    asset="adminhelper-agent-repo-${tag}.tar.gz"
    dl="${DL_BASE}/${REPO}/releases/download/${tag}"
    local code rc=0
    code=$(curl -fsSL --retry 3 --retry-connrefused -o "${tmp}/${asset}" -w '%{http_code}' "${dl}/${asset}" 2>/dev/null) || rc=$?
    if [ "$rc" -ne 0 ]; then
        # 404 (asset genuinely absent) or 000 (file:// tests / no HTTP layer) → skip;
        # a 5xx or other failure means the asset may exist but the fetch failed —
        # that must NOT be mistaken for "no asset" (4.58).
        case "$code" in
            404|000) log "Kein Agent-Repo-Asset in ${tag} — ueberspringe Repo-Update (Paket-Repo unveraendert)."; return 0 ;;
            *) log "Agent-Repo-Asset ${asset} nicht ladbar (HTTP ${code})."; return 1 ;;
        esac
    fi
    expected=$(awk -v a="$asset" '$2==a {print $1; exit}' "${tmp}/SHA256SUMS" 2>/dev/null || true)
    [ -n "$expected" ] || { log "Keine Checksumme fuer ${asset} — ueberspringe Repo-Update."; return 0; }
    echo "${expected}  ${tmp}/${asset}" | sha256sum -c - >/dev/null 2>&1 \
        || { log "Checksumme des Agent-Repo-Assets stimmt nicht (moegliche Manipulation)."; return 1; }
    log "Aktualisiere Paket-Repo unter ./repo ..."
    # Unpack into staging FIRST: a tar failure returns before ./repo is touched,
    # so a corrupt asset can't leave the gateway serving an empty repo. The
    # dir inode is kept (content swapped in place) so the live bind mount stays valid (4.59).
    local staging; staging=$(mktemp -d "${tmp}/repo.XXXXXX") || return 1
    tar xzf "${tmp}/${asset}" -C "$staging" --no-same-owner \
        || { log "Agent-Repo-Asset ${asset} nicht entpackbar."; return 1; }
    mkdir -p repo || return 1
    find repo -mindepth 1 -delete 2>/dev/null || true
    cp -a "$staging"/. repo/ || return 1
}

# Start the stack and wait. --wait waits for every service with a healthcheck to
# turn healthy and fails on an unhealthy or exited container; a service without
# one counts as soon as it runs (probed with Compose v5.5.1, docs/features/update-rollback.md).
stack_up() {
    log "Starting the stack and waiting for the health checks (Alembic runs at startup)..."
    docker compose up -d --wait --wait-timeout "${AH_WAIT_TIMEOUT:-600}"
}

# >>> pg18-migration
# PostgreSQL 17 -> 18 (docs/features/kern-pg-1.md). A major version does not read
# the old data directory, so the data move by dump: pg_dumpall of the 18 image
# against the running 17 (the PostgreSQL docs recommend the dump programs of the
# newer version), a fresh 18 on the new volume postgres18-data, the dump played
# in. The old volume postgres-data is never touched: it is the way back, the admin
# removes it after checking. upgrade_path_test.sh runs this block on its own
# against real data, so it uses only docker, log and say.
PG_OLD_VOL=""; PG_NEW_VOL=""; PG_CID=""; PG_MOUNTS=" "; PG_DUMP=""; PG_WHY=""
PG_MIGRATE=0    # the old volume holds a running 17, the new one is not there yet
PG_MIGRATED=0   # from here on a rollback owns the new volume
PG_DONE=0       # the dump is in the new cluster
pg_volume_exists() { docker volume inspect "$1" >/dev/null 2>&1; }
# The postgres container (empty: none runs) and its volumes, " a b ". Status 1 with
# PG_WHY when docker does not answer: set -e would end the run without a word.
pg_container() {
    PG_CID=$(docker compose ps -q postgres 2>/dev/null) \
        || { PG_WHY="the postgres container cannot be looked up (docker compose ps -q postgres failed)"; return 1; }
    PG_CID=${PG_CID%%$'\n'*}; PG_MOUNTS=" "
    [ -n "$PG_CID" ] || return 0
    PG_MOUNTS=$(docker inspect -f '{{range .Mounts}}{{.Name}} {{end}}' "$PG_CID" 2>/dev/null) \
        || { PG_WHY="the volumes of the postgres container cannot be read (docker inspect $PG_CID failed)"; return 1; }
    PG_MOUNTS=" $PG_MOUNTS "
}
pg18_names() {
    local proj
    proj=$(docker compose config 2>/dev/null | sed -n 's/^name: *//p' | head -n 1)
    [ -n "$proj" ] || { PG_WHY="the compose project name is unreadable (docker compose config)"; return 1; }
    PG_OLD_VOL="${proj}_postgres-data"
    PG_NEW_VOL="${proj}_postgres18-data"
}
# Sets PG_MIGRATE=1 when the data still live in the old volume. Returns 1 with
# PG_WHY when the state is not safe to go on with.
pg18_detect() {
    pg18_names || return 1
    pg_volume_exists "$PG_OLD_VOL" || return 0
    pg_container || return 1
    if pg_volume_exists "$PG_NEW_VOL"; then
        case "$PG_MOUNTS" in
            *" $PG_OLD_VOL "*)
                PG_WHY="volume $PG_NEW_VOL is left from an aborted move to PostgreSQL 18 while PostgreSQL 17 still runs on $PG_OLD_VOL; remove it (docker volume rm $PG_NEW_VOL) and run the update again"
                return 1 ;;
        esac
        return 0
    fi
    case "$PG_MOUNTS" in
        *" $PG_OLD_VOL "*) ;;
        *)
            PG_WHY="the data in $PG_OLD_VOL move to PostgreSQL 18 by a dump of the running database, but postgres does not run on it; start the installed stack (docker compose up -d) and run the update again"
            return 1 ;;
    esac
    PG_MIGRATE=1
}
# Free KiB and mount point of the filesystem that holds $1, empty if df cannot tell.
pg18_df() { df -Pk -- "$1" 2>/dev/null | awk 'NR == 2 && $4 ~ /^[0-9]+$/ {print $4, $6}'; }
# The new cluster needs about the size of the old one, twice that leaves room for
# the WAL and the indexes the restore builds; the dump lies in backups/. What
# cannot be measured is a warning only: the old volume stays the way back.
pg18_space() {
    local size root="" r="" h need_root need_here
    size=$(docker exec "$PG_CID" psql -X -U adminhelper -d postgres -tAc \
        'SELECT sum(pg_database_size(datname)) FROM pg_database' </dev/null 2>/dev/null | tr -d '[:space:]') || size=""
    root=$(docker info -f '{{.DockerRootDir}}' 2>/dev/null) || root=""
    [ -z "$root" ] || r=$(pg18_df "$root")
    h=$(pg18_df .)
    case "$size" in
        '' | *[!0-9]*) log "WARN: size of the PostgreSQL 17 cluster unreadable, free space not checked."; return 0 ;;
    esac
    if [ -z "$r" ] || [ -z "$h" ]; then
        log "WARN: free space of the Docker root (${root:-unknown}) or of the install dir unreadable, not checked."
        return 0
    fi
    need_root=$(( size * 2 / 1024 + 1 )); need_here=$(( size / 1024 + 1 ))
    if [ "${r#* }" = "${h#* }" ]; then need_root=$(( need_root + need_here )); need_here=0; fi
    if [ "${r%% *}" -lt "$need_root" ] || [ "${h%% *}" -lt "$need_here" ]; then
        PG_WHY="not enough free space for the move to PostgreSQL 18: the cluster is $(( size / 1048576 )) MiB; needed $(( need_root / 1024 )) MiB under $root (free $(( ${r%% *} / 1024 )) MiB)"
        [ "$need_here" = 0 ] || PG_WHY+=" and $(( need_here / 1024 )) MiB in $(pwd) for the dump (free $(( ${h%% *} / 1024 )) MiB)"
        return 1
    fi
}
# The DROP below hits whatever compose started as postgres; an override may start
# another server or volume there, and the old database must never be the one
# that goes.
pg18_target() {
    local num
    pg_container || { log "ERROR: ${PG_WHY}, nothing dropped."; return 1; }
    [ -n "$PG_CID" ] || { log "ERROR: the started postgres container is not found (docker compose ps -q postgres), nothing dropped."; return 1; }
    case "$PG_MOUNTS" in
        *" $PG_NEW_VOL "*) ;;
        *) log "ERROR: the started postgres does not run on ${PG_NEW_VOL} (volumes:${PG_MOUNTS% }), nothing dropped."; return 1 ;;
    esac
    num=$(docker exec "$PG_CID" psql -X -U adminhelper -d postgres -tAc 'SHOW server_version_num' </dev/null 2>/dev/null \
        | tr -d '[:space:]') || num=""
    case "$num" in
        18[0-9][0-9][0-9][0-9]) ;;
        *) log "ERROR: the started postgres is not PostgreSQL 18 (server_version_num ${num:-unreadable}), nothing dropped."; return 1 ;;
    esac
}
# One step, like migrate_env: the caller tests the status, so every part returns 1
# itself. The services but postgres stop first, so the dump is consistent.
pg18_migrate() {
    local list img svcs=()
    PG_MIGRATED=1
    log "PostgreSQL 17 -> 18: stopping every service but postgres for the dump..."
    list=$(docker compose config --services) || return 1
    mapfile -t svcs < <(grep -vx postgres <<<"$list")
    [ "${#svcs[@]}" = 0 ] || docker compose stop "${svcs[@]}" || return 1
    img=$(docker compose config --images postgres) || return 1
    [ -n "$img" ] || return 1
    PG_DUMP=$(mktemp -p backups pg17-dumpall.XXXXXX) || return 1
    log "Dumping PostgreSQL 17 with pg_dumpall of ${img%%@*} to ${PG_DUMP}..."
    docker run --rm --network "container:${PG_CID}" "$img" pg_dumpall -h 127.0.0.1 -U adminhelper \
        > "$PG_DUMP" || return 1
    [ -s "$PG_DUMP" ] || return 1
    log "Starting PostgreSQL 18 on ${PG_NEW_VOL} and restoring the dump..."
    docker compose up -d --wait --wait-timeout "${AH_WAIT_TIMEOUT:-600}" postgres || return 1
    pg18_target || return 1
    # The fresh cluster already has the role and the database of POSTGRES_USER and
    # POSTGRES_DB, the dump creates both again: the database goes, the role's
    # CREATE line (before the first \connect) is left out. ALTER ROLE then carries
    # its password over.
    docker compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U adminhelper -d postgres \
        -c 'DROP DATABASE adminhelper' </dev/null || return 1
    awk '!c && /^\\connect / {c = 1} !c && $0 == "CREATE ROLE adminhelper;" {next} {print}' "$PG_DUMP" \
        | docker compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U adminhelper -d postgres >/dev/null \
        || return 1
    PG_DONE=1
    rm -f -- "$PG_DUMP"; PG_DUMP=""
    log "PostgreSQL 18 holds the data. ${PG_OLD_VOL} stays untouched as the way back; after checking, remove it: docker volume rm ${PG_OLD_VOL}"
}
# The way back of the rollback: the new cluster goes, the old volume never held
# anything else. A volume left behind stops the next update with the hint above.
pg18_undo() {
    [ -z "$PG_DUMP" ] || rm -f -- "$PG_DUMP" || log "WARN: could not remove the dump ${PG_DUMP}."
    PG_DUMP=""
    docker compose rm -f -s postgres >/dev/null || log "WARN: could not remove the PostgreSQL 18 container."
    if pg_volume_exists "$PG_NEW_VOL"; then
        docker volume rm "$PG_NEW_VOL" >/dev/null \
            || log "WARN: could not remove ${PG_NEW_VOL}; remove it before the next update: docker volume rm ${PG_NEW_VOL}"
    fi
}
# <<< pg18-migration

# Each full backup is a whole copy of the data and none goes by itself (Kevin 2026-12-22,
# R-2229): name how many there are, and from four on how to thin them out; delete nothing.
# Counts what backup.sh --keep would: its own names, regular files of this user, no link.
backup_count() {
    local n=0 f D='[0123456789]'
    for f in backups/adminhelper-backup-*.tar.gz*; do
        # shellcheck disable=SC2254  # $D is meant as a pattern
        case "${f##*/}" in adminhelper-backup-$D$D$D$D-$D$D-${D}${D}_$D$D-$D$D-$D$D.tar.gz | adminhelper-backup-$D$D$D$D-$D$D-${D}${D}_$D$D-$D$D-$D$D.tar.gz.age | adminhelper-backup-$D$D$D$D-$D$D-${D}${D}_$D$D-$D$D-$D$D.tar.gz.gpg) ;; *) continue ;; esac
        [ ! -f "$f" ] || [ -L "$f" ] || [ ! -O "$f" ] || n=$((n + 1))
    done
    log "Full backups in backups/: ${n}."
    [ "$n" -le 3 ] || log "To keep only the newest N of them: ./scripts/backup.sh --keep N (takes a new backup first)."
}

# ---------------------------------------------------------------------------
# Self-heal: re-pull the already-pinned images and recreate. No version move,
# no file swap — the old bare-update behaviour, now behind an explicit flag.
# ---------------------------------------------------------------------------
if [ "$REDEPLOY" = 1 ]; then
    # A compose file on 18 with the data still in the old volume (an update ended
    # half way with --no-rollback) would start an empty database.
    if grep -q 'postgres18-data' docker-compose.yml; then
        pg18_names || die "${PG_WHY}. Re-Deploy abgebrochen, nichts geaendert."
        if pg_volume_exists "$PG_OLD_VOL" && ! pg_volume_exists "$PG_NEW_VOL"; then
            die "the data are still in ${PG_OLD_VOL} (PostgreSQL 17), --redeploy would start an empty PostgreSQL 18. Re-Deploy abgebrochen, nichts geaendert. Move them with: ./scripts/update.sh --ref $(v=$(installed_version); [ "$v" = unknown ] && echo "<release>" || echo "v$v")"
        fi
    fi
    if [ "$SKIP_BACKUP" != 1 ]; then log "Backup-first..."; ./scripts/backup.sh ${BACKUP_ARGS[@]+"${BACKUP_ARGS[@]}"}; backup_count; fi
    log "Ziehe die gepinnten Images neu..."
    docker compose pull || die "Ziehen der Images fehlgeschlagen (Netz/Rate-Limit?) — Re-Deploy abgebrochen, Container unveraendert."
    pg_dump_dir move \
        || log "WARNING: could not prepare backups/pg/ for pg-backup or move older dumps there; check them (sudo ls -la backups/ backups/pg/)"
    stack_up || die "stack start or health check failed (docker compose up --wait). Restore: ./scripts/restore.sh ./backups/<neuestes>.tar.gz"
    log "Re-Deploy fertig (Version unveraendert: $(installed_label))."
    agent_repo_note
    exit 0
fi

# --- Resolve target + guard rails -------------------------------------------
INSTALLED=$(installed_version)
INSTALLED_LABEL=$(installed_label)
if [ -n "$REF" ]; then
    TARGET="$REF"
else
    TARGET=$(resolve_latest_tag)
fi
TARGET_VER="${TARGET#v}"

# Compare only for the bare (latest) path; --ref is an explicit, unconditional move.
if [ -z "$REF" ]; then
    if [ "$INSTALLED" != "unknown" ] && [ "$TARGET_VER" = "$INSTALLED" ]; then
        log "Bereits auf der neuesten Version ${INSTALLED}. (--redeploy zum Neuziehen, --ref ${TARGET} zum erneuten Anwenden.)"
        agent_repo_note
        exit 0
    fi
    if [ "$INSTALLED" != "unknown" ] && semver_gt "$INSTALLED" "$TARGET_VER"; then
        die "Installiert ist ${INSTALLED}, neuestes Release ist ${TARGET_VER} — kein stiller Downgrade. Explizit: --ref ${TARGET}."
    fi
fi

if [ "$CHECK" = 1 ]; then
    log "Installiert: ${INSTALLED_LABEL}   Ziel: ${TARGET_VER} (${TARGET})"
    if [ "$INSTALLED" = "$TARGET_VER" ]; then log "Aktuell — kein Update noetig."; else log "Update verfuegbar."; fi
    agent_repo_note
    exit 0
fi

# Without .env there is no installed state to roll back to; checked before the
# backup and the snapshot, so a broken install dir gets neither.
[ -f .env ] || die ".env fehlt im Install-Verzeichnis — kein Stand zum Zurueckrollen. Abbruch (nichts veraendert)."

log "Update ${INSTALLED_LABEL} -> ${TARGET_VER}"

# --- Fetch + verify the bundle (before touching anything) -------------------
TMP=$(mktemp -d)
# A re-exec'd updater also removes the TMP of the run that handed off to it (its
# exec skipped its own EXIT trap), but only when it runs from exactly that dir: the
# variable alone never makes this script delete a directory.
PARENT_TMP=""
if [ -n "${AH_UPDATE_PARENT_TMP:-}" ] && [ "$0" = "${AH_UPDATE_PARENT_TMP}/update-new.sh" ]; then
    PARENT_TMP="$AH_UPDATE_PARENT_TMP"
fi
# The .env working copies (upsert_env, both rollbacks) sit next to .env; one an
# abort leaves between mktemp and mv goes with the exit as well (R-0592).
ENV_TMPS=()
# ${a[@]+…}: bash before 4.4 calls an empty array unbound under set -u.
trap 'rm -rf -- "$TMP" ${PARENT_TMP:+"$PARENT_TMP"}; rm -f -- ${ENV_TMPS[@]+"${ENV_TMPS[@]}"}' EXIT
EXTRACT=$(fetch_bundle "$TARGET" "$TMP")

# --- Back over the PostgreSQL 17/18 line (R-2099) --------------------------
# A target on 17 mounts postgres-data, which holds the data of before the move or
# none, and 17 does not read the data of 18. Checked before the hand-off: a release
# on 17 brings an update.sh that knows nothing of this. Only when the data live on
# 18; after an update that stopped half way 17 still runs on the old volume, and
# going back there is the way out the refusal in pg18 names.
if ! grep -q 'postgres18-data' "${EXTRACT}/docker-compose.yml" && grep -q 'postgres18-data' docker-compose.yml; then
    pg18_names || die "${PG_WHY}. Update abgebrochen, nichts geaendert."
    if pg_volume_exists "$PG_NEW_VOL"; then
        pg_container || die "${PG_WHY}. Update abgebrochen, nichts geaendert."
        case "$PG_MOUNTS" in
            *" $PG_OLD_VOL "*) ;;
            *) die "the data live in PostgreSQL 18 (${PG_NEW_VOL}), ${TARGET} still runs PostgreSQL 17 on ${PG_OLD_VOL}, which holds the data of before the move to 18 or none. Going back over this line is a restore: install ${TARGET} on its own and restore a backup made on it (./scripts/restore.sh ./backups/<archive>). Update abgebrochen, nichts geaendert." ;;
        esac
    fi
fi

# --- Self-update: hand off to the release's update.sh if it differs ----------
# A running bash script must not overwrite its own on-disk file, so we re-exec the
# new updater from a temp copy (it then performs the actual swap). The marker
# prevents an exec loop; we pass --ref TARGET so the hand-off is deterministic.
if [ "${AH_UPDATE_REEXECED:-0}" != 1 ] && ! cmp -s "${EXTRACT}/scripts/update.sh" ./scripts/update.sh; then
    log "Release bringt eine neuere update.sh — uebergebe an die neue Version..."
    cp "${EXTRACT}/scripts/update.sh" "${TMP}/update-new.sh"; chmod +x "${TMP}/update-new.sh"
    pass=(--ref "$TARGET")
    [ "$SKIP_BACKUP" = 1 ] && pass+=(--skip-backup)
    [ "$NO_ROLLBACK" = 1 ] && pass+=(--no-rollback)
    [ "$ASSUME_YES" = 1 ] && pass+=(--yes)
    [ ${#BACKUP_ARGS[@]} -gt 0 ] && pass+=("${BACKUP_ARGS[@]}")
    # exec replaces this process: the EXIT trap won't fire, so $TMP survives for
    # the new updater to run from; AH_UPDATE_PARENT_TMP has it remove $TMP at its end.
    exec env AH_UPDATE_REEXECED=1 AH_UPDATE_PARENT_TMP="$TMP" bash "${TMP}/update-new.sh" "${pass[@]}"
fi

# --- Target images, read before anything changes ---------------------------
# KEY=image, for the pull and the pins: the tag plus the digest the release
# signed, from the bundle's IMAGES (R-0460, checked in fetch_bundle); a release
# from before has none and pins the tag (vX.Y.Z -> :X.Y.Z). Read here, so an
# invalid file stops the run while "nothing changed" is still true.
TARGET_IMAGES=()
PIN_LABEL=":${TARGET_VER}"
if [ -e "${EXTRACT}/IMAGES" ]; then
    _pins=$(image_pins "${EXTRACT}/IMAGES" "$TARGET_VER") \
        || die "the IMAGES file of the bundle is invalid; aborted, nothing changed."
    mapfile -t TARGET_IMAGES <<< "$_pins"
    PIN_LABEL=":${TARGET_VER}@sha256 (Digest aus dem signierten Bundle)"
else
    for _img in SERVER:server GATEWAY:gateway FRPS:frps CA_ISSUER:ca-issuer MONITORING:monitoring; do
        TARGET_IMAGES+=("${_img%%:*}_IMAGE=ghcr.io/admincave/adminhelper/${_img#*:}:${TARGET_VER}")
    done
fi
# --- PostgreSQL 17 -> 18: is the move due, is it safe, is there room? -------
# Before the backup, so a refusal changes nothing; the move itself runs after the
# pull (pg18_migrate). Only for a release whose compose file is on 18.
if grep -q 'postgres18-data' "${EXTRACT}/docker-compose.yml"; then
    pg18_detect || die "${PG_WHY}. Update abgebrochen, nichts geaendert."
    if [ "$PG_MIGRATE" = 1 ]; then
        # An update that stopped half way (--no-rollback) leaves the compose file on
        # 18 with the data in the old volume; a rollback of this run would bring
        # back that file and start it on an empty new volume.
        ! grep -q 'postgres18-data' docker-compose.yml \
            || die "the installed docker-compose.yml already names postgres18-data while the data are still in ${PG_OLD_VOL} (an earlier update stopped half way); put back the files of the release you came from (./scripts/update.sh --ref <that release>) and run the update again. Update abgebrochen, nichts geaendert."
        pg18_space || die "${PG_WHY}. Update abgebrochen, nichts geaendert."
        log "This update moves the data from PostgreSQL 17 (${PG_OLD_VOL}) to PostgreSQL 18 (${PG_NEW_VOL}); ${PG_OLD_VOL} stays as the way back."
    fi
fi

# --- Backup-first (data) + snapshot the current runtime files ---------------
# The archive goes into a rollback's message once the database may be migrated.
BACKUP_ARCHIVE=""
if [ "$SKIP_BACKUP" != 1 ]; then
    log "Backup-first..."
    ./scripts/backup.sh ${BACKUP_ARGS[@]+"${BACKUP_ARGS[@]}"} | tee "${TMP}/backup.out" \
        || die "Backup-first failed: update aborted, nothing changed."
    BACKUP_ARCHIVE=$(sed -n 's/^\[backup\] OK -> \(.*\) ([^)]*)$/\1/p' "${TMP}/backup.out")
    backup_count
else
    log "Backup uebersprungen (--skip-backup)."
fi

# The Alembic revisions of both databases, one line each, "unknown" for a query
# that fails. The new images migrate at startup, and the old ones do not start on
# a newer revision, so a rollback after the start compares against these.
db_revisions() {
    local db rev
    for db in adminhelper adminhelper_monitor; do
        rev=$(docker compose exec -T postgres psql -U adminhelper -d "$db" -tAc \
            'SELECT version_num FROM alembic_version ORDER BY 1' </dev/null 2>/dev/null) || rev=unknown
        printf '%s=%s\n' "$db" "$rev"
    done
}
REVS_BEFORE=$(db_revisions)

mkdir -p backups
SNAP="backups/runtime-prev-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
SNAP_FILES=(docker-compose.yml .env.example scripts)
# Include ./repo so a rollback restores the old agent package repo too — not just
# compose + scripts (else a rolled-back update keeps the new version's repo) (4.129).
[ -d repo ] && SNAP_FILES+=(repo)
# The snapshot is the auto-rollback's ONLY basis, so a failure here (full disk,
# backups/ perms) must abort — nothing is swapped yet, so aborting is clean. A
# best-effort snapshot would let a later health-fail rollback restore nothing while
# claiming success, leaving old images + new compose (2.41).
# Built in $TMP (0700, outside every container mount), which is what the rollback
# unpacks (R-1782): backups/ is shared with containers, so nothing there is written
# through or read back. The copy kept in backups/ is created under a fresh name that
# must not exist yet (dd conv=excl: O_EXCL, refuses a link too), then renamed onto its
# timestamped name, which replaces whatever stands there instead of writing through it.
SNAP_TMP="${TMP}/runtime-prev.tar.gz"
SNAP_KEEP="backups/.runtime-prev-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
ENV_TMPS+=("$SNAP_KEEP")   # an abort between dd and mv leaves it to the EXIT trap
if ! { ( umask 077; tar czf "$SNAP_TMP" "${SNAP_FILES[@]}" \
            && dd if="$SNAP_TMP" of="$SNAP_KEEP" conv=excl status=none ) \
        && mv -fT -- "$SNAP_KEEP" "$SNAP"; }; then
    rm -f -- "$SNAP_KEEP"
    die "Laufzeit-Snapshot fehlgeschlagen (backups/ nicht beschreibbar?) — Abbruch (noch nichts veraendert)."
fi
log "Laufzeit-Snapshot: ${SNAP}"
# Keep this run's snapshot and the two newest others (Kevin 2026-11-24, R-1714): the
# names carry a UTC timestamp, so the glob's order is their age. $SNAP is the rollback's
# only basis and never goes, even when a clock set back left newer names behind. Full
# backups stay, backup.sh owns them.
OTHERS=()
for old in backups/runtime-prev-*.tar.gz; do
    [ "$old" = "$SNAP" ] || [ ! -e "$old" ] || OTHERS+=("$old")
done
if [ "${#OTHERS[@]}" -gt 2 ]; then
    for old in "${OTHERS[@]:0:${#OTHERS[@]}-2}"; do rm -f -- "$old" || log "WARNING: could not delete ${old}"; done
fi
# backups/pg/ for pg-backup, with the dumps an older one left in backups/ (R-1841).
pg_dump_dir move \
    || log "WARNING: could not prepare backups/pg/ for pg-backup or move older dumps there; check them (sudo ls -la backups/ backups/pg/)"
# .env as it was, for both rollbacks below: all of it goes back while no container
# has been touched, only its image pins once containers may have started. Kept in $TMP
# (0700, removed on exit), not in the snapshot, which both restore in whole.
cp -p .env "${TMP}/env.prev" || die "Kopie der .env fehlgeschlagen — Abbruch (noch nichts veraendert)."

# --- Both rollbacks: the runtime files as the snapshot holds them -----------
# tar only adds and overwrites, so the paths the swap added go first, and ./repo is
# emptied IN PLACE (the dir inode stays, so the gateway's live bind mount stays
# valid): afterwards ./repo holds exactly the snapshot's tree, or stays empty if the
# update created it. Every step runs; returns 1 if any of them failed.
restore_snapshot() {
    local rel rc=0
    # The snapshot in $TMP, not the copy in backups/ (R-1782).
    [ -f "$SNAP_TMP" ] || { log "WARN: Snapshot ${SNAP_TMP} fehlt — nicht entpackt."; return 1; }
    while IFS= read -r rel; do
        [ -n "$rel" ] || continue
        rm -f "$rel" || rc=1
    done <<< "$ADDED_PATHS"
    if [ -d repo ]; then find repo -mindepth 1 -delete || rc=1; fi
    tar xzf "$SNAP_TMP" || rc=1
    return "$rc"
}

# --- Rollback while no container has been touched yet ------------------------
# A failed swap, .env migration, agent-repo refresh or pull (registry down, rate
# limit, an image the release did not publish) comes before the recreate, so
# nothing of the new version ever ran: the installed state is the snapshot plus the
# old .env as a whole, pins of a floating tag included. No recreate needed. $1 says
# what failed, $2 is the way on that --no-rollback names: the new runtime files
# stay, so --ref applies the release again. $3 replaces what --no-rollback says
# stays: the pins reach .env only after the pull (pin_images). Signals: see
# rollback_signals.
rollback_before_deploy() {
    rollback_signals rollback_before_deploy "$@"
    if [ "$NO_ROLLBACK" = 1 ]; then
        die "$1. --no-rollback gesetzt: ${3:-neue Laufzeit-Dateien bleiben stehen, Image-Pins unveraendert}, Container unveraendert. $2"
    fi
    local incomplete=0
    say ""
    log "Rolle Laufzeit-Dateien + .env auf ${INSTALLED_LABEL} zurueck (Snapshot ${SNAP})..."
    restore_snapshot || { log "WARN: Snapshot-Restore fehlgeschlagen — Rollback UNVOLLSTAENDIG, bitte manuell pruefen."; incomplete=1; }
    # Copy next to .env, then rename: an interrupted restore leaves no half .env.
    local envtmp
    { envtmp=$(mktemp "${PWD}/.env.ah-XXXXXX") && ENV_TMPS+=("$envtmp") \
        && cp -pT "${TMP}/env.prev" "$envtmp" && mv -fT "$envtmp" .env; } \
        || { log "WARN: .env-Restore fehlgeschlagen — Rollback UNVOLLSTAENDIG, bitte manuell pruefen."; incomplete=1; }
    [ "$incomplete" = 0 ] \
        || die "$1 — Rollback auf ${INSTALLED_LABEL} UNVOLLSTAENDIG (siehe WARN), Container unveraendert. Bitte manuell pruefen."
    die "$1 — zurueckgerollt auf ${INSTALLED_LABEL}, Container unveraendert. Update danach erneut ausfuehren."
}

# --- Atomic-ish swap: place every manifest file, drop obsolete ops scripts ---
# Paths come from the bundle's MANIFEST.sha256 (col 2). Each file is copied next to
# its place from the already-verified extract dir and renamed over it; scripts/*
# get the exec bit. A path that does not exist yet is noted in ADDED_PATHS first:
# the snapshot cannot bring back its absence, so a rollback removes it
# (restore_snapshot). One step, like migrate_env: the caller tests the status,
# which turns set -e off in here, so every part that can fail returns 1 itself, a
# copy left half written goes, and the caller rolls back. -T: a directory
# <path>.ah-new in the way fails the copy, it takes no file.
MANIFEST_PATHS=$(awk '{print $2}' "${EXTRACT}/MANIFEST.sha256")
ADDED_PATHS=""
swap_runtime_files() {
    local rel f
    while IFS= read -r rel; do
        [ -n "$rel" ] || continue
        rel="${rel#./}"
        # The pins live in .env; a copy of IMAGES here would only invite an edit.
        [ "$rel" != IMAGES ] || continue
        [ -e "$rel" ] || [ -L "$rel" ] || ADDED_PATHS+="${rel}"$'\n'
        mkdir -p "$(dirname "$rel")" || return 1
        { cp -T "${EXTRACT}/${rel}" "${rel}.ah-new" && mv -fT "${rel}.ah-new" "$rel"; } \
            || { rm -f "${rel}.ah-new"; return 1; }
        case "$rel" in scripts/*.sh) chmod +x "$rel" || return 1 ;; esac
    done <<< "$MANIFEST_PATHS"

    # Remove ops scripts that this release no longer ships: scripts/*.sh absent from
    # the manifest, and of those only what the installed release shipped, when its
    # list .shipped-paths is there; a script of the admin's own stays (R-2224). An
    # install from before the list keeps the old rule. Never touches non-script files.
    for f in scripts/*.sh; do
        [ -e "$f" ] || continue
        if ! printf '%s\n' "$MANIFEST_PATHS" | grep -qxF "./$f" && \
           ! printf '%s\n' "$MANIFEST_PATHS" | grep -qxF "$f"; then
            if [ -f .shipped-paths ] && ! grep -qxF "$f" .shipped-paths; then
                log "Keeping $f: the installed release did not ship it, so it is a file of your own."
                continue
            fi
            log "Entferne nicht mehr ausgelieferte Datei: $f"
            rm -f "$f" || return 1
        fi
    done
}
# --- Abort by signal: roll back like a failure at the same point ------------
# From here on files change. bash runs a trap only once the foreground command
# ends; a dropped SSH session sends SIGHUP to the whole foreground process group,
# so docker compose ends too. Before the recreate the containers are untouched,
# after it they may run the new version. The rollback itself ignores further INT
# and TERM. After SIGHUP (or a failed write, out_lost) the terminal is gone, so its
# messages go to a log file.
# NO_ROLLBACK_STAYS is what --no-rollback leaves in place at this point, empty for
# the default text of rollback_before_deploy.
DEPLOY_STARTED=0
# At the start of a rollback, $@ = the rollback call. INT and TERM would cut it
# short, so the shell ignores them, and so does a command it starts unless it
# sets a handler of its own. HUP cannot be ignored: a write to the dead terminal
# would end the script before anything is back. The first HUP (it also ended the
# running command) moves the output to the log and starts the rollback again;
# from then on HUP is ignored. A second run of rollback_after_deploy stops the
# migrating services on the old compose file: if that lacks one, the revision
# counts as unconfirmed and the stack stops with the restore hint.
ROLLBACK_CALL=()
rollback_signals() {
    trap '' INT TERM
    if [ -n "$HUP_LOG" ]; then
        trap '' HUP
    else
        ROLLBACK_CALL=("$@")
        trap 'hup_to_log; "${ROLLBACK_CALL[@]}"' HUP
    fi
}
NO_ROLLBACK_STAYS="teils getauschte Laufzeit-Dateien bleiben stehen, .env unveraendert"
on_signal() {
    trap '' INT TERM HUP
    if [ "$1" = HUP ]; then hup_to_log; fi
    if [ "$DEPLOY_STARTED" = 1 ]; then
        rollback_after_deploy "interrupted by SIG$1"
    fi
    rollback_before_deploy "interrupted by SIG$1" \
        "Weiter mit ./scripts/update.sh --ref ${TARGET} (Release erneut anwenden)." "$NO_ROLLBACK_STAYS"
}
trap 'on_signal INT' INT
trap 'on_signal TERM' TERM
trap 'on_signal HUP' HUP
swap_runtime_files || rollback_before_deploy "Tausch der Laufzeit-Dateien fehlgeschlagen" \
    "Weiter mit ./scripts/update.sh --ref ${TARGET} (Release erneut anwenden)." "$NO_ROLLBACK_STAYS"
NO_ROLLBACK_STAYS=""

# --- .env migration: add new keys, fill new secrets --------------------------
# One step: the caller tests the status, which turns set -e off in here, so every
# part that can fail returns 1 itself, and the caller rolls the whole .env back.
# Additive only: append active KEY=value from the new .env.example that .env is
# missing — never overwrite an existing value (no clobbering of secrets/config).
# Only an active line counts, as compose reads it: a key that is there only as a
# comment is missing to compose, and the example's keys are the ones it needs.
migrate_env() {
    local line key rc
    # A .env that ends without a newline would glue the first appended key onto its
    # last line, so that value silently grows and the new key is missing (R-1692).
    if [ -s .env ] && [ -n "$(tail -c1 .env)" ]; then printf '\n' >> .env || return 1; fi
    if [ -f .env.example ]; then
        while IFS= read -r line; do
            case "$line" in
                [A-Z_]*=*)
                    key="${line%%=*}"
                    rc=0; LC_ALL=C grep -a -qE "^[[:space:]]*(export[[:space:]]+)?${key}[[:space:]]*[=:]" .env || rc=$?
                    case $rc in
                        0) ;;
                        1) printf '%s\n' "$line" >> .env || return 1; log ".env: neuen Key ${key} ergaenzt" ;;
                        *) return 1 ;;
                    esac
                    ;;
            esac
        done < .env.example || return 1
    fi
    # Fill any newly-added empty secrets (idempotent — leaves set values alone).
    ./scripts/init-secrets.sh >/dev/null || return 1
}
migrate_env || rollback_before_deploy ".env-Migration fehlgeschlagen" \
    ".env kann halb migriert sein. Weiter mit ./scripts/update.sh --ref ${TARGET} (Release erneut anwenden)."

# --- Refresh the gateway's agent package repo --------------------------------
# --redeploy never calls update_agent_repo, so only --ref re-applies the repo.
update_agent_repo "$TARGET" "$TMP" \
    || rollback_before_deploy "Paket-Repo-Update fehlgeschlagen" \
        "./repo kann halb gefuellt sein. Weiter mit ./scripts/update.sh --ref ${TARGET} (Release samt Paket-Repo erneut anwenden)."

# --- Rollback once containers may have started -------------------------------
# A failed recreate or health check: parts of the new version may have run. $1
# says what failed. With --no-rollback, .env stays pinned on the target and a bare
# re-run would call the install current; --ref is never stopped by the downgrade
# guard, but it pins a release, so a floating tag only comes back by hand.
# Signals: see rollback_signals.
rollback_after_deploy() {
    rollback_signals rollback_after_deploy "$@"
    # An unfinished move to PostgreSQL 18 has nothing to inspect but its log, and a
    # half filled new volume left in place would count as moved at the next run.
    if [ "$NO_ROLLBACK" = 1 ] && { [ "$PG_MIGRATED" = 0 ] || [ "$PG_DONE" = 1 ]; }; then
        local back="zurueck mit ./scripts/update.sh --ref v${INSTALLED}"
        [ "$INSTALLED" != "unknown" ] || back="zurueck auf den vorigen Floating-Tag nur von Hand (Image-Pins in .env)"
        die "$1. --no-rollback gesetzt: kaputter Stand bleibt zum Debuggen stehen, .env auf ${TARGET_VER} gepinnt. Danach: ./scripts/update.sh --redeploy (gepinnte Images neu starten); ${back}. Alembic kann die Datenbank beim Start schon migriert haben; Daten-Restore bei Bedarf: ./scripts/restore.sh ./backups/<neuestes>.tar.gz"
    fi
    local incomplete=0
    say ""
    # server, scheduler and monitoring may still be migrating behind a failed or
    # interrupted `up --wait`: until that transaction commits, the query sees the old
    # revision. Stopped, every migration has committed or rolled back; if the stop
    # fails, the revision read below is not trusted. Before the snapshot goes back:
    # the target's compose file knows all three (scheduler exists since 0.38.0).
    local settled=1
    docker compose stop server scheduler monitoring \
        || { log "WARN: Stoppen von server/scheduler/monitoring fehlgeschlagen — Migrationsstand unbestaetigt."; settled=0; }
    if [ "$PG_MIGRATED" = 1 ]; then
        [ "$NO_ROLLBACK" = 0 ] || log "--no-rollback does not keep an unfinished move to PostgreSQL 18: rolling back."
        log "Removing PostgreSQL 18 and ${PG_NEW_VOL}; ${PG_OLD_VOL} is untouched..."
        pg18_undo
    fi
    log "Rolle Laufzeit-Dateien + Image-Pins auf ${INSTALLED_LABEL} zurueck (Snapshot ${SNAP})..." >&2
    # If the snapshot restore fails, the rollback is INCOMPLETE (new runtime files
    # stay in place) — say so loudly rather than claiming a clean rollback (4.60).
    restore_snapshot || { log "WARN: Snapshot-Restore fehlgeschlagen — Rollback UNVOLLSTAENDIG, bitte manuell pruefen."; incomplete=1; }
    # The containers ran, so only the pin lines of the old .env go back: a key the
    # migration added (CA_ROOT_PASSPHRASE= the compose file needs) or a secret
    # init-secrets.sh filled may be in use already. Taken from env.prev, not
    # rebuilt from INSTALLED, which is "unknown" for a floating tag (:latest/:main):
    # pins left on the target make the next run call the install current. A pin
    # the old .env lacked stays absent. grep exits 1 for "no line selected", which
    # is fine on either side.
    # LC_ALL=C grep -a, as in upsert_env: a file grep takes for binary loses lines.
    local pins='^#?[[:space:]]*(SERVER|GATEWAY|FRPS|CA_ISSUER|MONITORING)_IMAGE=' envtmp
    { envtmp=$(mktemp "${PWD}/.env.ah-XXXXXX") && ENV_TMPS+=("$envtmp") \
        && { LC_ALL=C grep -a -vE "$pins" .env || [ $? -eq 1 ]; } > "$envtmp" \
        && { LC_ALL=C grep -a -E "$pins" "${TMP}/env.prev" || [ $? -eq 1 ]; } >> "$envtmp" \
        && mv -fT "$envtmp" .env; } \
        || { log "WARN: Image-Pin-Restore fehlgeschlagen — Rollback UNVOLLSTAENDIG, bitte manuell pruefen."; incomplete=1; }
    # After a move to PostgreSQL 18 the new images only ever ran on the new volume,
    # which is gone: the old one holds the revisions of ${INSTALLED_LABEL} as before.
    local revs_after=""; [ "$PG_MIGRATED" = 1 ] || revs_after=$(db_revisions)
    if [ "$PG_MIGRATED" = 0 ] && { [ "$settled" = 0 ] || [ "$revs_after" != "$REVS_BEFORE" ] || grep -q '=unknown$' <<<"$revs_after"; }; then
        log "Alembic revisions before: $(tr '\n' ' ' <<<"$REVS_BEFORE")now: $(tr '\n' ' ' <<<"$revs_after")" >&2
        docker compose stop \
            || { log "WARN: Stoppen des Stacks fehlgeschlagen — bitte manuell pruefen."; incomplete=1; }
        # The database is on ${TARGET_VER} now: the restore.sh of that version knows its
        # tables, the one of ${INSTALLED_LABEL} the snapshot put back may fail to empty
        # them (R-1846). Kept as a file of its own, the rest stays on ${INSTALLED_LABEL}.
        # Its name takes the version only in release form: --ref is free text (R-1878).
        # Classes spelled out, under de_DE.UTF-8 a range matches more than ASCII.
        local rs="./scripts/restore.sh" keep="scripts/restore-target.sh" d='[0123456789]+'
        [[ $TARGET_VER =~ ^${d}\.${d}\.${d}(-[0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.]+)?$ ]] \
            && keep="scripts/restore-${TARGET_VER}.sh"
        if rm -f "$keep" && cp "${EXTRACT}/scripts/restore.sh" "$keep" && chmod 0755 "$keep"; then
            rs="./${keep}"
        else
            log "WARN: could not keep the restore.sh of ${TARGET_VER} as ${keep}; ./scripts/restore.sh is the one of ${INSTALLED_LABEL}"
        fi
        local restore="${rs} ${BACKUP_ARCHIVE:-./backups/<neuestes>.tar.gz}"
        if [ "$SKIP_BACKUP" = 1 ]; then
            local last=""; local f
            # The newest by its name, encrypted or not.
            for f in backups/adminhelper-backup-*.tar.gz{,.age,.gpg}; do
                if [ -e "$f" ] && [[ $f > $last ]]; then last="$f"; fi
            done
            restore="${rs} ${last:-<backup>} (this run made no backup, --skip-backup; that is the last backup before it)"
        fi
        [ "$incomplete" = 0 ] || die "$1 — Rollback auf ${INSTALLED_LABEL} UNVOLLSTAENDIG (siehe WARN), bitte manuell pruefen. The database may already be migrated by ${TARGET_VER}. Back: ${restore}; forward again: ./scripts/update.sh --ref ${TARGET}"
        die "$1. The database was already migrated by ${TARGET_VER} (or its revision is unreadable or unconfirmed); the images of ${INSTALLED_LABEL} do not start on it. Runtime files and image pins are back on ${INSTALLED_LABEL}, the stack is stopped. Back: ${restore} (restores the state before the update and starts ${INSTALLED_LABEL}); forward again: ./scripts/update.sh --ref ${TARGET}"
    fi
    stack_up >/dev/null \
        || { log "WARN: Start des Stands ${INSTALLED_LABEL} fehlgeschlagen — Rollback UNVOLLSTAENDIG, bitte manuell pruefen."; incomplete=1; }
    [ "$incomplete" = 0 ] \
        || die "$1 — Rollback auf ${INSTALLED_LABEL} UNVOLLSTAENDIG (siehe WARN), bitte manuell pruefen. Daten-Restore bei Bedarf: ./scripts/restore.sh ./backups/<neuestes>.tar.gz"
    die "$1 — zurueckgerollt auf ${INSTALLED_LABEL}. Daten-Restore bei Bedarf: ./scripts/restore.sh ./backups/<neuestes>.tar.gz"
}

# --- Deploy + health check, with automatic rollback on failure --------------
# The pull gets the target images from the environment, which Compose ranks above
# .env (docs/features/update-rollback.md): .env keeps the old pins until every image
# is here, so an abort during the pull leaves nothing to undo in it.
log "Ziehe die Images..."
env "${TARGET_IMAGES[@]}" docker compose pull \
    || rollback_before_deploy "Ziehen der Images fehlgeschlagen (Netz/Rate-Limit/Image nicht veroeffentlicht?)" \
        "Weiter mit ./scripts/update.sh --ref ${TARGET} (Release erneut anwenden)."
# One step, like migrate_env: the caller tests the status.
pin_images() {
    local kv
    for kv in "${TARGET_IMAGES[@]}"; do
        upsert_env "${kv%%=*}" "${kv#*=}" || return 1
    done
    chmod 600 .env 2>/dev/null || true
    log "Images gepinnt auf ${PIN_LABEL}"
}
NO_ROLLBACK_STAYS="neue Laufzeit-Dateien + Image-Pins (teils) bleiben stehen"
pin_images || rollback_before_deploy ".env-Migration fehlgeschlagen" \
    ".env kann halb migriert sein. Weiter mit ./scripts/update.sh --ref ${TARGET} (Release erneut anwenden)." \
    "$NO_ROLLBACK_STAYS"
DEPLOY_STARTED=1
if [ "$PG_MIGRATE" = 1 ]; then
    pg18_migrate || rollback_after_deploy "the move to PostgreSQL 18 failed (dump or restore, see above)"
fi
stack_up || rollback_after_deploy "stack start or health check failed (docker compose up --wait)"
# The paths this release shipped, for the next swap (R-2224); written once the update
# stands, so a rollback keeps the list of the release it goes back to.
{ printf '%s\n' "$MANIFEST_PATHS" | sed -e 's|^\./||' -e '/^$/d' > .shipped-paths.ah-new \
    && mv -fT .shipped-paths.ah-new .shipped-paths; } \
    || { rm -f .shipped-paths.ah-new
         if [ -f .shipped-paths ]; then
             log "WARN: .shipped-paths not written, the list of the release before stays; the next update keeps a scripts/*.sh that only this release shipped."
         else
             log "WARN: .shipped-paths not written; the next update removes every scripts/*.sh its release does not ship."
         fi; }
log "backups/ holds $(du -sh backups 2>/dev/null | cut -f1) (delete older adminhelper-backup-* by hand)."
log "Fertig. Jetzt auf ${TARGET_VER}. Bei Problemen: ./scripts/restore.sh ./backups/<neuestes>.tar.gz"
