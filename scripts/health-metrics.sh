#!/usr/bin/env bash
#
# Write barkeep health metrics for node-exporter's textfile collector.
# Run every minute by barkeep-health.timer as the barkeep service user.
#
set -euo pipefail

repo_dir="${BARKEEP_REPO_DIR:-/opt/barkeep}"
state_dir="${BARKEEP_STATE_DIR:-/var/lib/barkeep}/status"
backup_dir="${BARKEEP_BACKUP_DIR:-/var/lib/barkeep-backup}"
out_dir="${STATUS_TEXTFILE_DIR:-/var/lib/node-exporter/textfile}"
out_file="$out_dir/barkeep.prom"

now=$(date +%s)

read_field() {
    local file="$1"
    local key="$2"
    if [[ -r "$file" ]]; then
        sed -n "s/^${key}=//p" "$file" | head -n1
    fi
}

read_timestamp() {
    local value
    value=$(read_field "$1" timestamp || true)
    if [[ "$value" =~ ^[0-9]+$ ]]; then
        printf '%s' "$value"
    else
        printf '0'
    fi
}

last_run_timestamp() {
    read_timestamp "$state_dir/$1.last"
}

last_run_success() {
    local value
    value=$(read_field "$state_dir/$1.last" service_result || true)
    if [[ "$value" == "success" ]]; then
        printf '1'
    else
        printf '0'
    fi
}

last_success_timestamp() {
    read_timestamp "$state_dir/$1.last_success"
}

unit_failed() {
    if systemctl is-failed --quiet "$1" 2>/dev/null; then
        printf '1'
    else
        printf '0'
    fi
}

permissions_ok() {
    if bash "$repo_dir/scripts/check-runtime-permissions.sh" >/dev/null 2>&1; then
        printf '1'
    else
        printf '0'
    fi
}

db_healthy=0
db_id=$(bash "$repo_dir/scripts/compose.sh" ps -q db 2>/dev/null | head -n1 || true)
if [[ -n "$db_id" ]]; then
    health=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$db_id" 2>/dev/null || true)
    if [[ "$health" == "healthy" || "$health" == "running" ]]; then
        db_healthy=1
    fi
fi

newest_business_date_epoch=0
if [[ "$db_healthy" == "1" ]]; then
    newest=$(bash "$repo_dir/scripts/compose.sh" exec -T db sh -c \
        'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT max(business_date) FROM core.report"' \
        2>/dev/null | tr -d '[:space:]' || true)
    if [[ "$newest" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
        newest_business_date_epoch=$(date -d "$newest" +%s 2>/dev/null || printf '0')
    fi
fi

backup_size=0
if [[ -d "$backup_dir" ]]; then
    backup_size=$(find "$backup_dir" -maxdepth 1 -type f -name '*.sql.gz' \
        -printf '%T@ %s\n' 2>/dev/null | sort -nr | head -n1 | awk '{print $2}' || true)
    if [[ ! "$backup_size" =~ ^[0-9]+$ ]]; then
        backup_size=0
    fi
fi

ingest_last=$(last_run_timestamp ingest)
ingest_success=$(last_success_timestamp ingest)
ingest_last_ok=$(last_run_success ingest)
backup_last=$(last_run_timestamp backup)
backup_success=$(last_success_timestamp backup)
backup_last_ok=$(last_run_success backup)
ingest_failed=$(unit_failed barkeep-ingest.service)
backup_failed=$(unit_failed barkeep-backup.service)
permissions=$(permissions_ok)

workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT

{
    printf '# HELP barkeep_health_last_run_timestamp_seconds Unix time of the last health collection.\n'
    printf '# TYPE barkeep_health_last_run_timestamp_seconds gauge\n'
    printf 'barkeep_health_last_run_timestamp_seconds %s\n' "$now"

    printf '# HELP barkeep_unit_failed 1 if the systemd unit is in the failed state, else 0.\n'
    printf '# TYPE barkeep_unit_failed gauge\n'
    printf 'barkeep_unit_failed{unit="barkeep-ingest.service"} %s\n' "$ingest_failed"
    printf 'barkeep_unit_failed{unit="barkeep-backup.service"} %s\n' "$backup_failed"

    printf '# HELP barkeep_service_last_run_timestamp_seconds Unix time of the last service attempt.\n'
    printf '# TYPE barkeep_service_last_run_timestamp_seconds gauge\n'
    printf 'barkeep_service_last_run_timestamp_seconds{service="ingest"} %s\n' "$ingest_last"
    printf 'barkeep_service_last_run_timestamp_seconds{service="backup"} %s\n' "$backup_last"

    printf '# HELP barkeep_service_last_run_success 1 if the last service run succeeded, else 0.\n'
    printf '# TYPE barkeep_service_last_run_success gauge\n'
    printf 'barkeep_service_last_run_success{service="ingest"} %s\n' "$ingest_last_ok"
    printf 'barkeep_service_last_run_success{service="backup"} %s\n' "$backup_last_ok"

    printf '# HELP barkeep_service_last_success_timestamp_seconds Unix time of the last successful service run.\n'
    printf '# TYPE barkeep_service_last_success_timestamp_seconds gauge\n'
    printf 'barkeep_service_last_success_timestamp_seconds{service="ingest"} %s\n' "$ingest_success"
    printf 'barkeep_service_last_success_timestamp_seconds{service="backup"} %s\n' "$backup_success"

    printf '# HELP barkeep_ingest_newest_business_date_timestamp_seconds Midnight timestamp of the newest loaded sales report.\n'
    printf '# TYPE barkeep_ingest_newest_business_date_timestamp_seconds gauge\n'
    printf 'barkeep_ingest_newest_business_date_timestamp_seconds %s\n' "$newest_business_date_epoch"

    printf '# HELP barkeep_backup_size_bytes Size of the newest backup dump, or 0 if none exists.\n'
    printf '# TYPE barkeep_backup_size_bytes gauge\n'
    printf 'barkeep_backup_size_bytes %s\n' "$backup_size"

    printf '# HELP barkeep_permissions_ok 1 if the service user can read and execute the checkout, else 0.\n'
    printf '# TYPE barkeep_permissions_ok gauge\n'
    printf 'barkeep_permissions_ok %s\n' "$permissions"

    printf '# HELP barkeep_db_healthy 1 if the barkeep db container is running/healthy, else 0.\n'
    printf '# TYPE barkeep_db_healthy gauge\n'
    printf 'barkeep_db_healthy %s\n' "$db_healthy"
} >"$workdir/barkeep.prom"

install -d -m 0755 "$out_dir"
install -m 0644 "$workdir/barkeep.prom" "$out_file"
