#!/usr/bin/env bash
#
# backup.sh — full AdminHelper backup including the CA crown jewel (ADR 0001 §5).
#
# Bundles into one timestamped tarball:
#   - ca-pki              the unified PKI (Root + intermediates) — THE crown jewel
#   - postgres            pg_dump (custom format) of both DBs
#   - monitoring-data     the monitoring service's local state
#   - victoria-data       metric history (optional, large — pass --with-victoria)
#   - env.sanitized       .env WITHOUT CA_ROOT_PASSPHRASE (see below)
#
# Deliberately NOT backed up: gateway-certs / frps-certs (the ca-issuer
# re-provisions them from ca-pki on boot) and ./certs (obsolete since the
# gateway took over TLS).
#
# >>> CA_ROOT_PASSPHRASE is intentionally stripped from the backup <<<
# It encrypts the Root key, which IS in the backup — storing both together
# would defeat the encryption (ADR 0001 §5 / D7). Keep the passphrase
# separately (password manager). A restored stack runs WITHOUT it; the
# passphrase is only needed to rotate intermediates later.
#
# --age RECIPIENT / --gpg FINGERPRINT: encrypt the archive for that public key; it is then
# named adminhelper-backup-<date>_<time>.tar.gz.age or .gpg. RECIPIENT is what `age -r`
# takes (age1..., ssh-ed25519 ...), FINGERPRINT the full one (40 or 64 hex digits) of a key
# in the keyring of the user running this. The private key does not belong on this host;
# without it nobody can restore the backup. Tool and key are tried before the backup.
#
# --keep N: after a backup that succeeded, delete the oldest of this user's archives
# (adminhelper-backup-<date>_<time>.tar.gz, also .age and .gpg) in the output dir
# until N are left (1 <= N <= 999999); the archive just written always stays, other files
# and other users' files are left alone. Without --keep nothing is deleted.
#
# Run from the repository root with the stack up:
#   ./scripts/backup.sh [--with-victoria] [--output DIR] [--keep N] [--age RECIPIENT | --gpg FINGERPRINT]

set -euo pipefail

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

# Everything this script creates (a new output dir, the staging files, the archive)
# holds the PKI, both DB dumps or the .env: owner-only from the start.
umask 077

OUT_DIR="./backups"
WITH_VICTORIA=0
KEEP=""
AGE_TO=""
GPG_TO=""

while [ $# -gt 0 ]; do
    case "$1" in
        --with-victoria) WITH_VICTORIA=1 ;;
        --output) OUT_DIR="${2:?--output needs a directory}"; shift ;;
        --keep) KEEP="${2:?--keep needs a number}"; shift ;;
        --age) AGE_TO="${2:?--age needs a recipient}"; shift ;;
        --gpg) GPG_TO="${2:?--gpg needs a key fingerprint}"; shift ;;
        -h|--help) awk 'NR > 1 { if (!/^#/) exit; print }' "$0"; exit 0 ;;
        *) echo "Unbekannte Option: $1" >&2; exit 2 ;;
    esac
    shift
done
# Digits spelled out: a range like [0-9] also matches other digits in some locales.
case "$KEEP" in
    '') ;;
    0*|*[!0123456789]*|???????*) echo "[backup] ERROR: --keep needs a whole number from 1 to 999999, not '$KEEP'; nothing written." >&2; exit 2 ;;
esac

# encrypt: stdin to stdout, for the chosen recipient. gpg takes a full fingerprint only:
# with --trust-model always (a key is rarely signed on a server) a name or a short id could
# also match a key somebody else put into the keyring.
ENC_EXT=""
if [ -n "$AGE_TO" ] && [ -n "$GPG_TO" ]; then
    echo "[backup] ERROR: --age and --gpg exclude each other; nothing written." >&2; exit 2
elif [ -n "$AGE_TO" ]; then
    ENC_EXT=.age
    encrypt() { age --encrypt --recipient "$AGE_TO"; }
