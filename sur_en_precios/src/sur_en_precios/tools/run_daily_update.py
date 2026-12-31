"""Orchestrator tool to run the daily supermarket price harvest and ETL pipeline.

Executed on the UNPSJB ingestion server to produce public.sqlite for upload to the web host.
"""

import argparse
import asyncio
import logging
import sys
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from sur_en_precios.config import Config, read_config
from sur_en_precios.domain.models_public import DailyPrice
from sur_en_precios.tools.run_etl import find_latest_raw_date, run_etl_pipeline
from sur_en_precios.tools.run_harvest import run_harvest
from sur_en_precios.tools.sync_client import sync_catalog_to_web
from sur_en_precios.web.control_app.app import ControlBase, ScraperLogModel

logger = logging.getLogger("sur_en_precios.daily_update")


def record_update_log(
    control_db_path: Path,
    status: str,
    duration_ms: int,
    file_size_bytes: int = 0,
    error_message: Optional[str] = None,
) -> None:
    """Logs the update execution status into control.sqlite."""
    try:
        engine = create_engine(f"sqlite:///{control_db_path}")
        ControlBase.metadata.create_all(engine)
        with Session(engine) as session:
            log_entry = ScraperLogModel(
                job_name="daily_database_update",
                status=status,
                file_size_bytes=file_size_bytes,
                duration_ms=duration_ms,
                error_message=error_message,
                timestamp=datetime.now(timezone.utc),
            )
            session.add(log_entry)
            session.commit()
    except Exception as exc:
        logger.error("Failed to record update log to control db: %s", exc)


def _catalog_needs_etl(config: Config, public_db: Path) -> bool:
    """True when the catalog is missing or older than the newest harvested archive.

    Comparing dates, instead of asking whether this run downloaded anything, makes a
    failed ETL run again next time.
    """
    if not _has_content(public_db):
        return True
    latest_raw = find_latest_raw_date(config.raw_dir)
    if latest_raw is None:
        return False
    engine = create_engine(f"sqlite:///{public_db}")
    try:
        with Session(engine) as session:
            latest_catalog = session.scalar(select(func.max(DailyPrice.date)))
    except SQLAlchemyError as exc:
        logger.warning("Could not read the catalog date, rebuilding it: %s", exc)
        return True
    finally:
        engine.dispose()
    return latest_catalog is None or latest_catalog < latest_raw


