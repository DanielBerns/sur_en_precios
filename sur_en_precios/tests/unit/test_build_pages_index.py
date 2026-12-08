"""Unit tests for the GitHub Pages reports portal generator."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from sur_en_precios.tools.build_pages_index import (
    build_pages_index,
    discover_docs_reports,
)


def test_build_pages_index_discovers_all_categories_and_links_exist(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    docs = repo / "docs"
    src_reports = tmp_path / "local_reports"
    src_reports.mkdir(parents=True)

    # 1. Fake local evolution dashboard to sync
    evo_payload = json.dumps(
        {
            "baskets": [{"key": "hogar", "name": "Canasta Hogar Chubut"}],
            "cities": ["Comodoro Rivadavia", "Trelew"],
            "date_range": ["2026-10-01", "2026-12-08"],
        }
    )
    evo_html = (
        "<!DOCTYPE html><html><head><title>Evolución</title></head><body>"
        f'<script id="evolution-data" type="application/json">{evo_payload}</script>'
        "</body></html>"
    )
    (src_reports / "evolution_latest.html").write_text(evo_html, encoding="utf-8")
    (src_reports / "evolution_2026-12-08.html").write_text(evo_html, encoding="utf-8")

    # 2. Periodic report (Layer A + Layer B)
    conc_dir = docs / "periodic" / "2026-11" / "conclusions"
    dp_dir = docs / "periodic" / "2026-11" / "data_package"
    (dp_dir / "charts").mkdir(parents=True)
    (dp_dir / "tables").mkdir(parents=True)
    conc_dir.mkdir(parents=True)

    (dp_dir / "manifest.json").write_text(
        json.dumps(
            {
                "power": {
                    "first_date": "2026-10-01",
                    "last_date": "2026-11-27",
                    "total_days": 53,
                    "power_status": "EXPLORATORY",
                }
            }
        ),
        encoding="utf-8",
    )
    (dp_dir / "data_explorer.html").write_text(
        "<html><head><title>Paquete 2026-11</title></head><body><h1>Capa A — 2026-11</h1></body></html>",
        encoding="utf-8",
    )
    (dp_dir / "charts" / "01_test.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (dp_dir / "tables" / "city_monthly_summary.csv").write_text(
        "city,val\nTrelew,1\n", encoding="utf-8"
    )
    (conc_dir / "reporte_conclusiones_2026-11.html").write_text(
        "<html><head><title>Conclusiones 2026-11</title></head><body><h1>Conclusiones Chubut</h1></body></html>",
        encoding="utf-8",
    )
    (conc_dir / "reporte_conclusiones_2026-11.pdf").write_bytes(b"%PDF-1.4")

    # 3. Article & V1 doc
    (docs / "articulos").mkdir(parents=True)
    (docs / "articulos" / "nota.html").write_text(
        "<html><head><title>Nota Metodológica</title></head><body><h1>Nota Aplicada</h1></body></html>",
        encoding="utf-8",
    )
    (docs / "V1").mkdir(parents=True)
    (docs / "V1" / "doc_v1.html").write_text(
        "<html><head><title>Doc V1</title></head><body><h1>Proyecto V1</h1></body></html>",
        encoding="utf-8",
    )

    res = build_pages_index(repo, sync_evolution_dir=src_reports)
    assert res.docs_index_path.is_file()
    assert res.root_index_path is not None and res.root_index_path.is_file()
    assert (docs / ".nojekyll").is_file()
    assert (repo / ".nojekyll").is_file()
    assert len(res.synced_evolution_files) == 2
    assert res.reports_count == 6

    cards = discover_docs_reports(docs)
    categories = {c.category for c in cards}
    assert categories == {"evolution", "periodic", "articulos", "documentos"}
    assert cards[0].featured is True

    docs_html = res.docs_index_path.read_text(encoding="utf-8")
    # Zero external script/stylesheet links
    assert '<script src="http' not in docs_html
    assert '<link rel="stylesheet" href="http' not in docs_html
    assert "Canasta Hogar Chubut" in docs_html
    assert "Conclusiones Chubut" in docs_html

    # Every relative href/src resolves to a real file in docs/
    rel_links = re.findall(r'(?:href|src)="(\./[^"]+)"', docs_html)
    assert len(rel_links) >= 6
    for lnk in rel_links:
        assert (docs / lnk).resolve().is_file(), (
            f"Broken link in docs/index.html: {lnk}"
        )

    # Root redirect points to ./docs/index.html
    root_html = res.root_index_path.read_text(encoding="utf-8")
    assert "./docs/index.html" in root_html

    # Verify inline JS syntax with Node if available
    node_bin = shutil.which("node")
    if node_bin is not None:
        m_js = re.search(r"<script>\s*(.*?)\s*</script>", docs_html, re.DOTALL)
        assert m_js is not None
        js_file = tmp_path / "portal.js"
        js_file.write_text(m_js.group(1), encoding="utf-8")
        chk = subprocess.run(
            [node_bin, "--check", str(js_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert chk.returncode == 0, chk.stderr


def test_build_pages_index_excludes_trelew_project_and_mansilla_reports(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    docs = repo / "docs"
    (docs / "evolution").mkdir(parents=True)
    (docs / "articulos").mkdir(parents=True)
    (docs / "V1").mkdir(parents=True)
    (docs / "periodic" / "2026-11" / "conclusions").mkdir(parents=True)
    (docs / "periodic" / "2026-11" / "data_package").mkdir(parents=True)

    (docs / "evolution" / "evolution_latest.html").write_text(
        "<html><head><title>Evo</title></head><body><h1>Evolución</h1></body></html>",
        encoding="utf-8",
    )
    (docs / "periodic" / "2026-11" / "data_package" / "data_explorer.html").write_text(
        "<html><head><title>Capa A</title></head><body><h1>Capa A</h1></body></html>",
        encoding="utf-8",
    )
    (
        docs / "periodic" / "2026-11" / "conclusions" / "reporte_conclusiones.html"
    ).write_text(
        "<html><body><h1>Conclusiones</h1><p>Dir. Mag. Marina Yolanda Mansilla</p></body></html>",
        encoding="utf-8",
    )
    (docs / "articulos" / "trelew.html").write_text(
        "<html><body><h1>Artículo</h1><p>Estrategias de consumo y posición social de hogares en Trelew</p></body></html>",
        encoding="utf-8",
    )
    (docs / "V1" / "trelew_v1.html").write_text(
        "<html><body><h1>Doc V1</h1><p>Marina Mansilla</p></body></html>",
        encoding="utf-8",
    )

    res = build_pages_index(repo)
    assert res.reports_count == 2
    html_text = res.docs_index_path.read_text(encoding="utf-8")
    assert "evolution_latest.html" in html_text
    assert "data_explorer.html" in html_text
    assert "reporte_conclusiones.html" not in html_text
    assert "trelew.html" not in html_text
    assert "trelew_v1.html" not in html_text
    assert 'data-filter="articulos"' not in html_text
    assert 'data-filter="documentos"' not in html_text


def test_repo_docs_index_has_no_broken_relative_links() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    docs_dir = repo_root / "docs"
    index_path = docs_dir / "index.html"
    assert index_path.is_file()

    content = index_path.read_text(encoding="utf-8")
    rel_links = re.findall(r'(?:href|src)="(\./[^"]+)"', content)
    assert len(rel_links) >= 3
    for lnk in rel_links:
        assert (docs_dir / lnk).resolve().is_file(), (
            f"Broken link in repo docs/index.html: {lnk}"
        )

    lowered = content.lower()
    assert "mansilla" not in lowered
    assert (
        "estrategias de consumo y posición social de hogares en trelew" not in lowered
    )
    assert "reporte_conclusiones_2026-11" not in content
    assert "implicancia_practica_surenprecios_proyecto_trelew_chubut" not in content
    assert "reporte_surenprecios_consumo_trelew" not in content
