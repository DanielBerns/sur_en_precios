"""Domain models and value objects for raw SEPA archive & restore workflows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

__all__ = [
    "ArchiveDateOutcome",
    "ArchivedDateRecord",
    "ArchivedFileEntry",
    "RawArchiveBatchResult",
    "RawArchiveManifest",
    "RawDateInventoryEntry",
    "RawRestoreBatchResult",
    "RawStorageInventory",
    "RawVerifyBatchResult",
    "RestoreDateOutcome",
    "VerifyDateOutcome",
]


@dataclass(frozen=True, slots=True)
class ArchivedFileEntry:
    """Metadata and checksum for a single file stored inside a raw daily archive."""

    relpath: str
    size_bytes: int
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "relpath": self.relpath,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ArchivedFileEntry:
        return cls(
            relpath=str(data["relpath"]),
            size_bytes=int(data["size_bytes"]),
            sha256=str(data["sha256"]),
        )


@dataclass(frozen=True, slots=True)
class RawArchiveManifest:
    """Self-describing manifest embedded as `<YYYY-MM-DD>/manifest.json` inside each archive."""

    schema_version: int
    price_date: date
    archived_at_utc: str
    mode: str  # "canonical_zip" | "full_directory"
    canonical_zip: str | None
    canonical_zip_sha256: str | None
    canonical_zip_size_bytes: int
    original_dir_size_bytes: int
    had_extracted_dir: bool
    archived_files: tuple[ArchivedFileEntry, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "price_date": self.price_date.isoformat(),
            "archived_at_utc": self.archived_at_utc,
            "mode": self.mode,
            "canonical_zip": self.canonical_zip,
            "canonical_zip_sha256": self.canonical_zip_sha256,
            "canonical_zip_size_bytes": self.canonical_zip_size_bytes,
            "original_dir_size_bytes": self.original_dir_size_bytes,
            "had_extracted_dir": self.had_extracted_dir,
            "archived_files": [entry.to_dict() for entry in self.archived_files],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RawArchiveManifest:
        raw_files = data.get("archived_files")
        if not isinstance(raw_files, list):
            raise ValueError("Invalid manifest: 'archived_files' must be a list.")
        return cls(
            schema_version=int(data["schema_version"]),
            price_date=date.fromisoformat(str(data["price_date"])),
            archived_at_utc=str(data["archived_at_utc"]),
            mode=str(data["mode"]),
            canonical_zip=(
                str(data["canonical_zip"])
                if data.get("canonical_zip") is not None
                else None
            ),
            canonical_zip_sha256=(
                str(data["canonical_zip_sha256"])
                if data.get("canonical_zip_sha256") is not None
                else None
            ),
            canonical_zip_size_bytes=int(data.get("canonical_zip_size_bytes", 0)),
            original_dir_size_bytes=int(data.get("original_dir_size_bytes", 0)),
            had_extracted_dir=bool(data.get("had_extracted_dir", False)),
            archived_files=tuple(
                ArchivedFileEntry.from_dict(item) for item in raw_files
            ),
        )


@dataclass(frozen=True, slots=True)
class ArchivedDateRecord:
    """Descriptor for an archived raw SEPA date present on disk."""

    price_date: date
    archive_path: Path
    sha256_path: Path
    archive_size_bytes: int
    sha256_exists: bool


@dataclass(frozen=True, slots=True)
class ArchiveDateOutcome:
    """Outcome of archiving a single raw SEPA date directory."""

    price_date: date
    status: str
    archive_path: Path
    sha256_path: Path
    original_bytes: int
    archived_bytes: int
    removed_raw: bool
    mode: str | None = None
    error: str | None = None

    @property
    def bytes_reclaimed(self) -> int:
        if not self.removed_raw:
            return 0
        return self.original_bytes


@dataclass(frozen=True, slots=True)
class RestoreDateOutcome:
    """Outcome of restoring a single archived raw SEPA date back to raw storage."""

    price_date: date
    status: str
    archive_path: Path
    restored_dir: Path
    extracted_files_count: int
    verified_sha256: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class VerifyDateOutcome:
    """Integrity verification outcome for a single archived raw SEPA date."""

    price_date: date
    archive_path: Path
    is_valid: bool
    sha256_ok: bool
    tar_ok: bool
    manifest_ok: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class RawDateInventoryEntry:
    """Combined storage status for a single SEPA date across raw, archive, and history."""

    price_date: date
    in_raw: bool
    in_archive: bool
    in_history: bool | None
    raw_bytes: int
    archive_bytes: int
    archive_path: Path | None
    sha256_exists: bool

    @property
    def location_status(self) -> str:
        if self.in_raw and self.in_archive:
            return "BOTH"
        if self.in_raw:
            return "RAW_ONLY"
        if self.in_archive:
            return "ARCHIVED_ONLY"
        return "HISTORY_ONLY"


@dataclass(frozen=True, slots=True)
class RawStorageInventory:
    """Full inventory snapshot of raw and archived SEPA daily datasets."""

    raw_dir: Path
    archive_dir: Path
    history_available: bool
    entries: tuple[RawDateInventoryEntry, ...]

    @property
    def total_raw_bytes(self) -> int:
        return sum(e.raw_bytes for e in self.entries)

    @property
    def total_archive_bytes(self) -> int:
        return sum(e.archive_bytes for e in self.entries)


@dataclass(frozen=True, slots=True)
class RawArchiveBatchResult:
    """Aggregate result of an archive batch operation."""

    raw_dir: Path
    archive_dir: Path
    cutoff_date: date
    inclusive: bool
    dry_run: bool
    outcomes: tuple[ArchiveDateOutcome, ...]
    warnings: tuple[str, ...] = ()

    @property
    def archived_count(self) -> int:
        return sum(
            1
            for o in self.outcomes
            if o.status in ("ARCHIVED", "PRUNED_ALREADY_ARCHIVED", "DRY_RUN")
        )

    @property
    def failed_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "FAILED")

    @property
    def skipped_count(self) -> int:
        return sum(
            1
            for o in self.outcomes
            if o.status in ("SKIPPED_EXISTS", "SKIPPED_NOT_IN_HISTORY")
        )

    @property
    def total_original_bytes(self) -> int:
        return sum(
            o.original_bytes
            for o in self.outcomes
            if o.status in ("ARCHIVED", "PRUNED_ALREADY_ARCHIVED", "DRY_RUN")
        )

    @property
    def total_archived_bytes(self) -> int:
        return sum(
            o.archived_bytes
            for o in self.outcomes
            if o.status in ("ARCHIVED", "PRUNED_ALREADY_ARCHIVED")
        )

    @property
    def total_reclaimed_bytes(self) -> int:
        return sum(o.bytes_reclaimed for o in self.outcomes)


@dataclass(frozen=True, slots=True)
class RawRestoreBatchResult:
    """Aggregate result of a restore batch operation."""

    raw_dir: Path
    archive_dir: Path
    dry_run: bool
    outcomes: tuple[RestoreDateOutcome, ...]

    @property
    def restored_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status in ("RESTORED", "DRY_RUN"))

    @property
    def skipped_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "SKIPPED_EXISTS")

    @property
    def failed_count(self) -> int:
        return sum(1 for o in self.outcomes if o.status == "FAILED")


@dataclass(frozen=True, slots=True)
class RawVerifyBatchResult:
    """Aggregate result of a batch integrity verification run."""

    archive_dir: Path
    outcomes: tuple[VerifyDateOutcome, ...]

    @property
    def valid_count(self) -> int:
        return sum(1 for o in self.outcomes if o.is_valid)

    @property
    def invalid_count(self) -> int:
        return sum(1 for o in self.outcomes if not o.is_valid)