def _has_content(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


def _update_history(config: Config) -> None:
    """Appends pending raw SEPA dates into the DuckDB/Parquet history store."""
    from sur_en_precios.tools.extract_chubut_history import extract_history

    hist_cfg = config.get_history_settings()
    hist_res = extract_history(
        workdir=config.workdir,
        region=config.get_region(),
        source_mode="local",
        workers=1,
        finalize_dq=True,
    )
    print(
        f"Almacén histórico actualizado: {hist_res['extracted_count']} fecha(s) nueva(s)."
    )
    if hist_cfg.auto_update_data_package:
        from sur_en_precios.tools.run_periodic_report import (
            _default_slots_path,
            run_periodic_pipeline,
        )

        run_periodic_pipeline(
            workdir=config.workdir,
            slots_yaml=_default_slots_path(),
            output_root=config.periodic_reports_dir,
            period_label="daily-latest",
            data_only=True,
            generate_pdf=False,
        )
    if hist_res["errors"]:
        raise RuntimeError(f"fechas sin extraer: {hist_res['errors']}")


def _update_evolution(config: Config) -> None:
    """Evaluates every date missing since the last one and refreshes the HTML report."""
    from sur_en_precios.adapters.history_reader import LocalHistoryReader
    from sur_en_precios.tools.run_basket_evolution import (
        backfill_basket_evolution,
        generate_evolution_html_report,
        run_basket_evolution,
    )

    evo_cfg = config.get_evolution_settings()
    latest_date: Optional[date]
    history_reader = LocalHistoryReader(config.history_dir)
    if history_reader.is_available:
        res = backfill_basket_evolution(
            config=config,
            only_new_dates=True,
            include_new_baskets=evo_cfg.auto_backfill_new_baskets,
        )
        evaluated = res.baskets_evaluated
        latest_date = history_reader.get_coverage_status().latest_date
        load_errors, evaluation_errors = res.load_errors, res.evaluation_errors
        print(
            f"Evolución registrada: {evaluated} canasta(s) actualizada(s), "
            f"{res.dates_count} día(s), {res.evaluations_count} observaciones."
        )
    else:
        evo_res = run_basket_evolution(config)
        evaluated, latest_date = evo_res.baskets_evaluated, evo_res.price_date
        load_errors, evaluation_errors = (
            evo_res.load_errors,
            evo_res.evaluation_errors,
        )
        print(
            f"Evolución registrada: {evaluated} canastas evaluadas "
            f"en {evo_res.cities_count} ciudades ({evo_res.evaluations_count} observaciones)."
        )

    latest_html = config.evolution_reports_dir / "evolution_latest.html"
    evolution_db = config.get_evolution_db_path()
    # Also covers a previous run that saved evaluations but failed to render them.
    is_stale = evolution_db.exists() and (
        not latest_html.exists()
        or latest_html.stat().st_mtime < evolution_db.stat().st_mtime
    )
    if evo_cfg.auto_generate_html_report and is_stale and not evaluation_errors:
        archive_html = config.evolution_reports_dir / (
            f"evolution_{(latest_date or date.today()).isoformat()}.html"
        )
        generate_evolution_html_report(
            config=config,
            output_path=latest_html,
            archive_path=archive_html,
        )
        print(
            f"Reporte HTML interactivo generado: {latest_html} y archivo {archive_html}"
        )
    if load_errors or evaluation_errors:
        raise RuntimeError("; ".join(load_errors + evaluation_errors))


def _archive_old_raw_data(config: Config, older_than_days: int) -> None:
    """Archives raw dates older than the configured threshold."""
    from sur_en_precios.use_cases.archive_raw_data import ManageRawArchiveUseCase

    archive_cfg = config.get_raw_archive_settings()
    cutoff_date = date.today() - timedelta(days=older_than_days)
    print(
        f"\n[ARCHIVO] Archivando datos crudos anteriores a {cutoff_date.isoformat()}..."
    )
    archive_uc = ManageRawArchiveUseCase(
        raw_dir=config.raw_dir,
        archive_dir=config.raw_archive_dir,
        use_case_logger=logger,
    )
    arch_res = archive_uc.archive_before(
        before_date=cutoff_date,
        inclusive=False,
        keep_raw=False,
        overwrite=False,
        dry_run=False,
        require_history_ingested=archive_cfg.require_history_ingested,
        history_dir=(
            config.workdir / config.get_history_settings().history_dir
        ).resolve(),
        compress_level=archive_cfg.compress_level,
        keep_latest=True,
    )
    print(
        f"Archivo de datos crudos finalizado: {arch_res.archived_count} archivada(s), "
        f"{arch_res.skipped_count} omitida(s), {arch_res.failed_count} error(es)."
    )
    if arch_res.failed_count > 0:
        raise RuntimeError(f"{arch_res.failed_count} fecha(s) sin archivar")


def run_daily_update_sync(
    workdir_override: Optional[Path] = None,
    force_harvest: bool = False,
) -> Dict[str, Any]:
    """Runs every step of the daily update.

    A failing step never stops the ones after it: each works from what is already on
    disk, so one bad night (portal down, web server unreachable) costs nothing else.
    Any failure still makes the run finish with status ``ERROR``.
    """
    start_time = time.perf_counter()
    config = read_config(workdir_override=workdir_override, should_create_override=True)
    control_db_path = config.get_control_db_path()
    public_db = config.get_public_db_path()

    harvest_result: Dict[str, Any] = {}
    errors: List[str] = []

    @contextmanager
    def step(name: str) -> Iterator[None]:
        try:
            yield
        except Exception as exc:
            logger.exception("Daily update step failed: %s", name)
            print(f"\nERROR en {name}: {exc}", file=sys.stderr)
            errors.append(f"{name}: {exc}")

    with step("recolección SEPA"):
        print("\n[1/5] Iniciando recolección de archivos SEPA...")
        harvest_result = asyncio.run(
            run_harvest(
                workdir_override=config.workdir,
                force_override=force_harvest,
            )
        )

    with step("ETL regional"):
        if (
            force_harvest
            or harvest_result.get("new_count", 0) > 0
            or _catalog_needs_etl(config, public_db)
        ):
            print("\n[2/5] Procesando datos regionales y actualizando catálogo...")
            run_etl_pipeline(
                workdir_override=config.workdir,
                should_create_override=False,
            )
        else:
            print(
                "\n[INFO] El catálogo local ya incluye el último archivo SEPA. Omitiendo ETL local."
            )

    # Runs even when local ETL was skipped so previously failed remote syncs self-heal;
    # sync_catalog_to_web skips immediately when remote SHA-256 already matches.
    if config.get_sync_settings().sync_to_web and _has_content(public_db):
        with step("sincronización web"):
            print("\n[3/5] Sincronizando catálogo con el servidor público...")
            sync_res = asyncio.run(sync_catalog_to_web(config))
            print(f"Sincronización remota finalizada: {sync_res.get('status')}")

    if config.get_history_settings().auto_extract_daily:
        with step("almacén histórico"):
            print("\n[4/5] Actualizando almacén histórico AR-U (DuckDB/Parquet)...")
            _update_history(config)

    if config.get_evolution_settings().auto_evaluate_daily and _has_content(public_db):
        with step("evolución de canastas"):
            print("\n[5/5] Evaluando evolución de precios de canastas...")
            _update_evolution(config)

    older_than_days = config.get_raw_archive_settings().auto_archive_older_than_days
    if older_than_days is not None:
        with step("archivado de datos crudos"):
            _archive_old_raw_data(config, older_than_days)

    status = "ERROR" if errors else "SUCCESS"
    error_msg = "; ".join(errors) or None
    duration_ms = int((time.perf_counter() - start_time) * 1000)
    total_bytes = sum(
        f.stat().st_size
        for f in harvest_result.get("extracted_files", [])
        if f.exists()
    )

    record_update_log(
        control_db_path=control_db_path,
        status=status,
        duration_ms=duration_ms,
        file_size_bytes=total_bytes,
        error_message=error_msg,
    )

    return {
        "status": status,
        "duration_ms": duration_ms,
        "error_message": error_msg,
        "harvest": harvest_result,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ejecuta la actualización diaria de artículos y precios (Harvest + ETL) en el servidor de ingesta UNPSJB."
    )
    parser.add_argument(
        "--workdir", help="Directorio de trabajo (por defecto ~/Info/sur_en_precios)"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Fuerza la descarga de archivos aunque ya existan",
    )

    args = parser.parse_args()
    workdir_path = Path(args.workdir).resolve() if args.workdir else None

    result = run_daily_update_sync(
        workdir_override=workdir_path,
        force_harvest=args.force,
    )

    if result["status"] != "SUCCESS":
        sys.exit(1)


if __name__ == "__main__":
    main()
