#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Synchronize Sur en Precios analytical SQLite databases, baskets, and reports.

Pulls consistent read-only snapshots of ``public.sqlite`` and ``evolution.sqlite``
plus incremental additive updates of ``data/baskets/`` and ``reports/`` from a
remote ingestion host (default: ``danielwaltherberns@100.124.218.2``) over SSH.

Explicitly excludes local-only and sensitive paths on both ends:
``user_data.sqlite``, ``control.sqlite``, ``config.yaml``, ``data/raw/``,
``data/tmp/``, and ``logs/``.

Designed for Linux and macOS targets using Python 3 standard library only
(zero third-party dependencies).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import errno
import fcntl
import hashlib
import io
import json
import logging
import os
import platform
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import threading
import time
import zlib
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("sur_en_precios.sync_databases")

__all__ = [
    "DEFAULT_REMOTE_WORKDIR",
    "DEFAULT_SOURCE",
    "EVOLUTION_DB_NAME",
    "EXIT_LOCKED",
    "EXIT_OFFLINE_OR_BUSY",
    "EXIT_OK",
    "EXIT_SAFETY_ERROR",
    "PUBLIC_DB_NAME",
    "SYNCED_DB_NAMES",
    "DbValidationMetrics",
    "LockError",
    "OfflineOrSshError",
    "RemoteBusyError",
    "RemoteDbInfo",
    "RemoteFileInfo",
    "RemoteProbeResult",
    "RollbackError",
    "SafetyGuardError",
    "SyncConfig",
    "SyncError",
    "SyncSummary",
    "main",
    "run_rollback",
    "run_sync",
]

DEFAULT_SOURCE = "danielwaltherberns@100.124.218.2"
DEFAULT_REMOTE_WORKDIR = "~/Info/sur_en_precios"
DEFAULT_LOCAL_WORKDIR_REL = Path("Info") / "sur_en_precios"

PUBLIC_DB_NAME = "public.sqlite"
EVOLUTION_DB_NAME = "evolution.sqlite"
SYNCED_DB_NAMES: tuple[str, str] = (PUBLIC_DB_NAME, EVOLUTION_DB_NAME)

SYNC_STATE_FILENAME = ".sync_state.json"
LOCK_FILENAME = ".sync_databases.lock"
SQLITE_MAGIC_HEADER = b"SQLite format 3\x00"
SQLITE_COMPANION_SUFFIXES: tuple[str, ...] = ("-wal", "-shm", "-journal")

PUBLIC_REQUIRED_TABLES: tuple[str, ...] = (
    "articles",
    "points_of_sale",
    "daily_prices",
    "daily_product_metrics",
)
PUBLIC_MAX_SHRINK_RATIO = 0.50

EVOLUTION_REQUIRED_TABLES: tuple[str, ...] = (
    "evolution_baskets",
    "evolution_runs",
    "evolution_daily_summaries",
    "evolution_daily_items",
)
EVOLUTION_MONOTONIC_TABLES: tuple[str, ...] = (
    "evolution_runs",
    "evolution_daily_summaries",
    "evolution_daily_items",
)

MIN_FREE_DISK_BUFFER_BYTES = 50 * 1024 * 1024  # 50 MiB safety margin

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_SAFETY_ERROR = 2
EXIT_OFFLINE_OR_BUSY = 75  # sysexits.h EX_TEMPFAIL
EXIT_LOCKED = 75

# Default safe target config.yaml written ONLY on brand-new uninitialized targets.
# Explicitly disables sync_to_web and daily evaluation, and stores zero secrets.
SAFE_DEFAULT_CONFIG_YAML = """\
app:
  name: "Sur en Precios"
  region: "AR-U"
  debug: false
database:
  public_db_filename: "public.sqlite"
  user_db_filename: "user_data.sqlite"
  control_db_filename: "control.sqlite"
  evolution_db_filename: "evolution.sqlite"
etl:
  insert_batch_size: 10000
  temp_dir: "data/tmp"
scraper:
  sepa_url: "https://datos.produccion.gob.ar/dataset/sepa-precios"
  raw_storage_dir: "data/raw"
  timeout_seconds: 120
logging:
  level: "INFO"
  log_dir: "logs"
  max_bytes: 10485760
  backup_count: 5
sync:
  sync_to_web: false
  server_url: ""
  api_token: ""
  chunk_size_bytes: 2097152
  timeout_seconds: 900
  staging_dir: "data/tmp/sync"
  retain_previous_slot: true
evolution:
  baskets_dir: "data/baskets"
  reports_dir: "reports"
  auto_evaluate_daily: false
  auto_generate_html_report: false
"""

REMOTE_PROBE_SCRIPT = r"""
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
from pathlib import Path

WRITER_PATTERNS = (
    "sur_en_precios.tools.run_daily_update",
    "sur_en_precios.tools.run_etl",
    "sur_en_precios.tools.run_basket_evolution",
    "run_daily_update.sh --project sur_en_precios",
)


def read_machine_id():
    for candidate in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            if candidate.exists():
                value = candidate.read_text(encoding="utf-8").strip()
                if value:
                    return value
        except OSError:
            pass
    if platform.system() == "Darwin":
        try:
            proc = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in proc.stdout.splitlines():
                if "IOPlatformUUID" in line and "=" in line:
                    return line.split("=", 1)[1].strip().strip('"')
        except OSError:
            pass
    return None


def find_active_writers():
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return []
    skip_pids = {os.getpid(), os.getppid()}
    found = []
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in skip_pids:
            continue
        cmdline_path = entry / "cmdline"
        try:
            raw = cmdline_path.read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        cmdline = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
        if "WRITER_PATTERNS" in cmdline:
            continue
        for pat in WRITER_PATTERNS:
            if pat in cmdline:
                found.append({"pid": pid, "cmdline": cmdline[:200]})
                break
    return found


def sha256_file(path):
    hasher = hashlib.sha256()
    with path.open("rb") as f_in:
        while True:
            chunk = f_in.read(262144)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


raw_workdir = sys.argv[1] if len(sys.argv) > 1 else "~/Info/sur_en_precios"
include_files = (sys.argv[2] == "1") if len(sys.argv) > 2 else True
workdir = Path(raw_workdir).expanduser().resolve()
data_dir = workdir / "data"

databases = {}
for db_name in ("public.sqlite", "evolution.sqlite"):
    db_path = data_dir / db_name
    journal_path = data_dir / f"{db_name}-journal"
    wal_path = data_dir / f"{db_name}-wal"
    if db_path.is_file():
        st = db_path.stat()
        wal_exists = wal_path.is_file()
        wal_size = wal_path.stat().st_size if wal_exists else 0
        databases[db_name] = {
            "exists": True,
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "has_journal": journal_path.exists(),
            "has_wal": wal_exists,
            "wal_size": wal_size,
        }
    else:
        databases[db_name] = {
            "exists": False,
            "size": 0,
            "mtime_ns": 0,
            "has_journal": journal_path.exists(),
            "has_wal": wal_path.exists(),
            "wal_size": 0,
        }

files = {}
if include_files and workdir.is_dir():
    for rel_root in (Path("data") / "baskets", Path("reports")):
        root_dir = workdir / rel_root
        if not root_dir.is_dir():
            continue
        for item in sorted(root_dir.rglob("*")):
            if item.is_symlink() or not item.is_file():
                continue
            rel = item.relative_to(workdir).as_posix()
            st = item.stat()
            files[rel] = {
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "sha256": sha256_file(item),
            }

result = {
    "machine_id": read_machine_id(),
    "hostname": socket.gethostname(),
    "resolved_workdir": str(workdir),
    "workdir_exists": workdir.is_dir(),
    "active_writers": find_active_writers(),
    "databases": databases,
    "files": files,
}
sys.stdout.write(json.dumps(result))
sys.stdout.flush()
"""

