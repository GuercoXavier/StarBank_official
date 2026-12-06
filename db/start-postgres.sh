#!/bin/sh
# Prepara os certificados TLS dentro do filesystem Linux do container.
# Evita permissões demasiado abertas herdadas de bind mounts Windows.
set -eu

CERT_SOURCE="/run/certs/dev.crt"
KEY_SOURCE="/run/certs/dev.key"
CERT_TARGET="/tmp/postgres-server.crt"
KEY_TARGET="/tmp/postgres-server.key"

if [ "$(id -u)" -ne 0 ]; then
  echo "start-postgres.sh precisa de iniciar como root para preparar a chave TLS." >&2
  exit 1
fi

cp "$CERT_SOURCE" "$CERT_TARGET"
cp "$KEY_SOURCE" "$KEY_TARGET"
chown postgres:postgres "$CERT_TARGET" "$KEY_TARGET"
chmod 0644 "$CERT_TARGET"
chmod 0600 "$KEY_TARGET"

exec /usr/local/bin/docker-entrypoint.sh postgres "$@"
