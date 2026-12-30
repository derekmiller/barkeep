#!/usr/bin/env bash
#
# Verify the service user can read and execute everything production needs.
#
# Run as barkeep from the systemd units (ExecStartPre) and the health timer. A
# restrictive-umask git pull can leave scripts mode 700 or a Compose override
# mode 600 owned by another user; without this check the failure only appears
# as an opaque 203/EXEC or Compose "permission denied" at timer time.
#
set -euo pipefail

repo_dir="${BARKEEP_REPO_DIR:-/opt/barkeep}"
fail=0

problem() {
    printf 'permission check failed: %s\n' "$1" >&2
    fail=1
}

required_files=(
    Dockerfile
    .dockerignore
    pyproject.toml
    compose.yaml
    deploy/compose.n8n.lan.yaml
    scripts/compose.sh
    scripts/backup.sh
    scripts/check-runtime-permissions.sh
    scripts/record-service-status.sh
    scripts/health-metrics.sh
)
if [[ -f "$repo_dir/.env" ]]; then
    required_files+=(.env)
fi

for rel in "${required_files[@]}"; do
    if [[ ! -f "$repo_dir/$rel" ]]; then
        problem "missing required file: $rel"
    elif [[ ! -r "$repo_dir/$rel" ]]; then
        problem "not readable by $(id -un): $rel"
    fi
done

for dir in src sql scripts deploy; do
    if [[ ! -d "$repo_dir/$dir" ]]; then
        problem "missing required directory: $dir"
    elif [[ ! -r "$repo_dir/$dir" || ! -x "$repo_dir/$dir" ]]; then
        problem "not readable/traversable by $(id -un): $dir/"
    fi
done

# Everything in these directories is read by the image build context or by the
# host-side wrappers. tests/ is excluded from the Docker build context.
for dir in src sql scripts deploy docs; do
    [[ -d "$repo_dir/$dir" ]] || continue
    while IFS= read -r -d '' file; do
        if [[ ! -r "$file" ]]; then
            problem "not readable by $(id -un): ${file#"$repo_dir"/}"
        fi
    done < <(find "$repo_dir/$dir" -type f -print0 2>/dev/null)
done

for script in "$repo_dir"/scripts/*.sh; do
    [[ -e "$script" ]] || continue
    if [[ ! -x "$script" ]]; then
        problem "not executable by $(id -un): ${script#"$repo_dir"/}"
    fi
done

if ((fail != 0)); then
    printf 'Fix ownership/modes so the service user can read the checkout and execute scripts/*.sh.\n' >&2
    exit 1
fi
