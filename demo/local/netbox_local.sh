#!/bin/bash
# Run the same NetBox as the AWS demo (netbox-docker) on this machine, for testing without AWS.
#   demo/local/netbox_local.sh up      start NetBox on http://localhost:8000 and write demo/local/.env
#   demo/local/netbox_local.sh down    stop and delete it, including its data
#   demo/local/netbox_local.sh status
set -euo pipefail

# Use the native architecture: a global DOCKER_DEFAULT_PLATFORM=linux/amd64 makes Valkey crash under emulation
unset DOCKER_DEFAULT_PLATFORM

HERE="$(cd "$(dirname "$0")" && pwd)"
REF="${NETBOX_DOCKER_REF:-5.1.2}"   # keep in sync with netbox_docker_ref in demo/terraform/variables.tf
DIR="$HERE/.netbox-docker"
ENVFILE="$HERE/.env"
PORT="${NETBOX_PORT:-8000}"

dc() { (cd "$DIR" && docker compose "$@"); }

up() {
  if [ ! -d "$DIR" ]; then
    git clone --depth 1 -b "$REF" https://github.com/netbox-community/netbox-docker.git "$DIR"
  fi
  PW=$(openssl rand -hex 16)
  cat > "$DIR/docker-compose.override.yml" <<EOF
services:
  netbox:
    ports:
      - "127.0.0.1:$PORT:8080"
    environment:
      SKIP_SUPERUSER: "false"
      SUPERUSER_NAME: admin
      SUPERUSER_EMAIL: admin@example.com
      SUPERUSER_PASSWORD: "$PW"
EOF
  chmod 600 "$DIR/docker-compose.override.yml"
  dc pull
  dc up -d || true   # the first start outlasts the health check
  for _ in $(seq 1 60); do
    [ "$(dc ps netbox --format '{{.Health}}')" = "healthy" ] && break
    sleep 10
  done
  dc up -d || true
  CODE="from users.models import Token; from django.contrib.auth import get_user_model; u=get_user_model().objects.get(username='admin'); t=Token(user=u, version=2, description='local test'); t.save(); print('TOKENOUT nbt_%s.%s' % (t.key, t.token))"
  TOKEN=$(dc exec -T netbox /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell -c "$CODE" 2>&1 | grep '^TOKENOUT ' | cut -d' ' -f2)
  umask 077
  printf 'NETBOX_URL=http://localhost:%s\nNETBOX_TOKEN=%s\nNETBOX_ADMIN_PASSWORD=%s\n' "$PORT" "$TOKEN" "$PW" > "$ENVFILE"
  echo "NetBox is up at http://localhost:$PORT (credentials in $ENVFILE, not committed)"
}

down() {
  [ -d "$DIR" ] && dc down -v
  rm -f "$ENVFILE"
  echo "NetBox removed"
}

case "${1:-}" in
  up) up ;;
  down) down ;;
  status) [ -d "$DIR" ] && dc ps || echo "not running" ;;
  *) echo "usage: $0 up|down|status"; exit 2 ;;
esac