elif [ -n "$GPG_TO" ]; then
    case "$GPG_TO" in *[!0123456789abcdefABCDEF]*) GPG_LEN=0 ;; *) GPG_LEN=${#GPG_TO} ;; esac
    [ "$GPG_LEN" = 40 ] || [ "$GPG_LEN" = 64 ] || {
        echo "[backup] ERROR: --gpg needs the full fingerprint of the key (40 or 64 hex digits, no spaces); nothing written." >&2; exit 2
    }
    ENC_EXT=.gpg
    encrypt() { gpg --batch --no-tty --quiet --trust-model always --compress-algo none --recipient "$GPG_TO" --encrypt; }
fi
# Tried before the dumps: a missing tool or a key it cannot use stops the backup here.
if [ -n "$ENC_EXT" ]; then
    command -v "${ENC_EXT#.}" >/dev/null 2>&1 \
        || { echo "[backup] ERROR: ${ENC_EXT#.} is not installed; nothing written." >&2; exit 1; }
    echo probe | encrypt >/dev/null \
        || { echo "[backup] ERROR: ${ENC_EXT#.} cannot encrypt for this recipient; nothing written." >&2; exit 1; }
fi

if ! docker compose ps --status running --quiet postgres >/dev/null 2>&1 \
    || [ -z "$(docker compose ps --status running --quiet postgres)" ]; then
    echo "[backup] FEHLER: Der Stack (postgres/ca-issuer) muss laufen. 'docker compose up -d' zuerst." >&2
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
    || { echo "[backup] ERROR: flock (util-linux) is missing; nothing written." >&2; exit 1; }
ops_lock_open() {
    local f=.adminhelper-ops.lock id
    [ -e "$f" ] || [ -L "$f" ] || ( umask 077; set -C; : >"$f" ) 2>/dev/null || true
    [ -f "$f" ] && [ ! -L "$f" ] && { exec 6<"$f"; } 2>/dev/null || return 1
    id=$(stat -L -c '%d %i' /dev/fd/6) && [ -n "$id" ] && [ "$id" = "$(stat -c '%d %i' -- "$f")" ] \
        && { exec 6>>/dev/fd/6; } 2>/dev/null
}
ops_lock_open \
    || { echo "[backup] ERROR: cannot create or open .adminhelper-ops.lock (or it is a symlink); nothing written." >&2; exit 1; }
if flock -n 6; then
    exec 7>&6
    export AH_OPS_LOCK="$PWD"
elif [ "${AH_OPS_LOCK:-}" != "$PWD" ]; then
    echo "[backup] ERROR: update.sh, backup.sh or restore.sh is already running in this directory (.adminhelper-ops.lock); nothing written." >&2
    exit 1
fi
exec 6>&-

TS=$(date +%Y-%m-%d_%H-%M-%S)
mkdir -p "$OUT_DIR"
# --keep deletes through this descriptor: the dir opened here, whatever its name leads to later.
[ -z "$KEEP" ] || exec 5<"$OUT_DIR"
# The staging holds every dump at full size until the archive is written: in the output
# dir, on the disk that takes the archive anyway, not in $TMPDIR, often a tmpfs that
# holds a fraction of the RAM (R-2100). The output dir may be shared and others may
# rename what is in it (no sticky bit), so the staging is reached through a descriptor
# opened once, never again by its name: a name swapped for a link to a dir of someone
# else takes no dump. The descriptor must be a dir of ours that only we can enter and
# that is still empty, as mktemp made it, and the very dir under that name (lstat, no
# link followed) on the output dir's own filesystem: a name swapped before the open
# for a link, or for a mount, opens something else.
STAGE_NAME=$(mktemp -d "${OUT_DIR%/}/.adminhelper-stage-$TS.XXXXXX")
STAGE=""
exec 9<"$STAGE_NAME"
stage_ok=n
case "$(LC_ALL=C stat -L -c '%F %u %a %d' /dev/fd/9)" in
    "directory $(id -u) 700 $(stat -L -c '%d' -- "$OUT_DIR")" | "directory $(id -u) 2700 $(stat -L -c '%d' -- "$OUT_DIR")")
        [ "$(stat -c '%d %i' -- "$STAGE_NAME")" = "$(stat -L -c '%d %i' /dev/fd/9)" ] \
            && [ -z "$(find /dev/fd/9/ -mindepth 1 -maxdepth 1 -print -quit)" ] && stage_ok=y ;;
