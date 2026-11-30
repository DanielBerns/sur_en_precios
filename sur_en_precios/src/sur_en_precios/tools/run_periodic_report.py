"""CLI orchestrator for generating the separated Layer A Data Package and Layer B Conclusions Report."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path
from typing import Optional

from sur_en_precios.adapters.reports.conclusions_renderer import (
    render_conclusions_report,
)
from sur_en_precios.adapters.reports.periodic_package import generate_data_package

logger = logging.getLogger("sur_en_precios.run_periodic_report")

__all__ = ["main", "run_periodic_pipeline"]


def _default_slots_path() -> Path:
    return (
        Path(__file__).resolve().parents[3]
        / "data"
        / "slots"
        / "chubut_slots_v1.yaml"
    )


def run_periodic_pipeline(
    *,
    workdir: Path,
    slots_yaml: Path,
    output_root: Path,
    period_label: str,
    since: Optional[date] = None,
    until: Optional[date] = None,
    data_only: bool = False,
    generate_pdf: bool = True,
) -> None:
    """Runs Layer A (Frozen Data Package) and optionally Layer B (Conclusions + Parity Check)."""
    wd = workdir.expanduser().resolve()
    duckdb_path = wd / "data" / "history" / "chubut_history.duckdb"
    period_dir = output_root.expanduser().resolve() / period_label
    dp_dir = period_dir / "data_package"
    concl_dir = period_dir / "conclusions"

    logger.info("Generating Layer A Frozen Data Package in %s...", dp_dir)
    dp_res = generate_data_package(
        history_duckdb_path=duckdb_path,
        slots_yaml_path=slots_yaml,
        output_package_dir=dp_dir,
        period_label=period_label,
        since=since,
        until=until,
        repo_root=Path(__file__).resolve().parents[4],
    )
    logger.info(
        "Layer A complete: %d tables, %d charts, power=%s (%s)",
        dp_res.tables_count,
        dp_res.charts_count,
        dp_res.power_status,
        dp_res.manifest_path,
    )

    if data_only:
        return

    logger.info("Rendering Layer B Spanish Conclusions Report in %s...", concl_dir)
    concl_res = render_conclusions_report(
        data_package_dir=dp_dir,
        conclusions_dir=concl_dir,
        period_label=period_label,
        generate_pdf=generate_pdf,
    )
    logger.info(
        "Layer B complete (Parity=%s, claims=%d, tables=%d): MD=%s, HTML=%s, PDF=%s",
        concl_res.parity_report.status,
        concl_res.parity_report.checked_claims,
        concl_res.parity_report.checked_tables,
        concl_res.markdown_path,
        concl_res.html_path,
        concl_res.pdf_path,
    )


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Genera el Paquete de Datos Congelado (Capa A) y el Informe de Conclusiones (Capa B) para Chubut."
    )
    parser.add_argument(
        "--workdir",
        default=str(Path.home() / "Info" / "sur_en_precios"),
        help="Directorio de trabajo con data/history/chubut_history.duckdb",
    )
    parser.add_argument(
        "--slots",
        default=str(_default_slots_path()),
        help="Archivo YAML de rubros homogéneos (por defecto data/slots/chubut_slots_v1.yaml)",
    )
    parser.add_argument(
        "--output-root",
        default=str(Path.home() / "Info" / "sur_en_precios" / "reports" / "periodic"),
        help="Directorio raíz donde se escribe <period>/data_package y <period>/conclusions",
    )
    parser.add_argument(
        "--period",
        default="2026-11",
        help="Etiqueta de período (ej. 2026-11 o daily-latest)",
    )
    parser.add_argument("--since", help="Fecha inicial YYYY-MM-DD (opcional)")
    parser.add_argument("--until", help="Fecha final YYYY-MM-DD (opcional)")
    parser.add_argument(
        "--data-only",
        action="store_true",
        help="Genera únicamente la Capa A (Paquete de Datos diario)",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Omite la conversión de HTML a PDF",
    )
    args = parser.parse_args()

    try:
        run_periodic_pipeline(
            workdir=Path(args.workdir),
            slots_yaml=Path(args.slots),
            output_root=Path(args.output_root),
            period_label=args.period,
            since=date.fromisoformat(args.since) if args.since else None,
            until=date.fromisoformat(args.until) if args.until else None,
            data_only=args.data_only,
            generate_pdf=not args.no_pdf,
        )
    except Exception:
        logger.exception("Periodic report pipeline failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
