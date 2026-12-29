#!/usr/bin/env bash

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

#
# restore.sh — restore an AdminHelper backup created by backup.sh (ADR 0001 §5).
#
# Restores the CA crown jewel (ca-pki), both databases, monitoring-data and —
# if present — victoria-data, then brings the stack back up. The restored CA
# means existing agents stay trusted (same Root + intermediates).
#
# Usage (from the repository root):
#   ./scripts/restore.sh [--yes] [--allow-foreign] <backup.tar.gz>
#
# The archive must belong to the caller (or root) and be writable by nobody else, nor
# sit in a folder others can write to without the sticky bit: restore.sh runs as root
# and puts the archive's CA and databases in place. --allow-foreign skips that check,
# not the check of the archive's content.
#
# DESTRUCTIVE: replaces the contents of the ca-pki / monitoring-data /
# victoria-data volumes and both databases. The script stops the stack first.
#
# The compose project name (volume prefix) is the one docker compose uses:
# COMPOSE_PROJECT_NAME from the environment or .env, else the directory name.

set -euo pipefail

usage() { echo "Usage: restore.sh [--yes] [--allow-foreign] <backup.tar.gz>" >&2; exit 1; }
ARCHIVE=""
ASSUME_YES=0
ALLOW_FOREIGN=0
for arg in "$@"; do
    case "$arg" in
        --yes) ASSUME_YES=1 ;;
        --allow-foreign) ALLOW_FOREIGN=1 ;;
        -*) usage ;;
        *) [ -z "$ARCHIVE" ] || usage; ARCHIVE="$arg" ;;
    esac
done
[ -n "$ARCHIVE" ] || usage

if [ ! -f "$ARCHIVE" ]; then
    echo "[restore] FEHLER: Backup nicht gefunden: $ARCHIVE" >&2
    exit 1
fi

# backup.sh --age/--gpg: the private key stays off this host, so the archive is decrypted
# before it comes here. umask: the plain archive is the owner's only.
case "$ARCHIVE" in
    *.age) hint="age --decrypt -i <key file> -o ${ARCHIVE%.age} $ARCHIVE" ;;
    *.gpg) hint="gpg -o ${ARCHIVE%.gpg} --decrypt $ARCHIVE" ;;
    *) hint="" ;;
esac
if [ -n "$hint" ]; then
    echo "[restore] ERROR: $ARCHIVE is encrypted; nothing changed. Decrypt it where the private key is, then restore the result: (umask 077; $hint)" >&2
    exit 1
fi

# The lock below counts per directory: outside an install dir it would hold off nobody
# and leave its file behind. COMPOSE_FILE names the compose files where they are not here.
if [ -z "${COMPOSE_FILE:-}" ] && ! grep -qs '^COMPOSE_FILE=' .env \
    && [ ! -f docker-compose.yml ] && [ ! -f docker-compose.yaml ] && [ ! -f compose.yaml ] && [ ! -f compose.yml ]; then
    echo "[restore] ERROR: no compose file in $PWD; run restore.sh from the installation directory. Nothing changed." >&2
    exit 1
fi

# One of update.sh, backup.sh and restore.sh at a time in an install dir (R-2098): a second
# run stops here, before it changes anything. A run one of them starts (update.sh calls
# backup.sh and re-execs itself) finds AH_OPS_LOCK set to this dir and the lock held, and
# goes on under it; set while nobody holds the lock, it takes the lock itself. fd 7: backup.sh
# uses 9 for its staging dir and 5 for its output dir, and the scripts use 3 and 4; another
# exec on 7 would drop it. Others may be able to write to the dir: the file is created with
# O_EXCL (set -C), which follows no link, opened by its name once, for reading, and must be
# the file under that name (lstat). The second open goes through the descriptor: flock on
# NFS wants one open for writing.
command -v flock >/dev/null 2>&1 \
    || { echo "[restore] ERROR: flock (util-linux) is missing; nothing changed." >&2; exit 1; }
ops_lock_open() {
    local f=.adminhelper-ops.lock id
    [ -e "$f" ] || [ -L "$f" ] || ( umask 077; set -C; : >"$f" ) 2>/dev/null || true
    [ -f "$f" ] && [ ! -L "$f" ] && { exec 6<"$f"; } 2>/dev/null || return 1
    id=$(stat -L -c '%d %i' /dev/fd/6) && [ -n "$id" ] && [ "$id" = "$(stat -c '%d %i' -- "$f")" ] \
        && { exec 6>>/dev/fd/6; } 2>/dev/null
}
ops_lock_open \
    || { echo "[restore] ERROR: cannot create or open .adminhelper-ops.lock (or it is a symlink); nothing changed." >&2; exit 1; }
if flock -n 6; then
    exec 7>&6
    export AH_OPS_LOCK="$PWD"
elif [ "${AH_OPS_LOCK:-}" != "$PWD" ]; then
    echo "[restore] ERROR: update.sh, backup.sh or restore.sh is already running in this directory (.adminhelper-ops.lock); nothing changed." >&2
    exit 1
fi
exec 6>&-

# Where the archive comes from (R-1786): opened once, the checks look at the open file
# and every later read goes to the copy in $HOLD, so nothing swapped in between counts.
TRUSTED_UIDS=" $(id -u) ${SUDO_UID:-} 0 "

