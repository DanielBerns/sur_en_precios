"""Orchestrator tool to run the daily supermarket price harvest and ETL pipeline.

Executed on the UNPSJB ingestion server to produce public.sqlite for upload to the web host.
"""

import argparse
import asyncio
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sur_en_precios.config import read_config
from sur_en_precios.tools.run_etl import run_etl_pipeline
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


def run_daily_update_sync(
    workdir_override: Optional[Path] = None,
    force_harvest: bool = False,
) -> Dict[str, Any]:
    """Synchronous orchestrator for daily harvest and regional ETL."""
    start_time = time.perf_counter()
    config = read_config(workdir_override=workdir_override, should_create_override=True)
    control_db_path = config.get_control_db_path()

    harvest_result: Dict[str, Any] = {}
    error_msg: Optional[str] = None
    status = "SUCCESS"

    try:
        # Step 1: Harvest daily SEPA archives
        print("\n[1/5] Iniciando recolección de archivos SEPA...")
        harvest_result = asyncio.run(
            run_harvest(
                workdir_override=config.workdir,
                force_override=force_harvest,
            )
        )

        public_db = config.get_public_db_path()
        new_count = harvest_result.get("new_count", 0)
        if (
            new_count == 0
            and not force_harvest
            and public_db.exists()
            and public_db.stat().st_size > 0
        ):
            print(
                "\n[INFO] No hay nuevos archivos SEPA y el catálogo local ya existe. Omitiendo ETL local."
            )
        else:
            # Step 2: Run Regional ETL to update public.sqlite
            print("\n[2/5] Procesando datos regionales y actualizando catálogo...")
            run_etl_pipeline(
                workdir_override=config.workdir,
                should_create_override=False,
            )

        # Step 3: Synchronize with public web server if enabled in config.yaml.
        # Runs even when local ETL was skipped so previously failed remote syncs self-heal;
        # sync_catalog_to_web skips immediately when remote SHA-256 already matches.
        if (
            config.get_sync_settings().sync_to_web
            and public_db.exists()
            and public_db.stat().st_size > 0
        ):
            print("\n[3/5] Sincronizando catálogo con el servidor público...")
            sync_res = asyncio.run(sync_catalog_to_web(config))
            print(f"Sincronización remota finalizada: {sync_res.get('status')}")

        # Step 4: Append any pending raw SEPA dates into DuckDB/Parquet history store
        hist_cfg = config.get_history_settings()
        if hist_cfg.auto_extract_daily:
            print("\n[4/5] Actualizando almacén histórico AR-U (DuckDB/Parquet)...")
            try:
                from sur_en_precios.tools.extract_chubut_history import (
                    extract_history,
                )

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
            except Exception as hist_exc:
                logger.warning(
                    "Fallo no crítico en actualización del almacén histórico AR-U: %s",
                    hist_exc,
                )
                print(
                    f"[AVISO] No se pudo actualizar el almacén histórico AR-U: {hist_exc}",
                    file=sys.stderr,
                )

        # Step 5: Backfill newly added baskets (if DuckDB is present) and evaluate daily evolution
        evo_cfg = config.get_evolution_settings()
        if (
            evo_cfg.auto_evaluate_daily
            and public_db.exists()
            and public_db.stat().st_size > 0
        ):
            print("\n[5/5] Evaluando evolución de precios de canastas...")
            try:
                from sur_en_precios.adapters.history_reader import LocalHistoryReader
                from sur_en_precios.tools.run_basket_evolution import (
                    backfill_basket_evolution,
                    generate_evolution_html_report,
                    run_basket_evolution,
                )

                if (
                    evo_cfg.auto_backfill_new_baskets
                    and LocalHistoryReader(config.history_dir).is_available
                ):
                    bf_res = backfill_basket_evolution(
                        config=config,
                        only_missing_baskets=True,
                    )
                    if bf_res.baskets_evaluated > 0:
                        print(
                            f"Backfill histórico automático: {bf_res.baskets_evaluated} canasta(s) nueva(s), "
                            f"{bf_res.evaluations_count} evaluaciones ({bf_res.dates_count} días)."
                        )

                evo_res = run_basket_evolution(config)
                print(
                    f"Evolución registrada: {evo_res.baskets_evaluated} canastas evaluadas "
                    f"en {evo_res.cities_count} ciudades ({evo_res.evaluations_count} observaciones)."
                )

                if evo_cfg.auto_generate_html_report and evo_res.is_success:
                    date_str = (
                        evo_res.price_date.isoformat()
                        if evo_res.price_date
                        else date.today().isoformat()
                    )
                    latest_html = config.evolution_reports_dir / "evolution_latest.html"
                    archive_html = (
                        config.evolution_reports_dir / f"evolution_{date_str}.html"
                    )
                    generate_evolution_html_report(
                        config=config,
                        output_path=latest_html,
                        archive_path=archive_html,
                    )
                    print(
                        f"Reporte HTML interactivo generado: {latest_html} y archivo {archive_html}"
                    )
            except Exception as evo_exc:
                logger.warning(
                    "Fallo no crítico en evaluación de evolución de canastas: %s",
                    evo_exc,
                )
                print(
                    f"[AVISO] No se pudo completar la evaluación de canastas: {evo_exc}",
                    file=sys.stderr,
                )

        # Optional post-pipeline retention step: archive raw dates older than configured threshold
        archive_cfg = config.get_raw_archive_settings()
        if archive_cfg.auto_archive_older_than_days is not None:
            cutoff_date = date.today() - timedelta(
                days=archive_cfg.auto_archive_older_than_days
            )
            print(
                f"\n[ARCHIVO] Archivando datos crudos anteriores a {cutoff_date.isoformat()}..."
            )
            try:
                from sur_en_precios.use_cases.archive_raw_data import (
                    ManageRawArchiveUseCase,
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
                    logger.warning(
                        "Archivado automático de datos crudos reportó %d error(es).",
                        arch_res.failed_count,
                    )
            except Exception as arch_exc:
                logger.warning(
                    "Fallo no crítico en archivado automático de datos crudos: %s",
                    arch_exc,
                )
                print(
                    f"[AVISO] No se pudo completar el archivado automático de datos crudos: {arch_exc}",
                    file=sys.stderr,
                )

    except Exception as exc:
        status = "ERROR"
        error_msg = str(exc)
        print(f"\nERROR en actualización diaria: {exc}", file=sys.stderr)

    duration_ms = int((time.perf_counter() - start_time) * 1000)

    total_bytes = 0
    if harvest_result and "extracted_files" in harvest_result:
        total_bytes = sum(
            f.stat().st_size for f in harvest_result["extracted_files"] if f.exists()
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