REMOTE_BACKUP_STREAM_SCRIPT = r"""
import gzip
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STALE_TMP_SECONDS = 7200
TMP_PREFIX = "surenprecios_sync_"


def cleanup_stale_tmp_dirs():
    tmp_root = Path(tempfile.gettempdir())
    now = time.time()
    uid = os.getuid()
    try:
        for entry in tmp_root.glob(f"{TMP_PREFIX}*"):
            if not entry.is_dir() or entry.is_symlink():
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            if st.st_uid == uid and (now - st.st_mtime) > STALE_TMP_SECONDS:
                shutil.rmtree(entry, ignore_errors=True)
    except OSError:
        pass


def handle_signal(signum, _frame):
    raise SystemExit(128 + signum)


for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGPIPE):
    signal.signal(sig, handle_signal)

if len(sys.argv) != 2:
    sys.stderr.write("Usage: remote_backup <db_path>\n")
    raise SystemExit(2)

src_path = Path(sys.argv[1]).expanduser().resolve()
if not src_path.is_file():
    sys.stderr.write(f"Source database not found: {src_path}\n")
    raise SystemExit(3)

cleanup_stale_tmp_dirs()
tmp_dir = Path(tempfile.mkdtemp(prefix=TMP_PREFIX))
try:
    dst_path = tmp_dir / src_path.name
    src_uri = f"{src_path.as_uri()}?mode=ro"
    src_conn = sqlite3.connect(src_uri, uri=True, timeout=60.0)
    try:
        dst_conn = sqlite3.connect(str(dst_path), timeout=60.0)
        try:
            src_conn.backup(dst_conn, pages=2000, sleep=0.2)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()

    hasher = hashlib.sha256()
    with dst_path.open("rb") as f_hash:
        while True:
            chunk = f_hash.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    digest = hasher.hexdigest()
    size = dst_path.stat().st_size

    header = json.dumps({"sha256": digest, "size": size}) + "\n"
    sys.stdout.buffer.write(header.encode("utf-8"))
    sys.stdout.buffer.flush()

    compressor = shutil.which("pigz") or shutil.which("gzip")
    if compressor:
        proc = subprocess.run([compressor, "-c", str(dst_path)], check=False)
        if proc.returncode != 0:
            raise SystemExit(proc.returncode)
    else:
        with (
            dst_path.open("rb") as f_in,
            gzip.GzipFile(
                fileobj=sys.stdout.buffer, mode="wb", compresslevel=6
            ) as gz_out,
        ):
            shutil.copyfileobj(f_in, gz_out, length=1024 * 1024)
        sys.stdout.buffer.flush()
finally:
    shutil.rmtree(tmp_dir, ignore_errors=True)
"""

REMOTE_TAR_STREAM_SCRIPT = r"""
import json
import sys
import tarfile
from pathlib import Path

payload = json.loads(sys.stdin.read() or "{}")
workdir = Path(payload["remote_workdir"]).expanduser().resolve()
relpaths = payload.get("relpaths", [])
allowed_prefixes = ("data/baskets/", "reports/")

with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as tar:
    for rel in relpaths:
        if (
            not isinstance(rel, str)
            or rel.startswith("/")
            or "\x00" in rel
            or ".." in Path(rel).parts
            or not rel.startswith(allowed_prefixes)
        ):
            raise ValueError(f"Disallowed relative path: {rel!r}")
        full_path = (workdir / rel).resolve()
        try:
            full_path.relative_to(workdir)
        except ValueError as exc:
            raise ValueError(f"Path escapes workdir: {rel!r}") from exc
        if full_path.is_symlink() or not full_path.is_file():
            continue
        tar.add(full_path, arcname=rel, recursive=False)
sys.stdout.buffer.flush()
"""


class SyncError(RuntimeError):
    """Base error raised for fatal database synchronization failures."""

    exit_code: int = EXIT_ERROR


class OfflineOrSshError(SyncError):
    """Raised when the remote host is unreachable or SSH transport drops."""

    exit_code: int = EXIT_OFFLINE_OR_BUSY


class RemoteBusyError(SyncError):
    """Raised when the remote ETL pipeline is actively modifying databases."""

    exit_code: int = EXIT_OFFLINE_OR_BUSY


class LockError(SyncError):
    """Raised when another local instance already holds the sync lock."""

    exit_code: int = EXIT_LOCKED


class SafetyGuardError(SyncError):
    """Raised when a safety check blocks a potentially destructive operation."""

    exit_code: int = EXIT_SAFETY_ERROR


class RollbackError(SyncError):
    """Raised when rollback cannot safely restore a backup database."""

    exit_code: int = EXIT_ERROR


@dataclasses.dataclass(frozen=True, slots=True)
class SyncConfig:
    """Resolved runtime configuration for database synchronization."""

    source: str
    remote_workdir: str
    local_workdir: Path
    identity_file: Path | None = None
    port: int | None = None
    ssh_timeout: int = 10
    wait_busy_seconds: int = 300
    wait_busy_interval: int = 15
    dry_run: bool = False
    force: bool = False
    clear_slots: bool = False
    allow_offline: bool = False
    accept_new_hostkey: bool = False
    json_logs: bool = False


@dataclasses.dataclass(frozen=True, slots=True)
class RemoteDbInfo:
    """Metadata describing a remote SQLite database file."""

    name: str
    exists: bool
    size: int
    mtime_ns: int
    has_journal: bool
    has_wal: bool
    wal_size: int


@dataclasses.dataclass(frozen=True, slots=True)
class RemoteFileInfo:
    """Metadata describing a remote auxiliary file in baskets/ or reports/."""

    relpath: str
    size: int
    mtime_ns: int
    sha256: str


@dataclasses.dataclass(frozen=True, slots=True)
class RemoteProbeResult:
    """Snapshot of remote host identity, writer status, DBs, and files."""

    machine_id: str | None
    hostname: str
    resolved_workdir: str
    workdir_exists: bool
    active_writers: tuple[dict[str, Any], ...]
    databases: dict[str, RemoteDbInfo]
    files: dict[str, RemoteFileInfo]

    def busy_reasons(self) -> list[str]:
        """Returns human-readable reasons if remote pipelines are actively writing."""
        reasons: list[str] = []
        for writer in self.active_writers:
            reasons.append(
                f"active process pid={writer.get('pid')}: {writer.get('cmdline', '')}"
            )
        for db_info in self.databases.values():
            if db_info.has_journal:
                reasons.append(f"{db_info.name}-journal present on remote host")
            if db_info.has_wal and db_info.wal_size > 0:
                reasons.append(
                    f"non-empty {db_info.name}-wal ({db_info.wal_size} bytes) on remote host"
                )
        return reasons


@dataclasses.dataclass(frozen=True, slots=True)
class DbValidationMetrics:
    """Structural and row-count metrics extracted from a SQLite database."""

    table_counts: dict[str, int]
    max_evolution_date: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class SyncSummary:
    """Structured summary of a completed synchronization run."""

    updated_dbs: tuple[str, ...]
    skipped_dbs: tuple[str, ...]
    updated_files: tuple[str, ...]
    skipped_files: int
    bootstrapped_config: bool
    dry_run: bool


class _JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON events for cron/cloud log ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(*, json_logs: bool, verbose: bool, quiet: bool) -> None:
    """Configures stderr logging in either structured JSON or human-readable form."""
    if quiet:
        level = logging.WARNING
    elif verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO

    handler = logging.StreamHandler(sys.stderr)
    if json_logs:
        handler.setFormatter(_JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s [%(levelname)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )

    root = logging.getLogger("sur_en_precios")
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False


def resolve_local_workdir(cli_workdir: str | None) -> Path:
    """Resolves local workdir via CLI flag, WORKING_DIRECTORY env, or default."""
    raw = cli_workdir or os.environ.get("WORKING_DIRECTORY")
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / DEFAULT_LOCAL_WORKDIR_REL).expanduser().resolve()


def read_local_machine_id() -> str | None:
    """Reads stable host machine identifier on Linux or macOS."""
    for candidate in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            if candidate.exists():
                value = candidate.read_text(encoding="utf-8").strip()
                if value:
                    return value
        except OSError:
            continue
    if platform.system() == "Darwin":
        try:
            proc = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in proc.stdout.splitlines():
                if "IOPlatformUUID" in line and "=" in line:
                    return line.split("=", 1)[1].strip().strip('"')
        except OSError:
            return None
    return None


