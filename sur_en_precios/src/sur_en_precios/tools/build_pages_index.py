"""CLI tool to generate the GitHub Pages reports portal (docs/index.html & root redirect).

Scans ``<repo>/docs/`` for interactive evolution dashboards, periodic empirical
reports (Layer A data packages + Layer B conclusions), methodological articles,
and versioned project documents, then renders a zero-CDN, searchable HTML index
suitable for GitHub Pages (both ``/docs`` and ``/`` root publishing modes).
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import re
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger("sur_en_precios.build_pages_index")

__all__ = [
    "DEFAULT_EXCLUDE_CONTENT_PATTERNS",
    "PagesIndexResult",
    "ReportCard",
    "build_pages_index",
    "discover_docs_reports",
    "main",
]

_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_EVOLUTION_DATA_RE = re.compile(
    r'<script\s+id="evolution-data"\s+type="application/json">\s*(.*?)\s*</script>',
    re.DOTALL,
)
_DATED_EVOLUTION_RE = re.compile(r"^evolution_(\d{4}-\d{2}-\d{2})\.html$")

DEFAULT_EXCLUDE_CONTENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bmansilla\b", re.IGNORECASE),
    re.compile(
        r"estrategias\s+de\s+consumo\s+y\s+posici[oó]n\s+social\s+de\s+hogares\s+en\s+trelew",
        re.IGNORECASE,
    ),
)


def _should_exclude_report(
    html_path: Path,
    exclude_patterns: Sequence[re.Pattern[str]] = DEFAULT_EXCLUDE_CONTENT_PATTERNS,
) -> bool:
    """Returns True if the HTML report content matches any exclusion pattern."""
    if not exclude_patterns:
        return False
    text = html_path.read_text(encoding="utf-8", errors="replace")
    return any(pat.search(text) is not None for pat in exclude_patterns)


@dataclass(frozen=True)
class RelatedLink:
    label: str
    href: str
    kind: str  # 'html' | 'pdf' | 'md' | 'json' | 'csv'


@dataclass(frozen=True)
class ReportCard:
    category: str  # 'evolution' | 'periodic' | 'articulos' | 'documentos'
    category_label: str
    title: str
    subtitle: str
    primary_href: str
    period_or_date: str
    size_bytes: int
    badges: tuple[str, ...] = ()
    downloads: tuple[RelatedLink, ...] = ()
    thumbnails: tuple[str, ...] = ()
    featured: bool = False
    sort_key: str = ""


@dataclass(frozen=True)
class PagesIndexResult:
    docs_index_path: Path
    root_index_path: Optional[Path]
    reports_count: int
    synced_evolution_files: List[Path] = field(default_factory=list)


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _extract_html_headings(html_path: Path) -> tuple[str, str]:
    """Reads <title> and first <h1> from an HTML file (scanning header chunk)."""
    raw = html_path.read_text(encoding="utf-8", errors="replace")[:16384]
    m_title = _TITLE_RE.search(raw)
    m_h1 = _H1_RE.search(raw)
    title = (
        re.sub(r"\s+", " ", html.unescape(m_title.group(1))).strip() if m_title else ""
    )
    h1 = (
        re.sub(r"\s+", " ", html.unescape(_TAG_RE.sub(" ", m_h1.group(1)))).strip()
        if m_h1
        else ""
    )
    return title, h1


def _extract_evolution_metadata(html_path: Path) -> Dict[str, Any]:
    """Reads embedded JSON metadata from an evolution HTML dashboard if present."""
    text = html_path.read_text(encoding="utf-8", errors="replace")
    match = _EVOLUTION_DATA_RE.search(text)
    if not match:
        return {}
    try:
        data = json.loads(match.group(1))
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        logger.warning("Could not parse evolution JSON payload in %s", html_path)
    return {}


def _rel_posix(path: Path, base_dir: Path) -> str:
    return "./" + path.resolve().relative_to(base_dir.resolve()).as_posix()


def _collect_sibling_downloads(html_path: Path, docs_dir: Path) -> List[RelatedLink]:
    links: List[RelatedLink] = []
    stem = html_path.stem
    for ext, label, kind in (
        (".pdf", "PDF", "pdf"),
        (".md", "Markdown", "md"),
        (".json", "JSON", "json"),
    ):
        cand = html_path.with_name(f"{stem}{ext}")
        if cand.is_file():
            links.append(
                RelatedLink(
                    label=f"{label} ({_format_size(cand.stat().st_size)})",
                    href=_rel_posix(cand, docs_dir),
                    kind=kind,
                )
            )
    return links


def sync_evolution_reports_to_docs(
    source_reports_dir: Path,
    docs_dir: Path,
    *,
    include_latest_dated: bool = True,
) -> List[Path]:
    """Copies evolution_latest.html (and optionally the newest dated snapshot) into docs/evolution/."""
    src_dir = Path(source_reports_dir).expanduser().resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Source reports directory not found: {src_dir}")

    dest_dir = docs_dir.resolve() / "evolution"
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: List[Path] = []

    latest_src = src_dir / "evolution_latest.html"
    if latest_src.is_file():
        dst = dest_dir / "evolution_latest.html"
        shutil.copy2(latest_src, dst)
        copied.append(dst)

    if include_latest_dated:
        dated_candidates = sorted(
            (
                p
                for p in src_dir.iterdir()
                if p.is_file() and _DATED_EVOLUTION_RE.match(p.name)
            ),
            key=lambda p: p.name,
        )
        if dated_candidates:
            newest = dated_candidates[-1]
            dst = dest_dir / newest.name
            shutil.copy2(newest, dst)
            copied.append(dst)

    return copied


def discover_docs_reports(
    docs_dir: Path,
    *,
    exclude_patterns: Sequence[re.Pattern[str]] = DEFAULT_EXCLUDE_CONTENT_PATTERNS,
) -> List[ReportCard]:
    """Discovers HTML reports under ``docs_dir``, filtering excluded content."""
    root = Path(docs_dir).expanduser().resolve()
    cards: List[ReportCard] = []

    # 1. Interactive Evolution Dashboards (docs/evolution/*.html)
    evo_dir = root / "evolution"
    if evo_dir.is_dir():
        evo_htmls = sorted(
            (p for p in evo_dir.glob("*.html") if p.is_file()),
            key=lambda p: (0 if p.name == "evolution_latest.html" else 1, p.name),
        )
        # Put latest first, then dated snapshots newest-first
        dated_evos = sorted(
            [p for p in evo_htmls if p.name != "evolution_latest.html"],
            key=lambda p: p.name,
            reverse=True,
        )
        ordered_evos = (
            [evo_dir / "evolution_latest.html"]
            if (evo_dir / "evolution_latest.html").is_file()
            else []
        ) + dated_evos
        for p in ordered_evos:
            if _should_exclude_report(p, exclude_patterns):
                continue
            meta = _extract_evolution_metadata(p)
            raw_baskets = meta.get("baskets")
            baskets: List[Any] = raw_baskets if isinstance(raw_baskets, list) else []
            raw_cities = meta.get("cities")
            cities: List[Any] = raw_cities if isinstance(raw_cities, list) else []
            raw_dr = meta.get("date_range")
            dr: List[Any] = raw_dr if isinstance(raw_dr, list) else []
            date_span = (
                f"{dr[0]} → {dr[1]}"
                if len(dr) == 2 and dr[0] and dr[1]
                else "Actualizado"
            )

            is_latest = p.name == "evolution_latest.html"
            m_dated = _DATED_EVOLUTION_RE.match(p.name)
            snap_label = m_dated.group(1) if m_dated else p.stem

            basket_names = [
                str(b.get("name", ""))
                for b in baskets
                if isinstance(b, dict) and b.get("name")
            ]
            subtitle = (
                f"Tablero interactivo con zoom, pan, minimapa y comparación interurbana. "
                f"Incluye: {', '.join(basket_names)}."
                if basket_names
                else "Tablero interactivo offline de evolución histórica de canastas testigo en Chubut."
            )
            badges = [
                f"{len(baskets)} canastas" if baskets else "Interactivo",
                f"{len(cities)} localidades" if cities else "AR-U",
                "Zoom & Base 100",
            ]
            if is_latest:
                badges.insert(0, "Última versión")

            cards.append(
                ReportCard(
                    category="evolution",
                    category_label="Evolución Interactiva",
                    title=(
                        "Tablero Interactivo de Evolución de Canastas (Último)"
                        if is_latest
                        else f"Evolución de Canastas — Corte {snap_label}"
                    ),
                    subtitle=subtitle,
                    primary_href=_rel_posix(p, root),
                    period_or_date=date_span,
                    size_bytes=p.stat().st_size,
                    badges=tuple(badges),
                    featured=is_latest,
                    sort_key=f"0_{'0' if is_latest else '1_' + snap_label}",
                )
            )

    # 2. Periodic Reports (docs/periodic/<period>/)
    periodic_dir = root / "periodic"
    if periodic_dir.is_dir():
        period_dirs = sorted(
            (p for p in periodic_dir.iterdir() if p.is_dir()),
            key=lambda p: p.name,
            reverse=True,
        )
        for pdir in period_dirs:
            period_label = pdir.name
            manifest_path = pdir / "data_package" / "manifest.json"
            manifest: Dict[str, Any] = {}
            if manifest_path.is_file():
                try:
                    loaded_m = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if isinstance(loaded_m, dict):
                        manifest = loaded_m
                except json.JSONDecodeError:
                    pass

            raw_power = manifest.get("power")
            power: Dict[str, Any] = raw_power if isinstance(raw_power, dict) else {}
            first_d = power.get("first_date")
            last_d = power.get("last_date")
            total_days = power.get("total_days")
            power_status = power.get("power_status")
            date_span = (
                f"{first_d} → {last_d} ({total_days} días)"
                if (first_d and last_d and total_days)
                else period_label
            )

            # Collect chart thumbnails for the period
            charts_dir = pdir / "data_package" / "charts"
            thumbs: List[str] = []
            if charts_dir.is_dir():
                for png in sorted(charts_dir.glob("*.png"))[:4]:
                    thumbs.append(_rel_posix(png, root))

            # Layer B: Conclusions report
            conc_dir = pdir / "conclusions"
            if conc_dir.is_dir():
                for html_p in sorted(conc_dir.glob("*.html")):
                    if _should_exclude_report(html_p, exclude_patterns):
                        continue
                    title, h1 = _extract_html_headings(html_p)
                    downloads = _collect_sibling_downloads(html_p, root)
                    parity_p = conc_dir / "parity_check.json"
                    if parity_p.is_file():
                        downloads.append(
                            RelatedLink(
                                label="Parity JSON",
                                href=_rel_posix(parity_p, root),
                                kind="json",
                            )
                        )
                    badges = [f"Período {period_label}", "Capa B · Conclusiones"]
                    if power_status:
                        badges.append(str(power_status))
                    cards.append(
                        ReportCard(
                            category="periodic",
                            category_label="Informes Periódicos",
                            title=h1
                            or title
                            or f"Informe de Conclusiones ({period_label})",
                            subtitle=(
                                "Análisis interpretativo sobre estrategias de consumo (S1–S5), "
                                "dispersión minorista, penalización por envase y dinámica intramensual en Chubut."
                            ),
                            primary_href=_rel_posix(html_p, root),
                            period_or_date=date_span,
                            size_bytes=html_p.stat().st_size,
                            badges=tuple(badges),
                            downloads=tuple(downloads),
                            thumbnails=tuple(thumbs),
                            featured=False,
                            sort_key=f"1_{period_label}_0_conclusions",
                        )
                    )

            # Layer A: Frozen data package explorer
            dp_html = pdir / "data_package" / "data_explorer.html"
            if dp_html.is_file() and not _should_exclude_report(
                dp_html, exclude_patterns
            ):
                title, h1 = _extract_html_headings(dp_html)
                dp_downloads: List[RelatedLink] = []
                if manifest_path.is_file():
                    dp_downloads.append(
                        RelatedLink(
                            label="Manifest JSON",
                            href=_rel_posix(manifest_path, root),
                            kind="json",
                        )
                    )
                tables_dir = pdir / "data_package" / "tables"
                tables_cnt = (
                    len(list(tables_dir.glob("*.csv"))) if tables_dir.is_dir() else 0
                )
                charts_cnt = (
                    len(list(charts_dir.glob("*.png"))) if charts_dir.is_dir() else 0
                )
                if tables_dir.is_dir():
                    for csv_name, lbl in (
                        ("city_monthly_summary.csv", "Resumen Ciudades CSV"),
                        ("poverty_penalty_city_summary.csv", "Poverty Penalty CSV"),
                        ("commuter_summary.csv", "Arbitraje CSV"),
                    ):
                        cp = tables_dir / csv_name
                        if cp.is_file():
                            dp_downloads.append(
                                RelatedLink(
                                    label=lbl,
                                    href=_rel_posix(cp, root),
                                    kind="csv",
                                )
                            )
                cards.append(
                    ReportCard(
                        category="periodic",
                        category_label="Informes Periódicos",
                        title=h1
                        or title
                        or f"Paquete de Datos Congelado ({period_label})",
                        subtitle=(
                            f"Salida empírica 100% determinista con {tables_cnt} tablas CSV/JSON "
                            f"y {charts_cnt} gráficos reproducibles verificados por checksum SHA-256."
                        ),
                        primary_href=_rel_posix(dp_html, root),
                        period_or_date=date_span,
                        size_bytes=dp_html.stat().st_size,
                        badges=(
                            f"Período {period_label}",
                            "Capa A · Datos",
                            f"{tables_cnt} tablas",
                            f"{charts_cnt} gráficos",
                        ),
                        downloads=tuple(dp_downloads),
                        thumbnails=tuple(thumbs),
                        sort_key=f"1_{period_label}_1_datapackage",
                    )
                )

    # 3. Articles & Methodological Notes (docs/articulos/*.html)
    art_dir = root / "articulos"
    if art_dir.is_dir():
        for html_p in sorted(art_dir.glob("*.html")):
            if _should_exclude_report(html_p, exclude_patterns):
                continue
            title, h1 = _extract_html_headings(html_p)
            mtime_str = datetime.fromtimestamp(
                html_p.stat().st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%d")
            cards.append(
                ReportCard(
                    category="articulos",
                    category_label="Artículos y Notas",
                    title=h1 or title or html_p.stem,
                    subtitle=(
                        "Artículo de análisis aplicado y metodología sobre precios minoristas "
                        "en la provincia del Chubut."
                    ),
                    primary_href=_rel_posix(html_p, root),
                    period_or_date=mtime_str,
                    size_bytes=html_p.stat().st_size,
                    badges=("Artículo", "FCE-UNPSJB"),
                    downloads=tuple(_collect_sibling_downloads(html_p, root)),
                    sort_key=f"2_{html_p.name}",
                )
            )

    # 4. Versioned Project Documents (docs/V2-draft, docs/V1, or any other folder under docs/)
    known_top = {"evolution", "periodic", "articulos"}
    other_dirs = sorted(
        (
            p
            for p in root.iterdir()
            if p.is_dir() and not p.name.startswith(".") and p.name not in known_top
        ),
        key=lambda p: p.name,
        reverse=True,
    )
    for odir in other_dirs:
        for html_p in sorted(odir.glob("*.html")):
            if _should_exclude_report(html_p, exclude_patterns):
                continue
            title, h1 = _extract_html_headings(html_p)
            mtime_str = datetime.fromtimestamp(
                html_p.stat().st_mtime, tz=timezone.utc
            ).strftime("%Y-%m-%d")
            ver_badge = odir.name
            cards.append(
                ReportCard(
                    category="documentos",
                    category_label="Documentos",
                    title=h1 or title or html_p.stem,
                    subtitle=(
                        f"Documento técnico de referencia ({ver_badge}) sobre el observatorio "
                        "Sur en Precios en Chubut."
                    ),
                    primary_href=_rel_posix(html_p, root),
                    period_or_date=mtime_str,
                    size_bytes=html_p.stat().st_size,
                    badges=(ver_badge, "Referencia"),
                    downloads=tuple(_collect_sibling_downloads(html_p, root)),
                    sort_key=f"3_{ver_badge}_{html_p.name}",
                )
            )

    return cards


def _render_card_html(card: ReportCard) -> str:
    esc = html.escape
    badges_html = "".join(
        f'<span class="pill{" pill-accent" if i == 0 and card.featured else ""}">{esc(b)}</span>'
        for i, b in enumerate(card.badges)
    )
    downloads_html = ""
    if card.downloads:
        dl_links = "".join(
            f'<a class="dl-link dl-{esc(d.kind)}" href="{esc(d.href)}" target="_blank" rel="noopener">{esc(d.label)}</a>'
            for d in card.downloads
        )
        downloads_html = f'<div class="card-downloads">{dl_links}</div>'

    thumbs_html = ""
    if card.thumbnails:
        img_tags = "".join(
            f'<a href="{esc(t)}" target="_blank" rel="noopener" class="thumb-link">'
            f'<img src="{esc(t)}" alt="Vista previa del gráfico" loading="lazy"></a>'
            for t in card.thumbnails
        )
        thumbs_html = f'<div class="card-thumbs">{img_tags}</div>'

    search_blob = esc(
        f"{card.title} {card.subtitle} {card.category_label} {' '.join(card.badges)} {card.period_or_date}".lower()
    )
    featured_cls = " report-card featured" if card.featured else " report-card"
    cta_label = (
        "Abrir tablero interactivo →"
        if card.category == "evolution"
        else "Abrir reporte HTML →"
    )

    return f"""            <article class="{featured_cls.strip()}" data-category="{esc(card.category)}" data-search="{search_blob}">
                <div class="card-top">
                    <span class="cat-tag cat-{esc(card.category)}">{esc(card.category_label)}</span>
                    <span class="card-date">{esc(card.period_or_date)}</span>
                </div>
                <h3 class="card-title"><a href="{esc(card.primary_href)}">{esc(card.title)}</a></h3>
                <p class="card-subtitle">{esc(card.subtitle)}</p>
                <div class="card-badges">{badges_html}<span class="pill pill-muted">{esc(_format_size(card.size_bytes))}</span></div>
                {thumbs_html}
                <div class="card-actions">
                    <a class="btn primary" href="{esc(card.primary_href)}">{cta_label}</a>
                    {downloads_html}
                </div>
            </article>"""


def render_docs_index_html(
    cards: Sequence[ReportCard],
    *,
    generated_at: Optional[datetime] = None,
) -> str:
    """Renders the complete standalone GitHub Pages portal HTML."""
    ts = generated_at or datetime.now(timezone.utc)
    ts_iso = ts.strftime("%Y-%m-%d %H:%M UTC")

    counts = {
        "all": len(cards),
        "evolution": sum(1 for c in cards if c.category == "evolution"),
        "periodic": sum(1 for c in cards if c.category == "periodic"),
        "articulos": sum(1 for c in cards if c.category == "articulos"),
        "documentos": sum(1 for c in cards if c.category == "documentos"),
    }

    filter_specs = (
        ("evolution", "Evolución Interactiva"),
        ("periodic", "Informes Periódicos"),
        ("articulos", "Artículos"),
        ("documentos", "Documentos"),
    )
    filter_tabs_html = [
        f'<button type="button" class="filter-btn active" data-filter="all">'
        f'Todos <span class="filter-count">{counts["all"]}</span></button>'
    ]
    for cat_key, cat_lbl in filter_specs:
        if counts[cat_key] > 0:
            filter_tabs_html.append(
                f'<button type="button" class="filter-btn" data-filter="{cat_key}">'
                f'{cat_lbl} <span class="filter-count">{counts[cat_key]}</span></button>'
            )
    filter_buttons_markup = "\n                ".join(filter_tabs_html)

    featured_card = next((c for c in cards if c.featured), cards[0] if cards else None)
    hero_cta = (
        f'<a class="btn primary btn-lg" href="{html.escape(featured_card.primary_href)}">'
        f"Abrir último tablero interactivo →</a>"
        if featured_card is not None
        else ""
    )

    cards_html = "\n".join(_render_card_html(c) for c in cards)
    if not cards_html:
        cards_html = '<div class="empty-state">No se encontraron reportes HTML publicados en <code>docs/</code>.</div>'

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Sur en Precios — Portal de Reportes (UNPSJB)</title>
    <meta name="description" content="Portal de reportes interactivos de evolución de canastas, informes periódicos y análisis de precios minoristas en Chubut (UNPSJB).">
    <style>
        :root {{
            --bg-main: #0b1120;
            --bg-card: #1e293b;
            --bg-card-elev: #162033;
            --bg-card-hover: #24344d;
            --bg-input: #0f172a;
            --border: #334155;
            --border-subtle: #253247;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --text-dim: #64748b;
            --accent: #38bdf8;
            --accent-strong: #0284c7;
            --accent-subtle: rgba(56, 189, 248, 0.14);
            --success: #22c55e;
            --success-subtle: rgba(34, 197, 94, 0.14);
            --warning: #f59e0b;
            --warning-subtle: rgba(245, 158, 11, 0.14);
            --purple: #a78bfa;
            --purple-subtle: rgba(167, 139, 250, 0.14);
            --font: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: var(--font);
            background: radial-gradient(circle at top right, #13223b 0%, var(--bg-main) 52%);
            color: var(--text-main);
            line-height: 1.55;
            min-height: 100vh;
            padding: 1.75rem 1.25rem 3rem;
        }}
        .container {{ max-width: 1240px; margin: 0 auto; }}

        /* Hero Header */
        .hero {{
            background: linear-gradient(135deg, rgba(30, 41, 59, 0.92), rgba(15, 23, 42, 0.96));
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 1.75rem 2rem;
            margin-bottom: 1.5rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 1.25rem;
        }}
        .hero-copy {{ max-width: 760px; }}
        .hero-kicker {{
            display: inline-flex;
            align-items: center;
            gap: 0.45rem;
            font-size: 0.76rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: var(--accent);
            margin-bottom: 0.45rem;
        }}
        .hero h1 {{
            font-size: 1.9rem;
            line-height: 1.2;
            letter-spacing: -0.025em;
            margin-bottom: 0.5rem;
        }}
        .hero p {{ color: var(--text-muted); font-size: 0.96rem; }}
        .hero-meta {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin-top: 0.9rem;
        }}
        .hero-actions {{
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 0.6rem;
        }}

        /* Buttons & Pills */
        .btn {{
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.52rem 1rem;
            border-radius: 9px;
            font-size: 0.86rem;
            font-weight: 600;
            text-decoration: none;
            border: 1px solid var(--border);
            background: var(--bg-card-elev);
            color: var(--text-main);
            cursor: pointer;
            transition: all 0.15s ease;
        }}
        .btn:hover {{ border-color: var(--accent); color: var(--accent); background: var(--bg-card-hover); }}
        .btn.primary {{ background: var(--accent-strong); border-color: var(--accent-strong); color: #fff; }}
        .btn.primary:hover {{ background: #0369a1; border-color: #0369a1; color: #fff; }}
        .btn-lg {{ padding: 0.7rem 1.2rem; font-size: 0.92rem; }}

        .pill {{
            display: inline-flex;
            align-items: center;
            padding: 0.2rem 0.6rem;
            border-radius: 9999px;
            font-size: 0.74rem;
            font-weight: 600;
            background: var(--bg-input);
            border: 1px solid var(--border);
            color: var(--text-muted);
        }}
        .pill-accent {{ background: var(--accent-subtle); color: var(--accent); border-color: rgba(56, 189, 248, 0.35); }}
        .pill-success {{ background: var(--success-subtle); color: var(--success); border-color: rgba(34, 197, 94, 0.35); }}
        .pill-muted {{ color: var(--text-dim); font-family: var(--mono); font-size: 0.7rem; }}

        /* Filter Bar */
        .filter-bar {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 0.85rem 1rem;
            margin-bottom: 1.5rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.85rem;
        }}
        .filter-tabs {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.4rem;
        }}
        .filter-btn {{
            background: var(--bg-input);
            color: var(--text-muted);
            border: 1px solid var(--border);
            padding: 0.38rem 0.75rem;
            border-radius: 8px;
            font-size: 0.82rem;
            font-weight: 600;
            cursor: pointer;
            font-family: var(--font);
            transition: all 0.14s ease;
        }}
        .filter-btn:hover {{ color: var(--text-main); border-color: var(--accent); }}
        .filter-btn.active {{ background: var(--accent-subtle); border-color: var(--accent); color: var(--accent); }}
        .filter-count {{
            display: inline-block;
            margin-left: 0.3rem;
            font-size: 0.72rem;
            opacity: 0.8;
            font-family: var(--mono);
        }}
        .search-wrap {{
            flex: 0 1 300px;
            width: 100%;
        }}
        .search-wrap input {{
            width: 100%;
            background: var(--bg-input);
            border: 1px solid var(--border);
            color: var(--text-main);
            padding: 0.45rem 0.8rem;
            border-radius: 8px;
            font-size: 0.86rem;
            outline: none;
            font-family: var(--font);
        }}
        .search-wrap input:focus {{ border-color: var(--accent); }}

        /* Cards Grid */
        .reports-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
            gap: 1.15rem;
        }}
        .report-card {{
            background: var(--bg-card);
            border: 1px solid var(--border);
            border-radius: 14px;
            padding: 1.3rem 1.35rem;
            display: flex;
            flex-direction: column;
            gap: 0.75rem;
            transition: border-color 0.15s ease, transform 0.15s ease;
        }}
        .report-card:hover {{
            border-color: var(--accent);
            transform: translateY(-2px);
        }}
        .report-card.featured {{
            grid-column: 1 / -1;
            background: linear-gradient(135deg, rgba(14, 116, 144, 0.18), rgba(30, 41, 59, 0.96));
            border-color: rgba(56, 189, 248, 0.55);
        }}
        .card-top {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 0.5rem;
            flex-wrap: wrap;
        }}
        .cat-tag {{
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding: 0.2rem 0.55rem;
            border-radius: 6px;
        }}
        .cat-evolution {{ background: var(--accent-subtle); color: var(--accent); }}
        .cat-periodic {{ background: var(--success-subtle); color: var(--success); }}
        .cat-articulos {{ background: var(--purple-subtle); color: var(--purple); }}
        .cat-documentos {{ background: var(--warning-subtle); color: var(--warning); }}

        .card-date {{
            font-size: 0.78rem;
            color: var(--text-muted);
            font-family: var(--mono);
        }}
        .card-title {{
            font-size: 1.1rem;
            line-height: 1.35;
        }}
        .card-title a {{
            color: var(--text-main);
            text-decoration: none;
        }}
        .card-title a:hover {{ color: var(--accent); }}
        .card-subtitle {{
            color: var(--text-muted);
            font-size: 0.87rem;
            flex: 1;
        }}
        .card-badges {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.4rem;
        }}
        .card-thumbs {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
            gap: 0.45rem;
            margin-top: 0.15rem;
        }}
        .thumb-link {{
            display: block;
            border: 1px solid var(--border-subtle);
            border-radius: 6px;
            overflow: hidden;
            background: #fff;
            aspect-ratio: 16 / 10;
        }}
        .thumb-link img {{
            width: 100%;
            height: 100%;
            object-fit: cover;
            display: block;
            transition: transform 0.2s ease;
        }}
        .thumb-link:hover img {{ transform: scale(1.04); }}

        .card-actions {{
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 0.65rem;
            padding-top: 0.65rem;
            border-top: 1px solid var(--border-subtle);
            margin-top: auto;
        }}
        .card-downloads {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.4rem;
        }}
        .dl-link {{
            font-size: 0.75rem;
            font-weight: 600;
            text-decoration: none;
            padding: 0.28rem 0.55rem;
            border-radius: 6px;
            border: 1px solid var(--border);
            background: var(--bg-input);
            color: var(--text-muted);
            transition: all 0.14s ease;
        }}
        .dl-link:hover {{ border-color: var(--accent); color: var(--accent); }}

        .empty-state {{
            grid-column: 1 / -1;
            text-align: center;
            padding: 3rem 1.5rem;
            color: var(--text-muted);
            background: var(--bg-card);
            border: 1px dashed var(--border);
            border-radius: 12px;
        }}

        footer {{
            margin-top: 2.25rem;
            padding-top: 1.15rem;
            border-top: 1px solid var(--border-subtle);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.75rem;
            color: var(--text-dim);
            font-size: 0.8rem;
        }}
        footer a {{ color: var(--accent); text-decoration: none; }}
        footer a:hover {{ text-decoration: underline; }}

        @media (max-width: 640px) {{
            .hero {{ padding: 1.25rem; }}
            .hero h1 {{ font-size: 1.45rem; }}
            .hero-actions {{ align-items: stretch; width: 100%; }}
            .reports-grid {{ grid-template-columns: 1fr; }}
        }}
    </style>
</head>
<body>
    <div class="container">
        <header class="hero">
            <div class="hero-copy">
                <div class="hero-kicker">UNPSJB · Chubut (AR-U) · Datos Oficiales SEPA</div>
                <h1>🛒 Sur en Precios — Portal de Reportes</h1>
                <p>Repositorio navegable de tableros interactivos de evolución de canastas, informes empíricos periódicos y paquetes de datos reproducibles sobre precios minoristas en la provincia del Chubut.</p>
                <div class="hero-meta">
                    <span class="pill pill-accent">{counts["all"]} reportes publicados</span>
                    <span class="pill pill-success">100% Estático · GitHub Pages</span>
                    <span class="pill">Índice actualizado: {html.escape(ts_iso)}</span>
                </div>
            </div>
            <div class="hero-actions">
                {hero_cta}
                <a class="btn" href="https://surenprecios.unp.edu.ar/" target="_blank" rel="noopener">Sitio web público Sur en Precios ↗</a>
            </div>
        </header>

        <section class="filter-bar" aria-label="Filtros de reportes">
            <div class="filter-tabs" role="tablist">
                {filter_buttons_markup}
            </div>
            <div class="search-wrap">
                <input type="search" id="inp-search" placeholder="Buscar reporte, período o tema…" aria-label="Buscar reportes">
            </div>
        </section>

        <main class="reports-grid" id="reports-grid">
{cards_html}
            <div class="empty-state" id="no-results" style="display:none;">
                No se encontraron reportes que coincidan con el filtro seleccionado.
            </div>
        </main>

        <footer>
            <span>Sur en Precios — Universidad Nacional de la Patagonia San Juan Bosco (UNPSJB).</span>
            <span>Datos fuente: SEPA (Sistema Electrónico de Publicidad de Precios Argentinos).</span>
        </footer>
    </div>

    <script>
        (function () {{
            'use strict';
            let activeCat = 'all';
            const inp = document.getElementById('inp-search');
            const cards = Array.from(document.querySelectorAll('.report-card'));
            const emptyEl = document.getElementById('no-results');

            function applyFilters() {{
                const q = (inp.value || '').trim().toLowerCase();
                let visible = 0;
                cards.forEach(card => {{
                    const cat = card.getAttribute('data-category');
                    const hay = card.getAttribute('data-search') || '';
                    const matchCat = (activeCat === 'all' || cat === activeCat);
                    const matchQ = (!q || hay.includes(q));
                    const show = matchCat && matchQ;
                    card.style.display = show ? '' : 'none';
                    if (show) visible++;
                }});
                if (emptyEl) emptyEl.style.display = visible === 0 ? 'block' : 'none';
            }}

            document.querySelectorAll('.filter-btn').forEach(btn => {{
                btn.addEventListener('click', () => {{
                    activeCat = btn.getAttribute('data-filter') || 'all';
                    document.querySelectorAll('.filter-btn').forEach(b => b.classList.toggle('active', b === btn));
                    applyFilters();
                }});
            }});

            if (inp) inp.addEventListener('input', applyFilters);
        }})();
    </script>
</body>
</html>
"""


