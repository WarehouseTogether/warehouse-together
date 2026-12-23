#!/usr/bin/env bash
# Sets up and resets the public demo server. See docs/operations/demo-server.md.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$PROJECT_DIR/.env"
SERVICES=(web scheduler handset)
export WT_HOST_UID="$(id -u)"
umask 077
cd "$PROJECT_DIR"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
say() { printf '[demo] %s\n' "$*"; }
env_value() { awk -F= -v key="$1" '$1 == key {sub(/^[^=]*=/, ""); print; exit}' "$ENV_FILE"; }
compose() { docker compose --project-directory "$PROJECT_DIR" "$@"; }

set_env() {
  local temp
  temp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
  grep -v "^$1=" "$ENV_FILE" > "$temp" || true
  printf '%s=%s\n' "$1" "$2" >> "$temp"
  mv "$temp" "$ENV_FILE"
}

# psql inside the bundled database container: sql DATABASE STATEMENT
sql() { compose exec -T db psql -X -v ON_ERROR_STOP=1 -U "$(env_value DATABASE_USER)" -d "$1" -Atc "$2"; }

require_demo() {
  [[ -f "$ENV_FILE" ]] || die 'Run "deployment/demo/demo.sh setup HOST EMAIL" first.'
  [[ "$(env_value WT_DEMO_MODE)" == 1 && "$(env_value WT_DATABASE_MODE)" == local ]] \
    || die 'This is not a demo server (WT_DEMO_MODE=1 is not set in .env). Nothing was changed.'
}

# A mistake in .env must never cost anyone a real warehouse, so look at the data too.
check_replaceable() {
  local name="$1"
  [[ "$(sql postgres "SELECT count(*) FROM pg_database WHERE datname = '$name'")" == 1 ]] || return 0
  if [[ "$(sql "$name" "SELECT count(*) FROM information_schema.tables WHERE table_schema IN ('public', 'wms', 'engine')")" == 0 ]]; then
    return 0
  fi
  [[ "$(sql "$name" "SELECT to_regclass('engine.global_settings') IS NOT NULL")" == t \
    && "$(sql "$name" "SELECT count(*) FROM engine.global_settings WHERE key = 'demo_warehouse'")" == 1 ]] \
    || die "Database $name does not hold demo data, so it will not be replaced. Nothing was changed."
}

wait_for_database() {
  compose up -d db
  for _ in $(seq 60); do
    # The image briefly runs a private server while it initialises; only the real one listens on TCP.
    if compose exec -T db pg_isready -q -h 127.0.0.1 -U "$(env_value DATABASE_USER)" -d postgres; then return 0; fi
    sleep 1
  done
  die 'PostgreSQL did not start.'
}

reset() {
  require_demo
  local lock="$PROJECT_DIR/.warehouse-together.lock" name next old
  mkdir "$lock" 2>/dev/null || die "Another deployment operation is running, or there is a stale lock at $lock"
  trap "rmdir '$lock'" EXIT
  name="$(env_value DATABASE_NAME)"
  [[ "$name" =~ ^[a-z][a-z0-9_]{0,40}$ ]] || die 'DATABASE_NAME must be lower-case letters, numbers and underscores.'
  next="${name}_demo_next" old="${name}_demo_old"

  wait_for_database
  check_replaceable "$name"
  sql postgres "DROP DATABASE IF EXISTS $next WITH (FORCE)" >/dev/null
  sql postgres "DROP DATABASE IF EXISTS $old WITH (FORCE)" >/dev/null

  # Build the new warehouse beside the old one. If this fails, the demo keeps running as it was.
  say 'Building a fresh warehouse'
  sql postgres "CREATE DATABASE $next" >/dev/null
  compose run --rm -T -e DATABASE_NAME="$next" lifecycle install
  compose run --rm -T -e DATABASE_NAME="$next" --entrypoint python lifecycle -m deployment.demo

  say 'Swapping it in'
  compose stop "${SERVICES[@]}"
  # Unfinished handset sessions belong to the visitors who are about to disappear.
  compose run --rm -T --no-deps --entrypoint sh lifecycle -c 'find /var/lib/warehouse-together -mindepth 1 -delete'
  sql postgres "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('$name', '$next')" >/dev/null
  if [[ "$(sql postgres "SELECT count(*) FROM pg_database WHERE datname = '$name'")" == 1 ]]; then
    sql postgres "ALTER DATABASE $name RENAME TO $old" >/dev/null
  fi
  sql postgres "ALTER DATABASE $next RENAME TO $name" >/dev/null
  # Recreating the containers also clears their logs.
  compose up -d --no-build --force-recreate "${SERVICES[@]}"
  compose up -d caddy
  compose run --rm -T lifecycle health --timeout 180
  sql postgres "DROP DATABASE IF EXISTS $old WITH (FORCE)" >/dev/null
  say "Ready at $(env_value WEB_BASE_URL)"
}

setup() {
  [[ $# -eq 2 ]] || die 'Usage: deployment/demo/demo.sh setup HOST EMAIL'
  local host="$1" email="$2" key
  [[ "$host" =~ ^[A-Za-z0-9.-]+$ ]] || die 'HOST is a name such as demo.example.com, without https://'
  if [[ -f "$ENV_FILE" ]]; then
    require_demo
  else
    cp .env.example "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    for key in DATABASE_PASSWORD SECRET_KEY SECURITY_PASSWORD_SALT SCHEDULER_API_KEY WT_ADMIN_PASSWORD; do
      set_env "$key" "$(openssl rand -hex 32)"
    done
  fi
  set_env WT_DEMO_MODE 1
  set_env COMPOSE_FILE compose.yaml:deployment/demo/compose.yaml
  set_env DEMO_HOST "$host"
  set_env WEB_BASE_URL "https://$host"
  set_env HANDSET_ALLOWED_ORIGINS "https://$host"
  set_env PROXY_HOPS 1
  set_env WT_ADMIN_EMAIL "$email"
  set_env COMPOSE_PROFILES database
  update
}

update() {
  require_demo
  say 'Building the application image'
  compose build web
  # The shared volume starts out owned by root.
  compose run --rm -T --no-deps --user 0:0 --entrypoint chmod lifecycle 0770 /var/lib/warehouse-together
  reset
}

schedule() {
  require_demo
  local job="17 4 * * * cd '$PROJECT_DIR' && deployment/demo/demo.sh reset > '$PROJECT_DIR/demo-reset.log' 2>&1"
  { crontab -l 2>/dev/null | grep -vF 'deployment/demo/demo.sh reset' || true; printf '%s\n' "$job"; } | crontab -
  say 'The demo will reset every night at 04:17 server time. The last run is in demo-reset.log.'
}

case "${1:-}" in
  setup) shift; setup "$@" ;;
  update) update ;;
  reset) reset ;;
  schedule) schedule ;;
  *) die 'Usage: deployment/demo/demo.sh setup HOST EMAIL | update | reset | schedule' ;;
esac
