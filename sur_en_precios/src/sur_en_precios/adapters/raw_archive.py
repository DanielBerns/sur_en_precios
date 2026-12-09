"""Filesystem adapter for archiving, verifying, and restoring raw SEPA daily datasets.

Packages each raw SEPA date (``YYYY-MM-DD``) into an immutable per-day ``.tar.gz``
archive organized under ``<archive_dir>/<YYYY-MM>/sepa_raw_<YYYY-MM-DD>.tar.gz``
alongside a GNU ``sha256sum``-compatible ``.sha256`` sidecar.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import json
import logging
import os
import re
import shutil
import tarfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import BinaryIO, List, cast

from sur_en_precios.domain.models_archive import (
    ArchiveDateOutcome,
    ArchivedDateRecord,
    ArchivedFileEntry,
    RawArchiveManifest,
    RestoreDateOutcome,
    VerifyDateOutcome,
)
from sur_en_precios.domain.ports import RawArchivePort

logger = logging.getLogger(__name__)

__all__ = [
    "ARCHIVE_FILENAME_REGEX",
    "DATE_DIR_REGEX",
    "MANIFEST_FILENAME",
    "MANIFEST_SCHEMA_VERSION",
    "RawArchiveError",
    "RawArchiveIntegrityError",
    "TarGzRawArchiveAdapter",
    "archive_path_for_date",
    "sha256_path_for_archive",
]

DATE_DIR_REGEX = re.compile(r"^(\d{4}-\d{2}-\d{2})$")
ARCHIVE_FILENAME_REGEX = re.compile(r"^sepa_raw_(\d{4}-\d{2}-\d{2})\.tar\.gz$")
SHA256_HEX_REGEX = re.compile(r"^[0-9a-fA-F]{64}$")
MANIFEST_FILENAME = "manifest.json"
MANIFEST_SCHEMA_VERSION = 1
_CHUNK_SIZE = 262_144  # 256 KiB streaming buffer for HDD-friendly sequential I/O


class RawArchiveError(Exception):
    """Base exception for raw SEPA archive and restore operations."""


class RawArchiveIntegrityError(RawArchiveError):
    """Raised when checksum, tar, zip, or manifest integrity verification fails."""


def archive_path_for_date(archive_dir: Path, target_date: date) -> Path:
    """Returns canonical per-day archive path: ``<archive_dir>/<YYYY-MM>/sepa_raw_<YYYY-MM-DD>.tar.gz``."""
    month_dir = target_date.strftime("%Y-%m")
    filename = f"sepa_raw_{target_date.isoformat()}.tar.gz"
    return archive_dir.expanduser().resolve() / month_dir / filename


def sha256_path_for_archive(archive_path: Path) -> Path:
    """Returns the sibling ``.sha256`` sidecar path for an archive file."""
    return archive_path.with_name(f"{archive_path.name}.sha256")


class _HashingReader:
    """Streaming file wrapper that computes SHA-256 and tracks bytes read in a single pass."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._hasher = hashlib.sha256()
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        if chunk:
            self._hasher.update(chunk)
            self.bytes_read += len(chunk)
        return chunk

    def hexdigest(self) -> str:
        return self._hasher.hexdigest()


