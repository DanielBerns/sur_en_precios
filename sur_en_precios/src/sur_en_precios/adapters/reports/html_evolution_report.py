"""Standalone interactive HTML report renderer for basket price evolution.

Compiles a zero-dependency, 100% offline single-file HTML dashboard with inlined
CSS/JS, adaptive non-overlapping time axes, zoom/pan/minimap brush controls,
multi-city comparison overlays, and interactive SVG subcharts.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

from sur_en_precios.domain.ports_evolution import (
    EvolutionReportData,
    EvolutionReportRendererPort,
)

logger = logging.getLogger(__name__)

__all__ = ["HtmlBasketEvolutionReportRenderer"]

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


class HtmlBasketEvolutionReportRenderer(EvolutionReportRendererPort):
    """Generates an air-gapped, zero-CDN interactive HTML report."""

    def render(self, data: EvolutionReportData, output_path: Path) -> Path:
        """Serializes evolution data and writes a standalone interactive HTML dashboard."""
        serialized_payload = self._serialize_report_data(data)
        json_data_str = json.dumps(serialized_payload, ensure_ascii=False).replace(
            "</", "<\\/"
        )

        html_content = self._generate_html(json_data_str)

        resolved_out = Path(output_path).expanduser().resolve()
        resolved_out.parent.mkdir(parents=True, exist_ok=True)
        resolved_out.write_text(html_content, encoding="utf-8")
        logger.info("Rendered evolution HTML report to %s", resolved_out)
        return output_path

    def _serialize_report_data(self, data: EvolutionReportData) -> Dict[str, Any]:
        """Converts domain objects into compact JSON-serializable dictionaries."""
        baskets_json = [
            {
                "key": b.basket_key,
                "name": b.name,
                "items_count": b.items_count,
                "composition_hash": b.composition_hash,
                "first_date": b.first_date.isoformat() if b.first_date else None,
                "last_date": b.last_date.isoformat() if b.last_date else None,
                "evaluations_count": b.evaluations_count,
            }
            for b in data.baskets
        ]

        trends_json: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        for b_key, city_dict in data.trends.items():
            trends_json[b_key] = {}
            for city_name, rows in city_dict.items():
                trends_json[b_key][city_name] = [
                    {
                        "date": r.price_date.isoformat(),
                        "min": r.record.total_min_price,
                        "ref": r.record.total_reference_price,
                        "max": r.record.total_max_price,
                        "best_store_label": r.record.best_store_label,
                        "best_store_total": r.record.best_store_total,
                        "dispersion_pct": r.record.dispersion_pct,
                        "change_prev_pct": r.change_prev_pct,
                        "change_base_pct": r.change_base_pct,
                        "comparable": r.comparable_with_prev,
                        "matched_items": r.record.matched_items_count,
                        "requested_items": r.record.requested_items_count,
                        "active_stores": r.record.active_stores_count,
                        "complete_stores": r.record.complete_stores_count,
                        "prices": r.record.prices_count,
                        "carried_prices": r.record.carried_prices_count,
                    }
                    for r in rows
                ]

        comparisons_json: Dict[str, Dict[str, Any]] = {}
        for b_key, (reg_ref, comp_rows) in data.city_comparisons.items():
            comparisons_json[b_key] = {
                "regional_reference": reg_ref,
                "rows": [
                    {
                        "city": c.record.city,
                        "ref": c.record.total_reference_price,
                        "min": c.record.total_min_price,
                        "max": c.record.total_max_price,
                        "best_store_label": c.record.best_store_label,
                        "best_store_total": c.record.best_store_total,
                        "dispersion_pct": c.record.dispersion_pct,
                        "gap_vs_regional_pct": c.gap_vs_regional_pct,
                        "rank": c.rank,
                        "is_complete": c.record.is_complete,
                        "matched_items": c.record.matched_items_count,
                        "requested_items": c.record.requested_items_count,
                    }
                    for c in comp_rows
                ],
            }

        rankings_json: Dict[str, List[Dict[str, Any]]] = {}
        for b_key, r_rows in data.store_rankings.items():
            rankings_json[b_key] = [
                {
                    "city": r.city,
                    "store_label": r.store_label,
                    "days_best": r.days_best,
                    "days_evaluated": r.days_evaluated,
                    "share_pct": r.share_pct,
                }
                for r in r_rows
            ]

        drivers_json: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
        for b_key, city_drivers in data.inflation_drivers.items():
            drivers_json[b_key] = {}
            for city_name, d_list in city_drivers.items():
                drivers_json[b_key][city_name] = [
                    {
                        "ean": d.ean,
                        "product_name": d.product_name,
                        "quantity": d.quantity,
                        "numerator": d.numerator,
                        "denominator": d.denominator,
                        "initial_price": d.initial_price,
                        "latest_price": d.latest_price,
                        "initial_line_cost": d.initial_line_cost,
                        "latest_line_cost": d.latest_line_cost,
                        "cost_change": d.cost_change,
                        "change_pct": d.change_pct,
                        "weight_pct": d.weight_pct,
                        "contribution_pct": d.contribution_pct,
                        "latest_dispersion_pct": d.latest_dispersion_pct,
                        "cheapest_store_code": d.cheapest_store_code,
                    }
                    for d in d_list
                ]

        return {
            "generated_at": data.generated_at.isoformat(),
            "baskets": baskets_json,
            "cities": data.cities,
            "date_range": [
                data.date_range[0].isoformat() if data.date_range[0] else None,
                data.date_range[1].isoformat() if data.date_range[1] else None,
            ],
            "trends": trends_json,
            "city_comparisons": comparisons_json,
            "store_rankings": rankings_json,
            "inflation_drivers": drivers_json,
        }

    @staticmethod
    def _load_asset(filename: str) -> str:
        asset_path = _ASSETS_DIR / filename
        return asset_path.read_text(encoding="utf-8")

    def _generate_html(self, json_payload: str) -> str:
        """Constructs the standalone HTML document with inlined CSS and JS."""
        css_text = self._load_asset("evolution_report.css")
        js_text = self._load_asset("evolution_report.js")

        return f"""<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Sur en Precios — Evolución de Canastas Testigo (UNPSJB)</title>
    <style>
{css_text}
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <header>
            <div class="header-title">
                <h1>🛒 Sur en Precios — Evolución de Canastas Testigo</h1>
                <p>Análisis histórico de precios, disparidad interurbana y motores de inflación en la Patagonia.</p>
                <div class="header-badges">
                    <span class="badge accent">UNPSJB Ingestion Server</span>
                    <span class="badge success">Modo 100% Offline</span>
                    <span class="badge">Generado: <span id="lbl-generated-at"></span></span>
                </div>
            </div>
            <div class="header-actions">
                <button class="btn primary" onclick="exportFilteredCSV()">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                    Exportar CSV
                </button>
                <button class="btn" onclick="window.print()">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 6 2 18 2 18 9"></polyline><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path><rect x="6" y="14" width="12" height="8"></rect></svg>
                    Imprimir / PDF
                </button>
            </div>
        </header>

        <!-- Control Bar -->
        <div class="controls-card">
            <div class="form-group" style="flex: 2 1 280px;">
                <label for="sel-basket">Canasta Testigo</label>
                <select id="sel-basket" onchange="onBasketChanged()"></select>
            </div>
            <div class="form-group" style="flex: 1.5 1 220px;">
                <label for="sel-city">Ciudad Principal</label>
                <select id="sel-city" onchange="onCityChanged()"></select>
            </div>
            <div class="form-group">
                <label for="dt-since">Desde</label>
                <input type="date" id="dt-since" onchange="onDateFilterChanged()">
            </div>
            <div class="form-group">
                <label for="dt-until">Hasta</label>
                <input type="date" id="dt-until" onchange="onDateFilterChanged()">
            </div>
            <div style="display: flex; align-items: flex-end;">
                <button class="btn" onclick="resetDateFilter()">Restablecer Fechas</button>
            </div>
        </div>

        <!-- KPI Grid -->
        <div class="kpi-grid">
            <div class="kpi-card accent">
                <div class="kpi-label">Precio Canasta de Referencia</div>
                <div class="kpi-value" id="kpi-ref-price">$ 0</div>
                <div class="kpi-subtext" id="kpi-ref-subtext">Media geométrica robusta</div>
            </div>
            <div class="kpi-card" id="kpi-card-variation">
                <div class="kpi-label">Variación en el Período</div>
                <div class="kpi-value" id="kpi-variation">0.0%</div>
                <div class="kpi-subtext" id="kpi-var-subtext">Inflación acumulada en ventana</div>
            </div>
            <div class="kpi-card warning">
                <div class="kpi-label">Mejor Comercio Único (100% Canasta)</div>
                <div class="kpi-value" id="kpi-best-store-price" style="font-size: 1.4rem;">$ 0</div>
                <div class="kpi-subtext" id="kpi-best-store-label">N/D</div>
            </div>
            <div class="kpi-card success">
                <div class="kpi-label">Brecha vs. Promedio Provincial</div>
                <div class="kpi-value" id="kpi-regional-gap">0.0%</div>
                <div class="kpi-subtext" id="kpi-regional-subtext">Comparativa interurbana</div>
            </div>
        </div>

        <!-- Section 1: Interactive Time Series Chart -->
        <div class="section-card">
            <div class="section-header">
                <div class="section-title">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline></svg>
                    Evolución Temporal del Costo de Canasta
                </div>
                <span class="zoom-status-badge" id="zoom-window-badge"></span>
            </div>

            <!-- Chart Controls Toolbar -->
            <div class="chart-toolbar">
                <div class="toolbar-group">
                    <span class="toolbar-label">Ventana</span>
                    <div class="segmented" role="group" aria-label="Atajos de rango temporal">
                        <button type="button" class="pill-btn" data-preset="7">7D</button>
                        <button type="button" class="pill-btn" data-preset="15">15D</button>
                        <button type="button" class="pill-btn" data-preset="30">30D</button>
                        <button type="button" class="pill-btn" data-preset="60">60D</button>
                        <button type="button" class="pill-btn active" data-preset="all">Todo</button>
                    </div>
                </div>

                <div class="toolbar-group">
                    <span class="toolbar-label">Vista</span>
                    <div class="segmented" role="group" aria-label="Modo de visualización">
                        <button type="button" class="pill-btn active" data-view="detail">Detalle ciudad</button>
                        <button type="button" class="pill-btn" data-view="compare">Comparar ciudades</button>
                    </div>
                </div>

                <div class="toolbar-group">
                    <span class="toolbar-label">Escala</span>
                    <div class="segmented" role="group" aria-label="Escala vertical">
                        <button type="button" class="pill-btn active" data-scale="ars">$ ARS</button>
                        <button type="button" class="pill-btn" data-scale="base100">Base 100</button>
                    </div>
                </div>

                <div class="toolbar-group">
                    <div class="segmented" role="group" aria-label="Herramienta de arrastre">
                        <button type="button" class="pill-btn active" data-dragmode="zoom" title="Arrastrar para seleccionar zona de zoom">🔍 Zoom</button>
                        <button type="button" class="pill-btn" data-dragmode="pan" title="Arrastrar para desplazar el período">✋ Pan</button>
                    </div>
                    <button type="button" class="btn btn-icon" id="btn-zoom-in" title="Acercar">+</button>
                    <button type="button" class="btn btn-icon" id="btn-zoom-out" title="Alejar">−</button>
                    <button type="button" class="btn btn-sm" id="btn-zoom-reset" title="Restablecer zoom">↺ Todo</button>
                    <button type="button" class="btn btn-sm" id="btn-export-svg" title="Descargar gráfico como SVG">⬇ SVG</button>
                </div>
            </div>

            <!-- Interactive Series / Cities Bar -->
            <div class="series-bar">
                <div class="series-toggles" id="series-toggles-wrap"></div>
                <span class="chart-hint">Arrastrá para hacer zoom · Rueda del mouse para acercar/alejar · Shift+arrastrar para desplazar · Doble clic para restablecer</span>
            </div>

            <!-- Main Time-Series SVG -->
            <div class="chart-container" id="time-series-container">
                <svg id="svg-time-series" class="evolution-chart" role="img" aria-label="Gráfico interactivo de evolución temporal de precios"></svg>
                <div id="chart-tooltip" class="floating-tooltip"></div>
            </div>

            <!-- Interactive Overview Minimap / Brush Slider -->
            <div class="overview-container" id="overview-brush-container" title="Arrastrá la ventana o los bordes para navegar el período completo">
                <svg id="svg-overview-brush" class="overview-chart"></svg>
            </div>
        </div>

        <!-- Section 2: Detailed Tabs -->
        <div class="section-card">
            <div class="tabs-nav">
                <button class="tab-btn active" onclick="switchTab('tab-cities', this)">🏙️ Disparidad Interurbana</button>
                <button class="tab-btn" onclick="switchTab('tab-drivers', this)">📦 Motores de Inflación (Artículos)</button>
                <button class="tab-btn" onclick="switchTab('tab-stores', this)">🛒 Competitividad de Comercios</button>
                <button class="tab-btn" onclick="switchTab('tab-history', this)">📅 Historial Completo</button>
            </div>

            <!-- Tab: Inter-city Comparison -->
            <div id="tab-cities" class="tab-content active">
                <div class="tab-controls">
                    <span class="chart-hint">Rango Mínimo–Máximo (verde–rojo), Referencia (círculo azul), Mejor Comercio Único (rombo naranja). Hacé clic en una ciudad para explorar su evolución.</span>
                    <div class="toolbar-group">
                        <span class="toolbar-label">Orden</span>
                        <select id="sel-city-sort" style="width:auto; min-width:190px; padding:0.35rem 0.6rem; font-size:0.8rem;">
                            <option value="ref_asc">Más barata → Más cara</option>
                            <option value="ref_desc">Más cara → Más barata</option>
                            <option value="disp_desc">Mayor dispersión local</option>
                            <option value="name">Alfabético (A–Z)</option>
                        </select>
                    </div>
                </div>
                <div class="subchart-box" id="city-chart-box">
                    <svg id="svg-city-comparison" class="subchart-svg"></svg>
                    <div id="city-chart-tooltip" class="floating-tooltip"></div>
                </div>
                <div class="table-responsive">
                    <table class="data-table" id="tbl-city-comparison">
                        <thead>
                            <tr>
                                <th>Posición</th>
                                <th>Ciudad</th>
                                <th class="text-right">Canasta Referencia</th>
                                <th class="text-right">Mínimo Óptimo</th>
                                <th class="text-right">Máximo</th>
                                <th class="text-right">Brecha vs Región</th>
                                <th class="text-right">Dispersión Local</th>
                                <th>Mejor Comercio</th>
                                <th class="text-center">Completitud</th>
                            </tr>
                        </thead>
                        <tbody></tbody>
                    </table>
                </div>
            </div>

            <!-- Tab: Inflation Drivers -->
            <div id="tab-drivers" class="tab-content">
                <div class="tab-controls">
                    <div class="toolbar-group">
                        <span class="toolbar-label">Métrica</span>
                        <div class="segmented">
                            <button type="button" class="pill-btn active" data-driver-metric="contribution">Aporte (pp)</button>
                            <button type="button" class="pill-btn" data-driver-metric="change_pct">Variación (%)</button>
                        </div>
                        <select id="sel-driver-limit" style="width:auto; padding:0.32rem 0.55rem; font-size:0.78rem;">
                            <option value="10">Top 10</option>
                            <option value="12" selected>Top 12</option>
                            <option value="20">Top 20</option>
                            <option value="100">Todos</option>
                        </select>
                    </div>
                    <div style="flex: 0 1 280px; width: 100%;">
                        <input type="search" id="inp-driver-search" placeholder="Filtrar artículo o EAN…" style="padding:0.36rem 0.7rem; font-size:0.82rem;">
                    </div>
                </div>
                <div class="subchart-box" id="drivers-chart-box">
                    <svg id="svg-drivers-chart" class="subchart-svg"></svg>
                    <div id="drivers-chart-tooltip" class="floating-tooltip"></div>
                </div>
                <div class="table-responsive">
                    <table class="data-table" id="tbl-drivers">
                        <thead>
                            <tr>
                                <th class="sortable" data-sort="ean">EAN <span class="sort-ind">⇅</span></th>
                                <th class="sortable" data-sort="product_name">Descripción del Artículo <span class="sort-ind">⇅</span></th>
                                <th class="text-center sortable" data-sort="quantity">Cant. <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="initial_price">Precio Inicial <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="latest_price">Precio Actual <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="change_pct">Variación Unit. <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable sort-active" data-sort="contribution_pct">Aporte a Canasta <span class="sort-ind">▼</span></th>
                                <th class="text-right sortable" data-sort="weight_pct">Peso en Canasta <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="latest_dispersion_pct">Dispersión Súpers <span class="sort-ind">⇅</span></th>
                            </tr>
                        </thead>
                        <tbody></tbody>
                    </table>
                </div>
            </div>

            <!-- Tab: Store Rankings -->
            <div id="tab-stores" class="tab-content">
                <div class="tab-controls">
                    <div class="toolbar-group">
                        <span class="toolbar-label">Alcance</span>
                        <div class="segmented">
                            <button type="button" class="pill-btn active" data-store-scope="city">Ciudad seleccionada</button>
                            <button type="button" class="pill-btn" data-store-scope="all">Todas las ciudades</button>
                        </div>
                    </div>
                    <span class="chart-hint">Porcentaje de días en los que cada sucursal ofreció la canasta completa más económica.</span>
                </div>
                <div class="subchart-box" id="stores-chart-box">
                    <svg id="svg-stores-chart" class="subchart-svg"></svg>
                    <div id="stores-chart-tooltip" class="floating-tooltip"></div>
                </div>
                <div class="table-responsive">
                    <table class="data-table" id="tbl-stores">
                        <thead>
                            <tr>
                                <th class="sortable" data-sort="city">Ciudad <span class="sort-ind">⇅</span></th>
                                <th class="sortable" data-sort="store_label">Comercio Supermercado <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="days_best">Días Más Económico <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="days_evaluated">Días Evaluados <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable sort-active" data-sort="share_pct">% de Liderazgo en Precios <span class="sort-ind">▼</span></th>
                            </tr>
                        </thead>
                        <tbody></tbody>
                    </table>
                </div>
            </div>

            <!-- Tab: History Table -->
            <div id="tab-history" class="tab-content">
                <div class="tab-controls">
                    <span class="badge accent" id="history-range-info"></span>
                    <span class="chart-hint">La tabla se sincroniza automáticamente con la ventana de zoom del gráfico principal.</span>
                </div>
                <div class="table-responsive">
                    <table class="data-table" id="tbl-history">
                        <thead>
                            <tr>
                                <th class="sortable sort-active" data-sort="date">Fecha <span class="sort-ind">▼</span></th>
                                <th>Ciudad</th>
                                <th class="text-right sortable" data-sort="ref">Referencia <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="min">Mínimo <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="max">Máximo <span class="sort-ind">⇅</span></th>
                                <th>Mejor Súper</th>
                                <th class="text-right sortable" data-sort="best_store_total">Costo Mejor Súper <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="change_prev_pct">Var. vs Ayer <span class="sort-ind">⇅</span></th>
                                <th class="text-right sortable" data-sort="dispersion_pct">Dispersión <span class="sort-ind">⇅</span></th>
                                <th class="text-center">Completitud</th>
                                <th class="text-right sortable" data-sort="carried_prices" title="Precios de hasta 6 días antes, usados cuando un comercio no informó ese día">Precios Arrastrados <span class="sort-ind">⇅</span></th>
                            </tr>
                        </thead>
                        <tbody></tbody>
                    </table>
                </div>
            </div>
        </div>
    </div>

    <!-- Data Injection -->
    <script id="evolution-data" type="application/json">
{json_payload}
    </script>

    <!-- Offline Interactive Application Engine -->
    <script>
{js_text}
    </script>
</body>
</html>"""
