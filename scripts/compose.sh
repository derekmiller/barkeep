#!/usr/bin/env bash
#
# Production compose entry point on roadkill.
#
# `db` is attached to the external `barkeep_data` network so other stacks on
# the host (n8n, Metabase) can reach the analytics views without putting
# Postgres on `edge`. This wrapper makes that override impossible to forget:
#
#   ./scripts/compose.sh up -d
#   ./scripts/compose.sh --profile ingest run --rm migrate
#   ./scripts/compose.sh exec -T db psql -U barkeep -d barkeep
#
# Arguments are passed to `docker compose` unchanged, so --help and every
# subcommand work, and Compose's exit status is what the caller sees.
#
# Workstation commands name compose.dev.yaml explicitly instead: there is no
# `barkeep_data` network on a laptop, so this script would fail there. The
# explicit form `docker compose -f compose.yaml -f deploy/compose.n8n.lan.yaml ...`
# still works and means exactly the same thing.
#
set -euo pipefail

cd "$(dirname "$0")/.."

exec docker compose \
  -f compose.yaml \
  -f deploy/compose.n8n.lan.yaml \
  "$@"