class _HashingWriter:
    """Streaming binary writer that computes SHA-256 while writing to disk."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._hasher = hashlib.sha256()
        self.bytes_written = 0

    def write(self, data: bytes | bytearray | memoryview) -> int:
        raw = bytes(data)
        written = self._stream.write(raw)
        if written:
            self._hasher.update(raw[:written])
            self.bytes_written += written
        return written

    def flush(self) -> None:
        self._stream.flush()

    def tell(self) -> int:
        return self.bytes_written

    def hexdigest(self) -> str:
        return self._hasher.hexdigest()


@dataclass(frozen=True, slots=True)
class _ArchivePlan:
    """Internal plan describing which files inside a raw date folder will be archived."""

    mode: str  # "canonical_zip" | "full_directory"
    canonical_zip_name: str | None
    canonical_zip_size: int
    original_dir_size: int
    had_extracted_dir: bool
    files: tuple[tuple[Path, str, int], ...]  # (abs_path, rel_posix, size_bytes)


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def _normalize_zip_relpath(raw_name: str) -> str:
    normalized = PurePosixPath(raw_name).as_posix()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _parse_sha256_sidecar(sidecar_path: Path, expected_filename: str) -> str:
    """Parses a GNU ``sha256sum`` sidecar file and validates its format and filename."""
    if not sidecar_path.is_file():
        raise RawArchiveIntegrityError(f"Missing SHA-256 sidecar file: {sidecar_path}")

    content = sidecar_path.read_text(encoding="utf-8").strip()
    if not content:
        raise RawArchiveIntegrityError(f"Empty SHA-256 sidecar file: {sidecar_path}")

    first_line = content.splitlines()[0].strip()
    parts = first_line.split(maxsplit=1)
    digest = parts[0].strip().lower()
    if not SHA256_HEX_REGEX.match(digest):
        raise RawArchiveIntegrityError(
            f"Malformed SHA-256 digest in sidecar {sidecar_path}: {first_line!r}"
        )

    if len(parts) == 2:
        listed_name = parts[1].strip().lstrip("*")
        if Path(listed_name).name != expected_filename:
            raise RawArchiveIntegrityError(
                f"Sidecar filename mismatch in {sidecar_path}: "
                f"expected '{expected_filename}', found '{listed_name}'"
            )

    return digest


def _validate_safe_relpath(raw_rel: str) -> PurePosixPath:
    """Validates a relative archive member path against traversal or absolute escapes."""
    pure = PurePosixPath(raw_rel)
    if pure.is_absolute() or raw_rel.startswith("/") or raw_rel.startswith("\\"):
        raise RawArchiveIntegrityError(
            f"Absolute path disallowed in archive: {raw_rel!r}"
        )
    if any(part in ("..", "") for part in pure.parts):
        raise RawArchiveIntegrityError(f"Unsafe path component in archive: {raw_rel!r}")
    return pure


def _inspect_raw_date_dir(raw_date_dir: Path, target_date: date) -> _ArchivePlan:
    """Inspects a raw date directory and builds a lossless archiving plan."""
    if raw_date_dir.is_symlink():
        raise RawArchiveError(
            f"Refusing to archive symlinked directory: {raw_date_dir}"
        )
    if not raw_date_dir.is_dir():
        raise FileNotFoundError(f"Raw date directory not found: {raw_date_dir}")

    date_str = target_date.isoformat()
    all_files: list[tuple[Path, str, int]] = []
    for path in sorted(raw_date_dir.rglob("*")):
        if path.is_symlink():
            raise RawArchiveError(f"Refusing to archive symlink inside raw dir: {path}")
        if path.is_file():
            rel_posix = path.relative_to(raw_date_dir).as_posix()
            all_files.append((path, rel_posix, path.stat().st_size))

    if not all_files:
        raise RawArchiveError(f"Raw date directory contains no files: {raw_date_dir}")

    original_dir_size = sum(size for _, _, size in all_files)
    canonical_zip_name = f"sepa_{date_str}.zip"
    canonical_zip_path = raw_date_dir / canonical_zip_name
    extracted_dir_name = f"sepa_{date_str}"
    extracted_dir_path = raw_date_dir / extracted_dir_name
    had_extracted_dir = extracted_dir_path.is_dir()

    if not canonical_zip_path.is_file():
        return _ArchivePlan(
            mode="full_directory",
            canonical_zip_name=None,
            canonical_zip_size=0,
            original_dir_size=original_dir_size,
            had_extracted_dir=had_extracted_dir,
            files=tuple(all_files),
        )

    canonical_zip_size = canonical_zip_path.stat().st_size
    if canonical_zip_size <= 0:
        raise RawArchiveIntegrityError(
            f"Canonical SEPA archive is empty: {canonical_zip_path}"
        )

    try:
        with zipfile.ZipFile(canonical_zip_path, "r") as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise RawArchiveIntegrityError(
                    f"Corrupt member '{bad_member}' inside canonical zip: {canonical_zip_path}"
                )
            zip_member_sizes: dict[str, int] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = _normalize_zip_relpath(info.filename)
                zip_member_sizes[norm] = info.file_size
    except zipfile.BadZipFile as exc:
        raise RawArchiveIntegrityError(
            f"Corrupt canonical zip archive: {canonical_zip_path}"
        ) from exc

    extracted_prefix = f"{extracted_dir_name}/"
    extracted_redundant = True
    if had_extracted_dir:
        for _, rel_posix, size_bytes in all_files:
            if not rel_posix.startswith(extracted_prefix):
                continue
            inner_rel = rel_posix[len(extracted_prefix) :]
            expected_size = zip_member_sizes.get(inner_rel)
            if expected_size is None or expected_size != size_bytes:
                extracted_redundant = False
                logger.warning(
                    "Extracted folder '%s' differs from '%s' at '%s'; falling back to full_directory archive mode.",
                    extracted_dir_path,
                    canonical_zip_path.name,
                    inner_rel,
                )
                break

    if not extracted_redundant:
        return _ArchivePlan(
            mode="full_directory",
            canonical_zip_name=canonical_zip_name,
            canonical_zip_size=canonical_zip_size,
            original_dir_size=original_dir_size,
            had_extracted_dir=had_extracted_dir,
            files=tuple(all_files),
        )

    planned_files = tuple(
        item for item in all_files if not item[1].startswith(extracted_prefix)
    )
    return _ArchivePlan(
        mode="canonical_zip",
        canonical_zip_name=canonical_zip_name,
        canonical_zip_size=canonical_zip_size,
        original_dir_size=original_dir_size,
        had_extracted_dir=had_extracted_dir,
        files=planned_files,
    )


def _verify_archive_stream(
    archive_path: Path,
    expected_date: date,
    expected_sha256: str | None = None,
) -> tuple[str, RawArchiveManifest]:
    """Single-pass streaming verification of .tar.gz checksum, gzip/tar structure, and manifest."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"Archive file not found: {archive_path}")

    date_prefix = f"{expected_date.isoformat()}/"
    manifest: RawArchiveManifest | None = None
    observed_files: dict[str, tuple[int, str]] = {}

    try:
        with archive_path.open("rb") as raw_fh:
            outer_reader = _HashingReader(raw_fh)
            with gzip.GzipFile(
                fileobj=cast(BinaryIO, outer_reader), mode="rb"
            ) as gz_fh:
                with tarfile.open(fileobj=gz_fh, mode="r|") as tar:
                    for member in tar:
                        if member.isdir():
                            continue
                        if not member.isreg():
                            raise RawArchiveIntegrityError(
                                f"Disallowed non-regular tar member '{member.name}' in {archive_path}"
                            )
                        if not member.name.startswith(date_prefix):
                            raise RawArchiveIntegrityError(
                                f"Tar member '{member.name}' outside expected prefix '{date_prefix}'"
                            )
                        rel_str = member.name[len(date_prefix) :]
                        rel_pure = _validate_safe_relpath(rel_str)
                        rel_posix = rel_pure.as_posix()

                        extracted = tar.extractfile(member)
                        if extracted is None:
                            raise RawArchiveIntegrityError(
                                f"Unable to read member '{member.name}' from {archive_path}"
                            )

                        if rel_posix == MANIFEST_FILENAME:
                            manifest_raw = extracted.read()
                            try:
                                manifest_data = json.loads(manifest_raw.decode("utf-8"))
                                manifest = RawArchiveManifest.from_dict(manifest_data)
                            except (UnicodeDecodeError, ValueError, KeyError) as exc:
                                raise RawArchiveIntegrityError(
                                    f"Malformed manifest.json in {archive_path}: {exc}"
                                ) from exc
                        else:
                            member_hasher = hashlib.sha256()
                            member_size = 0
                            while chunk := extracted.read(_CHUNK_SIZE):
                                member_hasher.update(chunk)
                                member_size += len(chunk)
                            observed_files[rel_posix] = (
                                member_size,
                                member_hasher.hexdigest(),
                            )

                # Drain remaining gzip bytes so gzip CRC32/ISIZE trailer is validated.
                while gz_fh.read(_CHUNK_SIZE):
                    pass
            # Drain any trailing file bytes so outer SHA-256 covers the entire file.
            while outer_reader.read(_CHUNK_SIZE):
                pass
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, OSError) as exc:
        raise RawArchiveIntegrityError(
            f"Corrupt or unreadable tar.gz archive '{archive_path}': {exc}"
        ) from exc

    actual_sha256 = outer_reader.hexdigest()
    if expected_sha256 is not None and not hmac.compare_digest(
        actual_sha256, expected_sha256.lower()
    ):
        raise RawArchiveIntegrityError(
            f"SHA-256 mismatch for {archive_path}: "
            f"expected {expected_sha256.lower()}, computed {actual_sha256}"
        )

    if manifest is None:
        raise RawArchiveIntegrityError(
            f"Missing '{date_prefix}{MANIFEST_FILENAME}' inside {archive_path}"
        )
    if manifest.schema_version != MANIFEST_SCHEMA_VERSION:
        raise RawArchiveIntegrityError(
            f"Unsupported manifest schema version {manifest.schema_version} in {archive_path}"
        )
    if manifest.price_date != expected_date:
        raise RawArchiveIntegrityError(
            f"Manifest date mismatch in {archive_path}: "
            f"expected {expected_date.isoformat()}, found {manifest.price_date.isoformat()}"
        )

    expected_map = {
        entry.relpath: (entry.size_bytes, entry.sha256.lower())
        for entry in manifest.archived_files
    }
    if set(expected_map.keys()) != set(observed_files.keys()):
        missing = sorted(set(expected_map.keys()) - set(observed_files.keys()))
        extra = sorted(set(observed_files.keys()) - set(expected_map.keys()))
        raise RawArchiveIntegrityError(
            f"Manifest file list mismatch in {archive_path} (missing={missing}, extra={extra})"
        )

    for rel_posix, (exp_size, exp_hash) in expected_map.items():
        obs_size, obs_hash = observed_files[rel_posix]
        if obs_size != exp_size or not hmac.compare_digest(obs_hash, exp_hash):
            raise RawArchiveIntegrityError(
                f"Member integrity mismatch for '{rel_posix}' in {archive_path}"
            )

    return actual_sha256, manifest


