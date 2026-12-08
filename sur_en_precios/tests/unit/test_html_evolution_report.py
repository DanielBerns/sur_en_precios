"""Unit tests for HtmlBasketEvolutionReportRenderer."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from sur_en_precios.adapters.reports.html_evolution_report import (
    HtmlBasketEvolutionReportRenderer,
)
from sur_en_precios.domain.evolution import (
    CityComparisonRow,
    EvolutionSummaryRecord,
    ItemInflationDriver,
    StoreRankingRow,
    TrendRow,
)
from sur_en_precios.domain.ports_evolution import (
    EvolutionReportData,
    TrackedBasketInfo,
)


def test_html_basket_evolution_report_renderer(tmp_path: Path) -> None:
    renderer = HtmlBasketEvolutionReportRenderer()
    output_path = tmp_path / "reports" / "evolution_latest.html"

    basket_info = TrackedBasketInfo(
        basket_key="basket_aceites",
        name="Aceites Comestibles",
        items_count=2,
        composition_hash="hash_aceites",
        source_file="basket_aceites.yaml",
        first_date=date(2026, 10, 1),
        last_date=date(2026, 10, 2),
        evaluations_count=2,
    )

    summary_1 = EvolutionSummaryRecord(
        price_date=date(2026, 10, 1),
        basket_key="basket_aceites",
        basket_name="Aceites Comestibles",
        region="AR-U",
        city="Comodoro Rivadavia",
        composition_hash="hash_aceites",
        requested_items_count=2,
        matched_items_count=2,
        active_stores_count=3,
        complete_stores_count=3,
        total_min_price=1000,
        total_reference_price=1100,
        total_max_price=1200,
        best_store_code="s1",
        best_store_label="La Anónima Suc. 24",
        best_store_total=1050,
        worst_store_label="Carrefour",
        worst_store_total=1180,
        dispersion_pct=10.0,
        store_dispersion_pct=9.5,
    )

    summary_2 = EvolutionSummaryRecord(
        price_date=date(2026, 10, 2),
        basket_key="basket_aceites",
        basket_name="Aceites Comestibles",
        region="AR-U",
        city="Comodoro Rivadavia",
        composition_hash="hash_aceites",
        requested_items_count=2,
        matched_items_count=2,
        active_stores_count=3,
        complete_stores_count=3,
        total_min_price=1050,
        total_reference_price=1150,
        total_max_price=1250,
        best_store_code="s1",
        best_store_label="La Anónima Suc. 24",
        best_store_total=1100,
        worst_store_label="Carrefour",
        worst_store_total=1220,
        dispersion_pct=9.5,
        store_dispersion_pct=9.0,
    )

    trend_rows = [
        TrendRow(
            price_date=date(2026, 10, 1),
            record=summary_1,
            change_prev_pct=None,
            change_base_pct=0.0,
            comparable_with_prev=False,
        ),
        TrendRow(
            price_date=date(2026, 10, 2),
            record=summary_2,
            change_prev_pct=4.55,
            change_base_pct=4.55,
            comparable_with_prev=True,
        ),
    ]

    city_comp = CityComparisonRow(
        record=summary_2,
        gap_vs_regional_pct=1.2,
        rank=1,
    )

    store_rank = StoreRankingRow(
        city="Comodoro Rivadavia",
        store_label="La Anónima Suc. 24",
        days_best=2,
        days_evaluated=2,
    )

    driver = ItemInflationDriver(
        ean="779001",
        product_name="Aceite Canola 500ml",
        quantity=1,
        numerator=1,
        denominator=1,
        initial_price=500,
        latest_price=550,
        initial_line_cost=500,
        latest_line_cost=550,
        cost_change=50,
        change_pct=10.0,
        weight_pct=47.83,
        contribution_pct=4.55,
        latest_dispersion_pct=12.0,
        cheapest_store_code="s1",
    )

    data = EvolutionReportData(
        generated_at=dt.datetime(2026, 10, 30, 12, 0, tzinfo=dt.timezone.utc),
        baskets=[basket_info],
        cities=["Comodoro Rivadavia"],
        date_range=(date(2026, 10, 1), date(2026, 10, 2)),
        summaries=[summary_1, summary_2],
        trends={"basket_aceites": {"Comodoro Rivadavia": trend_rows}},
        city_comparisons={"basket_aceites": (1150, [city_comp])},
        store_rankings={"basket_aceites": [store_rank]},
        inflation_drivers={"basket_aceites": {"Comodoro Rivadavia": [driver]}},
    )

    res_path = renderer.render(data, output_path)

    assert res_path == output_path
    assert output_path.exists()
    assert output_path.stat().st_size > 5000

    content = output_path.read_text(encoding="utf-8")

    # Localized Spanish UI assertions
    assert "Sur en Precios — Evolución de Canastas Testigo" in content
    assert "Disparidad Interurbana" in content
    assert "Motores de Inflación (Artículos)" in content
    assert "Competitividad de Comercios" in content
    assert "UNPSJB Ingestion Server" in content
    assert "Modo 100% Offline" in content

    # Self-containment & zero-CDN assertions (no external script/stylesheet links)
    assert '<script src="http' not in content
    assert '<link rel="stylesheet" href="http' not in content
    assert "unpkg.com" not in content
    assert "cdnjs.cloudflare.com" not in content

    # Embedded data verification
    assert '"basket_aceites"' in content
    assert '"Comodoro Rivadavia"' in content
    assert '"Aceite Canola 500ml"' in content

    # Interactive visualization controls & subcharts
    assert 'id="svg-time-series"' in content
    assert 'id="svg-overview-brush"' in content
    assert 'id="svg-city-comparison"' in content
    assert 'id="svg-drivers-chart"' in content
    assert 'id="svg-stores-chart"' in content
    assert 'data-preset="7"' in content
    assert 'data-view="compare"' in content
    assert 'data-scale="base100"' in content
    assert 'data-dragmode="pan"' in content
    assert "computeTimeTicks" in content

    # Compact payload (unused duplicate 'summaries' omitted) & valid JSON block
    match = re.search(
        r'<script id="evolution-data" type="application/json">\s*(.*?)\s*</script>',
        content,
        re.DOTALL,
    )
    assert match is not None
    parsed = json.loads(match.group(1))
    assert "summaries" not in parsed
    assert "trends" in parsed


def test_html_report_escapes_script_close_tag_in_product_name(tmp_path: Path) -> None:
    renderer = HtmlBasketEvolutionReportRenderer()
    output_path = tmp_path / "escape_test.html"
    driver = ItemInflationDriver(
        ean="779001",
        product_name="Aceite </script><script>alert(1)</script>",
        quantity=1,
        numerator=1,
        denominator=1,
        initial_price=500,
        latest_price=550,
        initial_line_cost=500,
        latest_line_cost=550,
        cost_change=50,
        change_pct=10.0,
        weight_pct=100.0,
        contribution_pct=10.0,
        latest_dispersion_pct=0.0,
        cheapest_store_code="s1",
    )
    data = EvolutionReportData(
        generated_at=dt.datetime(2026, 12, 8, 12, 0, tzinfo=dt.timezone.utc),
        baskets=[],
        cities=["Trelew"],
        date_range=(date(2026, 10, 1), date(2026, 12, 6)),
        summaries=[],
        trends={},
        city_comparisons={},
        store_rankings={},
        inflation_drivers={"b1": {"Trelew": [driver]}},
    )
    renderer.render(data, output_path)
    html = output_path.read_text(encoding="utf-8")
    assert "</script><script>alert(1)" not in html
    assert "<\\/script>" in html


def test_evolution_report_js_axis_and_zoom_math() -> None:
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node not available in test environment")

    js_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "sur_en_precios"
        / "adapters"
        / "reports"
        / "assets"
        / "evolution_report.js"
    )
    assert js_path.is_file()

    # Syntax check
    syntax = subprocess.run(
        [node_bin, "--check", str(js_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    # Functional assertions on computeTimeTicks, computeNiceNumericTicks, and clampWindow
    script = f"""
    const assert = require('assert');
    const h = require({json.dumps(str(js_path))});

    const t0 = h.parseIsoUTC('2026-10-01');
    const t62 = h.parseIsoUTC('2026-12-06');
    const tMultiYear = h.parseIsoUTC('2027-11-15');

    // 62-day series at desktop width (960px) -> clean non-overlapping ticks
    const deskTicks = h.computeTimeTicks(t0, t62, 960, 92);
    assert(deskTicks.length >= 4 && deskTicks.length <= 12, 'unexpected desktop tick count: ' + deskTicks.length);
    for (let i = 1; i < deskTicks.length; i++) {{
        const pxPrev = ((deskTicks[i - 1].ts - t0) / (t62 - t0)) * 960;
        const pxCur = ((deskTicks[i].ts - t0) / (t62 - t0)) * 960;
        assert(pxCur - pxPrev >= 65, 'desktop ticks overlap: ' + (pxCur - pxPrev));
    }}

    // 62-day series at narrow mobile width (320px) -> still zero overlap
    const mobTicks = h.computeTimeTicks(t0, t62, 320, 78);
    assert(mobTicks.length >= 2 && mobTicks.length <= 5, 'unexpected mobile tick count: ' + mobTicks.length);
    for (let i = 1; i < mobTicks.length; i++) {{
        const pxPrev = ((mobTicks[i - 1].ts - t0) / (t62 - t0)) * 320;
        const pxCur = ((mobTicks[i].ts - t0) / (t62 - t0)) * 320;
        assert(pxCur - pxPrev >= 58, 'mobile ticks overlap: ' + (pxCur - pxPrev));
    }}

    // Multi-year span -> includes year suffix and avoids crowding
    const myTicks = h.computeTimeTicks(t0, tMultiYear, 900, 92);
    assert(myTicks.length >= 3 && myTicks.length <= 12);
    assert(myTicks.some(tk => /26|27/.test(tk.label)), 'expected year indicator in multi-year labels');

    // Single-day edge case
    const oneTick = h.computeTimeTicks(t0, t0, 800, 92);
    assert.strictEqual(oneTick.length, 1);

    // Nice numeric Y ticks
    const yInfo = h.computeNiceNumericTicks(94123, 102489, 5);
    assert(yInfo.min <= 94123 && yInfo.max >= 102489);
    assert(yInfo.ticks.length >= 3 && yInfo.ticks.length <= 8);

    // Zoom window clamping
    const [cs, ce] = h.clampWindow(t0 - 5 * 86400000, t0 + 10 * 86400000, t0, t62, 86400000);
    assert.strictEqual(cs, t0);
    assert(ce <= t62 && ce > cs);

    console.log('JS_MATH_OK', JSON.stringify({{ desk: deskTicks.map(t => t.label), mob: mobTicks.map(t => t.label) }}));
    """
    run = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, f"Node test failed:\n{run.stderr}\n{run.stdout}"
    assert "JS_MATH_OK" in run.stdout
