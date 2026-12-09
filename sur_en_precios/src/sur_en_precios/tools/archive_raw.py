"""CLI tool to archive, restore, list, and verify old raw SEPA daily datasets.

Usage examples::

    uv run python -m sur_en_precios.tools.archive_raw list
    uv run python -m sur_en_precios.tools.archive_raw archive --before 2026-11-01 --dry-run
    uv run python -m sur_en_precios.tools.archive_raw archive --before 2026-11-01
    uv run python -m sur_en_precios.tools.archive_raw archive --older-than-days 30 --require-history
    uv run python -m sur_en_precios.tools.archive_raw restore --date 2026-10-15
    uv run python -m sur_en_precios.tools.archive_raw restore --from 2026-10-01 --to 2026-10-07
    uv run python -m sur_en_precios.tools.archive_raw verify
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Sequence

from sur_en_precios.adapters.logging import setup_application_logging
from sur_en_precios.config import Config, read_config
from sur_en_precios.domain.models_archive import (
    RawArchiveBatchResult,
    RawRestoreBatchResult,
    RawStorageInventory,
    RawVerifyBatchResult,
)
from sur_en_precios.use_cases.archive_raw_data import ManageRawArchiveUseCase

logger = logging.getLogger(__name__)

__all__ = [
    "build_parser",
    "format_bytes",
    "main",
    "resolve_use_case",
]


def format_bytes(num_bytes: int) -> str:
    """Formats byte sizes into concise human-readable strings."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    val = float(num_bytes)
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        val /= 1024.0
        if val < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}"
    return f"{val:.1f} TiB"


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid ISO date '{value}'. Expected YYYY-MM-DD."
        ) from exc


def _parse_positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer, got '{value}'.") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"Expected value >= 1, got {parsed}.")
    return parsed


