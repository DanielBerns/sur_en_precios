"""Unit tests for the landing page, institutional information, help page, and static assets."""

import re
from pathlib import Path

from flask import url_for

from sur_en_precios.web.public_app import create_public_app


def test_landing_page_institutional_content(tmp_path: Path):
    workdir = tmp_path / "landing_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True
    client = app.test_client()

    response = client.get("/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    # 1. Chakana icon and favicon
    assert "chakana.svg" in html
    assert "favicon.ico" in html
    assert 'rel="icon" type="image/svg+xml"' in html

    # 2. Required institutional information (Marco Institucional y Académico)
    inst_section_match = re.search(
        r'<section id="institucional".*?</section>', html, flags=re.DOTALL
    )
    assert inst_section_match is not None
    inst_section = inst_section_match.group(0)

    assert "Universidad Nacional de la Patagonia San Juan Bosco" in inst_section

    # 3. Three equal Facultad cards inside #institucional
    fce_card_match = re.search(
        r'<article class="inst-box" id="fce">.*?</article>',
        inst_section,
        flags=re.DOTALL,
    )
    fi_card_match = re.search(
        r'<article class="inst-box" id="fi">.*?</article>',
        inst_section,
        flags=re.DOTALL,
    )
    fhcs_card_match = re.search(
        r'<article class="inst-box" id="fhcs">.*?</article>',
        inst_section,
        flags=re.DOTALL,
    )
    assert fce_card_match is not None
    assert fi_card_match is not None
    assert fhcs_card_match is not None

    fce_card = fce_card_match.group(0)
    fi_card = fi_card_match.group(0)
    fhcs_card = fhcs_card_match.group(0)

    # All three Facultades share the exact same contributor badge
    for card in (fce_card, fi_card, fhcs_card):
        assert '<span class="badge badge-active">Unidad Académica</span>' in card
    assert "Unidad Académica Responsable" not in html
    assert "Unidad Académica Colaboradora" not in html

    # FCE card includes Observatorio de Economía content and contact details
    assert "Facultad de Ciencias Económicas (FCE - UNPSJB)" in fce_card
    assert (
        "Observatorio de Economía de los Recursos Naturales de la Patagonia" in fce_card
    )
    assert "observatorioFCE@gmail.com" in fce_card
    assert "@observatoriofce.unpsjb" in fce_card
    assert "(0297) 537-2525" in fce_card

    # FI card includes Departamento de Ingeniería Electrónica and GIPIS
    assert "Facultad de Ingeniería (UNPSJB)" in fi_card
    assert "Departamento de Ingeniería Electrónica" in fi_card
    assert (
        "Grupo de Investigación en Procesamiento de la Información y Sensores"
        in fi_card
    )

    # FHCS card is inside #institucional
    assert "Facultad de Humanidades y Ciencias Sociales (UNPSJB)" in fhcs_card

    # Neither OERNP nor GIPIS exist as standalone card headings
    assert not re.search(
        r"<h3[^>]*>[^<]*Observatorio de Economía de los Recursos Naturales de la Patagonia",
        html,
    )
    assert not re.search(
        r"<h3[^>]*>[^<]*Grupo de Investigación en Procesamiento de la Información y Sensores",
        html,
    )

    # 4. Removed sections, reserved labels, and obsolete footer anchors
    html_lower = html.lower()
    assert "articulación académica interdisciplinaria" not in html_lower
    assert "alianzas interdisciplinarias" not in html_lower
    assert "articulacion-academica" not in html_lower
    assert "espacio reservado" not in html_lower
    assert "espacios reservados" not in html_lower
    assert "espacios-reservados" not in html_lower
    assert "(Res.)" not in html
    assert "GI Proc. Información" not in html
    assert "#oernp" not in html
    assert 'id="oernp"' not in html
    assert "#unpsjb" in html
    assert "#fce" in html
    assert "#fi" in html
    assert "#fhcs" in html

    # 5. Spanish UI check
    assert "Sur en Precios" in html
    assert "Buscar Productos" in html
    assert "Mis Canastas" in html
    assert "Optimizar Precios" in html
    assert "Categorías" in html
    assert "Ayuda" in html
    assert "Marco Institucional" in html


def test_landing_page_aliases(tmp_path: Path):
    workdir = tmp_path / "aliases_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True
    client = app.test_client()

    res_inicio = client.get("/inicio")
    assert res_inicio.status_code == 200
    assert "Universidad Nacional de la Patagonia San Juan Bosco" in res_inicio.get_data(
        as_text=True
    )

    res_landing = client.get("/landing")
    assert res_landing.status_code == 200
    assert (
        "Observatorio de Economía de los Recursos Naturales de la Patagonia"
        in res_landing.get_data(as_text=True)
    )


def test_help_page(tmp_path: Path):
    workdir = tmp_path / "help_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True
    client = app.test_client()

    for path in ["/help", "/ayuda"]:
        response = client.get(path)
        assert response.status_code == 200
        html = response.get_data(as_text=True)

        assert "Centro de Ayuda y Guía de Uso" in html
        assert "Cómo Buscar Productos" in html
        assert "Estadísticas y Precios de Referencia" in html
        assert "media geométrica" in html.lower()
        assert "Gestión de Canastas de Compra" in html
        assert "Optimizador de Precios" in html
        assert "Preguntas Frecuentes" in html
        assert "Contacto Institucional y Soporte" in html
        assert "chakana.svg" in html


def test_static_assets_serving(tmp_path: Path):
    workdir = tmp_path / "static_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True
    client = app.test_client()

    # Favicon route
    res_favicon = client.get("/favicon.ico")
    assert res_favicon.status_code == 200

    # Static chakana svg
    res_svg = client.get("/static/img/chakana.svg")
    assert res_svg.status_code == 200
    assert "image/svg+xml" in res_svg.content_type
    assert b"<svg" in res_svg.data

    # Static favicon.ico
    res_ico = client.get("/static/img/favicon.ico")
    assert res_ico.status_code == 200


def test_search_view_and_url_for_resolution(tmp_path: Path):
    workdir = tmp_path / "routes_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True
    client = app.test_client()

    with app.test_request_context():
        assert url_for("catalog.index") == "/"
        assert url_for("catalog.landing") in ("/inicio", "/landing")
        assert url_for("catalog.search_view") in ("/buscar", "/productos")
        assert url_for("catalog.help") in ("/help", "/ayuda")

    res_buscar = client.get("/buscar")
    assert res_buscar.status_code == 200
    assert "Buscador de Productos" in res_buscar.get_data(as_text=True)


def test_external_group_tools_links(tmp_path: Path):
    workdir = tmp_path / "tools_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True
    client = app.test_client()

    # 1. Links present on the Landing Page
    res_landing = client.get("/")
    assert res_landing.status_code == 200
    landing_html = res_landing.get_data(as_text=True)

    assert "https://buscador-productos.vercel.app/" in landing_html
    assert "https://oefce-msj.streamlit.app/" in landing_html
    assert "https://buscador-productos.vercel.app/materiales/" in landing_html
    assert "Otras Herramientas" in landing_html
    assert "Buscador de Materiales" in landing_html
    assert "Monitor San Jorge" in landing_html

    # 2. Links present on the Help Page
    res_help = client.get("/help")
    assert res_help.status_code == 200
    help_html = res_help.get_data(as_text=True)

    assert "https://buscador-productos.vercel.app/" in help_html
    assert "https://oefce-msj.streamlit.app/" in help_html
    assert "https://buscador-productos.vercel.app/materiales/" in help_html