def extract_host_from_source(source: str) -> str:
    """Extracts the hostname or IP portion from a ``[user@]host`` SSH target."""
    if "@" in source:
        return source.rsplit("@", 1)[1].strip("[]")
    return source.strip("[]")


def is_local_ip_address(host: str) -> bool:
    """Returns True if ``host`` resolves to an address bound to this local machine."""
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        addr_infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        ip_str = str(sockaddr[0])
        if ip_str in ("127.0.0.1", "::1"):
            return True
        sock: socket.socket | None = None
        try:
            sock = socket.socket(family, socket.SOCK_DGRAM)
            sock.bind((ip_str, 0))
            return True
        except OSError:
            continue
        finally:
            if sock is not None:
                sock.close()
    return False


def assert_not_self_sync(
    config: SyncConfig,
    probe: RemoteProbeResult,
    *,
    local_machine_id: str | None = None,
    local_hostname: str | None = None,
) -> None:
    """Refuses synchronization if the remote source is this very machine."""
    local_mid = (
        local_machine_id if local_machine_id is not None else read_local_machine_id()
    )
    local_host = local_hostname if local_hostname is not None else socket.gethostname()
    source_host = extract_host_from_source(config.source)

    same_machine = False
    reason = ""
    if local_mid and probe.machine_id and local_mid == probe.machine_id:
        same_machine = True
        reason = f"matching machine-id ({local_mid[:8]}...)"
    elif is_local_ip_address(source_host):
        same_machine = True
        reason = f"source host '{source_host}' is bound to a local network interface"
    elif (
        not local_mid
        and local_host
        and probe.hostname
        and local_host == probe.hostname
        and str(config.local_workdir.resolve()) == probe.resolved_workdir
    ):
        same_machine = True
        reason = (
            f"matching hostname '{local_host}' and workdir '{probe.resolved_workdir}'"
        )

    if same_machine:
        raise SafetyGuardError(
            f"Self-sync guard triggered ({reason}): refusing to sync "
            f"'{config.source}:{probe.resolved_workdir}' onto this same machine "
            f"('{config.local_workdir}')."
        )


def compute_sha256(file_path: Path) -> str:
    """Computes lowercase hexadecimal SHA-256 digest of a local file."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as f_in:
        while True:
            chunk = f_in.read(262144)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def fsync_directory(dir_path: Path) -> None:
    """Best-effort fsync of a directory descriptor after atomic rename."""
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    fd: int | None = None
    try:
        fd = os.open(dir_path, flags)
        os.fsync(fd)
    except OSError as exc:
        logger.debug("Directory fsync skipped for %s: %s", dir_path, exc)
    finally:
        if fd is not None:
            os.close(fd)


def atomic_write_text(target_path: Path, content: str) -> None:
    """Atomically writes UTF-8 text to ``target_path`` via sibling temporary file."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.sync.{os.getpid()}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8") as f_out:
            f_out.write(content)
            f_out.flush()
            os.fsync(f_out.fileno())
        tmp_path.replace(target_path)
        fsync_directory(target_path.parent)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    """Atomically writes formatted JSON to ``target_path``."""
    atomic_write_text(target_path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


@contextlib.contextmanager
def acquire_sync_lock(workdir: Path) -> Iterator[None]:
    """Acquires an exclusive non-blocking POSIX flock for single-instance execution."""
    workdir.mkdir(parents=True, exist_ok=True)
    lock_path = workdir / LOCK_FILENAME
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LockError(
                f"Another sync_databases.py process is already running (lock: {lock_path})."
            ) from exc
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise LockError(
                    f"Another sync_databases.py process is already running (lock: {lock_path})."
                ) from exc
            raise
        try:
            lock_file.seek(0)
            lock_file.truncate()
            lock_file.write(f"pid={os.getpid()}\n")
            lock_file.flush()
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def cleanup_orphaned_temp_files(workdir: Path) -> None:
    """Removes leftover temporary staging files from prior killed sync runs."""
    patterns = (".*.sync.*.tmp", ".*.bak.*.tmp", ".*.rollback.*.tmp")
    search_dirs = (
        workdir,
        workdir / "data",
        workdir / "data" / "baskets",
        workdir / "reports",
    )
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for pattern in patterns:
            for orphan in directory.glob(pattern):
                if orphan.is_file() and not orphan.is_symlink():
                    logger.debug("Removing orphaned temp file: %s", orphan)
                    orphan.unlink(missing_ok=True)


def ensure_local_workdir_bootstrapped(workdir: Path, *, dry_run: bool) -> bool:
    """Ensures local directory layout and creates a safe default config.yaml if missing.

    Never modifies an existing ``config.yaml``. Returns True if ``config.yaml``
    was newly created (or would be created during ``--dry-run``).
    """
    config_path = workdir / "config.yaml"
    needs_config = not config_path.exists()
    if dry_run:
        if needs_config:
            logger.info("[dry-run] Would bootstrap safe default %s", config_path)
        return needs_config

    for sub in (
        workdir,
        workdir / "data",
        workdir / "data" / "baskets",
        workdir / "reports",
        workdir / "logs",
    ):
        sub.mkdir(parents=True, exist_ok=True)

    if needs_config:
        atomic_write_text(config_path, SAFE_DEFAULT_CONFIG_YAML)
        logger.info(
            "Bootstrapped safe default configuration (sync_to_web=false): %s",
            config_path,
        )
    return needs_config


def check_or_clear_catalog_slots(
    data_dir: Path, *, clear_slots: bool, dry_run: bool
) -> None:
    """Detects Red/Green catalog_state.json files that would shadow public.sqlite."""
    state_path = data_dir / "catalog_state.json"
    meta_path = data_dir / "catalog_meta.json"
    if not state_path.exists():
        return

    active_slot: str | None = None
    previous_slot: str | None = None
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            active_slot = raw.get("active_slot")
            previous_slot = raw.get("previous_slot")
    except (OSError, ValueError) as exc:
        logger.warning("Could not parse existing %s: %s", state_path, exc)

    slot_files = [
        p
        for p in (data_dir / "public_red.sqlite", data_dir / "public_green.sqlite")
        if p.exists()
    ]

    if not clear_slots:
        raise SafetyGuardError(
            f"Found Red/Green slot state file '{state_path}' "
            f"(active_slot={active_slot!r}, previous_slot={previous_slot!r}). "
            "Sur en Precios prioritizes public_red.sqlite / public_green.sqlite over "
            "public.sqlite whenever catalog_state.json exists, so syncing public.sqlite "
            "would be silently ignored. Re-run with --clear-slots to remove slot pointers."
        )

    if dry_run:
        logger.info(
            "[dry-run] Would remove %s (and %s if present) to clear Red/Green slots",
            state_path,
            meta_path,
        )
        return

    state_path.unlink(missing_ok=True)
    meta_path.unlink(missing_ok=True)
    logger.warning(
        "Cleared Red/Green slot pointer files (%s, %s).",
        state_path.name,
        meta_path.name,
    )
    if slot_files:
        logger.warning(
            "Old slot database files remain on disk and may be deleted manually to reclaim space: %s",
            ", ".join(p.name for p in slot_files),
        )


def build_ssh_base_cmd(config: SyncConfig) -> list[str]:
    """Builds the hardened non-interactive OpenSSH command prefix."""
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={config.ssh_timeout}",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        f"StrictHostKeyChecking={'accept-new' if config.accept_new_hostkey else 'yes'}",
        "-o",
        "LogLevel=ERROR",
    ]
    if config.identity_file is not None:
        cmd.extend(["-i", str(config.identity_file.expanduser().resolve())])
    if config.port is not None:
        cmd.extend(["-p", str(config.port)])
    cmd.append(config.source)
    return cmd