# The staging holds the archive twice (the copy in $HOLD, unpacked in $STAGE): on the
# disk of the installation, not in $TMPDIR, often a tmpfs that holds a fraction of the
# RAM (R-2100). AH_STAGE_DIR moves it elsewhere. The helper containers mount $STAGE by
# its name, so the name must stay ours: the base dir belongs to us or root, and others
# may not write to it unless the sticky bit keeps them from renaming our 0700 dirs.
# The same holds for every dir above it: whoever renames one of them swaps the staging.
# A dir of ours that lets nobody else through puts all below it out of reach, but its own
# name still hangs on the dirs above. A dir stat cannot read is refused.
# An installation dir the group may write to (a clone under umask 002) falls back to
# $TMPDIR, as before R-2100; a $TMPDIR or an AH_STAGE_DIR that fails is refused.
stage_dir_ok() {
    local uid mode
    read -r uid mode <<< "$(stat -c '%u %a' -- "$1")"
    [ -n "$mode" ] || return 1
    case "$TRUSTED_UIDS" in *" $uid "*) ;; *) return 1 ;; esac
    (( (8#$mode & 8#022) == 0 || (8#$mode & 8#1000) != 0 ))
}
# stage_base_ok <dir without symlinks, from readlink -f>
stage_base_ok() {
    local d="$1" uid mode open=0
    [ -d "$d" ] && stage_dir_ok "$d" || return 1
    while [ "$d" != / ]; do
        d=$(dirname -- "$d")
        read -r uid mode <<< "$(stat -c '%u %a' -- "$d")"
        [ -n "$mode" ] || return 1
        stage_dir_ok "$d" || open=1
        case "$TRUSTED_UIDS" in *" $uid "*) (( (8#$mode & 8#011) != 0 )) || open=0 ;; esac
    done
    [ "$open" = 0 ]
}
if [ -n "${AH_STAGE_DIR:-}" ]; then
    STAGE_BASE=$(readlink -f -- "$AH_STAGE_DIR") && stage_base_ok "$STAGE_BASE" || {
        echo "[restore] ERROR: AH_STAGE_DIR $AH_STAGE_DIR is no directory of yours, or others may write to it (mode $(stat -c %a -- "$AH_STAGE_DIR" 2>/dev/null)) or a folder above it; nothing was changed." >&2
        exit 1
    }
else
    STAGE_BASE=$(readlink -f -- "$PWD")
    if ! stage_base_ok "$STAGE_BASE"; then
        STAGE_BASE=$(readlink -f -- "${TMPDIR:-/tmp}") && stage_base_ok "$STAGE_BASE" || {
            echo "[restore] ERROR: others may write to $PWD and to ${TMPDIR:-/tmp}, or to a folder above them: no safe place for the staging; set AH_STAGE_DIR to a directory only you can write to. Nothing was changed." >&2
            exit 1
        }
        echo "[restore] Others may write to $PWD or a folder above it: staging in $STAGE_BASE instead (AH_STAGE_DIR picks a directory with room for twice the backup)."
    fi
fi
STAGE="" HOLD=""
env_tmp=""
# env_tmp holds every secret of the backup until it becomes .env; the prefix .env.ah-
# is what uninstall.sh sweeps, should even the trap not run (kill -9).
trap 'rm -rf -- ${STAGE:+"$STAGE"} ${HOLD:+"$HOLD"}; [ -z "$env_tmp" ] || rm -f "$env_tmp"' EXIT
STAGE=$(mktemp -d "$STAGE_BASE/.adminhelper-restore-stage.XXXXXX") \
    && HOLD=$(mktemp -d "$STAGE_BASE/.adminhelper-restore-hold.XXXXXX") || {
    echo "[restore] ERROR: cannot create the staging in $STAGE_BASE (read-only or full?); set AH_STAGE_DIR. Nothing was changed." >&2
    exit 1
}
foreign() {
    echo "[restore] FEHLER: $1 — abgebrochen. Ein Backup aus fremder Hand mit --allow-foreign einspielen." >&2
    exit 1
}
# The folder of the file itself: a link to the archive does not stand in for it.
DIR=$(dirname -- "$(readlink -f -- "$ARCHIVE")")
d_stat=$(stat -L -c '%u %a' -- "$DIR")
read -r d_uid d_mode <<< "$d_stat"
exec 3< "$ARCHIVE"
[ -f /dev/fd/3 ] || { echo "[restore] FEHLER: Backup ist keine Datei: $ARCHIVE" >&2; exit 1; }
a_stat=$(stat -L -c '%u %a' /dev/fd/3)
read -r a_uid a_mode <<< "$a_stat"
if [ "$ALLOW_FOREIGN" != 1 ]; then
    case "$TRUSTED_UIDS" in *" $a_uid "*) ;; *) foreign "Backup gehoert uid $a_uid, nicht dem Aufrufer" ;; esac
    (( (8#$a_mode & 8#022) == 0 )) || foreign "Backup ist fuer andere beschreibbar (Modus $a_mode)"
    case "$TRUSTED_UIDS" in *" $d_uid "*) ;; *) foreign "Ordner $DIR gehoert uid $d_uid, nicht dem Aufrufer" ;; esac
    (( (8#$d_mode & 8#022) == 0 || (8#$d_mode & 8#1000) != 0 )) \
        || foreign "Ordner $DIR ist fuer andere beschreibbar (Modus $d_mode)"
fi
cat <&3 > "$HOLD/backup.tar.gz"
exec 3<&-
ARCHIVE="$HOLD/backup.tar.gz"

# A backup is operator-supplied data. Before extracting it onto the host, reject
# a crafted archive that could escape $STAGE: absolute paths, ../ escapes, or
# sym/hardlink members (a symlink member can make tar write through it, out of
# $STAGE, on some tar versions). A genuine backup.sh archive has none of these.
# List to files (not a tar|grep pipeline, which pipefail+SIGPIPE could mask).
tar tzf  "$ARCHIVE" > "$STAGE/.names"
tar tzvf "$ARCHIVE" > "$STAGE/.verbose"
if grep -Eq '^/|(^|/)\.\.(/|$)' "$STAGE/.names"; then
    echo "[restore] FEHLER: Backup enthaelt absolute oder ../-Pfade — abgebrochen." >&2
    exit 1
fi
if grep -Eq '^[lh]' "$STAGE/.verbose"; then
    echo "[restore] FEHLER: Backup enthaelt Sym-/Hardlinks — abgebrochen." >&2
    exit 1
fi
rm -f "$STAGE/.names" "$STAGE/.verbose"
tar xzf "$ARCHIVE" -C "$STAGE" --no-same-owner --no-same-permissions

# cat -v: the MANIFEST comes from the backup; a control character in it must not
# reach the terminal before the question.
[ -f "$STAGE/MANIFEST.txt" ] && { echo "--- MANIFEST ---"; cat -v "$STAGE/MANIFEST.txt"; echo "----------------"; }

# >>> dotenv tokenizer: backup.sh, diagnostics.sh and restore.sh hold the same text, a test keeps it so
# The whitespace of a .env line as compose reads it, EREs for LC_ALL=C awk with the
# bytes spelled out. ENV_WS is what Go's unicode.IsSpace calls whitespace: ASCII
# whitespace and the UTF-8 forms of NEL, NBSP, OGHAM SPACE MARK, EN QUAD to HAIR SPACE,
# LINE and PARAGRAPH SEPARATOR, NARROW NBSP, MEDIUM MATHEMATICAL SPACE and IDEOGRAPHIC
# SPACE; compose trims it from the end of an unquoted value. In front of a key it skips
# that and a BOM: ENV_SP. Between key and separator, and between separator and value,
# it skips ASCII whitespace, NEL and NBSP: ENV_SEP.
ENV_WS="([[:space:]]|"$'\xc2[\x85\xa0]|\xe1\x9a\x80|\xe2\x80[\x80\x81\x82\x83\x84\x85\x86\x87\x88\x89\x8a\xa8\xa9\xaf]|\xe2\x81\x9f|\xe3\x80\x80)'
ENV_SP="(${ENV_WS}|"$'\xef\xbb\xbf)'
ENV_SEP="([[:space:]]|"$'\xc2[\x85\xa0])'

# ENV_TOK: awk functions that find the statements of a .env, for LC_ALL=C awk (byte
# for byte: a NUL byte or a byte outside UTF-8 passes). The program appends every line
# with a newline to S, defines want(k) (1 for a key whose values it needs) and
# hit(k, ks, vs, ve, q, closed, cs) (called for such a key only: a statement of k from
# ks, its value from vs to ve:
# q is its quote, "" for an unquoted value that ends before its newline; closed is 0
# for a quoted value without its closing quote; cs is the place of the "#" in front of
# a commented-out statement, 0 outside a comment), and calls tok_init(sp, sep,
# cmt) in BEGIN and tok_run() in END. A statement may be found more than once.
# tok_exact reads the file as compose does (compose-go dotenv: parse,
# getStatementStart, locateKeyName, extractVarValue): a quoted value runs on to its
# closing quote over any number of lines, whatever key it belongs to, and behind it
# the next statement begins. compose refuses a file with a key it cannot read (it sets
# tbad) and reads the value of an empty key like any other, then drops it; here a bad
# key's line is passed over and the next one read, an empty key read like any other.
# tok_alone then reads every line start and the place behind every quote as if it
# began a line, statements one behind the other while each quoted value closes on its
# line: the text may be a value of another key that only looks like an
# assignment, or a file compose refuses, and a secret there must still go.
# A quoted value of a wanted key runs on to its closing quote; with cmt also behind any
# "#" among the whitespace in front of a statement, and there over the commented-out
# lines that follow, to its closing quote or to the first line that is no comment.
ENV_TOK='
    function tok_init(sp, sep, cmt) {
        tsp = "^(" sp ")*"
        tspl = tok_nonl(sp)
        hs = tok_nonl(sep)
        tlead = "^(" tspl (cmt ? "|#" : "") ")*"
        tcre = "^(" tspl ")*#"
        tgre = "^(export(" tspl ")+)?[^[:space:]=:#\"\047]+(" hs ")*[=:]"
        tkey = "^(" hs "|[][A-Za-z0-9_.-]|[\200-\377])*"
        tcmt = cmt
    }
    # tok_nonl(re): re without the newline: a statement ends at its line.
    function tok_nonl(re) { gsub(/\[\[:space:\]\]/, "[ \t\v\f\r]", re); return re }
    # tok_eol(p): the place of the newline that ends the line of p.
    function tok_eol(p) { return p + index(substr(S, p), "\n") - 1 }
    # tok_close(s, c): the place of the quote c that closes a quoted value in s, 0
    # without one; a quote behind a backslash does not.
    function tok_close(s, c,    i, e, x) {
        for (i = 1; i <= length(s); i++) {
            x = substr(s, i, 1)
            if (e) e = 0
            else if (x == "\\") e = 1
            else if (x == c) return i
        }
        return 0
    }
    function tok_exact(    p, t, k, c, i, ks) {
        p = 1
        while (p <= N) {
            t = substr(S, p)
            match(t, tsp)
            p += RLENGTH
            if (p > N) return
            if (substr(S, p, 1) == "#") { p = tok_eol(p) + 1; continue }
            ks = p
            t = substr(S, p)
            if (match(t, "^export[ \t\f\r]")) { match(t, "^export(" hs ")*"); p += RLENGTH }
            match(substr(S, p), tkey)
            k = substr(S, p, RLENGTH)
            c = substr(S, p + RLENGTH, 1)
            p += RLENGTH + 1
            sub("(" hs ")+$", "", k)
            # compose takes a letter or digit of any script, awk under LC_ALL=C cannot
            # tell one: a key with a byte from \200 on may be one compose refuses.
            if (k ~ /[\200-\377]/) tbad = 1
            if (index(k, " ") || (c != "=" && c != ":" && c != "\n")) {
                tbad = 1
                p = tok_eol(ks) + 1; continue
            }
            if (c == "\n") continue
            match(substr(S, p), "^(" hs ")*")
            p += RLENGTH
            c = substr(S, p, 1)
            if (c == "\"" || c == "\047") {
                i = tok_close(substr(S, p + 1), c)
                if (want(k)) hit(k, ks, p, i ? p + i : N, c, i > 0, 0)
                p = i ? p + i + 1 : N + 1
                continue
            }
            i = tok_eol(p)
            if (want(k)) hit(k, ks, p, i - 1, "", 1, 0)
            p = i + 1
        }
    }
    # tok_alone(p, h): the statements from p on as described above; h: p stands in a
    # commented-out line.
    function tok_alone(p, h,    t, k, c, i, j, e, ks, cs, x) {
        while (1) {
            t = substr(S, p)
            match(t, tlead)
            if (i = index(substr(t, 1, RLENGTH), "#")) { h = 1; if (!cs) cs = p + i - 1 }
            p += RLENGTH
            t = substr(S, p)
            if (!match(t, tgre)) return
            k = substr(t, 1, RLENGTH - 1)
            sub("^export(" tspl ")+", "", k)
            sub("(" hs ")+$", "", k)
            ks = p
            p += RLENGTH
            match(substr(S, p), "^(" hs ")*")
            p += RLENGTH
            c = substr(S, p, 1)
            e = tok_eol(p)
            if (c != "\"" && c != "\047") { if (want(k)) hit(k, ks, p, e - 1, "", 1, cs); return }
            i = tok_close(substr(S, p + 1), c)
            if (i && p + i < e) {
                if (want(k)) hit(k, ks, p, p + i, c, 1, cs)
                p += i + 1
                continue
            }
            if (!want(k)) return
            if (!(h && tcmt)) { hit(k, ks, p, i ? p + i : N, c, i > 0, cs); return }
            for (x = e + 1; x <= N && substr(S, x, tok_eol(x) - x) ~ tcre; x = tok_eol(x) + 1)
                if (j = tok_close(substr(S, x, tok_eol(x) - x), c)) { hit(k, ks, p, x + j - 1, c, 1, cs); return }
            hit(k, ks, p, x - 2, c, 0, cs)
            return
        }
    }
    function tok_run(    p, c, h) {
        N = length(S)
        tok_exact()
        for (p = 1; p <= N; p++) {
            if (p == 1 || substr(S, p - 1, 1) == "\n") {
                h = substr(S, p, tok_eol(p) - p) ~ tcre
                tok_alone(p, 0)
            }
            c = substr(S, p, 1)
            if (c == "\"" || c == "\047") tok_alone(p + 1, h)
        }
    }
'
# <<< dotenv tokenizer

# Without a .env (a fresh host) the backup's env.sanitized can become the .env,
# with an empty CA_ROOT_PASSPHRASE= (compose needs the line; the restored
# hierarchy does not need the value to start). Staged here, written after the
# confirmation and before postgres starts: postgres initialises a new volume with
# the POSTGRES_PASSWORD it finds then.
# env.new keeps the keys of the application only: every statement of a key that compose
# or the docker CLI read for themselves (COMPOSE_*, DOCKER_*, any case) goes, except
# COMPOSE_PROJECT_NAME (the volume prefix of the backed-up project). The statements as
# ENV_TOK finds them (as compose reads the file, and every line start and the place
# behind every quote read alone); cut as backup.sh cuts CA_ROOT_PASSPHRASE: a statement
# that starts inside the closed quoted value of another key keeps that closing quote,
# and a cut behind it that ends inside a statement compose reads takes that statement
# to its end, a changed line keeps the bytes outside those statements, a line left
# with whitespace only goes. Any awk error stops the restore before anything changes.
if [ -f "$STAGE/env.sanitized" ]; then
    # shellcheck disable=SC2016 # an awk program, $0 is awk's
    LC_ALL=C awk -v sp="$ENV_SP" -v sep="$ENV_SEP" "$ENV_TOK"'
        BEGIN { tok_init(sp, sep, 0) }
        function drop(k) { return toupper(k) ~ /^(COMPOSE|DOCKER)_/ && k != "COMPOSE_PROJECT_NAME" }
        function want(k) { return ex || drop(k) }
        function hit(k, ks, vs, ve, q, closed, cs) {
            if (!drop(k)) {
                if (ex && q != "" && closed) { m++; QS[m] = vs; QE[m] = ve }
                if (ex) { ne++; ES[ne] = ks; EE[ne] = ve }
                return
            }
            n++
            A[n] = ks
            B[n] = q == "" ? tok_eol(ve) - 1 : ve
        }
        { S = S $0 "\n" }
        END {
            N = length(S)
            ex = 1; tok_exact(); ex = 0
            tok_run()
            n0 = n
            for (j = 1; j <= n0; j++)
                for (i = 1; i <= m; i++)
                    if (QS[i] < A[j] && A[j] < QE[i] && B[j] >= QE[i]) {
                        if (B[j] > QE[i]) {
                            n++; A[n] = QE[i] + 1; B[n] = B[j]
                            do {
                                g = 0
                                for (r = 1; r <= ne; r++)
                                    if (ES[r] <= B[n] && EE[r] > B[n] && EE[r] >= A[n]) { B[n] = EE[r]; g = 1 }
                            } while (g)
                        }
                        B[j] = QE[i] - 1
                    }
            for (ls = 1; ls <= N; ls = le + 1) {
                le = tok_eol(ls)
                o = ""
                ch = 0
                p = ls
                while (p < le) {
                    c = 0
                    for (j = 1; j <= n; j++) if (A[j] <= p && B[j] >= p && (!c || B[j] > B[c])) c = j
                    if (c) { ch = 1; p = B[c] + 1; continue }
                    x = le
                    for (j = 1; j <= n; j++) if (A[j] > p && A[j] < x) x = A[j]
                    o = o substr(S, p, x - p)
                    p = x
                }
                if (!ch) print substr(S, ls, le - ls)
                else if (o !~ ("^(" sp ")*$")) {
                    sub("(" sp ")+$", "", o)
                    print o
                }
            }
            print "CA_ROOT_PASSPHRASE="
        }
    ' "$STAGE/env.sanitized" > "$HOLD/env.new" \
        || { echo "[restore] ERROR: could not read the .env of the backup; nothing was changed." >&2; exit 1; }
fi
NEW_ENV=""
[ -f .env ] || [ ! -f "$HOLD/env.new" ] || NEW_ENV="$HOLD/env.new"

# The databases go back as the service roles that own them (db-init sets them up from
# these passwords), never as the superuser. Read them the way compose interpolates
# ${VAR}: the environment first, then the env file compose will read (.env, or the
# staged one above). Checked before the stack is stopped.
# In the file the last statement of the key counts, in every form compose reads
# (ENV_TOK): an unquoted value up to a " #" without the whitespace at its end, a quoted
# one between its quotes. A value restore cannot take as compose does (a quote left
# open, a line break, a backslash inside quotes, a "$" outside single quotes that is
# not doubled: compose would expand it) stops the restore with the key named, never
# its value. Outside single quotes compose reads "$$" as one "$", and so does restore.
ENV_FILE=.env
[ -z "$NEW_ENV" ] || ENV_FILE="$NEW_ENV"

role_password() {
    local key="$1" value="${!1:-}" rc=0
    if [ -z "$value" ] && [ -f "$ENV_FILE" ]; then
        # shellcheck disable=SC2016 # an awk program, $0 is awk's
        value=$(LC_ALL=C awk -v sp="$ENV_SP" -v sep="$ENV_SEP" -v ws="$ENV_WS" -v key="$key" "$ENV_TOK"'
            BEGIN { tok_init(sp, sep, 0) }
            function want(k) { return k == key }
            function hit(k, ks, vs, ve, q, closed, cs) {
                F = 1; Q = q; C = closed
                V = q == "" ? substr(S, vs, ve - vs + 1) : substr(S, vs + 1, ve - vs - 1)
            }
            { S = S $0 "\n" }
            END {
                N = length(S)
                tok_exact()
                if (!F) exit 0
                if (Q == "") {
                    if (i = index(V, " #")) V = substr(V, 1, i - 1)
                    sub("(" ws ")+$", "", V)
                }
                W = V
                if (Q != "\047") gsub(/\$\$/, "", W)
                if (!C || index(V, "\n") || (Q != "" && index(V, "\\")) || (Q != "\047" && index(W, "$"))) exit 3
                if (Q != "\047") gsub(/\$\$/, "$", V)
                printf "%s", V
            }
        ' "$ENV_FILE") || rc=$?
        if [ "$rc" = 3 ]; then
            echo "[restore] ERROR: ${key} in ${ENV_FILE} is no plain value (a quote left open, a line break, a backslash inside quotes or a single \$ outside single quotes); restore cannot read it as compose does. Write a literal \$ as \$\$, or set ${key} in the environment instead. Nothing was changed." >&2
            exit 1
        fi
        [ "$rc" = 0 ] || { echo "[restore] ERROR: could not read ${key} from ${ENV_FILE}; nothing was changed." >&2; exit 1; }
    fi
    printf '%s' "$value"
}
check_role_passwords() {
    local key value missing=()
    for key in SERVER_DB_PASSWORD SCHEDULER_DB_PASSWORD MONITOR_DB_PASSWORD CA_DB_PASSWORD BACKUP_DB_PASSWORD; do
        value=$(role_password "$key") || exit 1
        [ -n "$value" ] || missing+=("$key")
    done
    if [ "${#missing[@]}" -gt 0 ]; then
        if [ "$ENV_FILE" = .env ]; then
            echo "[restore] ERROR: .env lacks ${missing[*]} — run ./scripts/init-secrets.sh first. The stack keeps running unchanged." >&2
        else
            echo "[restore] ERROR: the .env of the backup lacks ${missing[*]} (a backup from before the per-service roles) — set them in the environment or create .env with ./scripts/init-secrets.sh first. Nothing was changed." >&2
        fi
        exit 1
    fi
}
# A backup from before the role ah_backup (R-1783) has no BACKUP_DB_PASSWORD. The .env it
# gives a fresh host gets one, as init-secrets.sh would add it: db-init needs every role's.
if [ -n "$NEW_ENV" ]; then
    BACKUP_PW=$(role_password BACKUP_DB_PASSWORD) || exit 1
    if [ -z "$BACKUP_PW" ]; then
        BACKUP_PW=$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')
        [ "${#BACKUP_PW}" = 64 ] || { echo "[restore] ERROR: could not generate BACKUP_DB_PASSWORD; nothing was changed." >&2; exit 1; }
        printf 'BACKUP_DB_PASSWORD=%s\n' "$BACKUP_PW" >> "$NEW_ENV"
    fi
    unset BACKUP_PW
fi
check_role_passwords

# Compose alone knows the project name (the volume prefix: it reads
# COMPOSE_PROJECT_NAME from .env too) and the pinned postgres image, which the
# helper containers below use instead of an unpinned alpine.
compose_names() {
    local compose_cfg
    if ! compose_cfg=$(docker compose "$@" config </dev/null 2>"$STAGE/.compose-err"); then
        echo "[restore] ERROR: docker compose config failed; nothing was changed:" >&2
        cat -v "$STAGE/.compose-err" >&2
        exit 1
    fi
    PROJECT=$(sed -n '1s/^name: //p' <<<"$compose_cfg")
    HELPER_IMAGE=$(docker compose "$@" config --images postgres </dev/null 2>"$STAGE/.compose-err") || HELPER_IMAGE=""
    if [ -z "$PROJECT" ] || [ -z "$HELPER_IMAGE" ]; then
        echo "[restore] ERROR: docker compose names no project or no postgres image; nothing was changed." >&2
        cat -v "$STAGE/.compose-err" >&2
        exit 1
    fi
    rm -f "$STAGE/.compose-err"
}
# postgres18-data is the volume of PostgreSQL 18; postgres-data, the volume of 17,
# stays after update.sh migrated it, as its rollback, and still marks an installation.
pg_volume_exists() { docker volume inspect "${PROJECT}_postgres18-data" </dev/null >/dev/null 2>&1; }
any_pg_volume_exists() {
    pg_volume_exists || docker volume inspect "${PROJECT}_postgres-data" </dev/null >/dev/null 2>&1
}

# The staged .env counts only where its project has no database volume yet;
# otherwise everything runs as today, against the environment and the .env.
FRESH=0
if [ -n "$NEW_ENV" ]; then
    compose_names --env-file "$NEW_ENV"
    any_pg_volume_exists || FRESH=1
fi
# The images the stack starts with the .env of the backup, named before the question,
# one per service. A value of the backup reaches the terminal here, so each must be one
# line of a plain image reference; control characters or a line break could make the
# list show other images than start. cat -v: compose's message may quote such values.
# Each image comes from the service's own key in compose's canonical YAML (service at
# indent 2, image at 4): `config --images <svc>` names the images of the service's
# dependencies too, in no fixed order (db-init depends on postgres). A value YAML
# quotes or writes as a block fails the check below; a service without an image key
# gets compose's default name <project>-<svc>.
compose_fail() {
    echo "[restore] ERROR: docker compose $1 failed; nothing was changed:" >&2
    cat -v "$STAGE/.compose-err" >&2
    exit 1
}
IMAGES=""
if [ "$FRESH" = 1 ]; then
    SERVICES=$(docker compose --env-file "$NEW_ENV" config --services </dev/null 2>"$STAGE/.compose-err") \
        || compose_fail "config --services"
    NEW_CFG=$(docker compose --env-file "$NEW_ENV" config </dev/null 2>"$STAGE/.compose-err") \
        || compose_fail "config"
    for svc in $SERVICES; do
        img=$(awk -v svc="$svc" '
            /^[^ ]/ { in_svc = ($0 == "services:"); cur = ""; next }
            in_svc && /^  [^ ]/ { cur = substr($0, 3); sub(/:$/, "", cur); next }
            in_svc && cur == svc && /^    image:/ { print substr($0, 12); found = 1 }
            END { if (!found) exit 3 }
        ' <<<"$NEW_CFG") || img="${PROJECT}-${svc}"
        if [ "$img" != "${img%%$'\n'*}" ] || ! LC_ALL=C grep -qxE '[A-Za-z0-9][A-Za-z0-9._/:@+-]*' <<<"$img"; then
            echo "[restore] ERROR: the image of service ${svc} in the .env of the backup is not one plain image reference (letters, digits and ._/:@+- on one line); nothing was changed." >&2
            exit 1
        fi
        IMAGES+="${svc}: ${img}"$'\n'
    done
fi
if [ "$FRESH" = 0 ]; then
    if [ "$ENV_FILE" != .env ]; then ENV_FILE=.env; check_role_passwords; fi
    compose_names
    PGVOL=0; pg_volume_exists && PGVOL=1
    # Without a volume postgres initialises one with POSTGRES_PASSWORD, from the
    # environment (backup_restore_test.sh exports it) or from .env.
    PG_PW=$(role_password POSTGRES_PASSWORD) || exit 1
    if [ "$PGVOL" = 0 ] && [ ! -f .env ] && [ -z "$PG_PW" ]; then
        if [ -n "$NEW_ENV" ]; then
            echo "[restore] ERROR: no .env here and no POSTGRES_PASSWORD in the environment; the .env of the backup belongs to a project whose database volume exists, not to ${PROJECT}. Nothing was changed." >&2
        else
            echo "[restore] ERROR: no .env here, no POSTGRES_PASSWORD in the environment and no env.sanitized in the backup: postgres cannot initialise a new volume; nothing was changed." >&2
        fi
        exit 1
    fi
    if [ "$PGVOL" = 1 ] && [ -z "$PG_PW" ]; then
        echo "[restore] ERROR: the volume ${PROJECT}_postgres18-data exists, but POSTGRES_PASSWORD is set neither in the environment nor in .env; pg_restore could not log in. Nothing was changed." >&2
        exit 1
    fi
fi
# A backup newer than the installation carries migrations the installed images do not
# know: the server would refuse the restored databases. Stop before anything changes
# (R-2101). The installed version is the X.Y.Z tag pinned on SERVER_IMAGE as compose will
# read it: the environment first, then ENV_FILE, which is settled only here (the .env of
# the backup counts on a fresh host alone, R-2538). A side without one (a floating tag,
# an older backup without the field) only warns.
semver() {
    # =~ matches the whole value, grep -x any line of it; the digits spelled out: a range
    # follows the locale.
    local n='[0123456789]+'
    if [[ "$1" =~ ^$n\.$n\.$n$ ]]; then printf '%s' "$1"; else printf 'unknown'; fi
}
BACKUP_VERSION=unknown
[ ! -f "$STAGE/MANIFEST.txt" ] \
    || BACKUP_VERSION=$(semver "$(sed -n 's/^app_version:[[:space:]]*//p' "$STAGE/MANIFEST.txt" | head -n 1)")
# Set but empty in the environment counts for compose too, so .env is not asked then. Of two
# lines in the .env compose takes the last.
INSTALLED_IMAGE="${SERVER_IMAGE:-}"
if [ -z "${SERVER_IMAGE+set}" ] && [ -f "$ENV_FILE" ]; then
    INSTALLED_IMAGE=$({ LC_ALL=C grep -a -E '^SERVER_IMAGE=' "$ENV_FILE" || true; } | tail -n 1)
fi
INSTALLED_VERSION=$(semver "$(sed -e 's/@.*//' -e 's/.*://' <<<"$INSTALLED_IMAGE")")
if [ "$BACKUP_VERSION" = unknown ] || [ "$INSTALLED_VERSION" = unknown ]; then
    echo "[restore] WARNING: version check skipped (backup: $BACKUP_VERSION, installation: $INSTALLED_VERSION)."
elif [ "$BACKUP_VERSION" != "$INSTALLED_VERSION" ] \
    && [ "$(printf '%s\n%s\n' "$BACKUP_VERSION" "$INSTALLED_VERSION" | sort -V | tail -n 1)" = "$BACKUP_VERSION" ]; then
    echo "[restore] ERROR: the backup comes from $BACKUP_VERSION, the installation runs $INSTALLED_VERSION." >&2
    echo "[restore]   Update first (./scripts/update.sh --ref v$BACKUP_VERSION), then restore; nothing was changed." >&2
    exit 1
fi

SERVER_PW=$(role_password SERVER_DB_PASSWORD) || exit 1
MONITOR_PW=$(role_password MONITOR_DB_PASSWORD) || exit 1

# Every part is read through before the question (R-2097): a part cut short or a dump
# pg_restore cannot read would otherwise stop the restore halfway, with the volumes
# already wiped. ./data is unpacked with the host's tar into the installation (not
# jailed like the volumes): its members are checked for escapes here as well.
for part in "$STAGE"/*.tar.gz; do
    [ -f "$part" ] || continue
    name=${part##*/}
    gzip -t "$part" 2>/dev/null && tar tzf "$part" > "$STAGE/.pnames" 2>/dev/null \
        || { echo "[restore] ERROR: ${name} in the backup is damaged (gzip/tar cannot read it); nothing was changed." >&2; exit 1; }
    if [ "$name" = server-data.tar.gz ]; then
        tar tzvf "$part" > "$STAGE/.pverbose"
        if grep -Eq '^/|(^|/)\.\.(/|$)' "$STAGE/.pnames" || grep -Eq '^[lh]' "$STAGE/.pverbose"; then
            echo "[restore] FEHLER: server-data.tar.gz enthaelt absolute/../-Pfade oder Sym-/Hardlinks — abgebrochen; nothing was changed." >&2
            exit 1
        fi
    fi
    rm -f "$STAGE/.pnames" "$STAGE/.pverbose"
done
for db in adminhelper adminhelper_monitor; do
    [ -f "$STAGE/$db.dump" ] || continue
    # -f /dev/null reads the whole dump (data too), -l only its table of contents.
    docker run --rm --network none --entrypoint pg_restore -v "$STAGE:/src:ro" "$HELPER_IMAGE" \
        -f /dev/null "/src/$db.dump" </dev/null >/dev/null 2>"$STAGE/.pg-err" \
        || { echo "[restore] ERROR: ${db}.dump in the backup is damaged or unreadable (pg_restore: $(tail -n 1 "$STAGE/.pg-err" | cat -v)); nothing was changed." >&2; exit 1; }
done

# The final start waits with up --wait (like install.sh and update.sh): without it, stop
# here, before the question, instead of after the volumes are replaced.
compose_up_help=$(docker compose up --help </dev/null 2>&1 || true)
{ grep -qE -- '--wait([[:space:]]|$)' <<<"$compose_up_help" && grep -q -- '--wait-timeout' <<<"$compose_up_help"; } \
    || { echo "[restore] ERROR: docker compose $(docker compose version --short </dev/null 2>/dev/null | cat -v || echo '?') lacks 'up --wait' and '--wait-timeout' (Compose v2.17 or newer); nothing was changed." >&2; exit 1; }

echo "[restore] Ziel-Compose-Projekt: $PROJECT"
[ "$FRESH" = 0 ] || echo "[restore] No .env and no database volume here: the .env of the backup becomes .env before postgres starts."
if [ "$FRESH" = 1 ]; then
    echo "[restore] With it the stack starts these images:"
    printf '%s' "$IMAGES" | sed 's/^/[restore]   /'
fi
echo "[restore] DIES ÜBERSCHREIBT ca-pki, monitoring-data, victoria-data und beide DBs."
if [ "$ASSUME_YES" != 1 ]; then
    printf "Fortfahren? [y/N] "
    read -r ans
    case "$ans" in y|Y|yes|j|J) ;; *) echo "Abgebrochen."; exit 0 ;; esac
fi

if [ "$FRESH" = 1 ]; then
    env_tmp=$(mktemp ./.env.ah-restore.XXXXXX)
    cat "$NEW_ENV" > "$env_tmp"
    mv -f "$env_tmp" .env
    env_tmp=""
    echo "[restore] .env created from the backup (CA_ROOT_PASSPHRASE= empty)."
fi

# Restore a volume from a staged tarball: wipe then extract, with the stack down.
# `docker run` creates the volume if it does not exist (fresh-host DR works).
# The helpers run as root (the files keep their owners) with sh, not the
# postgres entrypoint, and without a network.
restore_volume() {
    vol="$1"; tarball="$2"
    [ -f "$STAGE/$tarball" ] || { echo "[restore] $tarball nicht im Backup — überspringe $vol"; return; }
    echo "[restore] Volume ${PROJECT}_${vol} <- $tarball"
    docker run --rm --network none --entrypoint sh -v "${PROJECT}_${vol}:/dst" -v "$STAGE:/src:ro" "$HELPER_IMAGE" \
        -c 'find /dst -mindepth 1 -delete 2>/dev/null || true; tar xzf "/src/'"$tarball"'" -C /dst'
}

echo "[restore] Stoppe den Stack (Volumes bleiben erhalten)..."
docker compose down

restore_volume ca-pki          ca-pki.tar.gz
restore_volume monitoring-data monitoring-data.tar.gz
restore_volume victoria-data   victoria-data.tar.gz

# ./data is a host bind mount, not a named volume, so restore it directly (it carries
# the server's .secret_key). Stack is down here, matching restore_volume (2.36).
if [ -f "$STAGE/server-data.tar.gz" ]; then
    echo "[restore] ./data <- server-data.tar.gz"
    mkdir -p data
    # Wipe + extract as container-root, symmetric to how backup.sh captured this
    # dir (dump_dir tars /app/data INSIDE the server container) and to
    # restore_volume above. The server container owns these files as root, so a
    # host-side tar run by the invoking user cannot clean up or write into the
    # dir at all — that failed silently (find) and then died confusingly
    # ("Cannot utime" / "Cannot mkdir: Permission denied"), breaking DR exactly
    # when it is needed. The escape guard above still applies (defense in
    # depth, checked before the question); the extraction is jailed to /dst as well.
    docker run --rm --network none --entrypoint sh -v "$PWD/data:/dst" -v "$STAGE:/src:ro" "$HELPER_IMAGE" \
        -c 'find /dst -mindepth 1 -delete 2>/dev/null || true; tar xzf /src/server-data.tar.gz -C /dst' \
        || { echo "[restore] FEHLER: ./data konnte nicht wiederhergestellt werden." >&2; exit 1; }
else
    echo "[restore] server-data.tar.gz nicht im Backup — überspringe ./data"
fi

echo "[restore] Starte postgres für den DB-Restore..."
docker compose up -d postgres
# Wait for postgres to accept connections — over TCP, the way restore_db connects.
# On a fresh volume the image's init server listens on the socket only, so a
# socket probe says ready while 127.0.0.1 still refuses until the restart.
ready=0
for _ in $(seq 1 60); do
    if docker compose exec -T postgres pg_isready -h 127.0.0.1 -U adminhelper >/dev/null 2>&1; then ready=1; break; fi
    sleep 1
done
# The loop just falling through on timeout would let restore_db run against a
# not-ready postgres and fail confusingly mid-restore — abort clearly (4.54).
[ "$ready" = 1 ] || { echo "[restore] FEHLER: postgres nach 60s nicht bereit — Abbruch." >&2; exit 1; }

# db-init creates the roles and, on a fresh host, adminhelper_monitor, and hands the
# schema with everything already in it to its role: only the owner may drop what
# --clean drops, and a restore as the superuser would leave objects the service
# roles cannot touch.
echo "[restore] db-init: roles, monitoring DB, ownership..."
docker compose run --rm -T db-init

# restore_db <db> <role> <password>: the password goes in through the environment of
# docker compose (-e without a value), never through an argv.
# It first empties the database as its role (R-1686): pg_restore --clean drops only
# what the dump holds, so a database an update has already migrated forward keeps its
# newer tables; one with a foreign key into an older table fails the restore, one
# without stays behind and breaks the next migration. db-init has just handed every
# object in public to the role, so the role may drop them; the schema, its grants and
# the default privileges stay as db-init set them.
restore_db() {
    db="$1"; role="$2"
    [ -f "$STAGE/$db.dump" ] || { echo "[restore] $db.dump nicht im Backup — überspringe"; return; }
    echo "[restore] leere $db as $role"
    PGPASSWORD="$3" docker compose exec -T -e PGPASSWORD postgres \
        psql -h 127.0.0.1 -U "$role" -d "$db" -v ON_ERROR_STOP=1 -q <<'SQL' \
        || { echo "[restore] FEHLER: konnte $db nicht leeren — Abbruch; den Restore erneut starten." >&2; exit 1; }
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT c.relname, c.relkind FROM pg_class c
             JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
               AND NOT EXISTS (SELECT 1 FROM pg_depend d
                               WHERE d.objid = c.oid AND d.deptype = 'e')
    LOOP
        EXECUTE format('DROP %s IF EXISTS public.%I CASCADE',
            CASE r.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' ELSE 'TABLE' END,
            r.relname);
    END LOOP;
    FOR r IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind = 'S'
    LOOP
        EXECUTE format('DROP SEQUENCE IF EXISTS public.%I CASCADE', r.relname);
    END LOOP;
    -- Enum, domain and range types, and composite types of their own (a table's row
    -- type went with its table). Types first: a range type takes its constructor
    -- functions along, which cannot be dropped on their own.
    FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
             LEFT JOIN pg_class c ON c.oid = t.typrelid
             WHERE n.nspname = 'public'
               AND (t.typtype IN ('e', 'd', 'r') OR (t.typtype = 'c' AND c.relkind = 'c'))
               AND NOT EXISTS (SELECT 1 FROM pg_depend d
                               WHERE d.objid = t.oid AND d.deptype = 'e')
    LOOP
        EXECUTE format('DROP TYPE IF EXISTS public.%I CASCADE', r.typname);
    END LOOP;
    -- Routines (functions, procedures, aggregates, window functions) by their full
    -- signature, overloads included. A CASCADE before may have taken one along: its
    -- OID is checked first, its signature formed only then. Members of an extension
    -- and parts of another object (deptype i) go with their owner.
    FOR r IN SELECT p.oid, p.prokind FROM pg_proc p
             JOIN pg_namespace n ON n.oid = p.pronamespace
             WHERE n.nspname = 'public'
               AND NOT EXISTS (SELECT 1 FROM pg_depend d
                               WHERE d.objid = p.oid AND d.deptype IN ('e', 'i'))
    LOOP
        CONTINUE WHEN NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid = r.oid);
        EXECUTE format('DROP %s IF EXISTS %s CASCADE',
            CASE r.prokind WHEN 'a' THEN 'AGGREGATE' ELSE 'ROUTINE' END, r.oid::regprocedure);
    END LOOP;
END
$$;
SQL
    echo "[restore] pg_restore $db as $role"
    PGPASSWORD="$3" docker compose exec -T -e PGPASSWORD postgres \
        pg_restore -h 127.0.0.1 -U "$role" --clean --if-exists --no-owner --no-privileges -d "$db" \
        < "$STAGE/$db.dump"
}

# The certificate register (R-0224) admits only the certificates it recorded, and the
# restored copy lacks those issued or renewed since the backup. Moving its install
# time to now reopens the transition: they are taken over at first contact, for 90
# days from here. Without the table (a backup from before the register), the server's
# migration writes the time itself when it starts.
reopen_register_transition() {
    [ -f "$STAGE/adminhelper.dump" ] || return 0
    echo "[restore] certificate register: transition reopened as of now (90 days)"
    PGPASSWORD="$SERVER_PW" docker compose exec -T -e PGPASSWORD postgres \
        psql -h 127.0.0.1 -U ah_server -d adminhelper -v ON_ERROR_STOP=1 -q \
        <<'SQL'
DO $$
BEGIN
    IF to_regclass('public.certificate_register_state') IS NOT NULL THEN
        UPDATE certificate_register_state SET installed_at = timezone('UTC', now());
    END IF;
END
$$;
SQL
}

restore_db adminhelper ah_server "$SERVER_PW"
reopen_register_transition
restore_db adminhelper_monitor ah_monitor "$MONITOR_PW"

echo "[restore] Starte den kompletten Stack..."
# A stack that does not get healthy still leaves .env.restored below: the data is back,
# and the admin needs the .env of the backup to find out why.
healthy=1
docker compose up -d --wait --wait-timeout "${AH_WAIT_TIMEOUT:-600}" || healthy=0

# .env: never clobber an existing one (it may hold the live CA_ROOT_PASSPHRASE).
if [ "$FRESH" = 0 ] && [ -f "$STAGE/env.sanitized" ]; then
    ( umask 077; cat "$HOLD/env.new" > ./.env.restored )
    chmod 600 ./.env.restored
    echo "[restore] .env aus dem Backup nach ./.env.restored geschrieben (mit leerer Zeile CA_ROOT_PASSPHRASE=)."
    if [ "$PGVOL" = 0 ]; then
        echo "[restore]   -> the database volume was initialised with POSTGRES_PASSWORD of the current .env:"
        echo "[restore]      keep that one when you take values over from .env.restored."
    fi
fi

if [ "$healthy" = 0 ]; then
    echo "[restore] ERROR: data restored, but the stack is not healthy (docker compose ps, docker compose logs)." >&2
    exit 1
fi

echo "[restore] Fertig. Der ca-issuer lädt die wiederhergestellte Hierarchie — Agenten bleiben vertraut."
