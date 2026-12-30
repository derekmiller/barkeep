from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"


def _run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(args, text=True, capture_output=True, env=merged, check=False)


def _make_repo(root: Path) -> Path:
    repo = root / "barkeep"
    for directory in ("src", "sql", "scripts", "deploy", "docs"):
        (repo / directory).mkdir(parents=True)
    for name in ("Dockerfile", ".dockerignore", "pyproject.toml", "compose.yaml"):
        (repo / name).write_text("")
    (repo / "deploy" / "compose.n8n.lan.yaml").write_text("")
    (repo / "src" / "module.py").write_text("")
    (repo / "sql" / "001.sql").write_text("")
    (repo / "docs" / "README.md").write_text("")
    for script in (
        "compose.sh",
        "backup.sh",
        "check-runtime-permissions.sh",
        "record-service-status.sh",
        "health-metrics.sh",
    ):
        path = repo / "scripts" / script
        path.write_text("#!/usr/bin/env bash\n")
        path.chmod(0o755)
    return repo


def test_record_service_status_tracks_last_and_last_success(tmp_path: Path) -> None:
    state = tmp_path / "state"
    env = {"BARKEEP_STATE_DIR": str(state)}

    ok = _run(
        ["bash", str(SCRIPTS / "record-service-status.sh"), "ingest"],
        env | {"SERVICE_RESULT": "success", "EXIT_STATUS": "0"},
    )
    assert ok.returncode == 0, ok.stderr
    last = (state / "status" / "ingest.last").read_text()
    assert "service_result=success" in last
    assert (state / "status" / "ingest.last_success").exists()

    failed = _run(
        ["bash", str(SCRIPTS / "record-service-status.sh"), "ingest"],
        env | {"SERVICE_RESULT": "exit-code", "EXIT_STATUS": "1"},
    )
    assert failed.returncode == 0, failed.stderr
    last = (state / "status" / "ingest.last").read_text()
    assert "service_result=exit-code" in last
    assert "timestamp=" in last
    # A failed attempt must not move the last-success timestamp forward.
    assert (state / "status" / "ingest.last_success").exists()


