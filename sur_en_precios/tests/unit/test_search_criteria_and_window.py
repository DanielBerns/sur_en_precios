"""Unit and integration tests for multi-criteria and price-window article search."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from werkzeug.datastructures import MultiDict

from sur_en_precios.adapters.database.repositories import (
    SqlAlchemyCatalogRepository,
    SqlAlchemyPriceRepository,
)
from sur_en_precios.domain.models import (
    ArticleSearchCriteria,
    PriceWindow,
)
from sur_en_precios.domain.models_public import (
    Article,
    Brand,
    Category,
    DailyPrice,
    PointOfSale,
    PublicBase,
    Tag,
)
from sur_en_precios.use_cases.search_articles import SearchArticlesUseCase
from sur_en_precios.web.public_app import create_public_app
from sur_en_precios.web.public_app.schemas import ArticleSearchQuery


def _seed_aceite_scenario(engine) -> None:
    """Seeds a realistic mixed 'aceite' catalog with priced, stale, and unpriced items.

    Includes:
    - Cooking oils: Natura, Cocinero, Best, Cañuelas (ml/L, ARS 4,500 - 15,000)
    - Motor oils misclassified in Aceites y Vinagres: Elaion, Gulf (uni, ARS 24,000 - 60,000)
    - Non-matching similarly-named brands: Bestway (pool), Huella Natural (pet food)
    - Canned fish in oil (Pescados y Mariscos)
    - Unpriced Natura cooking oil (no DailyPrice rows at all)
    - Stale-priced Cocinero oil (only priced 10 days ago)
    """
    PublicBase.metadata.create_all(engine)

    with Session(engine) as session:
        dept_almacen = Category(name="Almacén", slug="almacen", level=1)
        dept_carnes = Category(
            name="Carnes y Pescados", slug="carnes-y-pescados", level=1
        )
        dept_hogar = Category(
            name="Electro, Bazar y Hogar", slug="electro-bazar-y-hogar", level=1
        )
        session.add_all([dept_almacen, dept_carnes, dept_hogar])
        session.flush()

        sub_aceites = Category(
            name="Aceites y Vinagres",
            slug="almacen-aceites-y-vinagres",
            level=2,
            parent_id=dept_almacen.id,
        )
        sub_pescados = Category(
            name="Pescados y Mariscos",
            slug="carnes-pescados-y-mariscos",
            level=2,
            parent_id=dept_carnes.id,
        )
        sub_bazar = Category(
            name="Bazar, Iluminación y Ferretería",
            slug="electro-bazar-e-iluminacion",
            level=2,
            parent_id=dept_hogar.id,
        )
        session.add_all([sub_aceites, sub_pescados, sub_bazar])
        session.flush()

        tag_girasol = Tag(name="aceite de girasol", slug="aceite-de-girasol")
        tag_oliva = Tag(name="aceite de oliva", slug="aceite-de-oliva")
        session.add_all([tag_girasol, tag_oliva])
        session.flush()

        b_natura = Brand(name="Natura", slug="natura")
        b_cocinero = Brand(name="Cocinero", slug="cocinero")
        b_best = Brand(name="Best", slug="best")
        b_canuelas = Brand(name="Cañuelas", slug="canuelas")
        b_elaion = Brand(name="Elaion", slug="elaion")
        b_gulf = Brand(name="Gulf", slug="gulf")
        b_bestway = Brand(name="Bestway", slug="bestway")
        b_huella = Brand(name="Huella Natural", slug="huella-natural")
        b_pennisi = Brand(name="Pennisi", slug="pennisi")
        session.add_all(
            [
                b_natura,
                b_cocinero,
                b_best,
                b_canuelas,
                b_elaion,
                b_gulf,
                b_bestway,
                b_huella,
                b_pennisi,
            ]
        )
        session.flush()

        stores = [
            PointOfSale(
                code="pos-cr-la",
                brand_name="La Anónima",
                branch_name="Centro CR",
                city="Comodoro Rivadavia",
                province="Chubut",
                province_code="AR-U",
            ),
            PointOfSale(
                code="pos-cr-car",
                brand_name="Carrefour",
                branch_name="Hiper CR",
                city="Comodoro Rivadavia",
                province="Chubut",
                province_code="AR-U",
            ),
            PointOfSale(
                code="pos-tw-la",
                brand_name="La Anónima",
                branch_name="Centro TW",
                city="Trelew",
                province="Chubut",
                province_code="AR-U",
            ),
        ]

        a_natura_900 = Article(
            ean="7790272001005",
            name="Aceite de Girasol Natura 900 ml",
            clean_description="Aceite de Girasol Natura 900 ml",
            brand_id=b_natura.id,
            brand_name="Natura",
            package="900 ml",
            package_amount=900.0,
            package_unit="ml",
            category_id=sub_aceites.id,
        )
        a_natura_900.tags.append(tag_girasol)

        a_natura_unpriced = Article(
            ean="7790272009999",
            name="Aceite de Girasol Natura 3 L Sin Stock",
            clean_description="Aceite de Girasol Natura 3 L Sin Stock",
            brand_id=b_natura.id,
            brand_name="Natura",
            package="3 L",
            package_amount=3.0,
            package_unit="L",
            category_id=sub_aceites.id,
        )
        a_natura_unpriced.tags.append(tag_girasol)

        a_natura_mayo = Article(
            ean="7790272005555",
            name="Mayonesa Clasica Natura 500 g",
            clean_description="Mayonesa Clasica Natura 500 g",
            brand_id=b_natura.id,
            brand_name="Natura",
            package="500 g",
            package_amount=500.0,
            package_unit="g",
            category_id=sub_aceites.id,
        )

        a_cocinero_900 = Article(
            ean="7790070012050",
            name="Aceite de Girasol Cocinero 900 ml",
            clean_description="Aceite de Girasol Cocinero 900 ml",
            brand_id=b_cocinero.id,
            brand_name="Cocinero",
            package="900 ml",
            package_amount=900.0,
            package_unit="ml",
            category_id=sub_aceites.id,
        )
        a_cocinero_900.tags.append(tag_girasol)

        a_cocinero_stale = Article(
            ean="7790070099999",
            name="Aceite de Oliva Cocinero 500 ml Viejo",
            clean_description="Aceite de Oliva Cocinero 500 ml Viejo",
            brand_id=b_cocinero.id,
            brand_name="Cocinero",
            package="500 ml",
            package_amount=500.0,
            package_unit="ml",
            category_id=sub_aceites.id,
        )
        a_cocinero_stale.tags.append(tag_oliva)

        a_cocinero_aceto = Article(
            ean="7790070228031",
            name="Aceto Balsamico Cocinero 250 ml",
            clean_description="Aceto Balsamico Cocinero 250 ml",
            brand_id=b_cocinero.id,
            brand_name="Cocinero",
            package="250 ml",
            package_amount=250.0,
            package_unit="ml",
            category_id=sub_aceites.id,
        )

        a_best_oil = Article(
            ean="7798000001111",
            name="Aceite de Girasol Best 1.5 L",
            clean_description="Aceite de Girasol Best 1.5 L",
            brand_id=b_best.id,
            brand_name="Best",
            package="1.5 L",
            package_amount=1.5,
            package_unit="L",
            category_id=sub_aceites.id,
        )
        a_best_oil.tags.append(tag_girasol)

        a_canuelas_oil = Article(
            ean="7792180001001",
            name="Aceite de Girasol Cañuelas 900 ml",
            clean_description="Aceite de Girasol Cañuelas 900 ml",
            brand_id=b_canuelas.id,
            brand_name="Cañuelas",
            package="900 ml",
            package_amount=900.0,
            package_unit="ml",
            category_id=sub_aceites.id,
        )

        a_elaion_motor = Article(
            ean="7790968914626",
            name="Aceite Motor Mi 15w40 Elaion 1 uni",
            clean_description="Aceite Motor Mi 15w40 Elaion 1 uni",
            brand_id=b_elaion.id,
            brand_name="Elaion",
            package="1 uni",
            package_amount=1.0,
            package_unit="uni",
            category_id=sub_aceites.id,
        )

        a_gulf_motor = Article(
            ean="7798056300191",
            name="Aceite Max 20w 50 Para Coches Gulf 1 uni",
            clean_description="Aceite Max 20w 50 Para Coches Gulf 1 uni",
            brand_id=b_gulf.id,
            brand_name="Gulf",
            package="1 uni",
            package_amount=1.0,
            package_unit="uni",
            category_id=sub_aceites.id,
        )

        a_bestway = Article(
            ean="0821808104734",
            name="Aceite Lubricante Bomba Pileta Bestway 1 uni",
            clean_description="Aceite Lubricante Bomba Pileta Bestway 1 uni",
            brand_id=b_bestway.id,
            brand_name="Bestway",
            package="1 uni",
            package_amount=1.0,
            package_unit="uni",
            category_id=sub_bazar.id,
        )

        a_huella = Article(
            ean="7799990001112",
            name="Aceite Omega Mascotas Huella Natural 250 ml",
            clean_description="Aceite Omega Mascotas Huella Natural 250 ml",
            brand_id=b_huella.id,
            brand_name="Huella Natural",
            package="250 ml",
            package_amount=250.0,
            package_unit="ml",
            category_id=sub_bazar.id,
        )

        a_pennisi_fish = Article(
            ean="7790202000085",
            name="Merluza en Aceite Pennisi 380 g",
            clean_description="Merluza en Aceite Pennisi 380 g",
            brand_id=b_pennisi.id,
            brand_name="Pennisi",
            package="380 g",
            package_amount=380.0,
            package_unit="g",
            category_id=sub_pescados.id,
        )

        latest = date(2026, 10, 28)
        prices = [
            # Natura 900ml: 2 stores in CR + 1 in TW on latest day
            DailyPrice(
                date=latest, ean="7790272001005", store_code="pos-cr-la", price=4900
            ),
            DailyPrice(
                date=latest, ean="7790272001005", store_code="pos-cr-car", price=4700
            ),
            DailyPrice(
                date=latest, ean="7790272001005", store_code="pos-tw-la", price=5100
            ),
            # Natura mayo (non-aceite)
            DailyPrice(
                date=latest, ean="7790272005555", store_code="pos-cr-la", price=2600
            ),
            # Cocinero 900ml: 2 days ago (within 3-day and 7-day window, outside 1-day window)
            DailyPrice(
                date=date(2026, 10, 26),
                ean="7790070012050",
                store_code="pos-cr-car",
                price=4500,
            ),
            # Cocinero stale: 10 days ago (outside 7-day window)
            DailyPrice(
                date=date(2026, 10, 18),
                ean="7790070099999",
                store_code="pos-cr-la",
                price=14500,
            ),
            # Cocinero Aceto Balsamico (not an aceite!)
            DailyPrice(
                date=latest,
                ean="7790070228031",
                store_code="pos-cr-car",
                price=3499,
            ),
            # Best 1.5L: 5 days ago (within 7-day window, outside 3-day window)
            DailyPrice(
                date=date(2026, 10, 23),
                ean="7798000001111",
                store_code="pos-tw-la",
                price=6800,
            ),
            # Cañuelas 900ml: latest day
            DailyPrice(
                date=latest, ean="7792180001001", store_code="pos-cr-la", price=4600
            ),
            # Motor oils (high ARS prices)
            DailyPrice(
                date=latest, ean="7790968914626", store_code="pos-cr-car", price=24990
            ),
            DailyPrice(
                date=latest, ean="7798056300191", store_code="pos-cr-car", price=60990
            ),
            # Similarly-named non-target brands
            DailyPrice(
                date=latest, ean="0821808104734", store_code="pos-cr-car", price=8900
            ),
            DailyPrice(
                date=latest, ean="7799990001112", store_code="pos-cr-la", price=7500
            ),
            # Canned fish in oil
            DailyPrice(
                date=latest, ean="7790202000085", store_code="pos-cr-la", price=5400
            ),
        ]

        session.add_all(
            [
                *stores,
                a_natura_900,
                a_natura_unpriced,
                a_natura_mayo,
                a_cocinero_900,
                a_cocinero_stale,
                a_cocinero_aceto,
                a_best_oil,
                a_canuelas_oil,
                a_elaion_motor,
                a_gulf_motor,
                a_bestway,
                a_huella,
                a_pennisi_fish,
                *prices,
            ]
        )
        session.commit()


def test_search_query_schema_parsing_and_url_roundtrip() -> None:
    raw = MultiDict(
        [
            ("q", "  aceite  "),
            ("brand", "Natura"),
            ("brand", "Cocinero"),
            ("brands", "best, natura"),
            ("exclude", "motor, 20w, Motor"),
            ("min_price", "$3.000"),
            ("max_price", "15000"),
            ("window_days", "7"),
            ("date_from", "2026-10-22"),
            ("date_to", "2026-10-28"),
            ("sort", "price_asc"),
            ("department", "almacen"),
            ("category", "almacen-aceites-y-vinagres"),
            ("package_unit", "ml"),
            ("chain", "Carrefour"),
            ("page", "2"),
            ("per_page", "50"),
            ("include_facets", "1"),
        ]
    )
    parsed = ArticleSearchQuery.from_request_args(raw)

    assert parsed.q == "aceite"
    assert parsed.brands == ["Natura", "Cocinero", "best"]
    assert parsed.exclude == ["motor", "20w"]
    assert parsed.min_price == 3000
    assert parsed.max_price == 15000
    assert parsed.window_days == 7
    assert parsed.date_from == date(2026, 10, 22)
    assert parsed.date_to == date(2026, 10, 28)
    assert parsed.priced_only is True
    assert parsed.sort == "price_asc"
    assert parsed.has_active_filters is True
    assert parsed.has_advanced_filters is True

    # Opting out of priced_only via include_unpriced or priced_only=0
    assert (
        ArticleSearchQuery.from_request_args({"include_unpriced": "1"}).priced_only
        is False
    )
    assert (
        ArticleSearchQuery.from_request_args({"priced_only": "0"}).priced_only is False
    )
    assert (
        ArticleSearchQuery.from_request_args({"priced_only": "1"}).priced_only is True
    )

    # URL kwargs removal helper preserves remaining brands
    removed_kwargs = parsed.to_url_kwargs(remove_brand="Cocinero")
    assert removed_kwargs["brand"] == ["Natura", "best"]
    assert "page" not in removed_kwargs
    pag_kwargs = parsed.to_url_kwargs(page=1)
    assert pag_kwargs["page"] == 1


def test_use_case_aceite_multicriteria_and_price_windows() -> None:
    engine = create_engine("sqlite:///:memory:")
    _seed_aceite_scenario(engine)

    with Session(engine) as session:
        cat_repo = SqlAlchemyCatalogRepository(session)
        price_repo = SqlAlchemyPriceRepository(session)
        uc = SearchArticlesUseCase(cat_repo, price_repo)

        # 1. User's flagship scenario: description="aceite" + brands=["natura", "cocinero", "best"] + 7-day window
        # Must exclude:
        # - unpriced Natura 3L (7790272009999)
        # - stale Cocinero from Oct 18 (7790070099999)
        # - Natura Mayonesa (doesn't match "aceite")
        # - Elaion & Gulf motor oils (not in requested brands)
        # - Bestway & Huella Natural (exact normalized brand match prevents substring false positives!)
        res = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                brands=("natura", "cocinero", "best"),
                price_window=PriceWindow(priced_only=True, window_days=7),
                include_facets=True,
            )
        )
        assert res.total == 3
        assert {h.article.ean for h in res.hits} == {
            "7790272001005",  # Natura 900ml (Oct 28)
            "7790070012050",  # Cocinero 900ml (Oct 26)
            "7798000001111",  # Best 1.5L (Oct 23)
        }
        assert res.effective_date_from == date(2026, 10, 22)
        assert res.effective_date_to == date(2026, 10, 28)

        # Every hit has hydrated window-scoped price summary
        natura_hit = next(h for h in res.hits if h.article.ean == "7790272001005")
        assert natura_hit.price_summary is not None
        assert natura_hit.price_summary.min_price == 4700
        assert natura_hit.price_summary.max_price == 5100
        assert natura_hit.price_summary.stores_count == 3
        assert natura_hit.price_summary.latest_date == date(2026, 10, 28)

        # Disjunctive brand facets still include sibling brands like Cañuelas
        facet_brands = {f.value for f in res.facets.brands}
        assert "Natura" in facet_brands
        assert "Cocinero" in facet_brands
        assert "Best" in facet_brands
        assert "Cañuelas" in facet_brands

        # 2. Narrower date window (window_days=3 -> Oct 26..28) excludes Best (Oct 23)
        res_3d = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                brands=("natura", "cocinero", "best"),
                price_window=PriceWindow(priced_only=True, window_days=3),
            )
        )
        assert {h.article.ean for h in res_3d.hits} == {
            "7790272001005",
            "7790070012050",
        }

        # 3. Single-day window (window_days=1 -> Oct 28 only) returns only Natura
        res_1d = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                brands=("natura", "cocinero", "best"),
                price_window=PriceWindow(priced_only=True, window_days=1),
            )
        )
        assert [h.article.ean for h in res_1d.hits] == ["7790272001005"]

        # 4. Explicit date window [2026-10-15, 2026-10-20] recovers only stale Cocinero
        res_hist = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                brands=("cocinero",),
                price_window=PriceWindow(
                    priced_only=True,
                    date_from=date(2026, 10, 15),
                    date_to=date(2026, 10, 20),
                ),
            )
        )
        assert [h.article.ean for h in res_hist.hits] == ["7790070099999"]

        # 5. Monetary price range window ($3,000 - $10,000) separates cooking oils from motor oils ($24k-$61k)
        res_price = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                department_slug="almacen",
                price_window=PriceWindow(
                    priced_only=True,
                    window_days=7,
                    min_price=3000,
                    max_price=10000,
                ),
                sort_by="price_asc",
            )
        )
        returned_eans = [h.article.ean for h in res_price.hits]
        assert "7790968914626" not in returned_eans  # Elaion motor oil ($24,990)
        assert "7798056300191" not in returned_eans  # Gulf motor oil ($60,990)
        assert "7790202000085" not in returned_eans  # Pennisi fish (different dept)
        # Sorted ascending by min_price: Cocinero (4500), Cañuelas (4600), Natura (4700), Best (6800)
        assert returned_eans == [
            "7790070012050",
            "7792180001001",
            "7790272001005",
            "7798000001111",
        ]

        # 6. Accent-insensitive brand filter ("canuelas" matches "Cañuelas")
        res_accent = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                brands=("canuelas",),
                price_window=PriceWindow(priced_only=True),
            )
        )
        assert [h.article.ean for h in res_accent.hits] == ["7792180001001"]

        # 7. Exclude terms ("motor", "20w") & package_units ("ml", "L")
        res_excl = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                exclude_terms=("motor", "20w", "lubricante", "merluza", "omega"),
                price_window=PriceWindow(priced_only=True, window_days=7),
            )
        )
        assert {h.article.ean for h in res_excl.hits} == {
            "7790272001005",
            "7790070012050",
            "7798000001111",
            "7792180001001",
        }

        res_units = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                category_slugs=("almacen-aceites-y-vinagres",),
                package_units=("ml", "L"),
                price_window=PriceWindow(priced_only=True, window_days=7),
            )
        )
        assert "7790968914626" not in {h.article.ean for h in res_units.hits}
        assert len(res_units.hits) == 4

        # 8. Filter-only search (empty query, brands + chain + price window)
        res_filter_only = uc.execute(
            ArticleSearchCriteria(
                query="",
                brands=("natura",),
                price_window=PriceWindow(
                    priced_only=True,
                    city="Comodoro Rivadavia",
                    chains=("La Anonima",),
                ),
                sort_by="price_asc",
            )
        )
        # Natura Mayonesa (2600) + Natura Aceite 900ml (4900), excludes unpriced 3L
        assert [h.article.ean for h in res_filter_only.hits] == [
            "7790272005555",
            "7790272001005",
        ]

        # 9. Including unpriced articles explicitly recovers unpriced Natura 3L
        res_unpriced = uc.execute(
            ArticleSearchCriteria(
                query="aceite",
                brands=("natura",),
                price_window=PriceWindow(priced_only=False),
            )
        )
        assert {h.article.ean for h in res_unpriced.hits} == {
            "7790272001005",
            "7790272009999",
        }
        unpriced_hit = next(
            h for h in res_unpriced.hits if h.article.ean == "7790272009999"
        )
        assert unpriced_hit.price_summary is None

        # 10. Invalid bounds fail fast with ValueError
        with pytest.raises(ValueError, match="min_price"):
            uc.execute(
                ArticleSearchCriteria(
                    query="aceite",
                    price_window=PriceWindow(min_price=10000, max_price=5000),
                )
            )
        with pytest.raises(ValueError, match="date_from"):
            uc.execute(
                ArticleSearchCriteria(
                    query="aceite",
                    price_window=PriceWindow(
                        date_from=date(2026, 10, 28), date_to=date(2026, 10, 20)
                    ),
                )
            )

        # 11. Brand autocomplete scoped to active price window
        suggestions = uc.suggest_brands(
            prefix="nat",
            limit=10,
            price_window=PriceWindow(priced_only=True, window_days=7),
        )
        sug_names = [name for name, _ in suggestions]
        assert sug_names[0] == "Natura"  # prefix match ranked before "Huella Natural"
        assert "Huella Natural" in sug_names


def test_web_and_api_multicriteria_search_endpoints(tmp_path: Path) -> None:
    workdir = tmp_path / "multicriteria_web_workdir"
    app = create_public_app(workdir=workdir)
    app.config["TESTING"] = True

    config = app.config["APP_CONFIG"]
    public_engine = create_engine(f"sqlite:///{config.get_public_db_path()}")
    _seed_aceite_scenario(public_engine)

    client = app.test_client()

    # 1. API multi-criteria search with repeated brand params + 7d window + facets
    res_api = client.get(
        "/api/articles/search?q=aceite&brand=natura&brand=cocinero&brand=best&window_days=7&paginated=1&include_facets=1"
    )
    assert res_api.status_code == 200
    data = res_api.get_json()
    assert data["total"] == 3
    assert {it["ean"] for it in data["items"]} == {
        "7790272001005",
        "7790070012050",
        "7798000001111",
    }
    assert data["effective_window"]["date_from"] == "2026-10-22"
    assert data["effective_window"]["date_to"] == "2026-10-28"
    assert data["facets"] is not None
    assert any(f["value"] == "Cañuelas" for f in data["facets"]["brands"])
    natura_item = next(it for it in data["items"] if it["ean"] == "7790272001005")
    assert natura_item["min_price"] == 4700
    assert natura_item["max_price"] == 5100
    assert natura_item["stores_count"] == 3

    # 2. API inverted price bounds return 400 with error message
    res_bad = client.get("/api/articles/search?q=aceite&min_price=10000&max_price=2000")
    assert res_bad.status_code == 400
    assert "error" in res_bad.get_json()

    # 3. API brand autocomplete endpoint
    res_brands = client.get("/api/brands/suggest?q=coc&window_days=7")
    assert res_brands.status_code == 200
    brands_json = res_brands.get_json()
    assert any(b["name"] == "Cocinero" for b in brands_json)

    # 4. Web /buscar renders multi-criteria form, active filter chips, facet strip, and price column
    res_web = client.get(
        "/buscar?q=aceite&brand=natura&brand=cocinero&brand=best&window_days=7"
    )
    assert res_web.status_code == 200
    html = res_web.get_data(as_text=True)
    assert "Aceite de Girasol Natura 900 ml" in html
    assert "Aceite de Girasol Cocinero 900 ml" in html
    assert "Aceite de Girasol Best 1.5 L" in html
    assert "Aceite Motor Mi 15w40 Elaion" not in html
    assert "Aceite de Girasol Natura 3 L Sin Stock" not in html
    assert "Precio en Ventana" in html
    assert "$4.700 ARS" in html
    assert "Marca: natura" in html
    assert "Filtrar por marca:" in html

    # 5. Root '/' switches to search results even when q is empty but brand filter is active
    res_root_brand = client.get("/?brand=natura&window_days=7")
    assert res_root_brand.status_code == 200
    root_html = res_root_brand.get_data(as_text=True)
    assert "Resultados de Búsqueda" in root_html
    assert "Aceite de Girasol Natura 900 ml" in root_html
    assert "Mayonesa Clasica Natura 500 g" in root_html
    assert "Sin Stock" not in root_html

    # 6. Basket editor renders compact multi-criteria controls
    res_new = client.get("/baskets/new")
    assert res_new.status_code == 302
    res_editor = client.get(res_new.headers["Location"])
    assert res_editor.status_code == 200
    editor_html = res_editor.get_data(as_text=True)
    assert 'id="editor_brands_input"' in editor_html
    assert 'id="editor_exclude_input"' in editor_html
    assert 'id="editor_window_days"' in editor_html
    assert 'id="editor_min_price"' in editor_html
    assert 'id="editor_max_price"' in editor_html
    assert 'id="editor_include_unpriced"' in editor_html