def _extract_zip_safely(zip_path: Path, dest_dir: Path) -> int:
    """Safely extracts a SEPA zip archive into dest_dir with zip-slip validation."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    extracted_count = 0

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                norm_name = _normalize_zip_relpath(info.filename)
                if not norm_name:
                    continue
                if info.is_dir():
                    safe_dir = _validate_safe_relpath(norm_name.rstrip("/"))
                    dir_path = (dest_root / safe_dir).resolve()
                    dir_path.relative_to(dest_root)
                    dir_path.mkdir(parents=True, exist_ok=True)
                    continue

                safe_rel = _validate_safe_relpath(norm_name)
                target_path = (dest_root / safe_rel).resolve()
                target_path.relative_to(dest_root)
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target_path.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=_CHUNK_SIZE)
                extracted_count += 1
    except (zipfile.BadZipFile, ValueError) as exc:
        raise RawArchiveIntegrityError(
            f"Failed extracting restored SEPA zip '{zip_path}': {exc}"
        ) from exc

    return extracted_count


class TarGzRawArchiveAdapter(RawArchivePort):
    """Stores and restores per-day raw SEPA datasets as verified ``.tar.gz`` + ``.sha256`` archives."""

    def list_raw_dates(self, raw_dir: Path) -> List[date]:
        """Lists sorted ``YYYY-MM-DD`` subdirectories present in ``raw_dir``."""
        resolved = raw_dir.expanduser().resolve()
        if not resolved.is_dir():
            return []

        dates: list[date] = []
        for entry in sorted(resolved.iterdir()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            match = DATE_DIR_REGEX.match(entry.name)
            if not match:
                continue
            try:
                dates.append(date.fromisoformat(match.group(1)))
            except ValueError:
                continue
        return sorted(set(dates))

    def list_archived_dates(self, archive_dir: Path) -> List[ArchivedDateRecord]:
        """Discovers all per-day ``sepa_raw_YYYY-MM-DD.tar.gz`` archives under ``archive_dir``."""
        resolved = archive_dir.expanduser().resolve()
        if not resolved.is_dir():
            return []

        records: dict[date, ArchivedDateRecord] = {}
        for path in sorted(resolved.rglob("sepa_raw_*.tar.gz")):
            if not path.is_file() or path.is_symlink():
                continue
            match = ARCHIVE_FILENAME_REGEX.match(path.name)
            if not match:
                continue
            try:
                price_date = date.fromisoformat(match.group(1))
            except ValueError:
                continue
            sidecar = sha256_path_for_archive(path)
            records[price_date] = ArchivedDateRecord(
                price_date=price_date,
                archive_path=path,
                sha256_path=sidecar,
                archive_size_bytes=path.stat().st_size,
                sha256_exists=sidecar.is_file(),
            )
        return [records[d] for d in sorted(records.keys())]

    def archive_date(
        self,
        raw_dir: Path,
        archive_dir: Path,
        target_date: date,
        *,
        keep_raw: bool = False,
        overwrite: bool = False,
        dry_run: bool = False,
        compress_level: int = 1,
    ) -> ArchiveDateOutcome:
        """Archives ``<raw_dir>/<YYYY-MM-DD>`` to ``.tar.gz`` + ``.sha256`` and verifies before removing raw."""
        if not (0 <= compress_level <= 9):
            raise ValueError(
                f"Invalid gzip compress_level '{compress_level}'. Expected 0..9."
            )

        resolved_raw = raw_dir.expanduser().resolve()
        resolved_archive = archive_dir.expanduser().resolve()
        date_str = target_date.isoformat()
        raw_date_dir = resolved_raw / date_str
        archive_path = archive_path_for_date(resolved_archive, target_date)
        sha256_path = sha256_path_for_archive(archive_path)

        plan = _inspect_raw_date_dir(raw_date_dir, target_date)

        # Handle already-archived dates safely and idempotently
        if archive_path.exists() and not overwrite:
            return self._handle_existing_archive(
                raw_date_dir=raw_date_dir,
                archive_path=archive_path,
                sha256_path=sha256_path,
                target_date=target_date,
                plan=plan,
                keep_raw=keep_raw,
                dry_run=dry_run,
            )

        if dry_run:
            return ArchiveDateOutcome(
                price_date=target_date,
                status="DRY_RUN",
                archive_path=archive_path,
                sha256_path=sha256_path,
                original_bytes=plan.original_dir_size,
                archived_bytes=0,
                removed_raw=not keep_raw,
                mode=plan.mode,
            )

        archive_path.parent.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        tmp_archive = archive_path.with_name(f"{archive_path.name}.tmp.{pid}")
        tmp_sha256 = sha256_path.with_name(f"{sha256_path.name}.tmp.{pid}")

        try:
            written_sha256, manifest = self._write_tar_gz(
                tmp_archive=tmp_archive,
                target_date=target_date,
                plan=plan,
                compress_level=compress_level,
            )

            # Read-back verification of gzip CRC, tar structure, outer SHA-256, and manifest hashes
            verified_sha256, _ = _verify_archive_stream(
                archive_path=tmp_archive,
                expected_date=target_date,
                expected_sha256=written_sha256,
            )

            sidecar_line = f"{verified_sha256}  {archive_path.name}\n"
            with tmp_sha256.open("w", encoding="utf-8", newline="\n") as sf:
                sf.write(sidecar_line)
                sf.flush()
                os.fsync(sf.fileno())

            tmp_archive.replace(archive_path)
            tmp_sha256.replace(sha256_path)

            archived_bytes = archive_path.stat().st_size
            removed_raw = False
            if not keep_raw:
                shutil.rmtree(raw_date_dir)
                removed_raw = True

            logger.info(
                "Archived raw SEPA data for %s (mode=%s, raw=%dB -> archive=%dB, removed_raw=%s)",
                date_str,
                manifest.mode,
                plan.original_dir_size,
                archived_bytes,
                removed_raw,
            )
            return ArchiveDateOutcome(
                price_date=target_date,
                status="ARCHIVED",
                archive_path=archive_path,
                sha256_path=sha256_path,
                original_bytes=plan.original_dir_size,
                archived_bytes=archived_bytes,
                removed_raw=removed_raw,
                mode=manifest.mode,
            )
        finally:
            tmp_archive.unlink(missing_ok=True)
            tmp_sha256.unlink(missing_ok=True)

    def _handle_existing_archive(
        self,
        *,
        raw_date_dir: Path,
        archive_path: Path,
        sha256_path: Path,
        target_date: date,
        plan: _ArchivePlan,
        keep_raw: bool,
        dry_run: bool,
    ) -> ArchiveDateOutcome:
        try:
            expected_sha = _parse_sha256_sidecar(sha256_path, archive_path.name)
            _, existing_manifest = _verify_archive_stream(
                archive_path=archive_path,
                expected_date=target_date,
                expected_sha256=expected_sha,
            )
        except RawArchiveError as exc:
            return ArchiveDateOutcome(
                price_date=target_date,
                status="FAILED",
                archive_path=archive_path,
                sha256_path=sha256_path,
                original_bytes=plan.original_dir_size,
                archived_bytes=archive_path.stat().st_size,
                removed_raw=False,
                mode=plan.mode,
                error=(
                    f"Existing archive failed integrity verification ({exc}); "
                    "refusing to remove raw data. Re-run with --overwrite to replace."
                ),
            )

        current_entries = {
            rel_posix: (size_bytes, _sha256_file(abs_path))
            for abs_path, rel_posix, size_bytes in plan.files
        }
        archived_entries = {
            e.relpath: (e.size_bytes, e.sha256.lower())
            for e in existing_manifest.archived_files
        }

        if current_entries != archived_entries:
            return ArchiveDateOutcome(
                price_date=target_date,
                status="FAILED",
                archive_path=archive_path,
                sha256_path=sha256_path,
                original_bytes=plan.original_dir_size,
                archived_bytes=archive_path.stat().st_size,
                removed_raw=False,
                mode=plan.mode,
                error=(
                    f"Existing archive {archive_path} differs from current raw data; "
                    "refusing to overwrite or remove raw data without --overwrite."
                ),
            )

        archived_bytes = archive_path.stat().st_size
        if dry_run:
            return ArchiveDateOutcome(
                price_date=target_date,
                status="DRY_RUN",
                archive_path=archive_path,
                sha256_path=sha256_path,
                original_bytes=plan.original_dir_size,
                archived_bytes=archived_bytes,
                removed_raw=not keep_raw,
                mode=existing_manifest.mode,
            )

        if keep_raw:
            return ArchiveDateOutcome(
                price_date=target_date,
                status="SKIPPED_EXISTS",
                archive_path=archive_path,
                sha256_path=sha256_path,
                original_bytes=plan.original_dir_size,
                archived_bytes=archived_bytes,
                removed_raw=False,
                mode=existing_manifest.mode,
            )

        shutil.rmtree(raw_date_dir)
        logger.info(
            "Verified existing archive for %s matches raw data identically; pruned raw dir.",
            target_date.isoformat(),
        )
        return ArchiveDateOutcome(
            price_date=target_date,
            status="PRUNED_ALREADY_ARCHIVED",
            archive_path=archive_path,
            sha256_path=sha256_path,
            original_bytes=plan.original_dir_size,
            archived_bytes=archived_bytes,
            removed_raw=True,
            mode=existing_manifest.mode,
        )

    def _write_tar_gz(
        self,
        *,
        tmp_archive: Path,
        target_date: date,
        plan: _ArchivePlan,
        compress_level: int,
    ) -> tuple[str, RawArchiveManifest]:
        date_str = target_date.isoformat()
        archived_entries: list[ArchivedFileEntry] = []
        canonical_zip_sha256: str | None = None

        with tmp_archive.open("wb") as raw_out:
            hash_writer = _HashingWriter(raw_out)
            with gzip.GzipFile(
                filename="",
                mode="wb",
                fileobj=cast(BinaryIO, hash_writer),
                compresslevel=compress_level,
                mtime=0,
            ) as gz_out:
                with tarfile.open(fileobj=gz_out, mode="w|") as tar:
                    for abs_path, rel_posix, expected_size in plan.files:
                        stat_res = abs_path.stat()
                        if stat_res.st_size != expected_size:
                            raise RawArchiveError(
                                f"File size changed while archiving: {abs_path}"
                            )
                        info = tarfile.TarInfo(name=f"{date_str}/{rel_posix}")
                        info.size = expected_size
                        info.mtime = int(stat_res.st_mtime)
                        info.mode = 0o644
                        with abs_path.open("rb") as src_fh:
                            reader = _HashingReader(src_fh)
                            tar.addfile(info, cast(BinaryIO, reader))
                        if reader.bytes_read != expected_size:
                            raise RawArchiveError(
                                f"Read length mismatch while archiving {abs_path}: "
                                f"expected {expected_size}, read {reader.bytes_read}"
                            )
                        digest = reader.hexdigest()
                        archived_entries.append(
                            ArchivedFileEntry(
                                relpath=rel_posix,
                                size_bytes=expected_size,
                                sha256=digest,
                            )
                        )
                        if (
                            plan.canonical_zip_name is not None
                            and rel_posix == plan.canonical_zip_name
                        ):
                            canonical_zip_sha256 = digest

                    manifest = RawArchiveManifest(
                        schema_version=MANIFEST_SCHEMA_VERSION,
                        price_date=target_date,
                        archived_at_utc=datetime.now(timezone.utc).isoformat(),
                        mode=plan.mode,
                        canonical_zip=plan.canonical_zip_name,
                        canonical_zip_sha256=canonical_zip_sha256,
                        canonical_zip_size_bytes=plan.canonical_zip_size,
                        original_dir_size_bytes=plan.original_dir_size,
                        had_extracted_dir=plan.had_extracted_dir,
                        archived_files=tuple(archived_entries),
                    )
                    manifest_bytes = (
                        json.dumps(manifest.to_dict(), indent=2, sort_keys=True).encode(
                            "utf-8"
                        )
                        + b"\n"
                    )
                    manifest_info = tarfile.TarInfo(
                        name=f"{date_str}/{MANIFEST_FILENAME}"
                    )
                    manifest_info.size = len(manifest_bytes)
                    manifest_info.mtime = int(datetime.now(timezone.utc).timestamp())
                    manifest_info.mode = 0o644
                    tar.addfile(manifest_info, io.BytesIO(manifest_bytes))

            hash_writer.flush()
            os.fsync(raw_out.fileno())

        return hash_writer.hexdigest(), manifest

    def restore_date(
        self,
        raw_dir: Path,
        archive_dir: Path,
        target_date: date,
        *,
        extract: bool = True,
        overwrite: bool = False,
        verify: bool = True,
        dry_run: bool = False,
    ) -> RestoreDateOutcome:
        """Restores an archived raw SEPA date back to ``<raw_dir>/<YYYY-MM-DD>`` atomically."""
        resolved_raw = raw_dir.expanduser().resolve()
        resolved_archive = archive_dir.expanduser().resolve()
        date_str = target_date.isoformat()
        archive_path = archive_path_for_date(resolved_archive, target_date)
        sha256_path = sha256_path_for_archive(archive_path)
        target_dir = resolved_raw / date_str

        if not archive_path.is_file():
            raise FileNotFoundError(
                f"Archived SEPA dataset for {date_str} not found at: {archive_path}"
            )

        if target_dir.exists() and not overwrite:
            return RestoreDateOutcome(
                price_date=target_date,
                status="SKIPPED_EXISTS",
                archive_path=archive_path,
                restored_dir=target_dir,
                extracted_files_count=0,
                verified_sha256=False,
            )

        expected_sha: str | None = None
        if verify:
            expected_sha = _parse_sha256_sidecar(sha256_path, archive_path.name)

        if dry_run:
            if verify:
                actual_sha = _sha256_file(archive_path)
                assert expected_sha is not None
                if not hmac.compare_digest(actual_sha, expected_sha):
                    raise RawArchiveIntegrityError(
                        f"SHA-256 mismatch for {archive_path}: "
                        f"expected {expected_sha}, computed {actual_sha}"
                    )
            return RestoreDateOutcome(
                price_date=target_date,
                status="DRY_RUN",
                archive_path=archive_path,
                restored_dir=target_dir,
                extracted_files_count=0,
                verified_sha256=verify,
            )

        resolved_raw.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        staging_dir = resolved_raw / f".restore_{date_str}_{pid}.tmp"
        if staging_dir.exists():
            shutil.rmtree(staging_dir)
        staging_dir.mkdir(parents=True, exist_ok=True)

        date_prefix = f"{date_str}/"
        manifest: RawArchiveManifest | None = None
        restored_files: dict[str, tuple[int, str]] = {}

        try:
            staging_root = staging_dir.resolve()
            try:
                with archive_path.open("rb") as raw_fh:
                    outer_reader = _HashingReader(raw_fh)
                    with gzip.GzipFile(
                        fileobj=cast(BinaryIO, outer_reader), mode="rb"
                    ) as gz_fh:
                        with tarfile.open(fileobj=gz_fh, mode="r|") as tar:
                            for member in tar:
                                if member.isdir():
                                    continue
                                if not member.isreg():
                                    raise RawArchiveIntegrityError(
                                        f"Disallowed non-regular tar member '{member.name}' in {archive_path}"
                                    )
                                if not member.name.startswith(date_prefix):
                                    raise RawArchiveIntegrityError(
                                        f"Tar member '{member.name}' outside expected prefix '{date_prefix}'"
                                    )
                                rel_pure = _validate_safe_relpath(
                                    member.name[len(date_prefix) :]
                                )
                                rel_posix = rel_pure.as_posix()

                                src_stream = tar.extractfile(member)
                                if src_stream is None:
                                    raise RawArchiveIntegrityError(
                                        f"Unable to read tar member '{member.name}'"
                                    )

                                if rel_posix == MANIFEST_FILENAME:
                                    manifest_bytes = src_stream.read()
                                    try:
                                        manifest = RawArchiveManifest.from_dict(
                                            json.loads(manifest_bytes.decode("utf-8"))
                                        )
                                    except (
                                        UnicodeDecodeError,
                                        ValueError,
                                        KeyError,
                                    ) as exc:
                                        raise RawArchiveIntegrityError(
                                            f"Malformed manifest.json in {archive_path}: {exc}"
                                        ) from exc
                                    continue

                                dest_file = (staging_root / rel_pure).resolve()
                                dest_file.relative_to(staging_root)
                                dest_file.parent.mkdir(parents=True, exist_ok=True)

                                member_hasher = hashlib.sha256()
                                member_size = 0
                                with dest_file.open("wb") as out_fh:
                                    while chunk := src_stream.read(_CHUNK_SIZE):
                                        out_fh.write(chunk)
                                        member_hasher.update(chunk)
                                        member_size += len(chunk)
                                restored_files[rel_posix] = (
                                    member_size,
                                    member_hasher.hexdigest(),
                                )

                        while gz_fh.read(_CHUNK_SIZE):
                            pass
                    while outer_reader.read(_CHUNK_SIZE):
                        pass
            except (tarfile.TarError, gzip.BadGzipFile, EOFError, OSError) as exc:
                raise RawArchiveIntegrityError(
                    f"Failed reading archive '{archive_path}': {exc}"
                ) from exc

            if verify:
                assert expected_sha is not None
                actual_sha = outer_reader.hexdigest()
                if not hmac.compare_digest(actual_sha, expected_sha):
                    raise RawArchiveIntegrityError(
                        f"SHA-256 mismatch for {archive_path}: "
                        f"expected {expected_sha}, computed {actual_sha}"
                    )

            if manifest is not None:
                if manifest.price_date != target_date:
                    raise RawArchiveIntegrityError(
                        f"Manifest date mismatch: expected {date_str}, found {manifest.price_date.isoformat()}"
                    )
                expected_map = {
                    e.relpath: (e.size_bytes, e.sha256.lower())
                    for e in manifest.archived_files
                }
                if set(expected_map.keys()) != set(restored_files.keys()):
                    raise RawArchiveIntegrityError(
                        f"Restored file set does not match manifest in {archive_path}"
                    )
                for rel_posix, (exp_size, exp_hash) in expected_map.items():
                    obs_size, obs_hash = restored_files[rel_posix]
                    if obs_size != exp_size or not hmac.compare_digest(
                        obs_hash, exp_hash
                    ):
                        raise RawArchiveIntegrityError(
                            f"Restored file '{rel_posix}' failed manifest checksum verification"
                        )
            elif verify:
                raise RawArchiveIntegrityError(
                    f"Missing manifest.json inside archive {archive_path}"
                )

            extracted_files_count = len(restored_files)
            canonical_zip_path = staging_root / f"sepa_{date_str}.zip"
            extracted_subdir = staging_root / f"sepa_{date_str}"
            if (
                extract
                and canonical_zip_path.is_file()
                and not extracted_subdir.exists()
            ):
                extracted_files_count += _extract_zip_safely(
                    canonical_zip_path, extracted_subdir
                )

            # Atomic cutover into <raw_dir>/<YYYY-MM-DD>
            backup_dir: Path | None = None
            if target_dir.exists():
                backup_dir = resolved_raw / f".restore_backup_{date_str}_{pid}.tmp"
                if backup_dir.exists():
                    shutil.rmtree(backup_dir)
                target_dir.replace(backup_dir)

            try:
                staging_dir.replace(target_dir)
            except Exception:
                if (
                    backup_dir is not None
                    and backup_dir.exists()
                    and not target_dir.exists()
                ):
                    backup_dir.replace(target_dir)
                raise

            if backup_dir is not None and backup_dir.exists():
                shutil.rmtree(backup_dir)

            logger.info(
                "Restored raw SEPA data for %s into %s (extracted_files=%d, verified=%s)",
                date_str,
                target_dir,
                extracted_files_count,
                verify,
            )
            return RestoreDateOutcome(
                price_date=target_date,
                status="RESTORED",
                archive_path=archive_path,
                restored_dir=target_dir,
                extracted_files_count=extracted_files_count,
                verified_sha256=verify,
            )
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)

    def verify_date(self, archive_dir: Path, target_date: date) -> VerifyDateOutcome:
        """Performs full sidecar SHA-256, gzip/tar, and manifest verification for one date."""
        resolved_archive = archive_dir.expanduser().resolve()
        archive_path = archive_path_for_date(resolved_archive, target_date)
        sha256_path = sha256_path_for_archive(archive_path)

        if not archive_path.is_file():
            return VerifyDateOutcome(
                price_date=target_date,
                archive_path=archive_path,
                is_valid=False,
                sha256_ok=False,
                tar_ok=False,
                manifest_ok=False,
                error=f"Archive file not found: {archive_path}",
            )

        try:
            expected_sha = _parse_sha256_sidecar(sha256_path, archive_path.name)
        except RawArchiveError as exc:
            return VerifyDateOutcome(
                price_date=target_date,
                archive_path=archive_path,
                is_valid=False,
                sha256_ok=False,
                tar_ok=False,
                manifest_ok=False,
                error=str(exc),
            )

        try:
            _verify_archive_stream(
                archive_path=archive_path,
                expected_date=target_date,
                expected_sha256=expected_sha,
            )
            return VerifyDateOutcome(
                price_date=target_date,
                archive_path=archive_path,
                is_valid=True,
                sha256_ok=True,
                tar_ok=True,
                manifest_ok=True,
            )
        except RawArchiveIntegrityError as exc:
            err_msg = str(exc)
            sha_failed = "SHA-256 mismatch" in err_msg
            tar_failed = "Corrupt or unreadable tar.gz" in err_msg
            return VerifyDateOutcome(
                price_date=target_date,
                archive_path=archive_path,
                is_valid=False,
                sha256_ok=not sha_failed and not tar_failed,
                tar_ok=not tar_failed,
                manifest_ok=False,
                error=err_msg,
            )