def classify_ssh_failure(returncode: int, stderr_text: str, source: str) -> SyncError:
    """Distinguishes host-key/auth security failures from transient offline errors."""
    lower = stderr_text.lower()
    if (
        "host key verification failed" in lower
        or "remote host identification has changed" in lower
        or "offending" in lower
    ):
        return SafetyGuardError(
            f"SSH host key verification failed for '{source}'. "
            "Verify the host fingerprint manually (or pass --accept-new-hostkey on first trust). "
            f"SSH stderr: {stderr_text.strip()}"
        )
    if (
        "permission denied" in lower
        or "too many authentication failures" in lower
        or "no such identity" in lower
    ):
        return SyncError(
            f"SSH cryptographic authentication failed for '{source}'. "
            f"Check your SSH key/agent configuration. SSH stderr: {stderr_text.strip()}"
        )

    offline_markers = (
        "connection timed out",
        "operation timed out",
        "no route to host",
        "network is unreachable",
        "could not resolve hostname",
        "temporary failure in name resolution",
        "connection refused",
        "connection reset",
        "broken pipe",
        "connection closed by",
        "kex_exchange_identification",
        "client_loop: send disconnect",
    )
    if returncode == 255 or any(marker in lower for marker in offline_markers):
        return OfflineOrSshError(
            f"Remote host '{source}' is unreachable or SSH transport failed "
            f"(exit {returncode}): {stderr_text.strip() or 'no stderr'}"
        )

    return SyncError(
        f"Remote command on '{source}' failed (exit {returncode}): "
        f"{stderr_text.strip() or 'no stderr'}"
    )