esac
[ "$stage_ok" = y ] || {
    echo "[backup] ERROR: $STAGE_NAME is not a directory of its own that only you can enter (owner, mode 700) — backup aborted." >&2
    echo "[backup] A target that does not keep Unix owner and mode (as a CIFS, vfat or NTFS mount often does not) cannot hold the backup safely: back up to a local directory and copy the archive from there." >&2
    exec 9<&-
    # Only an empty dir goes, and only by this name: a link or a dir with content stays.
    rmdir -- "$STAGE_NAME" 2>/dev/null || true
    exit 1
}
STAGE=/proc/$$/fd/9
# Emptied through its descriptor; its name is removed only while it is still that dir
# (a name swapped for anything else is left as it is).
drop_stage() {
    find "$STAGE/" -mindepth 1 -delete
    [ "$(stat -c '%d %i' -- "$STAGE_NAME")" != "$(stat -L -c '%d %i' "$STAGE")" ] || rmdir -- "$STAGE_NAME"
} 2>/dev/null
# The archive's own dir (below) is empty once the archive is renamed out of it or
# removed; rmdir only by name, so a name that is no longer our dir is left alone.
PART_DIR=""
trap '[ -z "$STAGE" ] || drop_stage; [ -z "$PART_DIR" ] || rmdir -- "$PART_DIR" 2>/dev/null || true' EXIT

# tar a service's mounted data dir to a staging file (uses the running container,
# so no compose-project volume-name guessing is needed).
dump_dir() {
    svc="$1"; src="$2"; out="$3"
    echo "[backup] $svc:$src -> $out"
    # tar over a live-written dir can exit 1 ("file changed as we read it"), which
    # would abort the whole backup under set -e though the archive is still usable.
    # Tolerate exit 1 (warn); a real error (exit 2) still aborts (4.120).
    rc=0
    docker compose exec -T "$svc" tar czf - -C "$src" . > "$STAGE/$out" || rc=$?
    if [ "$rc" -ne 0 ]; then
        [ "$rc" -eq 1 ] || { echo "[backup] FEHLER: tar $svc:$src exit $rc." >&2; return "$rc"; }
        echo "[backup] WARN: $svc:$src aenderte sich beim Lesen (tar exit 1) — Archiv ggf. inkonsistent." >&2
    fi
    # A docker-layer failure (service not running) also exits 1 but writes NOTHING to
    # stdout — and the preflight only checks postgres, so a stopped ca-issuer/monitoring
    # would otherwise slip through as a benign "file changed" tar warning and leave a
    # 0-byte crown-jewel archive that only surfaces at restore time. Require a non-empty
    # archive so a missing service fails the backup, not the disaster recovery.
    [ -s "$STAGE/$out" ] || { echo "[backup] FEHLER: $svc:$src ergab ein leeres Archiv (Service nicht laufend?)." >&2; return 1; }
    # Non-empty is not readable: a write cut short (a full disk) or a broken stream
    # passes the test above, and restore.sh would find it only at a disaster (R-2097).
    { gzip -t "$STAGE/$out" && tar tzf "$STAGE/$out" >/dev/null; } 2>/dev/null \
        || { echo "[backup] ERROR: $svc:$src gave an archive that cannot be read back — backup aborted." >&2; return 1; }
}

dump_db() {
    db="$1"
    echo "[backup] pg_dump $db -> $db.dump"
    docker compose exec -T postgres sh -c \
        "PGPASSWORD=\$POSTGRES_PASSWORD pg_dump -h 127.0.0.1 -U adminhelper -Fc \"$db\"" \
        > "$STAGE/$db.dump"
}

# --- The crown jewel + service state ---------------------------------------
dump_dir ca-issuer  /app/data                 ca-pki.tar.gz
dump_dir monitoring /app/data                 monitoring-data.tar.gz
# ./data holds the server's auto-generated .secret_key (persisted when SECRET_KEY is
# the placeholder — the default for a bare `docker compose up` without init-secrets).
# Without it a fresh-host restore signs with a new key: all sessions invalid and any
# SECRET_KEY-encrypted data unreadable. It's tiny, so always include it (2.36).
dump_dir server     /app/data                 server-data.tar.gz
if [ "$WITH_VICTORIA" = 1 ]; then
    dump_dir victoria /victoria-metrics-data  victoria-data.tar.gz
fi

# --- Databases --------------------------------------------------------------
dump_db adminhelper
dump_db adminhelper_monitor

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

