#!/usr/bin/env bash
# Runs on the demo server when the release pipeline connects. Reads a release package from
# standard input, installs it over the current one, and goes back if that fails.
# Install a copy outside the project folder: see docs/operations/demo-server.md.
set -euo pipefail

main() {
  local app="${WT_DEMO_DIR:-$HOME/warehouse-together}" work new
  [[ -f "$app/.env" ]] || { echo "ERROR: No demo is installed in $app" >&2; exit 1; }
  # A nightly reset may be running; the move below must not happen underneath it.
  [[ ! -e "$app/.warehouse-together.lock" ]] || { echo 'ERROR: The demo is being reset. Try again shortly.' >&2; exit 1; }

  work="$(mktemp -d "$(dirname "$app")/.release.XXXXXX")"
  trap "rm -rf '$work'" EXIT
  tar -xz -C "$work" --no-same-owner
  new="$work/warehouse-together"
  [[ -x "$new/deployment/demo/demo.sh" ]] || { echo 'ERROR: This is not a release package.' >&2; exit 1; }
  cp -p "$app/.env" "$new/.env"

  rm -rf "$app.previous"
  mv "$app" "$app.previous"
  mv "$new" "$app"
  cd "$app"
  if deployment/demo/demo.sh update; then
    # The proxy still has the old folder's settings file open.
    docker compose restart caddy
    echo "Installed $(cat VERSION)"
    return
  fi

  echo 'ERROR: The new version failed. Going back to the previous one.' >&2
  cd "$(dirname "$app")"
  mv "$app" "$work/failed"
  mv "$app.previous" "$app"
  cd "$app"
  deployment/demo/demo.sh update
  docker compose restart caddy
  exit 1
}

# Read the whole script before running it, and never read past this line.
main "$@"; exit
