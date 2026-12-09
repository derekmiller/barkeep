#!/usr/bin/env bash
#
# Production compose entry point on roadkill.
#
# The Metabase stack and its LAN override are not optional there: without them
# Metabase is not attached to the `edge` network the Caddy project reaches it
# through, and every request becomes a 502. This exists so those flags cannot be
# forgotten.
#
#   ./scripts/compose.sh up -d
#   ./scripts/compose.sh --profile ingest run --rm migrate
#   ./scripts/compose.sh exec -T db psql -U barkeep -d barkeep
#
# Arguments are passed to `docker compose` unchanged, so --help and every
# subcommand work, and Compose's exit status is what the caller sees.
#
# Workstation commands name compose.dev.yaml explicitly instead: there is no
# `edge` network on a laptop, so this script would fail there. The explicit form
# `docker compose -f compose.yaml -f compose.metabase.yaml \
# -f deploy/compose.metabase.lan.yaml ...` still works and means exactly the
# same thing.
#
set -euo pipefail

cd "$(dirname "$0")/.."

exec docker compose \
  -f compose.yaml \
  -f compose.metabase.yaml \
  -f deploy/compose.metabase.lan.yaml \
  "$@"
