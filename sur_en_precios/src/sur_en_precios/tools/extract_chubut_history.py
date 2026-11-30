"""CLI tool to extract regional SEPA daily archives into an immutable DuckDB/Parquet store.

Supports local raw zips, strictly read-only remote SSH streaming (safe even when
the remote ingestion host is mounted read-only), and hybrid auto mode.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import logging
import sys
import time
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

from sur_en_precios.adapters.history_duckdb import (
    ArticleMeta,
    DayExtractionStats,
    DuckDbHistoryStore,
    discover_local_raw_dates,
    discover_remote_raw_dates,
    load_public_article_cache,
)

logger = logging.getLogger("sur_en_precios.extract_chubut_history")

__all__ = ["extract_history", "main"]

_WORKER_CACHE: Dict[str, ArticleMeta] = {}


def _init_worker(public_db_str: Optional[str]) -> None:
    global _WORKER_CACHE
    _WORKER_CACHE = (
        load_public_article_cache(Path(public_db_str)) if public_db_str else {}
    )


def _extract_one_worker(
    history_dir_str: str,
    target_date: date,
    local_zip_str: Optional[str],
    source_mode: str,
    ssh_host: str,
    remote_raw_dir: str,
    region: str,
) -> DayExtractionStats:
    store = DuckDbHistoryStore(Path(history_dir_str))
    if source_mode == "local" or (source_mode == "auto" and local_zip_str is not None):
        if local_zip_str is None:
            raise FileNotFoundError(
                f"Local archive for {target_date.isoformat()} not found."
            )
        return store.ingest_local_zip(
            Path(local_zip_str),
            target_date,
            region=region,
            article_cache=_WORKER_CACHE,
        )
    return store.ingest_remote_ssh_day(
        ssh_target=ssh_host,
        remote_raw_dir=remote_raw_dir,
        price_date=target_date,
        region=region,
        article_cache=_WORKER_CACHE,
    )


def extract_history(
    *,
    workdir: Path,
    region: str = "AR-U",
    source_mode: str = "auto",
    ssh_host: str = "danielwaltherberns@100.124.218.2",
    remote_raw_dir: str = "~/Info/sur_en_precios/data/raw",
    target_dates: Optional[List[date]] = None,
    force: bool = False,
    workers: int = 4,
    finalize_dq: bool = True,
) -> Dict[str, object]:
    """Orchestrates extraction of daily SEPA archives into ``<workdir>/data/history``."""
    t0 = time.perf_counter()
    resolved_workdir = workdir.expanduser().resolve()
    history_dir = resolved_workdir / "data" / "history"
    raw_dir = resolved_workdir / "data" / "raw"
    public_db = resolved_workdir / "data" / "public.sqlite"

    store = DuckDbHistoryStore(history_dir)
    already_ingested = set(store.list_ingested_dates())

    local_pairs = discover_local_raw_dates(raw_dir)
    local_map: Dict[date, Path] = dict(local_pairs)

    candidate_dates: set[date] = set()
    if target_dates:
        candidate_dates.update(target_dates)
    else:
        if source_mode in ("local", "auto"):
            candidate_dates.update(local_map.keys())
        if source_mode in ("remote", "auto"):
            remote_dates = discover_remote_raw_dates(ssh_host, remote_raw_dir)
            candidate_dates.update(remote_dates)

    pending = sorted(
        d for d in candidate_dates if force or (d not in already_ingested)
    )
    logger.info(
        "Found %d candidate dates (%d already ingested, %d pending)",
        len(candidate_dates),
        len(already_ingested),
        len(pending),
    )

    extracted: List[DayExtractionStats] = []
    errors: List[str] = []

    if pending:
        pub_str = str(public_db) if public_db.is_file() else None
        max_workers = max(1, min(workers, len(pending)))
        if max_workers == 1:
            _init_worker(pub_str)
            for d in pending:
                try:
                    lz = local_map.get(d)
                    stats = _extract_one_worker(
                        str(history_dir),
                        d,
                        str(lz) if lz else None,
                        source_mode,
                        ssh_host,
                        remote_raw_dir,
                        region,
                    )
                    extracted.append(stats)
                    logger.info(
                        "[%s] extracted %d prices (%d stores, %d promo1, %d corrupt zips) via %s",
                        stats.price_date.isoformat(),
                        stats.prices_count,
                        stats.stores_count,
                        stats.promo1_count,
                        stats.corrupt_zips,
                        stats.source,
                    )
                except Exception as exc:
                    logger.exception("Failed extracting %s", d.isoformat())
                    errors.append(f"{d.isoformat()}: {exc}")
        else:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=max_workers,
                initializer=_init_worker,
                initargs=(pub_str,),
            ) as pool:
                future_map = {
                    pool.submit(
                        _extract_one_worker,
                        str(history_dir),
                        d,
                        str(local_map[d]) if d in local_map else None,
                        source_mode,
                        ssh_host,
                        remote_raw_dir,
                        region,
                    ): d
                    for d in pending
                }
                for fut in concurrent.futures.as_completed(future_map):
                    d = future_map[fut]
                    try:
                        stats = fut.result()
                        extracted.append(stats)
                        logger.info(
                            "[%s] extracted %d prices (%d stores, %d promo1, %d corrupt zips) via %s",
                            stats.price_date.isoformat(),
                            stats.prices_count,
                            stats.stores_count,
                            stats.promo1_count,
                            stats.corrupt_zips,
                            stats.source,
                        )
                    except Exception as exc:
                        logger.exception("Failed extracting %s", d.isoformat())
                        errors.append(f"{d.isoformat()}: {exc}")

    dq_summary: Dict[str, int] = {}
    if finalize_dq and store.list_ingested_dates():
        logger.info("Finalizing DuckDB catalog, dimensions, and Data Quality gate...")
        dq_summary = store.finalize_catalog_and_dq()
        logger.info("DQ summary: %s", dq_summary)

    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "history_dir": str(history_dir),
        "extracted_count": len(extracted),
        "skipped_count": len(candidate_dates) - len(pending),
        "errors": errors,
        "dq_summary": dq_summary,
        "elapsed_seconds": elapsed,
    }


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Extrae archivos diarios SEPA de Chubut (AR-U) hacia un repositorio histórico DuckDB/Parquet."
    )
    parser.add_argument(
        "--workdir",
        default=str(Path.home() / "Info" / "sur_en_precios"),
        help="Directorio de trabajo local (por defecto ~/Info/sur_en_precios)",
    )
    parser.add_argument("--region", default="AR-U", help="Código de provincia SEPA")
    parser.add_argument(
        "--source-mode",
        choices=["auto", "local", "remote"],
        default="auto",
        help="Origen de zips diarios: auto (local si existe, sino SSH), local o remote",
    )
    parser.add_argument(
        "--ssh-host",
        default="danielwaltherberns@100.124.218.2",
        help="Host SSH remoto en modo solo lectura",
    )
    parser.add_argument(
        "--remote-raw-dir",
        default="~/Info/sur_en_precios/data/raw",
        help="Directorio raw remoto en el host SSH",
    )
    parser.add_argument(
        "--date",
        action="append",
        dest="dates",
        help="Fecha específica YYYY-MM-DD (repetible). Si se omite, procesa todas las fechas disponibles.",
    )
    parser.add_argument(
        "--force", action="store_true", help="Re-extrae fechas existentes"
    )
    parser.add_argument(
        "--workers", type=int, default=4, help="Número de procesos concurrentes"
    )
    parser.add_argument(
        "--no-finalize",
        action="store_true",
        help="Omite la materialización de dimensiones y DQ al final",
    )
    args = parser.parse_args()

    parsed_dates = [date.fromisoformat(d) for d in args.dates] if args.dates else None
    try:
        result = extract_history(
            workdir=Path(args.workdir),
            region=args.region,
            source_mode=args.source_mode,
            ssh_host=args.ssh_host,
            remote_raw_dir=args.remote_raw_dir,
            target_dates=parsed_dates,
            force=args.force,
            workers=args.workers,
            finalize_dq=not args.no_finalize,
        )
    except Exception:
        logger.exception("Historical extraction failed")
        sys.exit(1)

    errors_obj = result.get("errors")
    errors_list = errors_obj if isinstance(errors_obj, list) else []
    if errors_list:
        logger.error("Completed with %d errors: %s", len(errors_list), errors_list)
        sys.exit(1)

    logger.info(
        "Extraction complete in %.2fs: %s",
        result["elapsed_seconds"],
        result["dq_summary"],
    )


if __name__ == "__main__":
    main()
