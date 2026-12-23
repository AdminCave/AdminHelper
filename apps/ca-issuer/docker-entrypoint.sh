#!/bin/sh

# SPDX-FileCopyrightText: 2026 Kevin Stenzel
#
# SPDX-License-Identifier: GPL-3.0-or-later

set -e

# --- Drop to the non-root app user -----------------------------------------
# Start as root only to fix ownership of the mounted volumes (a fresh named
# volume is root-owned), then re-exec unprivileged via setpriv. The gateway-certs
# drop is only mounted when CA_GATEWAY_CERT_DIR is set, so chown it conditionally.
if [ "$(id -u)" = "0" ]; then
    chown -R app:app /app/data
    [ -d /app/gateway-certs ] && chown -R app:app /app/gateway-certs
    [ -d /app/frps-certs ] && chown -R app:app /app/frps-certs
    [ -d /app/ca-trust ] && chown -R app:app /app/ca-trust
    # setpriv keeps the environment, HOME of root included; app's home is /app. It gives up
    # the capabilities only with its own exec, so env, already without them, execs sh.
    export HOME=/app
    exec setpriv --reuid=app --regid=app --init-groups env sh "$0" "$@"
fi

# Arguments run instead of the service, as app after the chown above: that is how
# `docker compose run --rm --no-deps ca-issuer python -m app.cli …` works, also
# while the service itself does not start (an expired intermediate).
if [ "$#" -gt 0 ]; then
    exec "$@"
fi

# The PKI hierarchy (Root + intermediates) is created/loaded by the app's
# lifespan (ensure_hierarchy), not here — no DB, no Alembic on this service.
exec uvicorn app.main:app --host 0.0.0.0 --port 8090 --no-proxy-headers
