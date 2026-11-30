"""Unit tests for the standalone scripts/sync_databases.py synchronization tool."""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import io
import json
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from sur_en_precios.config import read_config

SCRIPT_PATH = Path(__file__).resolve().parents[3] / "scripts" / "sync_databases.py"


def _load_sync_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_databases", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["sync_databases"] = module
    spec.loader.exec_module(module)
    return module


sync_mod = _load_sync_module()


def _create_public_db(
    path: Path,
    *,
    articles: int = 100,
    stores: int = 10,
    prices: int = 200,
    metrics: int = 150,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(
            """
            CREATE TABLE articles (id INTEGER PRIMARY KEY, ean TEXT);
            CREATE TABLE points_of_sale (id INTEGER PRIMARY KEY, store_code TEXT);
            CREATE TABLE daily_prices (id INTEGER PRIMARY KEY, ean TEXT, price INTEGER);
            CREATE TABLE daily_product_metrics (id INTEGER PRIMARY KEY, ean TEXT, ref_price INTEGER);
            """
        )
        conn.executemany(
            "INSERT INTO articles (ean) VALUES (?)",
            [(f"779000{i:07d}",) for i in range(articles)],
        )
        conn.executemany(
            "INSERT INTO points_of_sale (store_code) VALUES (?)",
            [(f"S{i}",) for i in range(stores)],
        )
        conn.executemany(
            "INSERT INTO daily_prices (ean, price) VALUES (?, ?)",
            [(f"779000{i:07d}", 1000 + i) for i in range(prices)],
        )
        conn.executemany(
            "INSERT INTO daily_product_metrics (ean, ref_price) VALUES (?, ?)",
            [(f"779000{i:07d}", 1000 + i) for i in range(metrics)],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _create_evolution_db(
    path: Path,
    *,
    baskets: int = 1,
    runs: int = 10,
    summaries: int = 40,
    items: int = 200,
    max_date: str = "2026-11-27",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(
            """
            CREATE TABLE evolution_baskets (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE evolution_runs (id INTEGER PRIMARY KEY, status TEXT);
            CREATE TABLE evolution_daily_summaries (id INTEGER PRIMARY KEY, price_date DATE);
            CREATE TABLE evolution_daily_items (id INTEGER PRIMARY KEY, ean TEXT);
            """
        )
        conn.executemany(
            "INSERT INTO evolution_baskets (name) VALUES (?)",
            [(f"Basket {i}",) for i in range(baskets)],
        )
        conn.executemany(
            "INSERT INTO evolution_runs (status) VALUES (?)",
            [("SUCCESS",) for _ in range(runs)],
        )
        conn.executemany(
            "INSERT INTO evolution_daily_summaries (price_date) VALUES (?)",
            [(max_date,) for _ in range(summaries)],
        )
        conn.executemany(
            "INSERT INTO evolution_daily_items (ean) VALUES (?)",
            [(f"779{i}",) for i in range(items)],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _make_probe(
    *,
    machine_id: str = "remote-machine-id-9999",
    hostname: str = "ingestion-server",
    resolved_workdir: str = "/home/danielwaltherberns/Info/sur_en_precios",
    workdir_exists: bool = True,
    active_writers: tuple[dict[str, Any], ...] = (),
    databases: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
) -> Any:
    return sync_mod.RemoteProbeResult(
        machine_id=machine_id,
        hostname=hostname,
        resolved_workdir=resolved_workdir,
        workdir_exists=workdir_exists,
        active_writers=active_writers,
        databases=databases or {},
        files=files or {},
    )


def test_bootstrap_creates_valid_safe_config_without_overwriting_existing(
    tmp_path: Path,
) -> None:
    workdir = tmp_path / "fresh_workdir"

    bootstrapped = sync_mod.ensure_local_workdir_bootstrapped(workdir, dry_run=False)
    assert bootstrapped is True
    assert (workdir / "config.yaml").is_file()
    assert (workdir / "data" / "baskets").is_dir()
    assert (workdir / "reports").is_dir()

    # Verify the generated YAML parses cleanly with sur_en_precios.config.read_config
    cfg = read_config(workdir_override=workdir, should_create_override=False)
    assert cfg.get_sync_settings().sync_to_web is False
    assert cfg.get_sync_settings().api_token == ""
    assert cfg.get_evolution_settings().auto_evaluate_daily is False

    # Existing config.yaml must never be overwritten
    custom_marker = "# custom local config\n"
    (workdir / "config.yaml").write_text(
        custom_marker + (workdir / "config.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    bootstrapped_again = sync_mod.ensure_local_workdir_bootstrapped(
        workdir, dry_run=False
    )
    assert bootstrapped_again is False
    assert (
        (workdir / "config.yaml").read_text(encoding="utf-8").startswith(custom_marker)
    )


def test_self_sync_guard_blocks_matching_machine_id_and_localhost(
    tmp_path: Path,
) -> None:
    cfg = sync_mod.SyncConfig(
        source="danielwaltherberns@100.124.218.2",
        remote_workdir="~/Info/sur_en_precios",
        local_workdir=tmp_path,
    )
    same_probe = _make_probe(machine_id="abc123456789")
    with pytest.raises(sync_mod.SafetyGuardError, match="Self-sync guard"):
        sync_mod.assert_not_self_sync(
            cfg, same_probe, local_machine_id="abc123456789", local_hostname="host-a"
        )

    localhost_cfg = sync_mod.SyncConfig(
        source="user@127.0.0.1",
        remote_workdir="~/Info/sur_en_precios",
        local_workdir=tmp_path,
    )
    other_probe = _make_probe(machine_id="remote-id")
    with pytest.raises(sync_mod.SafetyGuardError, match="Self-sync guard"):
        sync_mod.assert_not_self_sync(
            localhost_cfg,
            other_probe,
            local_machine_id="local-id",
            local_hostname="host-a",
        )

    # Distinct machine + non-local IP passes cleanly
    sync_mod.assert_not_self_sync(
        cfg,
        other_probe,
        local_machine_id="local-id",
        local_hostname="host-a",
    )


def test_catalog_slots_guard_blocks_by_default_and_clears_with_flag(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    state_file = data_dir / "catalog_state.json"
    meta_file = data_dir / "catalog_meta.json"
    red_slot = data_dir / "public_red.sqlite"
    state_file.write_text(json.dumps({"active_slot": "red"}), encoding="utf-8")
    meta_file.write_text(json.dumps({"active_slot": "red"}), encoding="utf-8")
    red_slot.write_bytes(b"placeholder")

    with pytest.raises(sync_mod.SafetyGuardError, match="--clear-slots"):
        sync_mod.check_or_clear_catalog_slots(
            data_dir, clear_slots=False, dry_run=False
        )
    assert state_file.exists()

    sync_mod.check_or_clear_catalog_slots(data_dir, clear_slots=True, dry_run=False)
    assert not state_file.exists()
    assert not meta_file.exists()
    # Physical slot file is left intact so users can reclaim manually
    assert red_slot.exists()


def test_sqlite_validation_and_shrink_guards(tmp_path: Path) -> None:
    # 1. Invalid magic header fails
    bogus = tmp_path / "bogus.sqlite"
    bogus.write_bytes(b"not a sqlite database at all")
    with pytest.raises(sync_mod.SafetyGuardError, match="not a valid SQLite 3"):
        sync_mod.inspect_sqlite_database(bogus, sync_mod.PUBLIC_DB_NAME)

    # 2. Public DB empty core table fails unless --force
    existing_public = _create_public_db(
        tmp_path / "local_public.sqlite", articles=100, prices=200, metrics=150
    )
    empty_metrics_candidate = _create_public_db(
        tmp_path / "empty_metrics.sqlite", articles=100, prices=200, metrics=0
    )
    metrics_zero = sync_mod.inspect_sqlite_database(
        empty_metrics_candidate, sync_mod.PUBLIC_DB_NAME
    )
    with pytest.raises(sync_mod.SafetyGuardError, match="zero rows"):
        sync_mod.validate_candidate_against_local(
            db_name=sync_mod.PUBLIC_DB_NAME,
            candidate_metrics=metrics_zero,
            existing_local_path=existing_public,
            force=False,
        )

    # 3. Public DB >50% shrink fails, but normal 20% dip passes
    shrunk_public = _create_public_db(
        tmp_path / "shrunk_public.sqlite", articles=100, prices=50, metrics=150
    )
    shrunk_metrics = sync_mod.inspect_sqlite_database(
        shrunk_public, sync_mod.PUBLIC_DB_NAME
    )
    with pytest.raises(sync_mod.SafetyGuardError, match="Shrink guard"):
        sync_mod.validate_candidate_against_local(
            db_name=sync_mod.PUBLIC_DB_NAME,
            candidate_metrics=shrunk_metrics,
            existing_local_path=existing_public,
            force=False,
        )
    # Overridable with --force
    sync_mod.validate_candidate_against_local(
        db_name=sync_mod.PUBLIC_DB_NAME,
        candidate_metrics=shrunk_metrics,
        existing_local_path=existing_public,
        force=True,
    )

    normal_dip_public = _create_public_db(
        tmp_path / "normal_dip.sqlite", articles=95, prices=170, metrics=130
    )
    normal_dip_metrics = sync_mod.inspect_sqlite_database(
        normal_dip_public, sync_mod.PUBLIC_DB_NAME
    )
    sync_mod.validate_candidate_against_local(
        db_name=sync_mod.PUBLIC_DB_NAME,
        candidate_metrics=normal_dip_metrics,
        existing_local_path=existing_public,
        force=False,
    )

    # 4. Evolution DB monotonic row and date regression guards
    existing_evo = _create_evolution_db(
        tmp_path / "local_evo.sqlite",
        runs=10,
        summaries=40,
        items=200,
        max_date="2026-11-27",
    )
    smaller_evo = _create_evolution_db(
        tmp_path / "smaller_evo.sqlite",
        runs=9,
        summaries=40,
        items=200,
        max_date="2026-11-27",
    )
    with pytest.raises(sync_mod.SafetyGuardError, match="Historical shrink guard"):
        sync_mod.validate_candidate_against_local(
            db_name=sync_mod.EVOLUTION_DB_NAME,
            candidate_metrics=sync_mod.inspect_sqlite_database(
                smaller_evo, sync_mod.EVOLUTION_DB_NAME
            ),
            existing_local_path=existing_evo,
            force=False,
        )

    older_date_evo = _create_evolution_db(
        tmp_path / "older_date_evo.sqlite",
        runs=10,
        summaries=40,
        items=200,
        max_date="2026-11-25",
    )
    with pytest.raises(sync_mod.SafetyGuardError, match="date regression guard"):
        sync_mod.validate_candidate_against_local(
            db_name=sync_mod.EVOLUTION_DB_NAME,
            candidate_metrics=sync_mod.inspect_sqlite_database(
                older_date_evo, sync_mod.EVOLUTION_DB_NAME
            ),
            existing_local_path=existing_evo,
            force=False,
        )

    # 5. Corrupt local DB heals cleanly instead of blocking replacement
    corrupt_local = tmp_path / "corrupt_local.sqlite"
    corrupt_local.write_bytes(b"corrupted bytes")
    sync_mod.validate_candidate_against_local(
        db_name=sync_mod.PUBLIC_DB_NAME,
        candidate_metrics=normal_dip_metrics,
        existing_local_path=corrupt_local,
        force=False,
    )


def test_local_wal_safety_backup_swap_and_rollback(tmp_path: Path) -> None:
    workdir = tmp_path / "workdir"
    data_dir = workdir / "data"
    old_public = _create_public_db(data_dir / "public.sqlite", articles=50)
    new_staged = _create_public_db(data_dir / ".public.sqlite.sync.tmp", articles=80)
    backup_path = data_dir / "public.sqlite.bak"

    # Non-empty WAL blocks install unless --force
    wal_path = data_dir / "public.sqlite-wal"
    shm_path = data_dir / "public.sqlite-shm"
    wal_path.write_bytes(b"uncommitted-wal-frames")
    shm_path.write_bytes(b"shm-data")

    with pytest.raises(sync_mod.SafetyGuardError, match="non-empty WAL"):
        sync_mod.atomic_install_database(
            staged_path=new_staged,
            target_path=old_public,
            backup_path=backup_path,
            force=False,
        )

    # Empty WAL + SHM are safe and get cleaned up on swap
    wal_path.write_bytes(b"")
    old_inode = old_public.stat().st_ino
    sync_mod.atomic_install_database(
        staged_path=new_staged,
        target_path=old_public,
        backup_path=backup_path,
        force=False,
    )

    assert not wal_path.exists()
    assert not shm_path.exists()
    assert backup_path.is_file()
    # Zero-gap hardlink backup keeps old inode while live DB gets new inode
    assert backup_path.stat().st_ino == old_inode
    assert old_public.stat().st_ino != old_inode
    assert (
        sync_mod.inspect_sqlite_database(
            old_public, sync_mod.PUBLIC_DB_NAME
        ).table_counts["articles"]
        == 80
    )

    # Rollback atomically restores the 50-article backup
    restored = sync_mod.run_rollback(
        workdir=workdir, db_selection="public", dry_run=False, force=False
    )
    assert restored == ("public.sqlite",)
    assert (
        sync_mod.inspect_sqlite_database(
            old_public, sync_mod.PUBLIC_DB_NAME
        ).table_counts["articles"]
        == 50
    )
    assert (data_dir / "public.sqlite.pre-rollback").is_file()


def test_aux_path_safety_and_additive_diff(tmp_path: Path) -> None:
    assert sync_mod.is_safe_aux_relpath("data/baskets/canasta_1.yaml") is True
    assert sync_mod.is_safe_aux_relpath("reports/evolution_latest.html") is True
    assert sync_mod.is_safe_aux_relpath("reports/2026/sub.html") is True

    for unsafe in (
        "",
        "/etc/passwd",
        "../secret.yaml",
        "data/baskets/../../config.yaml",
        "config.yaml",
        "data/user_data.sqlite",
        "data/raw/sepa.zip",
        "reports/bad\x00name.html",
    ):
        assert sync_mod.is_safe_aux_relpath(unsafe) is False

    # Existing identical file is skipped; local-only extra file is untouched
    baskets_dir = tmp_path / "data" / "baskets"
    baskets_dir.mkdir(parents=True)
    same_file = baskets_dir / "canasta_1.yaml"
    same_content = b"name: Canasta 1\n"
    same_file.write_bytes(same_content)
    local_only = baskets_dir / "mi_canasta_local.yaml"
    local_only.write_bytes(b"name: Custom Local\n")

    remote_files = {
        "data/baskets/canasta_1.yaml": sync_mod.RemoteFileInfo(
            relpath="data/baskets/canasta_1.yaml",
            size=len(same_content),
            mtime_ns=123,
            sha256=hashlib.sha256(same_content).hexdigest(),
        ),
        "reports/evolution_latest.html": sync_mod.RemoteFileInfo(
            relpath="reports/evolution_latest.html",
            size=12,
            mtime_ns=456,
            sha256=hashlib.sha256(b"<html></html>").hexdigest(),
        ),
    }

    changed, skipped = sync_mod.compute_changed_aux_files(tmp_path, remote_files)
    assert skipped == 1
    assert [f.relpath for f in changed] == ["reports/evolution_latest.html"]
    assert local_only.exists()


def test_ssh_failure_classification_and_allow_offline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    hostkey_err = sync_mod.classify_ssh_failure(
        255, "Host key verification failed.\n", "user@100.124.218.2"
    )
    assert isinstance(hostkey_err, sync_mod.SafetyGuardError)

    auth_err = sync_mod.classify_ssh_failure(
        255, "Permission denied (publickey).\n", "user@100.124.218.2"
    )
    assert type(auth_err) is sync_mod.SyncError

    offline_err = sync_mod.classify_ssh_failure(
        255,
        "ssh: connect to host 100.124.218.2 port 22: Connection timed out\n",
        "user@100.124.218.2",
    )
    assert isinstance(offline_err, sync_mod.OfflineOrSshError)

    def _raise_offline(_cfg: Any) -> Any:
        raise sync_mod.OfflineOrSshError("host unreachable")

    monkeypatch.setattr(sync_mod, "run_sync", _raise_offline)
    assert (
        sync_mod.main(["--workdir", str(tmp_path), "--quiet"])
        == sync_mod.EXIT_OFFLINE_OR_BUSY
    )
    assert (
        sync_mod.main(["--workdir", str(tmp_path), "--allow-offline", "--quiet"])
        == sync_mod.EXIT_OK
    )

    def _raise_hostkey(_cfg: Any) -> Any:
        raise sync_mod.SafetyGuardError("Host key verification failed")

    monkeypatch.setattr(sync_mod, "run_sync", _raise_hostkey)
    # --allow-offline must NEVER silence a host-key / safety error
    assert (
        sync_mod.main(["--workdir", str(tmp_path), "--allow-offline", "--quiet"])
        == sync_mod.EXIT_SAFETY_ERROR
    )


def test_flock_single_instance_lock_prevents_concurrent_runs(tmp_path: Path) -> None:
    with (
        sync_mod.acquire_sync_lock(tmp_path),
        pytest.raises(sync_mod.LockError, match="already running"),
        sync_mod.acquire_sync_lock(tmp_path),
    ):
        pass


def test_wait_until_remote_idle_polls_then_succeeds_or_times_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg = sync_mod.SyncConfig(
        source="user@100.124.218.2",
        remote_workdir="~/Info/sur_en_precios",
        local_workdir=tmp_path,
        wait_busy_seconds=60,
        wait_busy_interval=1,
    )
    busy_probe = _make_probe(
        active_writers=(
            {"pid": 4242, "cmdline": "python -m sur_en_precios.tools.run_daily_update"},
        )
    )
    idle_probe = _make_probe(active_writers=())
    probes = iter([busy_probe, idle_probe])

    monkeypatch.setattr(
        sync_mod, "probe_remote_host", lambda _c, include_files=True: next(probes)
    )
    monkeypatch.setattr(sync_mod.time, "sleep", lambda _s: None)

    result = sync_mod.wait_until_remote_idle(cfg)
    assert result.active_writers == ()

    # Zero wait timeout fails immediately with RemoteBusyError
    fast_fail_cfg = sync_mod.SyncConfig(
        source="user@100.124.218.2",
        remote_workdir="~/Info/sur_en_precios",
        local_workdir=tmp_path,
        wait_busy_seconds=0,
        wait_busy_interval=1,
    )
    monkeypatch.setattr(
        sync_mod, "probe_remote_host", lambda _c, include_files=True: busy_probe
    )
    with pytest.raises(sync_mod.RemoteBusyError, match="4242"):
        sync_mod.wait_until_remote_idle(fast_fail_cfg)


def test_end_to_end_run_sync_and_skip_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Prepare fake remote files on disk to serve through mocked SSH stream helpers
    remote_dir = tmp_path / "remote_host"
    remote_pub = _create_public_db(
        remote_dir / "data" / "public.sqlite", articles=120, prices=300, metrics=200
    )
    remote_evo = _create_evolution_db(
        remote_dir / "data" / "evolution.sqlite", runs=15, summaries=60, items=300
    )
    remote_basket = remote_dir / "data" / "baskets" / "canasta_1.yaml"
    remote_basket.parent.mkdir(parents=True, exist_ok=True)
    remote_basket.write_text("name: Canasta 1\n", encoding="utf-8")
    remote_report = remote_dir / "reports" / "evolution_latest.html"
    remote_report.parent.mkdir(parents=True, exist_ok=True)
    remote_report.write_text("<html><body>Report</body></html>", encoding="utf-8")

    local_dir = tmp_path / "target_host"
    (local_dir / "data").mkdir(parents=True)
    # Pre-existing local files that MUST remain untouched
    local_user_db = local_dir / "data" / "user_data.sqlite"
    local_user_db.write_bytes(b"local-user-data-untouched")
    local_extra_basket = local_dir / "data" / "baskets" / "custom_local.yaml"
    local_extra_basket.parent.mkdir(parents=True, exist_ok=True)
    local_extra_basket.write_text("name: Local Only\n", encoding="utf-8")

    pub_stat = remote_pub.stat()
    evo_stat = remote_evo.stat()
    b_bytes = remote_basket.read_bytes()
    r_bytes = remote_report.read_bytes()

    probe = _make_probe(
        machine_id="remote-unique-id",
        resolved_workdir=str(remote_dir),
        databases={
            "public.sqlite": sync_mod.RemoteDbInfo(
                name="public.sqlite",
                exists=True,
                size=pub_stat.st_size,
                mtime_ns=pub_stat.st_mtime_ns,
                has_journal=False,
                has_wal=False,
                wal_size=0,
            ),
            "evolution.sqlite": sync_mod.RemoteDbInfo(
                name="evolution.sqlite",
                exists=True,
                size=evo_stat.st_size,
                mtime_ns=evo_stat.st_mtime_ns,
                has_journal=False,
                has_wal=False,
                wal_size=0,
            ),
        },
        files={
            "data/baskets/canasta_1.yaml": sync_mod.RemoteFileInfo(
                relpath="data/baskets/canasta_1.yaml",
                size=len(b_bytes),
                mtime_ns=remote_basket.stat().st_mtime_ns,
                sha256=hashlib.sha256(b_bytes).hexdigest(),
            ),
            "reports/evolution_latest.html": sync_mod.RemoteFileInfo(
                relpath="reports/evolution_latest.html",
                size=len(r_bytes),
                mtime_ns=remote_report.stat().st_mtime_ns,
                sha256=hashlib.sha256(r_bytes).hexdigest(),
            ),
        },
    )

    monkeypatch.setattr(
        sync_mod, "probe_remote_host", lambda _c, include_files=True: probe
    )
    monkeypatch.setattr(sync_mod, "read_local_machine_id", lambda: "local-unique-id")

    class _FakePopen:
        def __init__(self, stdout_bytes: bytes, returncode: int = 0) -> None:
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(stdout_bytes)
            self.stderr = io.BytesIO(b"")
            self.returncode = returncode

        def wait(self) -> int:
            return self.returncode

        def poll(self) -> int:
            return self.returncode

        def kill(self) -> None:
            pass

    def _fake_popen(cmd: list[str], **_kwargs: Any) -> _FakePopen:
        remote_cmd = cmd[-1]
        if "tarfile" in remote_cmd:
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                tar.add(remote_basket, arcname="data/baskets/canasta_1.yaml")
                tar.add(remote_report, arcname="reports/evolution_latest.html")
            return _FakePopen(buf.getvalue())

        # Backup stream command: python3 - <path>
        db_file = remote_pub if "public.sqlite" in remote_cmd else remote_evo
        raw_bytes = db_file.read_bytes()
        header = (
            json.dumps(
                {
                    "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "size": len(raw_bytes),
                }
            )
            + "\n"
        ).encode("utf-8")
        return _FakePopen(header + gzip.compress(raw_bytes))

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)

    cfg = sync_mod.SyncConfig(
        source="danielwaltherberns@100.124.218.2",
        remote_workdir=str(remote_dir),
        local_workdir=local_dir,
    )

    # First sync pulls both DBs + both aux files and bootstraps safe config.yaml
    summary1 = sync_mod.run_sync(cfg)
    assert summary1.updated_dbs == ("public.sqlite", "evolution.sqlite")
    assert summary1.skipped_dbs == ()
    assert set(summary1.updated_files) == {
        "data/baskets/canasta_1.yaml",
        "reports/evolution_latest.html",
    }
    assert summary1.bootstrapped_config is True
    assert (local_dir / "data" / "public.sqlite").is_file()
    assert (local_dir / "data" / "evolution.sqlite").is_file()
    assert local_user_db.read_bytes() == b"local-user-data-untouched"
    assert local_extra_basket.read_text(encoding="utf-8") == "name: Local Only\n"

    # Second sync detects unchanged remote & local state and skips everything
    summary2 = sync_mod.run_sync(cfg)
    assert summary2.updated_dbs == ()
    assert summary2.skipped_dbs == ("public.sqlite", "evolution.sqlite")
    assert summary2.updated_files == ()
    assert summary2.skipped_files == 2