def render_root_redirect_html(target_rel: str = "./docs/index.html") -> str:
    """Renders a lightweight root index.html redirecting to docs/index.html."""
    esc_target = html.escape(target_rel)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Sur en Precios — Portal de Reportes</title>
    <meta http-equiv="refresh" content="0; url={esc_target}">
    <script>window.location.replace({json.dumps(target_rel)});</script>
    <style>
        body {{
            font-family: system-ui, -apple-system, sans-serif;
            background: #0b1120;
            color: #f8fafc;
            display: grid;
            place-items: center;
            min-height: 100vh;
            margin: 0;
            padding: 1.5rem;
            text-align: center;
        }}
        a {{
            display: inline-block;
            margin-top: 1rem;
            padding: 0.65rem 1.2rem;
            border-radius: 8px;
            background: #0284c7;
            color: #fff;
            text-decoration: none;
            font-weight: 600;
        }}
        a:hover {{ background: #0369a1; }}
    </style>
</head>
<body>
    <main>
        <h1>🛒 Sur en Precios — Portal de Reportes</h1>
        <p>Redirigiendo al índice de reportes…</p>
        <a href="{esc_target}">Ir al Portal de Reportes →</a>
    </main>
</body>
</html>
"""


def build_pages_index(
    repo_root: Path,
    *,
    sync_evolution_dir: Optional[Path] = None,
    write_root_redirect: bool = True,
    exclude_patterns: Sequence[re.Pattern[str]] = DEFAULT_EXCLUDE_CONTENT_PATTERNS,
) -> PagesIndexResult:
    """Builds ``<repo_root>/docs/index.html``, ``.nojekyll``, and optional root redirect."""
    resolved_root = Path(repo_root).expanduser().resolve()
    docs_dir = resolved_root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    synced: List[Path] = []
    if sync_evolution_dir is not None:
        synced = sync_evolution_reports_to_docs(sync_evolution_dir, docs_dir)

    cards = discover_docs_reports(docs_dir, exclude_patterns=exclude_patterns)
    docs_index = docs_dir / "index.html"
    docs_index.write_text(render_docs_index_html(cards), encoding="utf-8")

    # Prevent GitHub Pages Jekyll from altering HTML/JS/JSON assets
    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")

    root_index: Optional[Path] = None
    if write_root_redirect:
        root_index = resolved_root / "index.html"
        root_index.write_text(
            render_root_redirect_html("./docs/index.html"), encoding="utf-8"
        )
        (resolved_root / ".nojekyll").write_text("", encoding="utf-8")

    logger.info(
        "Built GitHub Pages portal at %s (%d reports)",
        docs_index,
        len(cards),
    )
    return PagesIndexResult(
        docs_index_path=docs_index,
        root_index_path=root_index,
        reports_count=len(cards),
        synced_evolution_files=synced,
    )


def _default_repo_root() -> Path:
    # src/sur_en_precios/tools/build_pages_index.py -> parents[4] is outer git repo root
    return Path(__file__).resolve().parents[4]


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Genera el portal estático GitHub Pages (docs/index.html) enlazando todos los reportes."
    )
    parser.add_argument(
        "--repo-root",
        default=str(_default_repo_root()),
        help="Raíz del repositorio git (contiene docs/)",
    )
    parser.add_argument(
        "--sync-evolution",
        default=None,
        help="Directorio local de reportes de evolución (ej. ~/Info/sur_en_precios/reports) para copiar el último tablero a docs/evolution/",
    )
    parser.add_argument(
        "--no-root-redirect",
        action="store_true",
        help="No crear index.html de redirección en la raíz del repositorio",
    )
    args = parser.parse_args()

    try:
        res = build_pages_index(
            repo_root=Path(args.repo_root),
            sync_evolution_dir=(
                Path(args.sync_evolution) if args.sync_evolution else None
            ),
            write_root_redirect=not args.no_root_redirect,
        )
        print(
            f"GitHub Pages index generated: {res.docs_index_path} "
            f"({res.reports_count} reports, {len(res.synced_evolution_files)} synced evolution files)."
        )
        if res.root_index_path:
            print(f"Root redirect generated: {res.root_index_path}")
    except Exception as exc:
        logger.exception("Failed generating GitHub Pages index: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