def _parse_compress_level(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer, got '{value}'.") from exc
    if not (0 <= parsed <= 9):
        raise argparse.ArgumentTypeError(
            f"Compression level must be between 0 and 9, got {parsed}."
        )
    return parsed


def _resolve_raw_dir(config: Config) -> Path:
    return (config.workdir / config.get_scraper_settings().raw_storage_dir).resolve()


def _resolve_history_dir(config: Config) -> Path:
    return (config.workdir / config.get_history_settings().history_dir).resolve()


def resolve_use_case(
    *,
    workdir_override: Path | None = None,
    archive_dir_override: Path | None = None,
) -> tuple[Config, ManageRawArchiveUseCase]:
    """Loads configuration and builds a configured ``ManageRawArchiveUseCase``."""
    config = read_config(
        workdir_override=workdir_override, should_create_override=False
    )
    app_logger = setup_application_logging(config)
    raw_dir = _resolve_raw_dir(config)
    archive_dir = (
        archive_dir_override.expanduser().resolve()
        if archive_dir_override is not None
        else config.raw_archive_dir
    )
    use_case = ManageRawArchiveUseCase(
        raw_dir=raw_dir,
        archive_dir=archive_dir,
        use_case_logger=app_logger,
    )
    return config, use_case


def _archive_result_to_dict(result: RawArchiveBatchResult) -> dict[str, Any]:
    return {
        "command": "archive",
        "raw_dir": str(result.raw_dir),
        "archive_dir": str(result.archive_dir),
        "cutoff_date": result.cutoff_date.isoformat(),
        "inclusive": result.inclusive,
        "dry_run": result.dry_run,
        "archived_count": result.archived_count,
        "skipped_count": result.skipped_count,
        "failed_count": result.failed_count,
        "total_original_bytes": result.total_original_bytes,
        "total_archived_bytes": result.total_archived_bytes,
        "total_reclaimed_bytes": result.total_reclaimed_bytes,
        "warnings": list(result.warnings),
        "outcomes": [
            {
                "price_date": o.price_date.isoformat(),
                "status": o.status,
                "archive_path": str(o.archive_path),
                "sha256_path": str(o.sha256_path),
                "original_bytes": o.original_bytes,
                "archived_bytes": o.archived_bytes,
                "removed_raw": o.removed_raw,
                "mode": o.mode,
                "error": o.error,
            }
            for o in result.outcomes
        ],
    }


def _restore_result_to_dict(result: RawRestoreBatchResult) -> dict[str, Any]:
    return {
        "command": "restore",
        "raw_dir": str(result.raw_dir),
        "archive_dir": str(result.archive_dir),
        "dry_run": result.dry_run,
        "restored_count": result.restored_count,
        "skipped_count": result.skipped_count,
        "failed_count": result.failed_count,
        "outcomes": [
            {
                "price_date": o.price_date.isoformat(),
                "status": o.status,
                "archive_path": str(o.archive_path),
                "restored_dir": str(o.restored_dir),
                "extracted_files_count": o.extracted_files_count,
                "verified_sha256": o.verified_sha256,
                "error": o.error,
            }
            for o in result.outcomes
        ],
    }


def _verify_result_to_dict(result: RawVerifyBatchResult) -> dict[str, Any]:
    return {
        "command": "verify",
        "archive_dir": str(result.archive_dir),
        "valid_count": result.valid_count,
        "invalid_count": result.invalid_count,
        "outcomes": [
            {
                "price_date": o.price_date.isoformat(),
                "archive_path": str(o.archive_path),
                "is_valid": o.is_valid,
                "sha256_ok": o.sha256_ok,
                "tar_ok": o.tar_ok,
                "manifest_ok": o.manifest_ok,
                "error": o.error,
            }
            for o in result.outcomes
        ],
    }


def _inventory_to_dict(inventory: RawStorageInventory) -> dict[str, Any]:
    return {
        "command": "list",
        "raw_dir": str(inventory.raw_dir),
        "archive_dir": str(inventory.archive_dir),
        "history_available": inventory.history_available,
        "total_dates": len(inventory.entries),
        "total_raw_bytes": inventory.total_raw_bytes,
        "total_archive_bytes": inventory.total_archive_bytes,
        "entries": [
            {
                "price_date": e.price_date.isoformat(),
                "location_status": e.location_status,
                "in_raw": e.in_raw,
                "in_archive": e.in_archive,
                "in_history": e.in_history,
                "raw_bytes": e.raw_bytes,
                "archive_bytes": e.archive_bytes,
                "archive_path": str(e.archive_path) if e.archive_path else None,
                "sha256_exists": e.sha256_exists,
            }
            for e in inventory.entries
        ],
    }


def _print_archive_result(result: RawArchiveBatchResult) -> None:
    op_label = "<=" if result.inclusive else "<"
    mode_tag = " [DRY-RUN]" if result.dry_run else ""
    print(f"\n=== SUR EN PRECIOS — RAW DATA ARCHIVE{mode_tag} ===")
    print(f" Raw Dir     : {result.raw_dir}")
    print(f" Archive Dir : {result.archive_dir}")
    print(f" Cutoff      : date {op_label} {result.cutoff_date.isoformat()}")

    for warning in result.warnings:
        print(f" [WARNING] {warning}")

    if not result.outcomes:
        print("\n No raw date directories matched the cutoff filter.\n")
        return

    print("")
    for o in result.outcomes:
        detail = f"raw={format_bytes(o.original_bytes)}"
        if o.archived_bytes > 0:
            detail += f", archive={format_bytes(o.archived_bytes)}"
        if o.mode:
            detail += f", mode={o.mode}"
        if o.error:
            detail += f" | ERROR: {o.error}"
        print(f"  {o.price_date.isoformat()}  {o.status:<24}  {detail}")

    print("\n Summary:")
    print(f"   Processed : {result.archived_count}")
    print(f"   Skipped   : {result.skipped_count}")
    print(f"   Failed    : {result.failed_count}")
    print(f"   Raw Size  : {format_bytes(result.total_original_bytes)}")
    if not result.dry_run:
        print(f"   Archived  : {format_bytes(result.total_archived_bytes)}")
        print(f"   Reclaimed : {format_bytes(result.total_reclaimed_bytes)}")
    print("")


def _print_restore_result(result: RawRestoreBatchResult) -> None:
    mode_tag = " [DRY-RUN]" if result.dry_run else ""
    print(f"\n=== SUR EN PRECIOS — RAW DATA RESTORE{mode_tag} ===")
    print(f" Archive Dir : {result.archive_dir}")
    print(f" Raw Dir     : {result.raw_dir}")

    if not result.outcomes:
        print("\n No archived dates matched the restore selector.\n")
        return

    print("")
    for o in result.outcomes:
        detail = f"-> {o.restored_dir}"
        if o.status == "RESTORED":
            detail += (
                f" ({o.extracted_files_count} files, verified={o.verified_sha256})"
            )
        if o.error:
            detail += f" | ERROR: {o.error}"
        print(f"  {o.price_date.isoformat()}  {o.status:<16}  {detail}")

    print("\n Summary:")
    print(f"   Restored : {result.restored_count}")
    print(f"   Skipped  : {result.skipped_count}")
    print(f"   Failed   : {result.failed_count}")
    if result.restored_count > 0 and not result.dry_run:
        print(
            "\n Tip: Re-process restored dates with:\n"
            "   uv run python -m sur_en_precios.tools.extract_chubut_history --source-mode local --date YYYY-MM-DD --force\n"
            "   uv run python -m sur_en_precios.tools.run_etl  # (set etl.target_date in config.yaml for a specific date)"
        )
    print("")


def _print_verify_result(result: RawVerifyBatchResult) -> None:
    print("\n=== SUR EN PRECIOS — RAW ARCHIVE VERIFICATION ===")
    print(f" Archive Dir : {result.archive_dir}")

    if not result.outcomes:
        print("\n No archived dates found to verify.\n")
        return

    print("")
    for o in result.outcomes:
        status = "OK" if o.is_valid else "INVALID"
        extra = f" | {o.error}" if o.error else ""
        print(
            f"  {o.price_date.isoformat()}  {status:<8}  "
            f"sha256={'ok' if o.sha256_ok else 'FAIL'}  "
            f"tar={'ok' if o.tar_ok else 'FAIL'}  "
            f"manifest={'ok' if o.manifest_ok else 'FAIL'}{extra}"
        )

    print("\n Summary:")
    print(f"   Valid   : {result.valid_count}")
    print(f"   Invalid : {result.invalid_count}\n")


def _print_inventory(inventory: RawStorageInventory) -> None:
    print("\n=== SUR EN PRECIOS — RAW & ARCHIVE INVENTORY ===")
    print(f" Raw Dir     : {inventory.raw_dir}")
    print(f" Archive Dir : {inventory.archive_dir}")
    print(
        f" History DB  : {'available' if inventory.history_available else 'not found'}"
    )

    if not inventory.entries:
        print("\n No raw or archived SEPA dates found.\n")
        return

    print(
        f"\n  {'DATE':<12}  {'LOCATION':<14}  {'RAW SIZE':>10}  "
        f"{'ARCH SIZE':>10}  {'SHA256':<7}  {'HISTORY':<7}"
    )
    print(f"  {'-' * 12}  {'-' * 14}  {'-' * 10}  {'-' * 10}  {'-' * 7}  {'-' * 7}")
    for e in inventory.entries:
        raw_str = format_bytes(e.raw_bytes) if e.in_raw else "-"
        arch_str = format_bytes(e.archive_bytes) if e.in_archive else "-"
        sha_str = "ok" if e.sha256_exists else ("MISSING" if e.in_archive else "-")
        hist_str = "n/a" if e.in_history is None else ("yes" if e.in_history else "no")
        print(
            f"  {e.price_date.isoformat():<12}  {e.location_status:<14}  "
            f"{raw_str:>10}  {arch_str:>10}  {sha_str:<7}  {hist_str:<7}"
        )

    raw_cnt = sum(1 for e in inventory.entries if e.in_raw)
    arch_cnt = sum(1 for e in inventory.entries if e.in_archive)
    print(
        f"\n Totals: {len(inventory.entries)} date(s) | "
        f"raw={raw_cnt} ({format_bytes(inventory.total_raw_bytes)}) | "
        f"archived={arch_cnt} ({format_bytes(inventory.total_archive_bytes)})\n"
    )


def build_parser() -> argparse.ArgumentParser:
    """Constructs the CLI argument parser for ``sur_en_precios.tools.archive_raw``."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--workdir",
        help="Path to working directory (defaults to WORKING_DIRECTORY or ~/Info/sur_en_precios)",
    )
    common.add_argument(
        "--archive-dir",
        help="Override destination/source cold archive directory (defaults to raw_archive.archive_dir in config.yaml)",
    )
    common.add_argument(
        "--json",
        action="store_true",
        dest="output_json",
        help="Emit machine-readable JSON output to stdout",
    )

    parser = argparse.ArgumentParser(
        prog="sur_en_precios.tools.archive_raw",
        description="Archive old raw SEPA daily datasets to verified .tar.gz + .sha256 bundles and restore them on demand.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # archive subcommand
    p_archive = subparsers.add_parser(
        "archive",
        parents=[common],
        help="Archive raw SEPA dates older than a cutoff date into verified per-day .tar.gz + .sha256 files.",
    )
    cutoff_group = p_archive.add_mutually_exclusive_group(required=True)
    cutoff_group.add_argument(
        "--before",
        type=_parse_iso_date,
        help="Archive raw dates strictly older than YYYY-MM-DD (combine with --inclusive for <=).",
    )
    cutoff_group.add_argument(
        "--older-than-days",
        type=_parse_positive_int,
        help="Archive raw dates older than N days before today.",
    )
    p_archive.add_argument(
        "--inclusive",
        action="store_true",
        help="With --before, include dates equal to the cutoff date (<=).",
    )
    p_archive.add_argument(
        "--keep-raw",
        action="store_true",
        help="Create verified archive without deleting the original raw date directory.",
    )
    p_archive.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing archive if one already exists for a date.",
    )
    p_archive.add_argument(
        "--require-history",
        action="store_true",
        help="Only archive dates already ingested in data/history (DuckDB/Parquet).",
    )
    p_archive.add_argument(
        "--keep-latest",
        action="store_true",
        help="Never archive the most recent raw date directory.",
    )
    p_archive.add_argument(
        "--compress-level",
        type=_parse_compress_level,
        default=None,
        help="Gzip compression level 0..9 (defaults to raw_archive.compress_level in config.yaml).",
    )
    p_archive.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview candidate dates and sizes without writing or deleting any files.",
    )

    # restore subcommand
    p_restore = subparsers.add_parser(
        "restore",
        parents=[common],
        help="Restore archived SEPA date(s) back into data/raw for ETL or history re-processing.",
    )
    p_restore.add_argument(
        "--date",
        action="append",
        dest="dates",
        type=_parse_iso_date,
        help="Specific date YYYY-MM-DD to restore (repeatable).",
    )
    p_restore.add_argument(
        "--from",
        dest="date_from",
        type=_parse_iso_date,
        help="Inclusive start date YYYY-MM-DD of a restore range.",
    )
    p_restore.add_argument(
        "--to",
        dest="date_to",
        type=_parse_iso_date,
        help="Inclusive end date YYYY-MM-DD of a restore range.",
    )
    p_restore.add_argument(
        "--all",
        action="store_true",
        dest="restore_all",
        help="Restore all archived dates.",
    )
    p_restore.add_argument(
        "--no-extract",
        action="store_true",
        help="Restore sepa_YYYY-MM-DD.zip only without re-extracting sepa_YYYY-MM-DD/.",
    )
    p_restore.add_argument(
        "--overwrite",
        action="store_true",
        help="Atomically replace an existing raw date directory.",
    )
    p_restore.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip .sha256 sidecar verification before restoring (not recommended).",
    )
    p_restore.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview restore actions and verify checksums without modifying data/raw.",
    )

    # list subcommand
    subparsers.add_parser(
        "list",
        parents=[common],
        help="List all dates across raw storage, cold archives, and DuckDB history.",
    )

    # verify subcommand
    p_verify = subparsers.add_parser(
        "verify",
        parents=[common],
        help="Verify .sha256 sidecars, .tar.gz readability, and manifest checksums.",
    )
    p_verify.add_argument(
        "--date",
        action="append",
        dest="dates",
        type=_parse_iso_date,
        help="Specific date YYYY-MM-DD to verify (repeatable).",
    )
    p_verify.add_argument(
        "--from",
        dest="date_from",
        type=_parse_iso_date,
        help="Inclusive start date YYYY-MM-DD.",
    )
    p_verify.add_argument(
        "--to",
        dest="date_to",
        type=_parse_iso_date,
        help="Inclusive end date YYYY-MM-DD.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entrypoint for ``sur_en_precios.tools.archive_raw``."""
    parser = build_parser()
    args = parser.parse_args(argv)

    workdir_path = Path(args.workdir).expanduser().resolve() if args.workdir else None
    archive_dir_path = (
        Path(args.archive_dir).expanduser().resolve() if args.archive_dir else None
    )

    try:
        config, use_case = resolve_use_case(
            workdir_override=workdir_path,
            archive_dir_override=archive_dir_path,
        )
        archive_cfg = config.get_raw_archive_settings()
        history_dir = _resolve_history_dir(config)

        if args.command == "archive":
            if args.before is not None:
                cutoff_date = args.before
                inclusive = bool(args.inclusive)
            else:
                cutoff_date = date.today() - timedelta(days=args.older_than_days)
                inclusive = False

            compress_level = (
                args.compress_level
                if args.compress_level is not None
                else archive_cfg.compress_level
            )
            require_history = bool(
                args.require_history or archive_cfg.require_history_ingested
            )

            arch_result = use_case.archive_before(
                before_date=cutoff_date,
                inclusive=inclusive,
                keep_raw=bool(args.keep_raw),
                overwrite=bool(args.overwrite),
                dry_run=bool(args.dry_run),
                require_history_ingested=require_history,
                history_dir=history_dir,
                compress_level=compress_level,
                keep_latest=bool(args.keep_latest),
            )
            if args.output_json:
                print(json.dumps(_archive_result_to_dict(arch_result), indent=2))
            else:
                _print_archive_result(arch_result)
            if arch_result.failed_count > 0:
                sys.exit(1)

        elif args.command == "restore":
            rest_result = use_case.restore_dates(
                dates=args.dates,
                date_from=args.date_from,
                date_to=args.date_to,
                restore_all=bool(args.restore_all),
                extract=not bool(args.no_extract),
                overwrite=bool(args.overwrite),
                verify=not bool(args.skip_verify),
                dry_run=bool(args.dry_run),
            )
            if args.output_json:
                print(json.dumps(_restore_result_to_dict(rest_result), indent=2))
            else:
                _print_restore_result(rest_result)
            if rest_result.failed_count > 0:
                sys.exit(1)

        elif args.command == "list":
            inventory = use_case.list_inventory(history_dir=history_dir)
            if args.output_json:
                print(json.dumps(_inventory_to_dict(inventory), indent=2))
            else:
                _print_inventory(inventory)

        elif args.command == "verify":
            ver_result = use_case.verify_archives(
                dates=args.dates,
                date_from=args.date_from,
                date_to=args.date_to,
            )
            if args.output_json:
                print(json.dumps(_verify_result_to_dict(ver_result), indent=2))
            else:
                _print_verify_result(ver_result)
            if ver_result.invalid_count > 0:
                sys.exit(1)

    except Exception as exc:
        logger.exception("Raw archive command '%s' failed", args.command)
        print(f"\n[ERROR] {exc}\n", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
