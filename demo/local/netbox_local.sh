#!/bin/bash
# Run the same NetBox as the AWS demo (netbox-docker) on this machine, for testing without AWS.
#   demo/local/netbox_local.sh up      start NetBox on http://localhost:8000; the first run writes demo/local/.env,
#                                      later runs keep the data (Docker volumes) and the credentials
#   demo/local/netbox_local.sh stop    stop it, keep the data
#   demo/local/netbox_local.sh reset   stop and delete it, including its data and demo/local/.env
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
  KEEP=no
  [ -f "$ENVFILE" ] && KEEP=yes
  PW=$(openssl rand -hex 16)
  KEY=$(openssl rand -hex 16)
  if [ $KEEP = yes ]; then
    PW=$(grep '^NETBOX_ADMIN_PASSWORD=' "$ENVFILE" | cut -d= -f2)
    KEY=$(grep '^DEMO_SERVICE_KEY=' "$ENVFILE" | cut -d= -f2)
  fi
  cat > "$DIR/docker-compose.override.yml" <<EOF
x-demo: &demo
  # the custom script calls the integration service (demo/service.py) running on this machine
  volumes:
    - ./configuration:/etc/netbox/config:z,ro
    - netbox-media-files:/opt/netbox/netbox/media:rw
    - netbox-reports-files:/opt/netbox/netbox/reports:rw
    - $HERE/../netbox_scripts:/opt/netbox/netbox/scripts:ro
  extra_hosts:
    - "host.docker.internal:host-gateway"
services:
  netbox:
    <<: *demo
    ports:
      - "127.0.0.1:$PORT:8080"
    environment:
      SKIP_SUPERUSER: "false"
      SUPERUSER_NAME: admin
      SUPERUSER_EMAIL: admin@example.com
      SUPERUSER_PASSWORD: "$PW"
      DEMO_SERVICE_URL: "http://host.docker.internal:8090"
      DEMO_SERVICE_KEY: "$KEY"
  netbox-worker:
    <<: *demo
    environment:
      DEMO_SERVICE_URL: "http://host.docker.internal:8090"
      DEMO_SERVICE_KEY: "$KEY"
EOF
  chmod 600 "$DIR/docker-compose.override.yml"
  dc pull
  dc up -d || true   # the first start outlasts the health check
  for _ in $(seq 1 60); do
    [ "$(dc ps netbox --format '{{.Health}}')" = "healthy" ] && break
    sleep 10
  done
  dc up -d || true
  # register the custom script (demo/netbox_scripts) so it shows under Customization > Scripts
  REG="from extras.models import ScriptModule; ScriptModule.objects.get_or_create(file_root='scripts', file_path='iq_remediation.py')"
  dc exec -T netbox /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell -c "$REG" >/dev/null 2>&1
  if [ $KEEP = yes ]; then
    echo "NetBox is up at http://localhost:$PORT (kept the existing data and $ENVFILE)"
    return
  fi
  CODE="from users.models import Token; from django.contrib.auth import get_user_model; u=get_user_model().objects.get(username='admin'); t=Token(user=u, version=2, description='local test'); t.save(); print('TOKENOUT nbt_%s.%s' % (t.key, t.token))"
  TOKEN=$(dc exec -T netbox /opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell -c "$CODE" 2>&1 | grep '^TOKENOUT ' | cut -d' ' -f2)
  umask 077
  printf 'NETBOX_URL=http://localhost:%s\nNETBOX_TOKEN=%s\nNETBOX_ADMIN_PASSWORD=%s\nDEMO_SERVICE_KEY=%s\n' "$PORT" "$TOKEN" "$PW" "$KEY" > "$ENVFILE"
  echo "NetBox is up at http://localhost:$PORT (credentials in $ENVFILE, not committed)"
}

stop() {
  [ -d "$DIR" ] && dc stop
}

reset() {
  [ -d "$DIR" ] && dc down -v
  rm -f "$ENVFILE"
  echo "NetBox removed"
}

case "${1:-}" in
  up) up ;;
  stop) stop ;;
  reset) reset ;;
  status) [ -d "$DIR" ] && dc ps || echo "not running" ;;
  *) echo "usage: $0 up|stop|reset|status"; exit 2 ;;
esac