# --- Secrets (passphrase stripped) -----------------------------------------
if [ -f .env ]; then
    # Drops every statement of CA_ROOT_PASSPHRASE that ENV_TOK finds (as compose reads the
    # file, and every line start and the place behind every quote read alone), the
    # commented-out ones too: in a comment from its '#' to the end of the line its value
    # ends on. A changed line keeps the bytes outside those statements without the
    # whitespace at its end; a commented-out line or one left with whitespace only goes.
    # CA_ROOT_PASSPHRASE_OLD and the like are other keys and stay. A statement that starts
    # inside the closed quoted value of another key (as compose reads the file: the first
    # tok_exact run notes those values) keeps that closing quote and drops the rest: cut
    # with it, the value would run on over the lines below. In a file compose refuses
    # (tbad) those values may be misread, the quote one of the passphrase: there the
    # statement goes whole. LC_ALL=C: awk reads bytes, so a NUL byte or a byte the
    # caller's locale cannot decode passes unchanged (grep took such a file for binary and
    # left lines out). Every other line is printed as is, the last with a newline; any awk
    # error (a write error too) aborts the backup.
    # shellcheck disable=SC2016 # an awk program, $0 is awk's
    LC_ALL=C awk -v sp="$ENV_SP" -v sep="$ENV_SEP" "$ENV_TOK"'
        BEGIN { tok_init(sp, sep, 1) }
        function want(k) { return 1 }
        function hit(k, ks, vs, ve, q, closed, cs) {
            if (k != "CA_ROOT_PASSPHRASE") {
                if (ex && q != "" && closed) { m++; QS[m] = vs; QE[m] = ve }
                if (ex) { ne++; ES[ne] = ks; EE[ne] = ve }
                return
            }
            n++
            A[n] = cs ? cs : ks
            B[n] = (cs || q == "") ? tok_eol(ve) - 1 : ve
        }
        { S = S $0 "\n" }
        END {
            N = length(S)
            ex = 1; tok_exact(); ex = 0
            tok_run()
            n0 = tbad ? 0 : n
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
                ch = kq = 0
                p = ls
                while (p < le) {
                    c = 0
                    for (j = 1; j <= n; j++) if (A[j] <= p && B[j] >= p && (!c || B[j] > B[c])) c = j
                    if (c) { ch = 1; p = B[c] + 1; continue }
                    x = le
                    for (j = 1; j <= n; j++) if (A[j] > p && A[j] < x) x = A[j]
                    o = o substr(S, p, x - p)
                    for (i = 1; i <= m; i++) if (p <= QE[i] && QE[i] < x) kq = 1
                    p = x
                }
                if (!ch) print substr(S, ls, le - ls)
                else if (kq || (substr(S, ls, le - ls) !~ tcre && o !~ ("^(" sp ")*$"))) {
                    sub("(" sp ")+$", "", o)
                    print o
                }
            }
        }
    ' .env > "$STAGE/env.sanitized" \
        || { echo "[backup] ERROR: could not copy .env without CA_ROOT_PASSPHRASE — backup aborted." >&2; exit 1; }
    echo "[backup] .env gesichert (CA_ROOT_PASSPHRASE entfernt — getrennt aufbewahren!)"
fi

# --- Manifest ---------------------------------------------------------------
# The versions the backup comes from: restore.sh refuses a backup newer than the
# installation before it changes anything (R-2101). The app version as update.sh reads
# it (the tag pinned on SERVER_IMAGE in .env), "unknown" for a floating tag; the
# Alembic revisions and the PostgreSQL version as the running database tells them,
# "unknown" where it does not.
app_version=""
[ ! -f .env ] || app_version=$({ LC_ALL=C grep -a -E '^SERVER_IMAGE=' .env || true; } | tail -n 1 | sed -e 's/@.*//' -e 's/.*://')
LC_ALL=C grep -qxE '[0-9]+\.[0-9]+\.[0-9]+' <<<"$app_version" || app_version=unknown
db_query() {
    local v
    v=$(docker compose exec -T postgres psql -X -U adminhelper -d "$1" -tAc "$2" </dev/null 2>/dev/null | tr '\n' ' ') || v=""
    v=${v% }
    LC_ALL=C grep -qxE '[0-9A-Za-z._ -]+' <<<"$v" && printf '%s' "$v" || printf 'unknown'
}
cat > "$STAGE/MANIFEST.txt" <<EOF
AdminHelper backup
created:        $TS
victoria-data:  $([ "$WITH_VICTORIA" = 1 ] && echo "included" || echo "skipped (--with-victoria)")
app_version:    $app_version
alembic_server: $(db_query adminhelper 'SELECT version_num FROM alembic_version ORDER BY 1')
alembic_monitor: $(db_query adminhelper_monitor 'SELECT version_num FROM alembic_version ORDER BY 1')
pg_version:     $(db_query postgres 'SHOW server_version_num')

