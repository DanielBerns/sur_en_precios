"""Application use case for archiving, restoring, listing, and verifying raw SEPA data."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

from sur_en_precios.adapters.raw_archive import (
    RawArchiveError,
    TarGzRawArchiveAdapter,
    archive_path_for_date,
    sha256_path_for_archive,
)
from sur_en_precios.domain.models_archive import (
    ArchiveDateOutcome,
    RawArchiveBatchResult,
    RawDateInventoryEntry,
    RawRestoreBatchResult,
    RawStorageInventory,
    RawVerifyBatchResult,
    RestoreDateOutcome,
    VerifyDateOutcome,
)
from sur_en_precios.domain.ports import RawArchivePort

logger = logging.getLogger(__name__)

__all__ = [
    "ManageRawArchiveUseCase",
    "discover_ingested_history_dates",
]


def _directory_size_bytes(directory: Path) -> int:
    if not directory.is_dir():
        return 0
    return sum(
        p.stat().st_size
        for p in directory.rglob("*")
        if p.is_file() and not p.is_symlink()
    )


def discover_ingested_history_dates(history_dir: Path | None) -> set[date] | None:
    """Reads ingested DuckDB/Parquet history dates without creating dirs or locking DuckDB.

    Returns ``None`` if no history store exists at ``history_dir``.
    """
    if history_dir is None:
        return None
    resolved = history_dir.expanduser().resolve()
    prices_dir = resolved / "prices"
    duckdb_file = resolved / "chubut_history.duckdb"
    if not prices_dir.is_dir() and not duckdb_file.is_file():
        return None

    ingested: set[date] = set()
    if prices_dir.is_dir():
        for p in sorted(prices_dir.glob("year=*/month=*/day=*.parquet")):
            stem = p.stem
            if stem.startswith("day="):
                try:
                    ingested.add(date.fromisoformat(stem[4:]))
                except ValueError:
                    continue
    return ingested


class ManageRawArchiveUseCase:
    """Orchestrates date-filtered archiving, restoring, verification, and inventory of raw SEPA data."""

    def __init__(
        self,
        raw_dir: Path,
        archive_dir: Path,
        adapter: RawArchivePort | None = None,
        use_case_logger: logging.Logger | None = None,
    ) -> None:
        self._raw_dir = raw_dir.expanduser().resolve()
        self._archive_dir = archive_dir.expanduser().resolve()
        self._adapter = adapter or TarGzRawArchiveAdapter()
        self._logger = use_case_logger or logger

    @property
    def raw_dir(self) -> Path:
        return self._raw_dir

    @property
    def archive_dir(self) -> Path:
        return self._archive_dir

    def archive_before(
        self,
        before_date: date,
        *,
        inclusive: bool = False,
        keep_raw: bool = False,
        overwrite: bool = False,
        dry_run: bool = False,
        require_history_ingested: bool = False,
        history_dir: Path | None = None,
        compress_level: int = 1,
        keep_latest: bool = False,
    ) -> RawArchiveBatchResult:
        """Archives all raw SEPA date directories older than (or up to) ``before_date``."""
        raw_dates = self._adapter.list_raw_dates(self._raw_dir)
        latest_raw_date = max(raw_dates) if raw_dates else None

        candidates = [
            d for d in raw_dates if (d <= before_date if inclusive else d < before_date)
        ]
        if keep_latest and latest_raw_date is not None:
            candidates = [d for d in candidates if d != latest_raw_date]

        warnings: list[str] = []
        recent_threshold = date.today() - timedelta(days=7)
        if any(d >= recent_threshold for d in candidates):
            warnings.append(
                "One or more candidate dates fall within the last 7 days; "
                "public.sqlite uses a 7-day rolling window and the SEPA portal "
                "may re-download recent dates on the next harvest."
            )

        ingested_dates = discover_ingested_history_dates(history_dir)
        outcomes: list[ArchiveDateOutcome] = []

        for target_date in candidates:
            archive_path = archive_path_for_date(self._archive_dir, target_date)
            sha256_path = sha256_path_for_archive(archive_path)
            raw_date_dir = self._raw_dir / target_date.isoformat()

            if require_history_ingested:
                if ingested_dates is None or target_date not in ingested_dates:
                    self._logger.warning(
                        "Skipping %s: date not yet ingested into history store (%s).",
                        target_date.isoformat(),
                        history_dir,
                    )
                    outcomes.append(
                        ArchiveDateOutcome(
                            price_date=target_date,
                            status="SKIPPED_NOT_IN_HISTORY",
                            archive_path=archive_path,
                            sha256_path=sha256_path,
                            original_bytes=_directory_size_bytes(raw_date_dir),
                            archived_bytes=0,
                            removed_raw=False,
                            error="Date not yet ingested in DuckDB/Parquet history store.",
                        )
                    )
                    continue
            elif ingested_dates is not None and target_date not in ingested_dates:
                warnings.append(
                    f"Date {target_date.isoformat()} is not yet ingested in data/history."
                )

            try:
                outcome = self._adapter.archive_date(
                    self._raw_dir,
                    self._archive_dir,
                    target_date,
                    keep_raw=keep_raw,
                    overwrite=overwrite,
                    dry_run=dry_run,
                    compress_level=compress_level,
                )
                outcomes.append(outcome)
            except (RawArchiveError, FileNotFoundError, OSError) as exc:
                self._logger.error(
                    "Failed archiving raw date %s: %s", target_date.isoformat(), exc
                )
                outcomes.append(
                    ArchiveDateOutcome(
                        price_date=target_date,
                        status="FAILED",
                        archive_path=archive_path,
                        sha256_path=sha256_path,
                        original_bytes=_directory_size_bytes(raw_date_dir),
                        archived_bytes=0,
                        removed_raw=False,
                        error=str(exc),
                    )
                )

        return RawArchiveBatchResult(
            raw_dir=self._raw_dir,
            archive_dir=self._archive_dir,
            cutoff_date=before_date,
            inclusive=inclusive,
            dry_run=dry_run,
            outcomes=tuple(outcomes),
            warnings=tuple(warnings),
        )

    def restore_dates(
        self,
        *,
        dates: list[date] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        restore_all: bool = False,
        extract: bool = True,
        overwrite: bool = False,
        verify: bool = True,
        dry_run: bool = False,
    ) -> RawRestoreBatchResult:
        """Restores selected archived dates back into ``raw_dir`` for ETL or history processing."""
        if not restore_all and not dates and date_from is None and date_to is None:
            raise ValueError(
                "Specify at least one selector: --date, --from/--to, or --all."
            )
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValueError(
                f"Invalid date range: --from ({date_from.isoformat()}) "
                f"is after --to ({date_to.isoformat()})."
            )

        archived_records = self._adapter.list_archived_dates(self._archive_dir)
        available_dates = [r.price_date for r in archived_records]

        selected: list[date] = []
        if restore_all:
            selected = list(available_dates)
        else:
            selected_set: set[date] = set()
            if dates:
                selected_set.update(dates)
            if date_from is not None or date_to is not None:
                for d in available_dates:
                    if date_from is not None and d < date_from:
                        continue
                    if date_to is not None and d > date_to:
                        continue
                    selected_set.add(d)
            selected = sorted(selected_set)

        outcomes: list[RestoreDateOutcome] = []
        for target_date in selected:
            archive_path = archive_path_for_date(self._archive_dir, target_date)
            target_dir = self._raw_dir / target_date.isoformat()
            try:
                outcome = self._adapter.restore_date(
                    self._raw_dir,
                    self._archive_dir,
                    target_date,
                    extract=extract,
                    overwrite=overwrite,
                    verify=verify,
                    dry_run=dry_run,
                )
                outcomes.append(outcome)
            except (RawArchiveError, FileNotFoundError, OSError) as exc:
                self._logger.error(
                    "Failed restoring archived date %s: %s",
                    target_date.isoformat(),
                    exc,
                )
                outcomes.append(
                    RestoreDateOutcome(
                        price_date=target_date,
                        status="FAILED",
                        archive_path=archive_path,
                        restored_dir=target_dir,
                        extracted_files_count=0,
                        verified_sha256=False,
                        error=str(exc),
                    )
                )

        return RawRestoreBatchResult(
            raw_dir=self._raw_dir,
            archive_dir=self._archive_dir,
            dry_run=dry_run,
            outcomes=tuple(outcomes),
        )

    def verify_archives(
        self,
        *,
        dates: list[date] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> RawVerifyBatchResult:
        """Verifies integrity of archived dates (all archives if no filter is given)."""
        if date_from is not None and date_to is not None and date_from > date_to:
            raise ValueError(
                f"Invalid date range: --from ({date_from.isoformat()}) "
                f"is after --to ({date_to.isoformat()})."
            )

        archived_records = self._adapter.list_archived_dates(self._archive_dir)
        available_dates = [r.price_date for r in archived_records]

        if not dates and date_from is None and date_to is None:
            selected = available_dates
        else:
            selected_set: set[date] = set()
            if dates:
                selected_set.update(dates)
            if date_from is not None or date_to is not None:
                for d in available_dates:
                    if date_from is not None and d < date_from:
                        continue
                    if date_to is not None and d > date_to:
                        continue
                    selected_set.add(d)
            selected = sorted(selected_set)

        outcomes: list[VerifyDateOutcome] = [
            self._adapter.verify_date(self._archive_dir, target_date)
            for target_date in selected
        ]
        return RawVerifyBatchResult(
            archive_dir=self._archive_dir,
            outcomes=tuple(outcomes),
        )

    def list_inventory(self, *, history_dir: Path | None = None) -> RawStorageInventory:
        """Produces a unified inventory across ``raw_dir``, ``archive_dir``, and optional ``history_dir``."""
        raw_dates = set(self._adapter.list_raw_dates(self._raw_dir))
        archived_map = {
            r.price_date: r
            for r in self._adapter.list_archived_dates(self._archive_dir)
        }
        ingested_dates = discover_ingested_history_dates(history_dir)

        all_dates = sorted(raw_dates | set(archived_map.keys()))
        entries: list[RawDateInventoryEntry] = []
        for d in all_dates:
            in_raw = d in raw_dates
            arch_rec = archived_map.get(d)
            raw_bytes = (
                _directory_size_bytes(self._raw_dir / d.isoformat()) if in_raw else 0
            )
            entries.append(
                RawDateInventoryEntry(
                    price_date=d,
                    in_raw=in_raw,
                    in_archive=arch_rec is not None,
                    in_history=(d in ingested_dates)
                    if ingested_dates is not None
                    else None,
                    raw_bytes=raw_bytes,
                    archive_bytes=arch_rec.archive_size_bytes if arch_rec else 0,
                    archive_path=arch_rec.archive_path if arch_rec else None,
                    sha256_exists=arch_rec.sha256_exists if arch_rec else False,
                )
            )

        return RawStorageInventory(
            raw_dir=self._raw_dir,
            archive_dir=self._archive_dir,
            history_available=ingested_dates is not None,
            entries=tuple(entries),
        )
