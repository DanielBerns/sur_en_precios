"""End-to-end integration test for Layer A (Data Package) + Layer B (Conclusions) + Parity Validator."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date, timedelta
from pathlib import Path

from sur_en_precios.adapters.history_duckdb import DuckDbHistoryStore
from sur_en_precios.adapters.reports.conclusions_renderer import (
    render_conclusions_report,
)
from sur_en_precios.adapters.reports.periodic_package import generate_data_package


def _write_synthetic_day_zip(zip_path: Path, day_idx: int) -> None:
    drift = 1.0 + 0.001 * day_idx
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as inner:
        inner.writestr(
            "comercio.csv",
            "id_comercio|id_bandera|comercio_bandera_nombre\n"
            "2|1|La Anonima\n"
            "10|1|Hipermercado Carrefour\n",
        )
        inner.writestr(
            "sucursales.csv",
            "id_comercio|id_bandera|id_sucursal|sucursales_nombre|sucursales_calle|"
            "sucursales_numero|sucursales_localidad|sucursales_provincia|sucursales_latitud|sucursales_longitud\n"
            "2|1|12|Trelew Centro|Belgrano|154|TRELEW|AR-U|-43.247|-65.311\n"
            "10|1|162|Hiper Trelew|Soberania|140|TRELEW|AR-U|-43.258|-65.306\n"
            "2|1|15|Rawson|Sarmiento|100|RAWSON|AR-U|-43.300|-65.102\n",
        )
        header = (
            "id_comercio|id_bandera|id_sucursal|id_producto|productos_ean|"
            "productos_descripcion|productos_cantidad_presentacion|"
            "productos_unidad_medida_presentacion|productos_marca|"
            "productos_precio_lista|productos_precio_referencia|"
            "productos_cantidad_referencia|productos_unidad_medida_referencia|"
            "productos_precio_unitario_promo1|productos_leyenda_promo1|"
            "productos_precio_unitario_promo2|productos_leyenda_promo2\n"
        )
        rows = [header]
        promo_p = f"{3900.0 * drift:.2f}" if (day_idx % 3 == 0) else ""
        promo_l = "15% con cualquier medio de pago" if promo_p else ""

        catalog = [
            (
                "7790272001005",
                "ACEITE GIRASOL NATURA 900 ML",
                "900",
                "ML",
                "NATURA",
                4800.0,
                4600.0,
                5100.0,
            ),
            (
                "7798316700808",
                "ACEITE GIRASOL LEGITIMO 900 ML",
                "900",
                "ML",
                "LEGITIMO",
                4000.0,
                3850.0,
                4200.0,
            ),
            (
                "7790272001029",
                "ACEITE GIRASOL NATURA 1.5 L",
                "1.5",
                "L",
                "NATURA",
                6900.0,
                6700.0,
                7200.0,
            ),
            (
                "7793940054006",
                "MANTECA LA SERENISIMA 200 G",
                "200",
                "G",
                "LA SERENISIMA",
                4600.0,
                4400.0,
                4800.0,
            ),
            (
                "7798085370080",
                "MANTECA PRIMER PREMIO 200 G",
                "200",
                "G",
                "PRIMER PREMIO",
                3500.0,
                3600.0,
                3700.0,
            ),
        ]
        for ean, desc, qty, unit, brand, p_la_tw, p_car_tw, p_la_rw in catalog:
            rows.append(
                f"2|1|12|{ean}|1|{desc}|{qty}|{unit}|{brand}|{p_la_tw * drift:.2f}|||L||||\n"
            )
            p1 = promo_p if ean == "7790272001005" else ""
            l1 = promo_l if ean == "7790272001005" else ""
            rows.append(
                f"10|1|162|{ean}|1|{desc}|{qty}|{unit}|{brand}|{p_car_tw * drift:.2f}|||L|{p1}|{l1}||\n"
            )
            rows.append(
                f"2|1|15|{ean}|1|{desc}|{qty}|{unit}|{brand}|{p_la_rw * drift:.2f}|||L||||\n"
            )
        inner.writestr("productos.csv", "".join(rows))

    with zipfile.ZipFile(zip_path, "w") as outer:
        outer.writestr("chain_1.zip", inner_buf.getvalue())


def test_full_periodic_data_package_and_conclusions_parity(tmp_path: Path) -> None:
    store = DuckDbHistoryStore(tmp_path / "history")
    start = date(2026, 11, 1)
    for idx in range(16):
        d = start + timedelta(days=idx)
        z = tmp_path / f"sepa_{d.isoformat()}.zip"
        _write_synthetic_day_zip(z, idx)
        store.ingest_local_zip(z, d)
    store.finalize_catalog_and_dq()

    slots_yaml = tmp_path / "slots.yaml"
    slots_yaml.write_text(
        """
version: "1.0"
slots:
  - slot_id: aceite_girasol
    label_es: Aceite de girasol
    target_quantity: 1.8
    base_unit: L
    min_pkg_base: 0.5
    max_pkg_base: 3.0
    min_unit_price_ars: 1500
    max_unit_price_ars: 15000
    is_storable: true
    allowed_departments: ["Almacén"]
    include_patterns: ["\\\\baceite\\\\b", "\\\\bgirasol\\\\b"]
    exclude_patterns: ["\\\\bvinagre\\\\b"]
    leader_ean: "7790272001005"
    leader_label: "Aceite Girasol Natura 900 ml"
    leader_qty: 2
    economy_ean: "7798316700808"
    economy_label: "Aceite Girasol Legítimo 900 ml"
    economy_qty: 2
  - slot_id: manteca
    label_es: Manteca
    target_quantity: 0.4
    base_unit: kg
    min_pkg_base: 0.1
    max_pkg_base: 0.5
    min_unit_price_ars: 8000
    max_unit_price_ars: 50000
    is_storable: false
    allowed_departments: ["Lácteos y Frescos"]
    include_patterns: ["\\\\bmanteca\\\\b"]
    exclude_patterns: ["\\\\bmargarina\\\\b"]
    leader_ean: "7793940054006"
    leader_label: "Manteca La Serenísima 200 g"
    leader_qty: 2
    economy_ean: "7798085370080"
    economy_label: "Manteca Primer Premio 200 g"
    economy_qty: 2
""",
        encoding="utf-8",
    )

    dp_dir = tmp_path / "out" / "2026-11" / "data_package"
    concl_dir = tmp_path / "out" / "2026-11" / "conclusions"

    dp_res = generate_data_package(
        history_duckdb_path=store.duckdb_path,
        slots_yaml_path=slots_yaml,
        output_package_dir=dp_dir,
        period_label="2026-11",
    )
    assert dp_res.power_status == "EXPLORATORY"
    assert dp_res.tables_count >= 15
    assert dp_res.charts_count >= 4
    assert dp_res.manifest_path.is_file()
    assert dp_res.explorer_html_path.is_file()

    concl_res = render_conclusions_report(
        data_package_dir=dp_dir,
        conclusions_dir=concl_dir,
        period_label="2026-11",
        generate_pdf=False,
    )
    assert concl_res.parity_report.status == "PASS"
    assert concl_res.parity_report.power_guard_ok is True
    assert concl_res.parity_report.checked_claims >= 15
    assert concl_res.markdown_path.is_file()
    assert concl_res.html_path.is_file()

    parity_payload = json.loads(concl_res.parity_json_path.read_text(encoding="utf-8"))
    assert parity_payload["status"] == "PASS"
