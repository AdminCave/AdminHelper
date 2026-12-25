#!/bin/sh

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

set -e

# The ca-issuer provisions our TLS material into the shared certs volume on its
# first boot (ADR 0001 §3.2): an access-signed server leaf + key + the CA trust
# bundle for client verification, and the fullchain of :8444. nginx fails to load
# without them, so wait until all four exist and are non-empty before starting.
CERT_DIR=/etc/nginx/certs
NEED="$CERT_DIR/gateway-fullchain.pem $CERT_DIR/gateway-enroll-fullchain.pem $CERT_DIR/gateway.key $CERT_DIR/client-ca.pem"

echo "[gateway] Warte auf Gateway-Zertifikate vom ca-issuer..."
ATTEMPT=0
while :; do
    MISSING=0
    for f in $NEED; do
        [ -s "$f" ] || MISSING=1
    done
    [ "$MISSING" = 0 ] && break
    ATTEMPT=$((ATTEMPT + 1))
    if [ "$ATTEMPT" -gt 120 ]; then
        echo "[gateway] FEHLER: Zertifikate nach 120s nicht bereitgestellt ($NEED)."
        exit 1
    fi
    sleep 1
done
echo "[gateway] Zertifikate vorhanden."

# A8 enforcement switch. MTLS_ENFORCE=true makes the data plane CERT_REQUIRED
# (reject certless connections at the TLS handshake); false stays "optional"
# (permissive — certless connections reach the app, which still enforces per route
# via the verified-cert header). Default ENFORCED (fail-closed), matching
# docker-compose.yml's MTLS_ENFORCE=${MTLS_ENFORCE:-true}; scripts/install.sh
# keeps the default, only its --permissive option writes MTLS_ENFORCE=false into
# .env. An unrecognized value fails closed too, so a typo can't silently drop to
# permissive.
SNIPPET_DIR=/etc/nginx/snippets
mkdir -p "$SNIPPET_DIR"
case "$(printf '%s' "${MTLS_ENFORCE:-true}" | tr '[:upper:]' '[:lower:]')" in
    1|true|yes|on)
        echo "ssl_verify_client on;" > "$SNIPPET_DIR/data-plane-mtls.conf"
        echo "[gateway] mTLS ENFORCED (CERT_REQUIRED) on the data plane (:443)."
        ;;
    0|false|no|off)
        echo "ssl_verify_client optional;" > "$SNIPPET_DIR/data-plane-mtls.conf"
        echo "[gateway] mTLS permissive (ssl_verify_client optional) on the data plane (:443)."
        ;;
    *)
        # Fail closed: an unrecognized value (a typo like 'ture', or 'enforced') must
        # NOT silently drop to permissive — an operator would believe mTLS is on while
        # certless connections reach the app (6.46).
        echo "ssl_verify_client on;" > "$SNIPPET_DIR/data-plane-mtls.conf"
        echo "[gateway] WARNUNG: MTLS_ENFORCE='${MTLS_ENFORCE:-}' unbekannt — fail-closed (ENFORCED)." >&2
        ;;
esac

# The ca-issuer renews the TLS material in the volume while the gateway runs, and nginx
# reads it only at start or reload. A loop beside nginx compares a checksum of the four
# files and reloads after `nginx -t` passes. A pair caught half written fails that test (key
# and certificate do not match), keeps the old checksum and is loaded by a later round.
# nginx stays PID 1 through the exec below, so the stop signal still reaches it directly.
INTERVAL="${CERT_CHECK_INTERVAL:-60}"
case "$INTERVAL" in
    ''|*[!0-9]*|0) INTERVAL=60 ;;
esac
material() { cat $NEED 2>/dev/null | sha256sum; }
# Before the fork, so before nginx reads the files: a renewal in between must count as a change.
LOADED="$(material)"
(
    while sleep "$INTERVAL"; do
        CURRENT="$(material)"
        [ "$CURRENT" = "$LOADED" ] && continue
        if nginx -t -q && nginx -s reload; then
            LOADED="$CURRENT"
            echo "[gateway] TLS-Material geaendert, nginx neu geladen."
        else
            echo "[gateway] TLS-Material geaendert, nginx -t scheitert noch; naechster Versuch in ${INTERVAL}s." >&2
        fi
    done
) &

echo "[gateway] starte nginx."

exec nginx -g 'daemon off;'