Restore:  ./scripts/restore.sh adminhelper-backup-$TS.tar.gz (an .age or .gpg archive decrypted first)

CA_ROOT_PASSPHRASE is NOT in this archive (it encrypts the Root key, which is).
Keep it separately. A restored stack runs without it; it is only needed to
rotate intermediates.
EOF

ARCHIVE="$OUT_DIR/adminhelper-backup-$TS.tar.gz$ENC_EXT"
# The archive is written in a directory of this run's own inside the output dir
# (mktemp -d, 0700): nobody else can put a name into it, so every name opened there is
# one this run made. The subshell checks it once, from inside: the directory it entered
# (cd -P) is the one under the name it had before (no link followed: a link under the
# name has an inode of its own), ours and 0700; from then on it works in the directory
# itself, not through its name, and with relative names only. A target that does not
# keep Unix owner and mode (as a CIFS, vfat or NTFS mount often does not) fails here.
#
# In it: a hidden temp file, then a rename into the output dir. mktemp creates it 0600
# whatever the umask or a default ACL, so the archive is never readable by others, not
# even while tar writes it; and a failed or aborted write (disk full, Ctrl-C) leaves no
# truncated archive under a name that restore.sh and the docs treat as valid. A rename
# keeps the mode (as in pg-backup.sh); `..` is the output dir: a directory that others
# cannot write to cannot be moved by them into another one. -T: a directory under the
# archive name fails the rename instead of taking the archive in, and a symlink there
# (to a directory too) is replaced, its target left alone (as in update.sh). The
# rename can reach the disk before the data does, and a power loss would then leave
# the name on an empty or truncated file: sync the file before the rename and the
# output dir (its new entry) after it; only these two, a bare sync flushes every
# filesystem.
#
# tar writes only into the file mktemp created: the name is opened for reading only (no
# O_CREAT, so nothing new appears through a link put there in between) and that same
# open file again for appending, without truncating it, and the open descriptor is
# checked before the first byte (a regular file of ours, 0600, one link, still empty,
# the same file as the name, which is no link). Anything else under that name aborts
# the backup instead of taking the archive.
PART_DIR=$(mktemp -d "${OUT_DIR%/}/.adminhelper-backup-$TS.XXXXXX")
write_archive() (
    PARTIAL=""
    trap '[ -z "$PARTIAL" ] || rm -f -- "$PARTIAL"' EXIT
    local_hint="A target that does not keep Unix owner and mode (as a CIFS, vfat or NTFS mount often does not) cannot hold the archive safely: back up to a local directory and copy the archive from there."
    dir_id=$(stat -c '%d %i' -- "$PART_DIR") || dir_id=""
    { [ -n "$dir_id" ] && [ "${PART_DIR%/*}" = "${OUT_DIR%/}" ] && cd -P -- "$PART_DIR" \
        && case "$(stat -c '%u %a %d %i' .)" in
               # 2700: mktemp -d inherits the setgid bit of a shared output dir; kept, so
               # the archive still takes that dir's group as before.
               "$(id -u) 700 $dir_id" | "$(id -u) 2700 $dir_id") ;;
               *) false ;;
           esac; } || {
        echo "[backup] ERROR: $PART_DIR is not a directory of its own that only you can enter (owner, mode 700) — backup aborted." >&2
        echo "[backup] $local_hint" >&2
        exit 1
    }
    PARTIAL=$(mktemp "./.adminhelper-backup-$TS.XXXXXX")
    archive_fd_ok() {
        [ "${PARTIAL%/*}" = . ] && [ -f "$PARTIAL" ] && [ ! -L "$PARTIAL" ] || return 1
        exec 4<"$PARTIAL" || return 1
        exec 3>>/dev/fd/4 || return 1
        # One comparison of the descriptor's inode with the name's own (lstat, no link
        # followed): a link under the name has an inode of its own, so a name swapped
        # between two separate tests cannot pass. With one link, the name is the file's
        # only one.
        [ "$(stat -L -c '%u %a %h %s' /dev/fd/3)" = "$(id -u) 600 1 0" ] \
            && [ "$(stat -L -c '%d %i' /dev/fd/3)" = "$(stat -c '%d %i' -- "$PARTIAL")" ]
    }
    archive_fd_ok || {
        echo "[backup] ERROR: $PART_DIR/${PARTIAL#./} is not a file of its own that only you can read (owner, mode 600, one link, empty) — backup aborted." >&2
        echo "[backup] $local_hint" >&2
        exit 1
    }
    if [ -n "$ENC_EXT" ]; then
        # pipefail: a tar that fails fails the backup, though the encryption went through.
        tar czf - -C "$STAGE" . | encrypt >&3
    else
        tar czf - -C "$STAGE" . >&3
    fi
    exec 3>&- 4<&-
    sync -- "$PARTIAL" \
        || { echo "[backup] ERROR: could not flush the archive to disk — backup aborted." >&2; exit 1; }
    mv -fT -- "$PARTIAL" "../${ARCHIVE##*/}" \
        || { echo "[backup] ERROR: could not move the archive to $ARCHIVE (is a directory in the way?) — backup aborted." >&2; exit 1; }
    PARTIAL=""
)
write_archive
# Gone before the sync below, so the output dir reaches the disk as it stays.
rmdir -- "$PART_DIR" 2>/dev/null || true
PART_DIR=""
drop_stage || true
exec 9<&-
STAGE=""
sync -- "$OUT_DIR" \
    || { echo "[backup] ERROR: could not flush $OUT_DIR to disk — $ARCHIVE is written, but its name may not survive a power loss." >&2; exit 1; }