def probe_remote_host(
    config: SyncConfig, *, include_files: bool = True
) -> RemoteProbeResult:
    """Executes the read-only remote metadata and writer-status probe over SSH."""
    include_flag = "1" if include_files else "0"
    ssh_cmd = build_ssh_base_cmd(config) + [
        f"python3 - {shlex.quote(config.remote_workdir)} {include_flag}"
    ]

    try:
        proc = subprocess.run(
            ssh_cmd,
            input=REMOTE_PROBE_SCRIPT.encode("utf-8"),
            capture_output=True,
            timeout=max(config.ssh_timeout + 30, 60),
            check=False,
        )
    except FileNotFoundError as exc:
        raise SyncError(
            "OpenSSH client ('ssh') not found in PATH on this machine."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise OfflineOrSshError(
            f"Timed out probing remote host '{config.source}'."
        ) from exc

    stderr_text = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise classify_ssh_failure(proc.returncode, stderr_text, config.source)

    stdout_text = proc.stdout.decode("utf-8", errors="replace").strip()
    try:
        data = json.loads(stdout_text)
    except ValueError as exc:
        raise SyncError(
            f"Remote probe returned invalid JSON: {stdout_text[:200]!r}"
        ) from exc

    databases: dict[str, RemoteDbInfo] = {}
    for db_name, info in data.get("databases", {}).items():
        databases[db_name] = RemoteDbInfo(
            name=db_name,
            exists=bool(info.get("exists", False)),
            size=int(info.get("size", 0)),
            mtime_ns=int(info.get("mtime_ns", 0)),
            has_journal=bool(info.get("has_journal", False)),
            has_wal=bool(info.get("has_wal", False)),
            wal_size=int(info.get("wal_size", 0)),
        )

    files: dict[str, RemoteFileInfo] = {}
    for relpath, finfo in data.get("files", {}).items():
        files[relpath] = RemoteFileInfo(
            relpath=relpath,
            size=int(finfo.get("size", 0)),
            mtime_ns=int(finfo.get("mtime_ns", 0)),
            sha256=str(finfo.get("sha256", "")),
        )

    return RemoteProbeResult(
        machine_id=data.get("machine_id"),
        hostname=str(data.get("hostname", "")),
        resolved_workdir=str(data.get("resolved_workdir", "")),
        workdir_exists=bool(data.get("workdir_exists", False)),
        active_writers=tuple(data.get("active_writers", ())),
        databases=databases,
        files=files,
    )


def wait_until_remote_idle(config: SyncConfig) -> RemoteProbeResult:
    """Probes the remote host, polling while the daily ETL pipeline is active."""
    deadline = time.monotonic() + max(config.wait_busy_seconds, 0)
    attempt = 0
    while True:
        attempt += 1
        probe = probe_remote_host(config, include_files=True)
        if not probe.workdir_exists:
            raise SyncError(
                f"Remote working directory '{probe.resolved_workdir}' does not exist "
                f"on '{config.source}' (configured: '{config.remote_workdir}')."
            )

        busy_reasons = probe.busy_reasons()
        if not busy_reasons:
            return probe

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RemoteBusyError(
                f"Remote host '{config.source}' is busy after waiting "
                f"{config.wait_busy_seconds}s: {'; '.join(busy_reasons)}"
            )

        sleep_sec = min(float(config.wait_busy_interval), remaining)
        logger.warning(
            "Remote pipeline busy (attempt %d): %s. Retrying in %.0fs...",
            attempt,
            "; ".join(busy_reasons),
            sleep_sec,
        )
        time.sleep(sleep_sec)


def load_sync_state(data_dir: Path) -> dict[str, Any]:
    """Loads local .sync_state.json tracking last synced remote metadata."""
    state_path = data_dir / SYNC_STATE_FILENAME
    if not state_path.is_file():
        return {"version": 1, "databases": {}}
    try:
        parsed = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            return parsed
    except (OSError, ValueError) as exc:
        logger.warning("Ignoring corrupt sync state %s: %s", state_path, exc)
    return {"version": 1, "databases": {}}


def is_database_unchanged(
    *,
    db_name: str,
    remote_db: RemoteDbInfo,
    local_db_path: Path,
    state: dict[str, Any],
    source: str,
    resolved_remote_workdir: str,
) -> bool:
    """Returns True when local DB already matches the last verified remote state."""
    if not local_db_path.is_file():
        return False
    if state.get("source") != source:
        return False
    if state.get("remote_workdir") != resolved_remote_workdir:
        return False

    recorded = state.get("databases", {}).get(db_name)
    if not isinstance(recorded, dict):
        return False

    try:
        local_stat = local_db_path.stat()
    except OSError:
        return False

    if local_stat.st_size <= 0:
        return False

    return (
        recorded.get("remote_size") == remote_db.size
        and recorded.get("remote_mtime_ns") == remote_db.mtime_ns
        and recorded.get("local_size") == local_stat.st_size
        and recorded.get("local_mtime_ns") == local_stat.st_mtime_ns
    )


def compute_changed_aux_files(
    workdir: Path, remote_files: dict[str, RemoteFileInfo]
) -> tuple[list[RemoteFileInfo], int]:
    """Determines which auxiliary files in baskets/ and reports/ are new or changed."""
    changed: list[RemoteFileInfo] = []
    skipped = 0
    for relpath, rinfo in sorted(remote_files.items()):
        if not is_safe_aux_relpath(relpath):
            raise SafetyGuardError(
                f"Unsafe remote auxiliary path rejected: {relpath!r}"
            )
        local_path = workdir / relpath
        if local_path.is_file() and not local_path.is_symlink():
            st = local_path.stat()
            if st.st_size == rinfo.size and compute_sha256(local_path) == rinfo.sha256:
                skipped += 1
                continue
        changed.append(rinfo)
    return changed, skipped


def is_safe_aux_relpath(relpath: str) -> bool:
    """Validates that a relative path stays strictly within data/baskets/ or reports/."""
    if not relpath or relpath.startswith("/") or "\x00" in relpath:
        return False
    parts = Path(relpath).parts
    if any(part in ("", ".", "..") for part in parts):
        return False
    return relpath.startswith(("data/baskets/", "reports/"))


def check_local_disk_space(target_dir: Path, required_bytes: int) -> None:
    """Verifies sufficient free disk space before writing staged files."""
    target_dir.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(target_dir)
    needed = required_bytes + MIN_FREE_DISK_BUFFER_BYTES
    if usage.free < needed:
        raise SafetyGuardError(
            f"Insufficient free disk space in '{target_dir}': "
            f"{usage.free // (1024 * 1024)} MiB free, "
            f"need at least {needed // (1024 * 1024)} MiB."
        )


def stream_remote_db_backup(
    config: SyncConfig,
    remote_db_path_str: str,
    staged_path: Path,
) -> tuple[str, int]:
    """Streams a consistent compressed SQLite backup from the remote host to ``staged_path``."""
    ssh_cmd = build_ssh_base_cmd(config) + [
        f"python3 - {shlex.quote(remote_db_path_str)}"
    ]

    try:
        proc = subprocess.Popen(
            ssh_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise SyncError(
            "OpenSSH client ('ssh') not found in PATH on this machine."
        ) from exc

    stderr_chunks: list[bytes] = []

    def _drain_stderr(stream: io.BufferedReader) -> None:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            stderr_chunks.append(chunk)

    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stderr is not None

    stderr_thread = threading.Thread(
        target=_drain_stderr, args=(proc.stderr,), daemon=True
    )
    stderr_thread.start()

    try:
        try:
            proc.stdin.write(REMOTE_BACKUP_STREAM_SCRIPT.encode("utf-8"))
            proc.stdin.close()
        except BrokenPipeError:
            pass

        header_line = proc.stdout.readline()
        if not header_line:
            proc.wait()
            stderr_thread.join(timeout=5)
            stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
            if proc.returncode != 0:
                raise classify_ssh_failure(proc.returncode, stderr_text, config.source)
            raise SyncError(
                f"Remote backup stream for '{remote_db_path_str}' returned empty output."
            )

        try:
            header = json.loads(header_line.decode("utf-8"))
            expected_sha256 = str(header["sha256"]).lower()
            expected_size = int(header["size"])
        except (ValueError, KeyError, UnicodeDecodeError) as exc:
            proc.kill()
            proc.wait()
            stderr_thread.join(timeout=5)
            raise SyncError(
                f"Malformed backup header from remote host: {header_line[:200]!r}"
            ) from exc

        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        hasher = hashlib.sha256()
        written_bytes = 0

        staged_path.parent.mkdir(parents=True, exist_ok=True)
        with staged_path.open("wb") as f_out:
            while True:
                compressed = proc.stdout.read(262144)
                if not compressed:
                    break
                decompressed = decompressor.decompress(compressed)
                if decompressed:
                    f_out.write(decompressed)
                    hasher.update(decompressed)
                    written_bytes += len(decompressed)
            tail = decompressor.flush()
            if tail:
                f_out.write(tail)
                hasher.update(tail)
                written_bytes += len(tail)
            f_out.flush()
            os.fsync(f_out.fileno())

        returncode = proc.wait()
        stderr_thread.join(timeout=5)
        stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
        if returncode != 0:
            raise classify_ssh_failure(returncode, stderr_text, config.source)

        if not decompressor.eof:
            raise SyncError(
                f"Truncated gzip stream while downloading '{remote_db_path_str}'."
            )

        actual_sha256 = hasher.hexdigest()
        if written_bytes != expected_size:
            raise SyncError(
                f"Size mismatch for '{remote_db_path_str}': "
                f"expected {expected_size} bytes, received {written_bytes} bytes."
            )
        if actual_sha256 != expected_sha256:
            raise SyncError(
                f"SHA-256 mismatch for '{remote_db_path_str}': "
                f"expected {expected_sha256}, received {actual_sha256}."
            )

        return actual_sha256, written_bytes
    except Exception:
        staged_path.unlink(missing_ok=True)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        stderr_thread.join(timeout=2)
        raise


def inspect_sqlite_database(
    db_path: Path, db_name: str, *, run_integrity_check: bool = True
) -> DbValidationMetrics:
    """Validates SQLite header, integrity, required schema, and extracts row counts."""
    if not db_path.is_file():
        raise SafetyGuardError(f"Database file missing: {db_path}")

    with db_path.open("rb") as f_hdr:
        magic = f_hdr.read(len(SQLITE_MAGIC_HEADER))
    if magic != SQLITE_MAGIC_HEADER:
        raise SafetyGuardError(f"File '{db_path}' is not a valid SQLite 3 database.")

    required_tables = (
        PUBLIC_REQUIRED_TABLES
        if db_name == PUBLIC_DB_NAME
        else EVOLUTION_REQUIRED_TABLES
    )

    uri = f"{db_path.expanduser().resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise SafetyGuardError(
            f"Failed opening SQLite database '{db_path}': {exc}"
        ) from exc

    try:
        if run_integrity_check:
            rows = conn.execute("PRAGMA integrity_check(1)").fetchall()
            if not rows or rows[0][0] != "ok":
                detail = rows[0][0] if rows else "empty response"
                raise SafetyGuardError(
                    f"SQLite integrity_check failed for '{db_path}': {detail}"
                )

        existing_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        missing = [t for t in required_tables if t not in existing_tables]
        if missing:
            raise SafetyGuardError(
                f"Database '{db_name}' at '{db_path}' is missing required tables: "
                f"{', '.join(missing)}"
            )

        table_counts: dict[str, int] = {}
        for table in required_tables:
            row = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()
            table_counts[table] = int(row[0]) if row is not None else 0

        max_evo_date: str | None = None
        if db_name == EVOLUTION_DB_NAME:
            row = conn.execute(
                'SELECT MAX(price_date) FROM "evolution_daily_summaries"'
            ).fetchone()
            if row is not None and row[0] is not None:
                max_evo_date = str(row[0])

        return DbValidationMetrics(
            table_counts=table_counts,
            max_evolution_date=max_evo_date,
        )
    except sqlite3.Error as exc:
        raise SafetyGuardError(
            f"SQLite validation query failed for '{db_path}': {exc}"
        ) from exc
    finally:
        conn.close()


def validate_candidate_against_local(
    *,
    db_name: str,
    candidate_metrics: DbValidationMetrics,
    existing_local_path: Path,
    force: bool,
) -> None:
    """Enforces non-empty and anti-shrink/wipe safety guards on a candidate database."""
    if db_name == PUBLIC_DB_NAME:
        empty_tables = [
            t
            for t in PUBLIC_REQUIRED_TABLES
            if candidate_metrics.table_counts.get(t, 0) <= 0
        ]
        if empty_tables and not force:
            raise SafetyGuardError(
                f"Candidate '{db_name}' has zero rows in core tables: "
                f"{', '.join(empty_tables)}. Refusing to overwrite (use --force to override)."
            )

    if not existing_local_path.is_file() or existing_local_path.stat().st_size == 0:
        return

    try:
        local_metrics = inspect_sqlite_database(
            existing_local_path, db_name, run_integrity_check=False
        )
    except SafetyGuardError as exc:
        logger.warning(
            "Existing local '%s' failed inspection (%s); allowing replacement to heal it.",
            existing_local_path,
            exc,
        )
        return

    if force:
        return

    if db_name == PUBLIC_DB_NAME:
        for table in PUBLIC_REQUIRED_TABLES:
            old_count = local_metrics.table_counts.get(table, 0)
            new_count = candidate_metrics.table_counts.get(table, 0)
            if old_count > 0 and new_count < int(old_count * PUBLIC_MAX_SHRINK_RATIO):
                raise SafetyGuardError(
                    f"Shrink guard triggered for '{db_name}' table '{table}': "
                    f"local has {old_count} rows, remote candidate has {new_count} rows "
                    f"(>{int((1 - PUBLIC_MAX_SHRINK_RATIO) * 100)}% drop). "
                    "Refusing to overwrite (use --force to override)."
                )
    elif db_name == EVOLUTION_DB_NAME:
        for table in EVOLUTION_MONOTONIC_TABLES:
            old_count = local_metrics.table_counts.get(table, 0)
            new_count = candidate_metrics.table_counts.get(table, 0)
            if new_count < old_count:
                raise SafetyGuardError(
                    f"Historical shrink guard triggered for '{db_name}' table '{table}': "
                    f"local has {old_count} rows, remote candidate only has {new_count} rows. "
                    "Refusing to overwrite historical evolution data (use --force to override)."
                )
        if (
            local_metrics.max_evolution_date
            and candidate_metrics.max_evolution_date
            and candidate_metrics.max_evolution_date < local_metrics.max_evolution_date
        ):
            raise SafetyGuardError(
                f"Historical date regression guard triggered for '{db_name}': "
                f"local max price_date is {local_metrics.max_evolution_date}, "
                f"remote candidate max price_date is {candidate_metrics.max_evolution_date}. "
                "Refusing to overwrite (use --force to override)."
            )


def check_local_wal_safety(target_db_path: Path, *, force: bool) -> None:
    """Aborts if a non-empty local WAL file suggests uncommitted local writes."""
    wal_path = target_db_path.with_name(f"{target_db_path.name}-wal")
    if wal_path.is_file() and wal_path.stat().st_size > 0 and not force:
        raise SafetyGuardError(
            f"Local database '{target_db_path}' has a non-empty WAL file "
            f"('{wal_path}', {wal_path.stat().st_size} bytes). "
            "Close local writers or pass --force to replace it."
        )


def remove_sqlite_companion_files(target_db_path: Path) -> None:
    """Removes stale SQLite -wal, -shm, and -journal sidecar files before swap."""
    for suffix in SQLITE_COMPANION_SUFFIXES:
        companion = target_db_path.with_name(f"{target_db_path.name}{suffix}")
        if companion.exists():
            logger.debug("Removing SQLite companion file: %s", companion)
            companion.unlink(missing_ok=True)


def create_zero_gap_backup(source_path: Path, backup_path: Path) -> None:
    """Creates/replaces ``backup_path`` from ``source_path`` without removing source.

    Uses a POSIX hard link for instantaneous zero-copy backup and falls back to
    an fsynced file copy if hard links are unsupported on the filesystem.
    """
    if not source_path.is_file():
        return

    tmp_bak = backup_path.with_name(f".{backup_path.name}.bak.{os.getpid()}.tmp")
    tmp_bak.unlink(missing_ok=True)
    try:
        try:
            tmp_bak.hardlink_to(source_path)
        except OSError as exc:
            if exc.errno not in (
                errno.EXDEV,
                errno.EPERM,
                errno.EOPNOTSUPP,
                errno.EMLINK,
            ):
                raise
            check_local_disk_space(backup_path.parent, source_path.stat().st_size)
            shutil.copy2(source_path, tmp_bak)
            with tmp_bak.open("rb") as f_sync:
                os.fsync(f_sync.fileno())
        tmp_bak.replace(backup_path)
        fsync_directory(backup_path.parent)
    except Exception:
        tmp_bak.unlink(missing_ok=True)
        raise


def atomic_install_database(
    *, staged_path: Path, target_path: Path, backup_path: Path, force: bool
) -> None:
    """Backs up the current database, cleans stale sidecars, and swaps staged file in."""
    check_local_wal_safety(target_path, force=force)
    if target_path.is_file():
        create_zero_gap_backup(target_path, backup_path)
    remove_sqlite_companion_files(target_path)
    staged_path.replace(target_path)
    fsync_directory(target_path.parent)


def stage_auxiliary_files(
    config: SyncConfig,
    changed_files: list[RemoteFileInfo],
    workdir: Path,
) -> list[tuple[Path, Path, str]]:
    """Downloads only new/changed files in data/baskets/ and reports/ into temp files."""
    if not changed_files:
        return []

    expected_by_rel = {item.relpath: item for item in changed_files}
    ssh_cmd = build_ssh_base_cmd(config) + [
        f"python3 -c {shlex.quote(REMOTE_TAR_STREAM_SCRIPT)}"
    ]
    req_bytes = json.dumps(
        {
            "remote_workdir": config.remote_workdir,
            "relpaths": [item.relpath for item in changed_files],
        }
    ).encode("utf-8")

    try:
        proc = subprocess.Popen(
            ssh_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise SyncError(
            "OpenSSH client ('ssh') not found in PATH on this machine."
        ) from exc

    stderr_chunks: list[bytes] = []

    def _feed_stdin(stream: io.BufferedWriter) -> None:
        try:
            stream.write(req_bytes)
            stream.close()
        except BrokenPipeError:
            pass

    def _drain_stderr(stream: io.BufferedReader) -> None:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            stderr_chunks.append(chunk)

    assert proc.stdin is not None
    assert proc.stdout is not None
    assert proc.stderr is not None

    stdin_thread = threading.Thread(target=_feed_stdin, args=(proc.stdin,), daemon=True)
    stderr_thread = threading.Thread(
        target=_drain_stderr, args=(proc.stderr,), daemon=True
    )
    stdin_thread.start()
    stderr_thread.start()

    staged_map: list[tuple[Path, Path, str]] = []
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|gz") as tar:
            for member in tar:
                relpath = member.name.lstrip("./")
                if not member.isfile() or member.issym() or member.islnk():
                    raise SafetyGuardError(
                        f"Refusing non-regular tar entry from remote: {member.name!r}"
                    )
                if not is_safe_aux_relpath(relpath) or relpath not in expected_by_rel:
                    raise SafetyGuardError(
                        f"Unexpected file in remote tar stream: {member.name!r}"
                    )
                expected = expected_by_rel[relpath]
                dest_path = (workdir / relpath).resolve()
                try:
                    dest_path.relative_to(workdir.resolve())
                except ValueError as exc:
                    raise SafetyGuardError(
                        f"Destination path escapes workdir: {relpath!r}"
                    ) from exc

                dest_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path = dest_path.with_name(
                    f".{dest_path.name}.sync.{os.getpid()}.tmp"
                )
                extracted = tar.extractfile(member)
                if extracted is None:
                    raise SyncError(f"Could not extract tar entry {relpath!r}")

                hasher = hashlib.sha256()
                written = 0
                with extracted, tmp_path.open("wb") as f_out:
                    while True:
                        chunk = extracted.read(262144)
                        if not chunk:
                            break
                        f_out.write(chunk)
                        hasher.update(chunk)
                        written += len(chunk)
                    f_out.flush()
                    os.fsync(f_out.fileno())

                if written != expected.size or hasher.hexdigest() != expected.sha256:
                    tmp_path.unlink(missing_ok=True)
                    raise SyncError(
                        f"Checksum or size mismatch for auxiliary file '{relpath}'."
                    )
                staged_map.append((tmp_path, dest_path, relpath))

        returncode = proc.wait()
        stdin_thread.join(timeout=5)
        stderr_thread.join(timeout=5)
        stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace")
        if returncode != 0:
            raise classify_ssh_failure(returncode, stderr_text, config.source)

        received_relpaths = {rel for _, _, rel in staged_map}
        missing_relpaths = sorted(set(expected_by_rel) - received_relpaths)
        if missing_relpaths:
            raise SyncError(
                f"Remote tar stream omitted expected auxiliary file(s): {', '.join(missing_relpaths)}"
            )

        return staged_map
    except Exception:
        for tmp_path, _dest, _rel in staged_map:
            tmp_path.unlink(missing_ok=True)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        stdin_thread.join(timeout=2)
        stderr_thread.join(timeout=2)
        raise


def commit_staged_auxiliary_files(
    staged_map: list[tuple[Path, Path, str]],
) -> list[str]:
    """Atomically moves verified staged auxiliary files into their final locations."""
    synced_relpaths: list[str] = []
    touched_dirs: set[Path] = set()
    for tmp_path, dest_path, relpath in staged_map:
        tmp_path.replace(dest_path)
        touched_dirs.add(dest_path.parent)
        synced_relpaths.append(relpath)
    for touched in touched_dirs:
        fsync_directory(touched)
    return synced_relpaths


def verify_remote_consistency_after_transfer(
    config: SyncConfig, initial_probe: RemoteProbeResult
) -> None:
    """Re-probes remote DBs after transfer to detect mid-sync ETL start / cross-DB skew."""
    post_probe = probe_remote_host(config, include_files=False)
    busy_reasons = post_probe.busy_reasons()
    if busy_reasons:
        raise RemoteBusyError(
            "Remote pipeline became active during transfer; aborting swap to prevent "
            f"cross-file skew: {'; '.join(busy_reasons)}"
        )

    for db_name in SYNCED_DB_NAMES:
        before = initial_probe.databases.get(db_name)
        after = post_probe.databases.get(db_name)
        if before is None or after is None:
            continue
        if (before.exists, before.size, before.mtime_ns) != (
            after.exists,
            after.size,
            after.mtime_ns,
        ):
            raise RemoteBusyError(
                f"Remote '{db_name}' changed while synchronization was in flight; "
                "aborting swap to preserve cross-database consistency. Re-run to pull the new snapshot."
            )


def run_sync(config: SyncConfig) -> SyncSummary:
    """Runs the full verified, atomic synchronization workflow on the target machine."""
    workdir = config.local_workdir.expanduser().resolve()
    data_dir = workdir / "data"

    if config.dry_run:
        bootstrapped = ensure_local_workdir_bootstrapped(workdir, dry_run=True)
        check_or_clear_catalog_slots(
            data_dir, clear_slots=config.clear_slots, dry_run=True
        )
        return _execute_sync_body(
            config=config, workdir=workdir, bootstrapped=bootstrapped
        )

    with acquire_sync_lock(workdir):
        cleanup_orphaned_temp_files(workdir)
        bootstrapped = ensure_local_workdir_bootstrapped(workdir, dry_run=False)
        check_or_clear_catalog_slots(
            data_dir, clear_slots=config.clear_slots, dry_run=False
        )
        return _execute_sync_body(
            config=config, workdir=workdir, bootstrapped=bootstrapped
        )


def _execute_sync_body(
    *, config: SyncConfig, workdir: Path, bootstrapped: bool
) -> SyncSummary:
    data_dir = workdir / "data"
    probe = wait_until_remote_idle(config)
    assert_not_self_sync(config, probe)

    state = load_sync_state(data_dir)
    dbs_to_sync: list[RemoteDbInfo] = []
    skipped_dbs: list[str] = []

    for db_name in SYNCED_DB_NAMES:
        remote_db = probe.databases.get(db_name)
        if remote_db is None or not remote_db.exists:
            logger.warning(
                "Remote database '%s' not found at %s:%s/data; skipping.",
                db_name,
                config.source,
                probe.resolved_workdir,
            )
            skipped_dbs.append(db_name)
            continue

        local_db_path = data_dir / db_name
        if not config.force and is_database_unchanged(
            db_name=db_name,
            remote_db=remote_db,
            local_db_path=local_db_path,
            state=state,
            source=config.source,
            resolved_remote_workdir=probe.resolved_workdir,
        ):
            logger.info("Up to date (skipping): %s", db_name)
            skipped_dbs.append(db_name)
        else:
            dbs_to_sync.append(remote_db)

    changed_aux_files, skipped_aux_count = compute_changed_aux_files(
        workdir, probe.files
    )

    if config.dry_run:
        for db in dbs_to_sync:
            logger.info(
                "[dry-run] Would snapshot, verify, and swap %s (%.2f MiB)",
                db.name,
                db.size / (1024 * 1024),
            )
        for aux in changed_aux_files:
            logger.info(
                "[dry-run] Would sync auxiliary file %s (%d bytes)",
                aux.relpath,
                aux.size,
            )
        if not dbs_to_sync and not changed_aux_files:
            logger.info("[dry-run] Everything is already up to date.")
        return SyncSummary(
            updated_dbs=tuple(db.name for db in dbs_to_sync),
            skipped_dbs=tuple(skipped_dbs),
            updated_files=tuple(f.relpath for f in changed_aux_files),
            skipped_files=skipped_aux_count,
            bootstrapped_config=bootstrapped,
            dry_run=True,
        )

    if not dbs_to_sync and not changed_aux_files:
        logger.info("All databases, baskets, and reports are already up to date.")
        return SyncSummary(
            updated_dbs=(),
            skipped_dbs=tuple(skipped_dbs),
            updated_files=(),
            skipped_files=skipped_aux_count,
            bootstrapped_config=bootstrapped,
            dry_run=False,
        )

    total_db_bytes = sum(db.size for db in dbs_to_sync)
    total_aux_bytes = sum(f.size for f in changed_aux_files)
    check_local_disk_space(data_dir, total_db_bytes + total_aux_bytes)

    # Pre-check local WAL safety before spending bandwidth on downloads.
    for db in dbs_to_sync:
        check_local_wal_safety(data_dir / db.name, force=config.force)

    staged_dbs: list[tuple[RemoteDbInfo, Path, str, int]] = []
    staged_aux: list[tuple[Path, Path, str]] = []
    try:
        for db in dbs_to_sync:
            remote_db_path_str = f"{probe.resolved_workdir}/data/{db.name}"
            staged_path = data_dir / f".{db.name}.sync.{os.getpid()}.tmp"
            logger.info(
                "Streaming consistent snapshot of %s (%.2f MiB uncompressed)...",
                db.name,
                db.size / (1024 * 1024),
            )
            sha256_hex, size_bytes = stream_remote_db_backup(
                config, remote_db_path_str, staged_path
            )
            logger.info(
                "Validating SQLite integrity and schema guards for %s...", db.name
            )
            metrics = inspect_sqlite_database(
                staged_path, db.name, run_integrity_check=True
            )
            validate_candidate_against_local(
                db_name=db.name,
                candidate_metrics=metrics,
                existing_local_path=data_dir / db.name,
                force=config.force,
            )
            logger.debug("Validated %s table counts: %s", db.name, metrics.table_counts)
            staged_dbs.append((db, staged_path, sha256_hex, size_bytes))

        if changed_aux_files:
            staged_aux = stage_auxiliary_files(config, changed_aux_files, workdir)

        if staged_dbs or staged_aux:
            verify_remote_consistency_after_transfer(config, probe)

        # Commit all verified auxiliary files and databases only after post-transfer consistency passes.
        updated_aux_relpaths = commit_staged_auxiliary_files(staged_aux)
        if updated_aux_relpaths:
            logger.info(
                "Synced %d auxiliary file(s) in data/baskets/ and reports/ (%d unchanged).",
                len(updated_aux_relpaths),
                skipped_aux_count,
            )

        db_state_entries = dict(state.get("databases", {}))
        updated_db_names: list[str] = []
        for db, staged_path, sha256_hex, _size_bytes in staged_dbs:
            target_path = data_dir / db.name
            backup_path = data_dir / f"{db.name}.bak"
            atomic_install_database(
                staged_path=staged_path,
                target_path=target_path,
                backup_path=backup_path,
                force=config.force,
            )
            st_after = target_path.stat()
            db_state_entries[db.name] = {
                "remote_size": db.size,
                "remote_mtime_ns": db.mtime_ns,
                "local_size": st_after.st_size,
                "local_mtime_ns": st_after.st_mtime_ns,
                "sha256": sha256_hex,
                "synced_at": datetime.now(timezone.utc).isoformat(),
            }
            updated_db_names.append(db.name)
            logger.info(
                "Atomically updated %s (sha256=%s..., backup=%s).",
                db.name,
                sha256_hex[:12],
                backup_path.name,
            )

        new_state: dict[str, Any] = {
            "version": 1,
            "source": config.source,
            "remote_workdir": probe.resolved_workdir,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "databases": db_state_entries,
        }
        atomic_write_json(data_dir / SYNC_STATE_FILENAME, new_state)

        return SyncSummary(
            updated_dbs=tuple(updated_db_names),
            skipped_dbs=tuple(skipped_dbs),
            updated_files=tuple(updated_aux_relpaths),
            skipped_files=skipped_aux_count,
            bootstrapped_config=bootstrapped,
            dry_run=False,
        )
    except Exception:
        for _db, staged_path, _sha, _sz in staged_dbs:
            staged_path.unlink(missing_ok=True)
        for tmp_path, _dest, _rel in staged_aux:
            tmp_path.unlink(missing_ok=True)
        raise


def run_rollback(
    *,
    workdir: Path,
    db_selection: str = "all",
    dry_run: bool = False,
    force: bool = False,
) -> tuple[str, ...]:
    """Atomically restores verified ``.bak`` database backups on the target machine."""
    resolved_workdir = workdir.expanduser().resolve()
    data_dir = resolved_workdir / "data"

    targets: tuple[str, ...]
    if db_selection == "public":
        targets = (PUBLIC_DB_NAME,)
    elif db_selection == "evolution":
        targets = (EVOLUTION_DB_NAME,)
    else:
        targets = SYNCED_DB_NAMES

    with acquire_sync_lock(resolved_workdir):
        cleanup_orphaned_temp_files(resolved_workdir)
        available: list[tuple[str, Path, Path]] = []
        for db_name in targets:
            bak_path = data_dir / f"{db_name}.bak"
            target_path = data_dir / db_name
            if bak_path.is_file():
                available.append((db_name, bak_path, target_path))
            elif db_selection != "all":
                raise RollbackError(
                    f"Backup file '{bak_path}' does not exist; cannot roll back {db_name}."
                )

        if not available:
            raise RollbackError(
                f"No .bak backup files found in '{data_dir}' to roll back."
            )

        # Validate ALL backups before mutating anything.
        for db_name, bak_path, target_path in available:
            logger.info("Verifying backup integrity for %s...", bak_path.name)
            inspect_sqlite_database(bak_path, db_name, run_integrity_check=True)
            check_local_wal_safety(target_path, force=force)

        if dry_run:
            for _db_name, bak_path, target_path in available:
                logger.info(
                    "[dry-run] Would restore %s -> %s", bak_path.name, target_path
                )
            return tuple(db_name for db_name, _, _ in available)

        state = load_sync_state(data_dir)
        db_state = dict(state.get("databases", {}))
        restored: list[str] = []

        for db_name, bak_path, target_path in available:
            staged = data_dir / f".{db_name}.rollback.{os.getpid()}.tmp"
            pre_rollback = data_dir / f"{db_name}.pre-rollback"
            try:
                create_zero_gap_backup(bak_path, staged)
                if target_path.is_file():
                    create_zero_gap_backup(target_path, pre_rollback)
                remove_sqlite_companion_files(target_path)
                staged.replace(target_path)
                fsync_directory(data_dir)
            except Exception:
                staged.unlink(missing_ok=True)
                raise

            db_state.pop(db_name, None)
            restored.append(db_name)
            logger.info(
                "Rolled back %s from %s (previous file preserved at %s).",
                db_name,
                bak_path.name,
                pre_rollback.name,
            )

        state["databases"] = db_state
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(data_dir / SYNC_STATE_FILENAME, state)
        logger.warning(
            "Note: the next normal sync run will re-pull from the remote host unless "
            "the upstream issue is resolved."
        )
        return tuple(restored)


def build_arg_parser() -> argparse.ArgumentParser:
    """Creates the CLI argument parser for sync_databases.py."""
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize Sur en Precios analytical databases (public.sqlite, "
            "evolution.sqlite), data/baskets/, and reports/ from the ingestion host over SSH."
        )
    )
    parser.add_argument(
        "--source",
        default=os.environ.get("SUR_EN_PRECIOS_SYNC_SOURCE", DEFAULT_SOURCE),
        help=f"Remote SSH source in user@host format (default: {DEFAULT_SOURCE})",
    )
    parser.add_argument(
        "--remote-workdir",
        default=os.environ.get("SUR_EN_PRECIOS_REMOTE_WORKDIR", DEFAULT_REMOTE_WORKDIR),
        help=f"Working directory path on remote host (default: {DEFAULT_REMOTE_WORKDIR})",
    )
    parser.add_argument(
        "--workdir",
        default=None,
        help="Local working directory (default: $WORKING_DIRECTORY or ~/Info/sur_en_precios)",
    )
    parser.add_argument(
        "--identity",
        default=os.environ.get("SUR_EN_PRECIOS_SSH_IDENTITY"),
        help="Optional SSH private key path (-i)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=(
            int(os.environ["SUR_EN_PRECIOS_SSH_PORT"])
            if os.environ.get("SUR_EN_PRECIOS_SSH_PORT")
            else None
        ),
        help="Optional SSH port (-p)",
    )
    parser.add_argument(
        "--ssh-timeout",
        type=int,
        default=10,
        help="SSH ConnectTimeout in seconds (default: 10)",
    )
    parser.add_argument(
        "--wait-busy",
        type=int,
        default=300,
        help="Max seconds to wait if remote daily ETL is running (default: 300; 0 to fail fast)",
    )
    parser.add_argument(
        "--wait-busy-interval",
        type=int,
        default=15,
        help="Polling interval in seconds while remote ETL is running (default: 15)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect remote/local state and report planned actions without modifying files",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if unchanged and override shrink/WAL safety guards",
    )
    parser.add_argument(
        "--clear-slots",
        action="store_true",
        help="Remove Red/Green catalog_state.json pointers on target if present",
    )
    parser.add_argument(
        "--allow-offline",
        action="store_true",
        help="Exit 0 instead of 75 when the remote host is offline/unreachable (useful for laptop cron)",
    )
    parser.add_argument(
        "--accept-new-hostkey",
        action="store_true",
        help="Use StrictHostKeyChecking=accept-new instead of yes (for first-time trust on new targets)",
    )
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Atomically restore verified .bak backup databases on this target machine",
    )
    parser.add_argument(
        "--db",
        choices=("all", "public", "evolution"),
        default="all",
        help="Which database(s) to restore when using --rollback (default: all)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_logs",
        help="Emit structured JSON log lines to stderr",
    )
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose DEBUG logging",
    )
    verbosity.add_argument(
        "--quiet",
        action="store_true",
        help="Only log warnings and errors",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint with fail-fast boundary error handling."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    configure_logging(json_logs=args.json_logs, verbose=args.verbose, quiet=args.quiet)

    if platform.system() == "Windows":
        logger.error(
            "sync_databases.py targets Linux and macOS (POSIX flock and atomic replace). "
            "Run under WSL on Windows."
        )
        return EXIT_SAFETY_ERROR

    local_workdir = resolve_local_workdir(args.workdir)

    try:
        if args.rollback:
            restored = run_rollback(
                workdir=local_workdir,
                db_selection=args.db,
                dry_run=args.dry_run,
                force=args.force,
            )
            logger.info("Rollback complete: %s", ", ".join(restored))
            return EXIT_OK

        identity_path = (
            Path(args.identity).expanduser().resolve() if args.identity else None
        )
        config = SyncConfig(
            source=args.source,
            remote_workdir=args.remote_workdir,
            local_workdir=local_workdir,
            identity_file=identity_path,
            port=args.port,
            ssh_timeout=args.ssh_timeout,
            wait_busy_seconds=args.wait_busy,
            wait_busy_interval=args.wait_busy_interval,
            dry_run=args.dry_run,
            force=args.force,
            clear_slots=args.clear_slots,
            allow_offline=args.allow_offline,
            accept_new_hostkey=args.accept_new_hostkey,
            json_logs=args.json_logs,
        )
        summary = run_sync(config)
        logger.info(
            "Sync complete: updated_dbs=%s skipped_dbs=%s updated_files=%d skipped_files=%d",
            list(summary.updated_dbs),
            list(summary.skipped_dbs),
            len(summary.updated_files),
            summary.skipped_files,
        )
        return EXIT_OK
    except OfflineOrSshError as exc:
        if args.allow_offline:
            logger.warning("Remote host unavailable (--allow-offline active): %s", exc)
            return EXIT_OK
        logger.error("%s", exc)
        return exc.exit_code
    except SyncError as exc:
        logger.error("%s", exc)
        return exc.exit_code
    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")
        return 130
    except Exception:
        logger.exception("Unexpected error during database synchronization.")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
