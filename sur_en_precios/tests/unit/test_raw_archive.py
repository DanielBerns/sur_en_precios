"""Unit and integration tests for raw SEPA archiving, verification, and restoration."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from sur_en_precios.adapters.history_duckdb import discover_local_raw_dates
from sur_en_precios.adapters.raw_archive import (
    RawArchiveIntegrityError,
    TarGzRawArchiveAdapter,
    archive_path_for_date,
    sha256_path_for_archive,
)
from sur_en_precios.adapters.sepa_archive import ZipSepaDatasetAdapter
from sur_en_precios.adapters.storage import FileSystemStorageAdapter
from sur_en_precios.config import read_config
from sur_en_precios.tools import archive_raw, run_daily_update
from sur_en_precios.use_cases.archive_raw_data import ManageRawArchiveUseCase


def _make_sepa_raw_day(
    raw_dir: Path,
    price_date: date,
    *,
    with_extracted: bool = True,
    price_value: str = "1500.00",
) -> Path:
    """Creates a realistic SEPA daily raw folder with nested chain zip and optional extracted copy."""
    date_str = price_date.isoformat()
    day_dir = raw_dir / date_str
    day_dir.mkdir(parents=True, exist_ok=True)

    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w", compression=zipfile.ZIP_DEFLATED) as inner_zf:
        inner_zf.writestr(
            "comercio.csv",
            "id_comercio|id_bandera|comercio_bandera_nombre\n10|1|Super Sur\n",
        )
        inner_zf.writestr(
            "sucursales.csv",
            "id_comercio|id_bandera|id_sucursal|sucursales_provincia|sucursales_localidad|sucursales_nombre\n"
            "10|1|1|AR-U|TRELEW|Centro\n",
        )
        inner_zf.writestr(
            "productos.csv",
            "id_comercio|id_bandera|id_sucursal|id_producto|productos_descripcion|productos_precio_lista\n"
            f"10|1|1|7790001000011|YERBA MATE 1KG|{price_value}\n",
        )

    outer_zip = day_dir / f"sepa_{date_str}.zip"
    inner_name = f"{date_str}/sepa_1_comercio-sepa-10_{date_str}_09-00-00.zip"
    with zipfile.ZipFile(outer_zip, "w", compression=zipfile.ZIP_STORED) as outer_zf:
        outer_zf.writestr(inner_name, inner_buf.getvalue())

    if with_extracted:
        FileSystemStorageAdapter(raw_dir).extract_archive(outer_zip)

    return day_dir


def _init_test_workdir(
    tmp_path: Path,
    *,
    archive_dir: Path | None = None,
    auto_archive_older_than_days: int | None = None,
    require_history_ingested: bool = False,
) -> tuple[Path, Path, Path]:
    workdir = tmp_path / "workdir"
    workdir.mkdir(parents=True, exist_ok=True)
    resolved_archive = archive_dir or (tmp_path / "cold_archive")

    cfg_data = {
        "app": {"region": "AR-U"},
        "scraper": {"raw_storage_dir": "data/raw"},
        "history": {"history_dir": "data/history", "auto_extract_daily": False},
        "evolution": {"auto_evaluate_daily": False},
        "sync": {"sync_to_web": False},
        "raw_archive": {
            "archive_dir": str(resolved_archive),
            "auto_archive_older_than_days": auto_archive_older_than_days,
            "compress_level": 1,
            "require_history_ingested": require_history_ingested,
        },
    }
    (workdir / "config.yaml").write_text(
        yaml.safe_dump(cfg_data, sort_keys=False), encoding="utf-8"
    )
    raw_dir = workdir / "data" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    return workdir, raw_dir, resolved_archive


def test_raw_archive_config_defaults_and_resolution(tmp_path: Path) -> None:
    workdir = tmp_path / "wd_defaults"
    cfg = read_config(workdir_override=workdir, should_create_override=True)
    settings = cfg.get_raw_archive_settings()

    assert settings.archive_dir == "~/Archive/datasets/sur_en_precios/raw"
    assert settings.auto_archive_older_than_days is None
    assert settings.compress_level == 1
    assert settings.require_history_ingested is False
    assert (
        cfg.raw_archive_dir
        == (Path.home() / "Archive" / "datasets" / "sur_en_precios" / "raw").resolve()
    )

    # Relative archive_dir resolves inside workdir without eagerly creating it
    rel_workdir = tmp_path / "wd_rel"
    rel_workdir.mkdir()
    (rel_workdir / "config.yaml").write_text(
        "raw_archive:\n  archive_dir: data/raw_archive\n  auto_archive_older_than_days: 14\n",
        encoding="utf-8",
    )
    rel_cfg = read_config(workdir_override=rel_workdir, should_create_override=False)
    assert rel_cfg.raw_archive_dir == (rel_workdir / "data" / "raw_archive").resolve()
    assert not rel_cfg.raw_archive_dir.exists()
    assert rel_cfg.get_raw_archive_settings().auto_archive_older_than_days == 14

    # Invalid values fail Pydantic validation fast
    bad_workdir = tmp_path / "wd_bad"
    bad_workdir.mkdir()
    (bad_workdir / "config.yaml").write_text(
        "raw_archive:\n  auto_archive_older_than_days: 0\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid configuration format"):
        read_config(workdir_override=bad_workdir, should_create_override=False)


def test_archive_canonical_zip_deduplicates_extracted_and_restores_for_processing(
    tmp_path: Path,
) -> None:
    _, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    target = date(2026, 10, 1)
    day_dir = _make_sepa_raw_day(raw_dir, target, with_extracted=True)
    orig_zip_bytes = (day_dir / "sepa_2026-10-01.zip").read_bytes()

    adapter = TarGzRawArchiveAdapter()
    outcome = adapter.archive_date(raw_dir, archive_dir, target)

    assert outcome.status == "ARCHIVED"
    assert outcome.mode == "canonical_zip"
    assert outcome.removed_raw is True
    assert not day_dir.exists()

    expected_arch = archive_dir / "2026-10" / "sepa_raw_2026-10-01.tar.gz"
    expected_sha = archive_dir / "2026-10" / "sepa_raw_2026-10-01.tar.gz.sha256"
    assert outcome.archive_path == expected_arch
    assert expected_arch.is_file()
    assert expected_sha.is_file()

    # Sidecar matches GNU sha256sum format
    sidecar_txt = expected_sha.read_text(encoding="utf-8")
    digest_hex = hashlib.sha256(expected_arch.read_bytes()).hexdigest()
    assert sidecar_txt == f"{digest_hex}  sepa_raw_2026-10-01.tar.gz\n"

    # Tarball stores canonical zip + manifest ONLY (not redundant extracted folder)
    with tarfile.open(expected_arch, "r:gz") as tar:
        names = sorted(m.name for m in tar.getmembers() if m.isreg())
    assert names == ["2026-10-01/manifest.json", "2026-10-01/sepa_2026-10-01.zip"]

    # Verification passes
    verify_res = adapter.verify_date(archive_dir, target)
    assert verify_res.is_valid is True
    assert verify_res.sha256_ok is True
    assert verify_res.tar_ok is True
    assert verify_res.manifest_ok is True

    # While archived, raw_dir no longer exposes 2026-10-01
    assert discover_local_raw_dates(raw_dir) == []

    # Restore for further processing (default extract=True)
    restore_res = adapter.restore_date(raw_dir, archive_dir, target)
    assert restore_res.status == "RESTORED"
    assert restore_res.verified_sha256 is True
    assert restore_res.restored_dir == day_dir
    assert (day_dir / "sepa_2026-10-01.zip").read_bytes() == orig_zip_bytes
    assert not (day_dir / "manifest.json").exists()

    # Compatible with BOTH extract_chubut_history and run_etl
    local_raw = discover_local_raw_dates(raw_dir)
    assert local_raw == [(target, day_dir / "sepa_2026-10-01.zip")]

    sepa_adapter = ZipSepaDatasetAdapter()
    chains = sepa_adapter.list_chain_archives(day_dir)
    assert len(chains) == 1
    extracted_csv = sepa_adapter.extract_member(
        chains[0], "productos.csv", tmp_path / "etl_tmp"
    )
    assert "YERBA MATE 1KG|1500.00" in extracted_csv.read_text(encoding="utf-8")


def test_restore_no_extract_restores_zip_only(tmp_path: Path) -> None:
    _, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    target = date(2026, 10, 2)
    _make_sepa_raw_day(raw_dir, target, with_extracted=True)

    adapter = TarGzRawArchiveAdapter()
    adapter.archive_date(raw_dir, archive_dir, target)
    restore_res = adapter.restore_date(raw_dir, archive_dir, target, extract=False)

    assert restore_res.status == "RESTORED"
    assert (raw_dir / "2026-10-02" / "sepa_2026-10-02.zip").is_file()
    assert not (raw_dir / "2026-10-02" / "sepa_2026-10-02").exists()
    assert discover_local_raw_dates(raw_dir) == [
        (target, raw_dir / "2026-10-02" / "sepa_2026-10-02.zip")
    ]


def test_full_directory_fallback_preserves_extra_and_loose_files(
    tmp_path: Path,
) -> None:
    _, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    adapter = TarGzRawArchiveAdapter()

    # Case 1: Extra custom file inside extracted sepa_YYYY-MM-DD/ triggers lossless full_directory mode
    d1 = date(2026, 10, 3)
    dir1 = _make_sepa_raw_day(raw_dir, d1, with_extracted=True)
    extra_inside = dir1 / "sepa_2026-10-03" / "custom_note.txt"
    extra_inside.write_text("do-not-lose", encoding="utf-8")

    o1 = adapter.archive_date(raw_dir, archive_dir, d1)
    assert o1.status == "ARCHIVED"
    assert o1.mode == "full_directory"
    adapter.restore_date(raw_dir, archive_dir, d1)
    assert extra_inside.read_text(encoding="utf-8") == "do-not-lose"

    # Case 2: Loose CSV directory without sepa_YYYY-MM-DD.zip
    d2 = date(2026, 10, 4)
    dir2 = raw_dir / "2026-10-04"
    dir2.mkdir()
    (dir2 / "sucursales.csv").write_text("col\nval\n", encoding="utf-8")

    o2 = adapter.archive_date(raw_dir, archive_dir, d2)
    assert o2.status == "ARCHIVED"
    assert o2.mode == "full_directory"
    assert not dir2.exists()
    adapter.restore_date(raw_dir, archive_dir, d2)
    assert (dir2 / "sucursales.csv").read_text(encoding="utf-8") == "col\nval\n"

    # Case 3: Sibling top-level metadata file alongside canonical zip
    d3 = date(2026, 10, 5)
    dir3 = _make_sepa_raw_day(raw_dir, d3, with_extracted=True)
    (dir3 / "harvest_notes.txt").write_text("kept", encoding="utf-8")
    o3 = adapter.archive_date(raw_dir, archive_dir, d3)
    assert o3.mode == "canonical_zip"
    adapter.restore_date(raw_dir, archive_dir, d3)
    assert (dir3 / "harvest_notes.txt").read_text(encoding="utf-8") == "kept"


def test_rearchive_after_restore_is_idempotent_and_protects_divergent_data(
    tmp_path: Path,
) -> None:
    _, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    target = date(2026, 10, 6)
    day_dir = _make_sepa_raw_day(raw_dir, target, with_extracted=True)

    adapter = TarGzRawArchiveAdapter()
    first = adapter.archive_date(raw_dir, archive_dir, target)
    assert first.status == "ARCHIVED"

    # Restore and re-archive unchanged data -> prunes raw without rewriting archive
    adapter.restore_date(raw_dir, archive_dir, target)
    rearch = adapter.archive_date(raw_dir, archive_dir, target)
    assert rearch.status == "PRUNED_ALREADY_ARCHIVED"
    assert rearch.removed_raw is True
    assert not day_dir.exists()

    # Restore, mutate data, and re-archive without --overwrite -> FAILS safely, keeps raw
    adapter.restore_date(raw_dir, archive_dir, target)
    _make_sepa_raw_day(raw_dir, target, with_extracted=True, price_value="2999.00")
    conflict = adapter.archive_date(raw_dir, archive_dir, target, overwrite=False)
    assert conflict.status == "FAILED"
    assert conflict.removed_raw is False
    assert day_dir.exists()

    # With overwrite=True -> replaces archive cleanly
    replaced = adapter.archive_date(raw_dir, archive_dir, target, overwrite=True)
    assert replaced.status == "ARCHIVED"
    assert replaced.removed_raw is True
    assert not day_dir.exists()


def test_integrity_and_security_guards(tmp_path: Path) -> None:
    _, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    adapter = TarGzRawArchiveAdapter()

    # 1. Corrupt zip fails fast before deleting raw or leaving .tmp artifacts
    d_corrupt = date(2026, 10, 7)
    bad_dir = raw_dir / "2026-10-07"
    bad_dir.mkdir()
    (bad_dir / "sepa_2026-10-07.zip").write_bytes(b"not-a-valid-zip")
    with pytest.raises(RawArchiveIntegrityError):
        adapter.archive_date(raw_dir, archive_dir, d_corrupt)
    assert bad_dir.exists()
    assert not list(archive_dir.rglob("*.tmp*"))

    # 2. Tampering with .tar.gz or .sha256 is caught by verify & restore
    d_ok = date(2026, 10, 8)
    _make_sepa_raw_day(raw_dir, d_ok, with_extracted=True)
    arch_out = adapter.archive_date(raw_dir, archive_dir, d_ok)
    arch_path = arch_out.archive_path
    sha_path = arch_out.sha256_path

    raw_bytes = bytearray(arch_path.read_bytes())
    raw_bytes[-1] ^= 0xFF
    arch_path.write_bytes(bytes(raw_bytes))

    v_tampered = adapter.verify_date(archive_dir, d_ok)
    assert v_tampered.is_valid is False
    with pytest.raises(RawArchiveIntegrityError):
        adapter.restore_date(raw_dir, archive_dir, d_ok)
    assert not (raw_dir / "2026-10-08").exists()
    assert not list(raw_dir.glob(".restore_*"))

    # Missing sidecar also fails verify & restore
    sha_path.unlink()
    assert adapter.verify_date(archive_dir, d_ok).is_valid is False
    with pytest.raises(RawArchiveIntegrityError):
        adapter.restore_date(raw_dir, archive_dir, d_ok)

    # 3. Tar path-traversal / symlink member is rejected on restore
    d_evil = date(2026, 10, 9)
    evil_arch = archive_path_for_date(archive_dir, d_evil)
    evil_arch.parent.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(evil_arch, "wb") as gz_out:
        with tarfile.open(fileobj=gz_out, mode="w|") as tar:
            info = tarfile.TarInfo(name="2026-10-09/../escape.txt")
            payload = b"pwned"
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    evil_sha = hashlib.sha256(evil_arch.read_bytes()).hexdigest()
    sha256_path_for_archive(evil_arch).write_text(
        f"{evil_sha}  {evil_arch.name}\n", encoding="utf-8"
    )

    with pytest.raises(RawArchiveIntegrityError, match="Unsafe path"):
        adapter.restore_date(raw_dir, archive_dir, d_evil)
    assert not (raw_dir / "escape.txt").exists()


def test_use_case_cutoff_history_guard_keep_latest_and_inventory(
    tmp_path: Path,
) -> None:
    workdir, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    history_dir = workdir / "data" / "history"
    prices_oct = history_dir / "prices" / "year=2026" / "month=10"
    prices_oct.mkdir(parents=True)
    # Mark only 2026-10-01 as ingested in DuckDB/Parquet history
    (prices_oct / "day=2026-10-01.parquet").write_bytes(b"PAR1")

    for d in (date(2026, 10, 1), date(2026, 10, 10), date(2026, 10, 20)):
        _make_sepa_raw_day(raw_dir, d, with_extracted=True)

    uc = ManageRawArchiveUseCase(raw_dir=raw_dir, archive_dir=archive_dir)

    # Dry run does not create archive_dir or delete raw data
    dry = uc.archive_before(date(2026, 10, 15), dry_run=True)
    assert dry.archived_count == 2
    assert not archive_dir.exists()
    assert (raw_dir / "2026-10-01").exists()

    # require_history_ingested=True archives 2026-10-01 and skips 2026-10-10
    res = uc.archive_before(
        date(2026, 10, 15),
        require_history_ingested=True,
        history_dir=history_dir,
    )
    assert res.archived_count == 1
    assert res.skipped_count == 1
    assert not (raw_dir / "2026-10-01").exists()
    assert (raw_dir / "2026-10-10").exists()
    assert (raw_dir / "2026-10-20").exists()

    # keep_latest=True protects 2026-10-20 even when cutoff is in the future
    res2 = uc.archive_before(
        date(2026, 12, 31),
        keep_latest=True,
        history_dir=history_dir,
    )
    assert res2.archived_count == 1
    assert not (raw_dir / "2026-10-10").exists()
    assert (raw_dir / "2026-10-20").exists()

    # Inventory shows full picture across raw, archive, and history
    inv = uc.list_inventory(history_dir=history_dir)
    assert inv.history_available is True
    by_date = {e.price_date: e for e in inv.entries}
    assert by_date[date(2026, 10, 1)].location_status == "ARCHIVED_ONLY"
    assert by_date[date(2026, 10, 1)].in_history is True
    assert by_date[date(2026, 10, 10)].location_status == "ARCHIVED_ONLY"
    assert by_date[date(2026, 10, 10)].in_history is False
    assert by_date[date(2026, 10, 20)].location_status == "RAW_ONLY"

    # Range restore brings back 2026-10-01 and 2026-10-10
    rest = uc.restore_dates(date_from=date(2026, 10, 1), date_to=date(2026, 10, 15))
    assert rest.restored_count == 2
    assert (raw_dir / "2026-10-01" / "sepa_2026-10-01.zip").is_file()
    assert (raw_dir / "2026-10-10" / "sepa_2026-10-10.zip").is_file()

    # Second restore without --overwrite skips existing cleanly
    rest_skip = uc.restore_dates(dates=[date(2026, 10, 1)], overwrite=False)
    assert rest_skip.skipped_count == 1
    assert rest_skip.restored_count == 0

    # Restore with --overwrite replaces atomically
    rest_ow = uc.restore_dates(dates=[date(2026, 10, 1)], overwrite=True)
    assert rest_ow.restored_count == 1


def test_cli_archive_list_verify_restore_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workdir, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    _make_sepa_raw_day(raw_dir, date(2026, 10, 1))
    _make_sepa_raw_day(raw_dir, date(2026, 10, 2))
    _make_sepa_raw_day(raw_dir, date(2026, 11, 5))

    # 1. Dry run
    archive_raw.main(
        [
            "archive",
            "--before",
            "2026-11-01",
            "--dry-run",
            "--workdir",
            str(workdir),
            "--json",
        ]
    )
    dry_payload = json.loads(capsys.readouterr().out)
    assert dry_payload["dry_run"] is True
    assert dry_payload["archived_count"] == 2
    assert (raw_dir / "2026-10-01").exists()

    # 2. Real archive
    archive_raw.main(
        [
            "archive",
            "--before",
            "2026-11-01",
            "--workdir",
            str(workdir),
            "--json",
        ]
    )
    arch_payload = json.loads(capsys.readouterr().out)
    assert arch_payload["archived_count"] == 2
    assert arch_payload["failed_count"] == 0
    assert not (raw_dir / "2026-10-01").exists()
    assert not (raw_dir / "2026-10-02").exists()
    assert (raw_dir / "2026-11-05").exists()

    # 3. Verify
    archive_raw.main(["verify", "--workdir", str(workdir), "--json"])
    ver_payload = json.loads(capsys.readouterr().out)
    assert ver_payload["valid_count"] == 2
    assert ver_payload["invalid_count"] == 0

    # 4. List
    archive_raw.main(["list", "--workdir", str(workdir), "--json"])
    list_payload = json.loads(capsys.readouterr().out)
    assert list_payload["total_dates"] == 3

    # 5. Restore single date
    archive_raw.main(
        [
            "restore",
            "--date",
            "2026-10-01",
            "--workdir",
            str(workdir),
            "--json",
        ]
    )
    rest_payload = json.loads(capsys.readouterr().out)
    assert rest_payload["restored_count"] == 1
    assert (raw_dir / "2026-10-01" / "sepa_2026-10-01.zip").is_file()
    assert (raw_dir / "2026-10-01" / "sepa_2026-10-01").is_dir()

    # 6. Tampered archive causes verify CLI to exit with status 1
    arch_file = archive_path_for_date(archive_dir, date(2026, 10, 2))
    arch_file.write_bytes(b"corrupted")
    with pytest.raises(SystemExit) as exc_info:
        archive_raw.main(["verify", "--workdir", str(workdir), "--json"])
    assert exc_info.value.code == 1


def test_cli_human_output_inclusive_keep_raw_and_older_than_days(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workdir, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    old_d1 = date.today() - timedelta(days=40)
    old_d2 = date.today() - timedelta(days=20)
    recent_d = date.today() - timedelta(days=2)
    for d in (old_d1, old_d2, recent_d):
        _make_sepa_raw_day(raw_dir, d)

    # --inclusive with --keep-raw preserves raw directory while creating archive
    archive_raw.main(
        [
            "archive",
            "--before",
            old_d1.isoformat(),
            "--inclusive",
            "--keep-raw",
            "--workdir",
            str(workdir),
        ]
    )
    out = capsys.readouterr().out
    assert "RAW DATA ARCHIVE" in out
    assert (raw_dir / old_d1.isoformat()).exists()
    assert archive_path_for_date(archive_dir, old_d1).is_file()

    # --older-than-days archives old_d2 (and prunes already-archived old_d1), leaves recent_d
    archive_raw.main(
        [
            "archive",
            "--older-than-days",
            "10",
            "--workdir",
            str(workdir),
        ]
    )
    out2 = capsys.readouterr().out
    assert "PRUNED_ALREADY_ARCHIVED" in out2
    assert "ARCHIVED" in out2
    assert not (raw_dir / old_d1.isoformat()).exists()
    assert not (raw_dir / old_d2.isoformat()).exists()
    assert (raw_dir / recent_d.isoformat()).exists()

    # Human-readable list, verify, restore
    archive_raw.main(["list", "--workdir", str(workdir)])
    list_out = capsys.readouterr().out
    assert "RAW & ARCHIVE INVENTORY" in list_out
    assert "ARCHIVED_ONLY" in list_out
    assert "RAW_ONLY" in list_out

    archive_raw.main(["verify", "--workdir", str(workdir)])
    ver_out = capsys.readouterr().out
    assert "RAW ARCHIVE VERIFICATION" in ver_out
    assert "Valid   : 2" in ver_out

    archive_raw.main(["restore", "--all", "--no-extract", "--workdir", str(workdir)])
    rest_out = capsys.readouterr().out
    assert "RAW DATA RESTORE" in rest_out
    assert "Restored : 2" in rest_out


def test_symlink_rejected_in_raw_and_tar_archive(tmp_path: Path) -> None:
    _, raw_dir, archive_dir = _init_test_workdir(tmp_path)
    adapter = TarGzRawArchiveAdapter()

    # Symlink inside raw dir fails fast without deleting raw dir
    d_sym = date(2026, 10, 11)
    sym_day_dir = raw_dir / d_sym.isoformat()
    sym_day_dir.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("do-not-read", encoding="utf-8")
    (sym_day_dir / "link.txt").symlink_to(outside)

    uc = ManageRawArchiveUseCase(raw_dir=raw_dir, archive_dir=archive_dir)
    res = uc.archive_before(date(2026, 10, 12))
    assert res.failed_count == 1
    assert sym_day_dir.exists()

    # Symlink member inside tar.gz rejected on restore
    d_tar_sym = date(2026, 10, 12)
    bad_arch = archive_path_for_date(archive_dir, d_tar_sym)
    bad_arch.parent.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(bad_arch, "wb") as gz_out:
        with tarfile.open(fileobj=gz_out, mode="w|") as tar:
            sym_info = tarfile.TarInfo(name="2026-10-12/evil_link")
            sym_info.type = tarfile.SYMTYPE
            sym_info.linkname = "/etc/passwd"
            tar.addfile(sym_info)
    bad_sha = hashlib.sha256(bad_arch.read_bytes()).hexdigest()
    sha256_path_for_archive(bad_arch).write_text(
        f"{bad_sha}  {bad_arch.name}\n", encoding="utf-8"
    )
    with pytest.raises(RawArchiveIntegrityError, match="non-regular"):
        adapter.restore_date(raw_dir, archive_dir, d_tar_sym)


def test_run_daily_update_opt_in_auto_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Disabled by default -> does not archive anything
    wd_disabled, raw_disabled, arch_disabled = _init_test_workdir(
        tmp_path / "disabled", auto_archive_older_than_days=None
    )
    old_day = date.today() - timedelta(days=45)
    recent_day = date.today() - timedelta(days=1)
    _make_sepa_raw_day(raw_disabled, old_day)
    _make_sepa_raw_day(raw_disabled, recent_day)

    async def _fake_harvest(**kwargs: object) -> dict[str, object]:
        return {"new_count": 0, "extracted_files": []}

    monkeypatch.setattr(run_daily_update, "run_harvest", _fake_harvest)
    monkeypatch.setattr(
        run_daily_update,
        "run_etl_pipeline",
        lambda **kwargs: wd_disabled / "data" / "public.sqlite",
    )
    (wd_disabled / "data" / "public.sqlite").write_bytes(b"fake-db")

    res_disabled = run_daily_update.run_daily_update_sync(workdir_override=wd_disabled)
    assert res_disabled["status"] == "SUCCESS"
    assert (raw_disabled / old_day.isoformat()).exists()
    assert not arch_disabled.exists()

    # Enabled with 14-day retention -> archives old_day, preserves recent_day
    wd_enabled, raw_enabled, arch_enabled = _init_test_workdir(
        tmp_path / "enabled", auto_archive_older_than_days=14
    )
    _make_sepa_raw_day(raw_enabled, old_day)
    _make_sepa_raw_day(raw_enabled, recent_day)
    (wd_enabled / "data" / "public.sqlite").write_bytes(b"fake-db")

    res_enabled = run_daily_update.run_daily_update_sync(workdir_override=wd_enabled)
    assert res_enabled["status"] == "SUCCESS"
    assert not (raw_enabled / old_day.isoformat()).exists()
    assert archive_path_for_date(arch_enabled, old_day).is_file()
    assert sha256_path_for_archive(
        archive_path_for_date(arch_enabled, old_day)
    ).is_file()
    assert (raw_enabled / recent_day.isoformat()).exists()
