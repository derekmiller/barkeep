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
report_cutoff="${BARKEEP_REPORT_CUTOFF:-09:30}"
report_lag_days="${BARKEEP_REPORT_LAG_DAYS:-1}"

if [[ ! "$report_cutoff" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]]; then
    printf 'health-metrics: invalid BARKEEP_REPORT_CUTOFF (expected HH:MM): %s\n' "$report_cutoff" >&2
    exit 2
fi
if [[ ! "$report_lag_days" =~ ^[0-9]+$ ]]; then
    printf 'health-metrics: invalid BARKEEP_REPORT_LAG_DAYS (expected non-negative integer): %s\n' "$report_lag_days" >&2
    exit 2
fi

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

last_run_success() {
    local value
    value=$(read_field "$state_dir/$1.last" service_result || true)
    if [[ "$value" == "success" ]]; then
        printf '1'
    else
        printf '0'
    fi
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

# NaN means unknown (database unavailable or query failed), so the stale-data
# alert cannot fire as a misleading secondary symptom of BarkeepDbUnhealthy.
# A healthy database with no reports yet is a real 0 and does count as stale.
newest_business_date_epoch="NaN"
if [[ "$db_healthy" == "1" ]]; then
    if newest=$(bash "$repo_dir/scripts/compose.sh" exec -T db sh -c \
        'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT max(business_date) FROM core.report"' \
        2>/dev/null); then
        newest=$(printf '%s' "$newest" | tr -d '[:space:]')
        if [[ -z "$newest" ]]; then
            newest_business_date_epoch=0
        elif [[ "$newest" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
            epoch=$(date -d "$newest" +%s 2>/dev/null || true)
            if [[ "$epoch" =~ ^[0-9]+$ ]]; then
                newest_business_date_epoch=$epoch
            fi
        fi
    fi
fi

# The daily report arrives in the morning for the previous business day. After
# the cutoff, flag it as overdue when the newest loaded sales date is older than
# expected. Before the cutoff it is not yet due. Unknown DB state stays NaN so
# BarkeepDbUnhealthy is the alert, not a misleading "report not arrived".
today_date=$(date -d "@$now" +%F)
expected_business_date=$(date -d "$today_date - $report_lag_days days" +%F)
expected_business_date_epoch=$(date -d "$expected_business_date" +%s)
now_hhmm=$(date -d "@$now" +%H%M)
cutoff_hhmm="${report_cutoff/:/}"
report_overdue="NaN"
if [[ "$db_healthy" == "1" && "$newest_business_date_epoch" != "NaN" ]]; then
    if (( 10#$now_hhmm >= 10#$cutoff_hhmm )) &&
        (( newest_business_date_epoch < expected_business_date_epoch )); then
        report_overdue=1
    else
        report_overdue=0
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

# Emit service status only once the corresponding status file exists. Before
# the first run there is no recorded success, which must not look like "missed
# for 26 hours"; ExecStopPost creates these files from the first attempt on.
run_ts_lines=()
run_success_lines=()
success_lines=()
for service in ingest backup; do
    last_file="$state_dir/$service.last"
    if [[ -f "$last_file" ]]; then
        run_ts_lines+=("barkeep_service_last_run_timestamp_seconds{service=\"$service\"} $(read_timestamp "$last_file")")
        run_success_lines+=("barkeep_service_last_run_success{service=\"$service\"} $(last_run_success "$service")")
    fi
    success_file="$state_dir/$service.last_success"
    if [[ -f "$success_file" ]]; then
        success_ts=$(read_timestamp "$success_file")
        if [[ "$success_ts" != "0" ]]; then
            success_lines+=("barkeep_service_last_success_timestamp_seconds{service=\"$service\"} $success_ts")
        fi
    fi
done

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
    for line in "${run_ts_lines[@]}"; do
        printf '%s\n' "$line"
    done

    printf '# HELP barkeep_service_last_run_success 1 if the last service run succeeded, else 0.\n'
    printf '# TYPE barkeep_service_last_run_success gauge\n'
    for line in "${run_success_lines[@]}"; do
        printf '%s\n' "$line"
    done

    printf '# HELP barkeep_service_last_success_timestamp_seconds Unix time of the last successful service run.\n'
    printf '# TYPE barkeep_service_last_success_timestamp_seconds gauge\n'
    for line in "${success_lines[@]}"; do
        printf '%s\n' "$line"
    done

    printf '# HELP barkeep_ingest_newest_business_date_timestamp_seconds Midnight timestamp of the newest loaded sales report.\n'
    printf '# TYPE barkeep_ingest_newest_business_date_timestamp_seconds gauge\n'
    printf 'barkeep_ingest_newest_business_date_timestamp_seconds %s\n' "$newest_business_date_epoch"

    printf '# HELP barkeep_ingest_expected_business_date_timestamp_seconds Midnight timestamp of the expected newest sales business date.\n'
    printf '# TYPE barkeep_ingest_expected_business_date_timestamp_seconds gauge\n'
    printf 'barkeep_ingest_expected_business_date_timestamp_seconds %s\n' "$expected_business_date_epoch"

    printf '# HELP barkeep_ingest_report_overdue 1 after the daily cutoff if the expected business date is not loaded, else 0; NaN if database state is unknown.\n'
    printf '# TYPE barkeep_ingest_report_overdue gauge\n'
    printf 'barkeep_ingest_report_overdue %s\n' "$report_overdue"

    printf '# HELP barkeep_backup_size_bytes Size of the newest backup dump, or 0 if none exists.\n'
    printf '# TYPE barkeep_backup_size_bytes gauge\n'
    printf 'barkeep_backup_size_bytes %s\n' "$backup_size"

    printf '# HELP barkeep_permissions_ok 1 if the service user can read and execute the checkout, else 0.\n'
    printf '# TYPE barkeep_permissions_ok gauge\n'
    printf 'barkeep_permissions_ok %s\n' "$permissions"

    printf '# HELP barkeep_db_healthy 1 if the barkeep db container is running and healthy, else 0.\n'
    printf '# TYPE barkeep_db_healthy gauge\n'
    printf 'barkeep_db_healthy %s\n' "$db_healthy"
} >"$workdir/barkeep.prom"

install -d -m 0755 "$out_dir"
install -m 0644 "$workdir/barkeep.prom" "$out_file"
