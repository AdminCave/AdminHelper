FROM nginx:1.30.9-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce

# The digest alone leaves packages behind that Alpine has already fixed.
RUN apk upgrade --no-cache

# The single TLS/mTLS edge for the HTTP planes (ADR 0001 D11). Server leaf +
# CA verification certs are provided at runtime under /etc/nginx/certs/ by the
# ca-issuer (shared volume); this image only carries the config + an entrypoint
# that waits for that material before starting nginx.
COPY nginx.conf /etc/nginx/nginx.conf
COPY identity-headers.conf /etc/nginx/snippets/identity-headers.conf
COPY docker-entrypoint.sh /docker-entrypoint.sh

EXPOSE 443 8444 8445

ENTRYPOINT ["/bin/sh", "/docker-entrypoint.sh"]
