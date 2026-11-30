#!/usr/bin/env python3
"""Synchronize or read-only-stream Chubut historical Parquet partitions over SSH.

Two modes:
- ``auto`` (default): If ``data/history/prices/`` already exists on the remote
  host, pulls missing immutable ``day=YYYY-MM-DD.parquet`` files over SSH with
  SHA-256 verification. Otherwise (or when the remote host is mounted read-only),
  falls back to strictly read-only SSH streaming via ``extract_chubut_history``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("sur_en_precios.sync_history")

__all__ = ["main", "sync_history"]

DEFAULT_SOURCE = "danielwaltherberns@100.124.218.2"
DEFAULT_REMOTE_WORKDIR = "~/Info/sur_en_precios"

_REMOTE_LIST_HISTORY_SCRIPT = r"""
import hashlib, json, sys
from pathlib import Path

workdir = Path(sys.argv[1]).expanduser().resolve()
hist = workdir / "data" / "history"
files = {}
if hist.is_dir():
    for sub in ("prices", "ingest_audit", "daily_stores", "daily_articles"):
        root = hist / sub
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*.parquet")):
            if not p.is_file() or p.is_symlink():
                continue
            rel = p.relative_to(hist).as_posix()
            h = hashlib.sha256()
            with p.open("rb") as f:
                while chunk := f.read(262144):
                    h.update(chunk)
            files[rel] = {"size": p.stat().st_size, "sha256": h.hexdigest()}
sys.stdout.write(json.dumps({"history_exists": hist.is_dir(), "files": files}))
"""

_REMOTE_TAR_HISTORY_SCRIPT = r"""
import json, sys, tarfile
from pathlib import Path

payload = json.loads(sys.stdin.read() or "{}")
hist = (Path(payload["remote_workdir"]).expanduser().resolve() / "data" / "history").resolve()
rels = payload.get("relpaths", [])
with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
    for rel in rels:
        if rel.startswith("/") or ".." in Path(rel).parts or not rel.endswith(".parquet"):
            raise ValueError(f"Disallowed relpath: {rel}")
        full = (hist / rel).resolve()
        full.relative_to(hist)
        if full.is_file() and not full.is_symlink():
            tar.add(full, arcname=rel, recursive=False)
sys.stdout.buffer.flush()
"""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(262144):
            h.update(chunk)
    return h.hexdigest()


def sync_history(
    *,
    source: str,
    remote_workdir: str,
    local_workdir: Path,
    ssh_timeout: int = 15,
    workers: int = 3,
) -> Dict[str, Any]:
    """Pulls pre-built remote Parquet history or falls back to read-only raw streaming."""
    local_wd = local_workdir.expanduser().resolve()
    local_hist = local_wd / "data" / "history"
    local_hist.mkdir(parents=True, exist_ok=True)

    probe_cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={ssh_timeout}",
        source,
        f"python3 - {shlex.quote(remote_workdir)}",
    ]
    probe = subprocess.run(
        probe_cmd,
        input=_REMOTE_LIST_HISTORY_SCRIPT,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0:
        raise RuntimeError(f"Remote probe failed: {probe.stderr.strip()}")
    remote_info = json.loads(probe.stdout)
    remote_files: Dict[str, Dict[str, Any]] = remote_info.get("files", {})

    if not remote_files:
        logger.info(
            "No pre-built Parquet files on %s; falling back to read-only SSH raw streaming.",
            source,
        )
        from sur_en_precios.tools.extract_chubut_history import extract_history

        return extract_history(
            workdir=local_wd,
            source_mode="auto",
            ssh_host=source,
            remote_raw_dir=f"{remote_workdir.rstrip('/')}/data/raw",
            workers=workers,
            finalize_dq=True,
        )

    needed: List[str] = []
    for rel, meta in sorted(remote_files.items()):
        local_p = local_hist / rel
        if not local_p.is_file() or _sha256(local_p) != meta["sha256"]:
            needed.append(rel)

    if needed:
        logger.info("Downloading %d updated/new Parquet files from %s...", len(needed), source)
        tar_cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={ssh_timeout}",
            source,
            f"python3 -c {shlex.quote(_REMOTE_TAR_HISTORY_SCRIPT)}",
        ]
        proc = subprocess.Popen(
            tar_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        assert proc.stdout is not None
        assert proc.stderr is not None
        proc.stdin.write(
            json.dumps({"remote_workdir": remote_workdir, "relpaths": needed}).encode(
                "utf-8"
            )
        )
        proc.stdin.close()

        with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
            for member in tar:
                if not member.isfile():
                    continue
                target = (local_hist / member.name).resolve()
                target.relative_to(local_hist)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_suffix(".sync.tmp")
                extracted = tar.extractfile(member)
                if extracted is None:
                    continue
                with tmp.open("wb") as f_out:
                    while chunk := extracted.read(262144):
                        f_out.write(chunk)
                expected_sha = remote_files[member.name]["sha256"]
                if _sha256(tmp) != expected_sha:
                    tmp.unlink(missing_ok=True)
                    raise RuntimeError(f"SHA-256 mismatch for {member.name}")
                tmp.replace(target)

        stderr_txt = proc.stderr.read().decode("utf-8", errors="replace").strip()
        if proc.wait() != 0:
            raise RuntimeError(f"Remote tar stream failed: {stderr_txt}")

    from sur_en_precios.adapters.history_duckdb import DuckDbHistoryStore

    dq_summary = DuckDbHistoryStore(local_hist).finalize_catalog_and_dq()
    return {
        "mode": "parquet_sync",
        "downloaded_files": len(needed),
        "skipped_files": len(remote_files) - len(needed),
        "dq_summary": dq_summary,
    }


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Sincroniza el almacén histórico AR-U (DuckDB/Parquet) desde el servidor de ingesta."
    )
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--remote-workdir", default=DEFAULT_REMOTE_WORKDIR)
    parser.add_argument(
        "--workdir", default=str(Path.home() / "Info" / "sur_en_precios")
    )
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()

    try:
        res = sync_history(
            source=args.source,
            remote_workdir=args.remote_workdir,
            local_workdir=Path(args.workdir),
            workers=args.workers,
        )
        logger.info("History sync completed: %s", res)
    except Exception:
        logger.exception("History sync failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