def test_check_runtime_permissions_catches_non_executable_script(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    check = repo / "scripts" / "check-runtime-permissions.sh"
    check.write_text((SCRIPTS / "check-runtime-permissions.sh").read_text())
    check.chmod(0o755)

    ok = _run(["bash", str(check)], {"BARKEEP_REPO_DIR": str(repo)})
    assert ok.returncode == 0, ok.stderr

    (repo / "scripts" / "compose.sh").chmod(0o644)
    bad = _run(["bash", str(check)], {"BARKEEP_REPO_DIR": str(repo)})
    assert bad.returncode != 0
    assert "not executable" in bad.stderr

    (repo / "scripts" / "compose.sh").unlink()
    missing = _run(["bash", str(check)], {"BARKEEP_REPO_DIR": str(repo)})
    assert missing.returncode != 0
    assert "missing required file: scripts/compose.sh" in missing.stderr


def test_health_metrics_writes_expected_prometheus_text(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / "scripts" / "check-runtime-permissions.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
    (repo / "scripts" / "compose.sh").write_text(
        "#!/usr/bin/env bash\n"
        'case " $* " in\n'
        '  *" ps -q db "*) echo db-container-id ;;\n'
        '  *" exec -T db "*) echo 2026-12-28 ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n"
    )
    (repo / "scripts" / "compose.sh").chmod(0o755)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    systemctl = bin_dir / "systemctl"
    systemctl.write_text(
        "#!/usr/bin/env bash\n"
        'if [[ "$1" == "is-failed" && "$2" == "--quiet" && "$3" == "barkeep-ingest.service" ]]; then\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    systemctl.chmod(0o755)
    docker = bin_dir / "docker"
    docker.write_text("#!/usr/bin/env bash\necho healthy\n")
    docker.chmod(0o755)

    state = tmp_path / "state"
    status_dir = state / "status"
    status_dir.mkdir(parents=True)
    (status_dir / "ingest.last").write_text(
        "timestamp=1700000000\nservice_result=exit-code\nexit_code=exited\nexit_status=1\n"
    )
    (status_dir / "ingest.last_success").write_text("timestamp=1699990000\n")
    (status_dir / "backup.last").write_text(
        "timestamp=1700000100\nservice_result=success\nexit_code=exited\nexit_status=0\n"
    )
    (status_dir / "backup.last_success").write_text("timestamp=1700000100\n")

    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    (backup_dir / "barkeep-2026-12-29T033000Z.sql.gz").write_bytes(b"x" * 1234)

    out_dir = tmp_path / "textfile"
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "BARKEEP_REPO_DIR": str(repo),
        "BARKEEP_STATE_DIR": str(state),
        "BARKEEP_BACKUP_DIR": str(backup_dir),
        "STATUS_TEXTFILE_DIR": str(out_dir),
    }
    result = _run(["bash", str(SCRIPTS / "health-metrics.sh")], env)
    assert result.returncode == 0, result.stderr

    prom = (out_dir / "barkeep.prom").read_text()
    assert 'barkeep_unit_failed{unit="barkeep-ingest.service"} 1' in prom
    assert 'barkeep_unit_failed{unit="barkeep-backup.service"} 0' in prom
    assert 'barkeep_service_last_run_success{service="ingest"} 0' in prom
    assert 'barkeep_service_last_run_success{service="backup"} 1' in prom
    assert 'barkeep_service_last_success_timestamp_seconds{service="ingest"} 1699990000' in prom
    assert 'barkeep_service_last_success_timestamp_seconds{service="backup"} 1700000100' in prom
    assert "barkeep_ingest_newest_business_date_timestamp_seconds " in prom
    assert "barkeep_ingest_newest_business_date_timestamp_seconds 0" not in prom
    assert "barkeep_backup_size_bytes 1234" in prom
    assert "barkeep_permissions_ok 1" in prom
    assert "barkeep_db_healthy 1" in prom
    assert "barkeep_health_last_run_timestamp_seconds " in prom


def _fake_health_env(
    tmp_path: Path, *, db_state: str = "healthy", fake_now: str | None = None
) -> tuple[dict[str, str], Path]:
    repo = _make_repo(tmp_path)
    (repo / "scripts" / "check-runtime-permissions.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
    (repo / "scripts" / "compose.sh").write_text(
        "#!/usr/bin/env bash\n"
        'case " $* " in\n'
        '  *" ps -q db "*) echo db-container-id ;;\n'
        '  *" exec -T db "*) echo "${FAKE_NEWEST-2026-12-28}" ;;\n'
        "  *) exit 0 ;;\n"
        "esac\n"
    )
    (repo / "scripts" / "compose.sh").chmod(0o755)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    systemctl = bin_dir / "systemctl"
    systemctl.write_text("#!/usr/bin/env bash\nexit 1\n")
    systemctl.chmod(0o755)
    docker = bin_dir / "docker"
    docker.write_text(f"#!/usr/bin/env bash\necho {db_state}\n")
    docker.chmod(0o755)
    if fake_now is not None:
        now_epoch = int(time.mktime(time.strptime(fake_now, "%Y-%m-%d %H:%M")))
        real_date = shutil.which("date")
        assert real_date is not None
        fake_date = bin_dir / "date"
        fake_date.write_text(
            "#!/usr/bin/env bash\n"
            'if [[ "$1" == "+%s" ]]; then\n'
            f"  echo {now_epoch}\n"
            "  exit 0\n"
            "fi\n"
            f'exec "{real_date}" "$@"\n'
        )
        fake_date.chmod(0o755)

    out_dir = tmp_path / "textfile"
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "BARKEEP_REPO_DIR": str(repo),
        "BARKEEP_STATE_DIR": str(tmp_path / "state"),
        "BARKEEP_BACKUP_DIR": str(tmp_path / "backups"),
        "STATUS_TEXTFILE_DIR": str(out_dir),
    }
    return env, out_dir


def test_health_metrics_omits_unrecorded_service_status(tmp_path: Path) -> None:
    env, out_dir = _fake_health_env(tmp_path)
    result = _run(["bash", str(SCRIPTS / "health-metrics.sh")], env)
    assert result.returncode == 0, result.stderr
    prom = (out_dir / "barkeep.prom").read_text()
    assert "barkeep_service_last_run_success{" not in prom
    assert "barkeep_service_last_run_timestamp_seconds{" not in prom
    assert "barkeep_service_last_success_timestamp_seconds{" not in prom
    assert "barkeep_ingest_newest_business_date_timestamp_seconds 0" not in prom


def test_health_metrics_uses_nan_when_database_is_unhealthy(tmp_path: Path) -> None:
    env, out_dir = _fake_health_env(tmp_path, db_state="unhealthy")
    result = _run(["bash", str(SCRIPTS / "health-metrics.sh")], env)
    assert result.returncode == 0, result.stderr
    prom = (out_dir / "barkeep.prom").read_text()
    assert "barkeep_db_healthy 0" in prom
    assert "barkeep_ingest_newest_business_date_timestamp_seconds NaN" in prom
    assert "barkeep_ingest_report_overdue NaN" in prom


def _overdue_prom(
    tmp_path: Path, *, fake_now: str, newest: str, db_state: str = "healthy"
) -> str:
    env, out_dir = _fake_health_env(tmp_path, db_state=db_state, fake_now=fake_now)
    env["FAKE_NEWEST"] = newest
    result = _run(["bash", str(SCRIPTS / "health-metrics.sh")], env)
    assert result.returncode == 0, result.stderr
    return (out_dir / "barkeep.prom").read_text()


def test_report_not_overdue_before_cutoff_even_with_old_data(tmp_path: Path) -> None:
    prom = _overdue_prom(tmp_path, fake_now="2026-12-29 08:00", newest="2026-12-27")
    assert "barkeep_ingest_report_overdue 0" in prom


def test_report_not_overdue_at_cutoff_with_expected_business_date(tmp_path: Path) -> None:
    prom = _overdue_prom(tmp_path, fake_now="2026-12-29 09:30", newest="2026-12-28")
    assert "barkeep_ingest_report_overdue 0" in prom
    expected_epoch = int(time.mktime(time.strptime("2026-12-28 00:00", "%Y-%m-%d %H:%M")))
    assert (
        f"barkeep_ingest_expected_business_date_timestamp_seconds {expected_epoch}" in prom
    )


def test_report_overdue_after_cutoff_when_yesterdays_report_is_missing(
    tmp_path: Path,
) -> None:
    prom = _overdue_prom(tmp_path, fake_now="2026-12-29 09:30", newest="2026-12-27")
    assert "barkeep_ingest_report_overdue 1" in prom


def test_report_overdue_after_cutoff_when_no_reports_are_loaded(tmp_path: Path) -> None:
    prom = _overdue_prom(tmp_path, fake_now="2026-12-29 09:31", newest="")
    assert "barkeep_ingest_newest_business_date_timestamp_seconds 0" in prom
    assert "barkeep_ingest_report_overdue 1" in prom
