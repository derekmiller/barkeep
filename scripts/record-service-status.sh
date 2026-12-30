#!/usr/bin/env bash
#
# Record the result of one ingest/backup run for the health metrics collector.
# Called from ExecStopPost= so it sees systemd's SERVICE_RESULT, EXIT_CODE, and
# EXIT_STATUS for both successful and failed runs, including failures before
# Python or Docker starts.
#
set -euo pipefail

service="${1:?usage: record-service-status.sh <ingest|backup>}"
case "$service" in
    ingest|backup) ;;
    *)
        printf 'record-service-status: unknown service: %s\n' "$service" >&2
        exit 2
        ;;
esac

state_dir="${BARKEEP_STATE_DIR:-/var/lib/barkeep}/status"
mkdir -p "$state_dir"

now=$(date +%s)
result="${SERVICE_RESULT:-unknown}"
exit_code="${EXIT_CODE:-}"
exit_status="${EXIT_STATUS:-}"

write_atomic() {
    local target="$1"
    local content="$2"
    local tmp
    tmp=$(mktemp "$state_dir/.${service}.XXXXXX")
    printf '%s\n' "$content" >"$tmp"
    chmod 0644 "$tmp"
    mv -f "$tmp" "$target"
}

write_atomic "$state_dir/$service.last" \
"timestamp=$now
service_result=$result
exit_code=$exit_code
exit_status=$exit_status"

if [[ "$result" == "success" && (-z "$exit_status" || "$exit_status" == "0") ]]; then
    write_atomic "$state_dir/$service.last_success" "timestamp=$now"
fi