echo "[backup] OK -> $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
echo "[backup] Erinnerung: CA_ROOT_PASSPHRASE separat sichern (nicht im Tarball)."
[ -z "$ENC_EXT" ] || echo "[backup] Encrypted: only the private key opens this archive; keep it off this host, and not only in one place."

# --keep N: this run's archive and the N-1 newest others stay. The names carry the
# timestamp, so the glob's order is their age; $ARCHIVE stays even when a clock set back
# left newer names behind. Only names in backup.sh's own form and files of this user
# count: in a shared output dir another user's files with later names would otherwise
# push this user's archives out, which they could not delete themselves. Listed and deleted
# through the dir opened at the start; without this run's archive in it, the name of the
# output dir leads elsewhere by now, and nothing goes. A failed delete is reported, the
# backup still counts.
if [ -n "$KEEP" ]; then
    D='[0123456789]'
    OTHERS=()
    if [ ! -f "/dev/fd/5/${ARCHIVE##*/}" ] || [ ! -O "/dev/fd/5/${ARCHIVE##*/}" ]; then
        echo "[backup] WARNING: --keep $KEEP: $OUT_DIR is not the directory it was at the start; nothing deleted." >&2
        exit 0
    fi
    for old in /dev/fd/5/adminhelper-backup-*.tar.gz*; do
        # shellcheck disable=SC2254  # $D is meant as a pattern
        case "${old##*/}" in adminhelper-backup-$D$D$D$D-$D$D-${D}${D}_$D$D-$D$D-$D$D.tar.gz | adminhelper-backup-$D$D$D$D-$D$D-${D}${D}_$D$D-$D$D-$D$D.tar.gz.age | adminhelper-backup-$D$D$D$D-$D$D-${D}${D}_$D$D-$D$D-$D$D.tar.gz.gpg) ;; *) continue ;; esac
        [ "${old##*/}" = "${ARCHIVE##*/}" ] || [ ! -f "$old" ] || [ -L "$old" ] || [ ! -O "$old" ] || OTHERS+=("$old")
    done
    if [ "${#OTHERS[@]}" -gt $((KEEP - 1)) ]; then
        for old in "${OTHERS[@]:0:${#OTHERS[@]}-KEEP+1}"; do
            if rm -f -- "$old"; then echo "[backup] --keep $KEEP: deleted $OUT_DIR/${old##*/}"
            else echo "[backup] WARNING: --keep $KEEP: could not delete $OUT_DIR/${old##*/}" >&2; fi
        done
    fi
fi
