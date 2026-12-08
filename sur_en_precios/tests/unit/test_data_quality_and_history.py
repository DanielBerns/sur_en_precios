"""Unit and integration tests for SEPA data quality gating and DuckDB historical extraction."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import duckdb

from sur_en_precios.adapters.history_duckdb import DuckDbHistoryStore
from sur_en_precios.domain.data_quality import (
    DQ_CLEAN,
    DQ_PROMO_ANOMALY,
    classify_promo,
    detect_bounce_back_outliers,
    detect_cross_store_outliers,
    haversine_km,
    normalize_unit_price,
)


def test_classify_promo_categories() -> None:
    p, ptype, flags = classify_promo(
        2995.0, 5990.0, "50% de descuento con cualquier medio de pago - Vigencia"
    )
    assert p == 2995.0
    assert ptype == "unconditional"
    assert flags == DQ_CLEAN

    p, ptype, flags = classify_promo(
        1500.0, 2000.0, "Llevando 2 unidades - Vigencia: Desde el 21/10/2026"
    )
    assert p == 1500.0
    assert ptype == "multi_unit_conditional"
    assert flags == DQ_CLEAN

    p, ptype, flags = classify_promo(
        1800.0, 2000.0, "10% exclusivo Tarjeta La Anónima Plus"
    )
    assert p == 1800.0
    assert ptype == "payment_restricted"
    assert flags == DQ_CLEAN

    p, ptype, flags = classify_promo(2500.0, 2000.0, "Precio especial")
    assert p is None
    assert ptype == "none"
    assert flags == DQ_PROMO_ANOMALY


def test_normalize_unit_price_variants() -> None:
    assert normalize_unit_price(1500.0, 500.0, "g") == (3000.0, "kg")
    assert normalize_unit_price(4500.0, 900.0, "cm3") == (5000.0, "L")
    assert normalize_unit_price(6000.0, 1.5, "lt") == (4000.0, "L")
    assert normalize_unit_price(2500.0, 1.0, "kgr") == (2500.0, "kg")
    assert normalize_unit_price(1000.0, 2.0, "cu") == (500.0, "u")
    assert normalize_unit_price(1000.0, None, "kg") == (None, None)


def test_outlier_detectors_and_haversine() -> None:
    flagged = detect_cross_store_outliers(
        {"s1": 1000.0, "s2": 1050.0, "s3": 1100.0, "s4": 5500.0}
    )
    assert "s4" in flagged
    assert len(flagged) == 1

    series = [
        (date(2026, 10, 10), 1000.0),
        (date(2026, 10, 11), 3500.0),  # single-day typo spike
        (date(2026, 10, 12), 1020.0),  # reverts within 10%
        (date(2026, 10, 13), 1020.0),
    ]
    bounces = detect_bounce_back_outliers(series)
    assert len(bounces) == 1
    assert bounces[0][0] == date(2026, 10, 11)

    # Trelew to Rawson great circle ~16-18 km
    dist = haversine_km(-43.2514, -65.3096, -43.3002, -65.1023)
    assert 15.0 < dist < 22.0


def _make_mock_sepa_zip(
    zip_path: Path,
    price_overrides: dict[tuple[str, str], tuple[float, str, str]],
    include_corrupt_inner: bool = False,
) -> None:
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
            "2|1|16|Trelew Fontana|Yrigoyen|1650|TRELEW|AR-U|-43.262|-65.294\n"
            "10|1|162|Hiper Trelew|Soberania|140|TRELEW|AR-U|-43.258|-65.306\n"
            "2|1|99|Buenos Aires|Corrientes|100|CABA|AR-C|-34.60|-58.38\n",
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
        lines = [header]
        for (store_code, ean), (p_list, p1, l1) in price_overrides.items():
            ic, ib, isuc = store_code.split("-")
            lines.append(
                f"{ic}|{ib}|{isuc}|{ean}|1|ACEITE GIRASOL NATURA 900 ML|900|ML|NATURA|"
                f"{p_list:.2f}|{p_list / 0.9:.2f}|1|L|{p1}|{l1}||\n"
            )
        # Non-AR-U store row should be filtered out
        lines.append(
            "2|1|99|7790272001005|1|ACEITE GIRASOL NATURA 900 ML|900|ML|NATURA|9999.00|11110.00|1|L||||\n"
        )
        inner.writestr("productos.csv", "".join(lines))

    with zipfile.ZipFile(zip_path, "w") as outer:
        outer.writestr("chain_ok.zip", inner_buf.getvalue())
        if include_corrupt_inner:
            outer.writestr("chain_corrupt.zip", b"not a valid zip payload")


def test_duckdb_history_store_ingest_and_dq_gate(tmp_path: Path) -> None:
    store = DuckDbHistoryStore(tmp_path / "history")
    ean = "7790272001005"

    # Day 1: normal prices across 3 stores in Trelew + promo1 on store 10-1-162
    z1 = tmp_path / "sepa_2026-10-10.zip"
    _make_mock_sepa_zip(
        z1,
        {
            ("2-1-12", ean): (4800.0, "", ""),
            ("2-1-16", ean): (4800.0, "", ""),
            ("10-1-162", ean): (4700.0, "3995.00", "15% con cualquier medio de pago"),
        },
        include_corrupt_inner=True,
    )
    # Day 2: cross-store & bounce-back anomaly on 2-1-12 (4800 -> 24000 -> 4800)
    z2 = tmp_path / "sepa_2026-10-11.zip"
    _make_mock_sepa_zip(
        z2,
        {
            ("2-1-12", ean): (24000.0, "", ""),
            ("2-1-16", ean): (4800.0, "", ""),
            ("10-1-162", ean): (4700.0, "", ""),
        },
    )
    # Day 3: reverts to 4800
    z3 = tmp_path / "sepa_2026-10-12.zip"
    _make_mock_sepa_zip(
        z3,
        {
            ("2-1-12", ean): (4800.0, "", ""),
            ("2-1-16", ean): (4800.0, "", ""),
            ("10-1-162", ean): (4700.0, "", ""),
        },
    )

    s1 = store.ingest_local_zip(z1, date(2026, 10, 10))
    assert s1.stores_count == 3
    assert s1.prices_count == 3
    assert s1.promo1_count == 1
    assert s1.corrupt_zips == 1

    store.ingest_local_zip(z2, date(2026, 10, 11))
    store.ingest_local_zip(z3, date(2026, 10, 12))

    summary = store.finalize_catalog_and_dq()
    assert summary["days"] == 3
    assert summary["raw_rows"] == 9
    assert summary["clean_rows"] == 8  # Day 2 outlier excluded from v_clean_prices
    assert summary["dq_anomalies"] >= 2  # caught by BOTH cross-store AND bounce-back!

    con = duckdb.connect(str(store.duckdb_path), read_only=True)
    try:
        reasons = {
            r[0]
            for r in con.execute(
                "SELECT DISTINCT reason FROM v_dq_anomalies"
            ).fetchall()
        }
        assert "CROSS_STORE_OUTLIER" in reasons
        assert "BOUNCE_BACK_OUTLIER" in reasons
        promo_chains = con.execute(
            "SELECT chain_name, reports_promo1 FROM v_stores ORDER BY store_code"
        ).fetchall()
        assert any(c == "Hipermercado Carrefour" and rep for c, rep in promo_chains)
    finally:
        con.close()
