"""Unit tests for McpDataContext and SurEnPreciosMcpService."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from sur_en_precios.adapters.database.catalog_slots import (
    SLOT_GREEN,
    SLOT_RED,
    activate_slot,
    compute_file_sha256,
)
from sur_en_precios.adapters.database.evolution_db import (
    create_evolution_engine,
    upgrade_evolution_schema,
)
from sur_en_precios.adapters.database.repositories import (
    SqlAlchemyCatalogRepository,
    SqlAlchemyPriceRepository,
)
from sur_en_precios.adapters.database.repositories_evolution import (
    SqlAlchemyEvolutionRepository,
)
from sur_en_precios.config import AppConfig, Config, read_config
from sur_en_precios.domain.models_public import (
    Article,
    Brand,
    Category,
    DailyPrice,
    DailyProductMetric,
    PointOfSale,
    PublicBase,
)
from sur_en_precios.domain.models_user import Basket, BasketItem, User, UserBase
from sur_en_precios.mcp.context import McpDataContext
from sur_en_precios.mcp.schemas import BasketItemInput
from sur_en_precios.mcp.service import SurEnPreciosMcpService
from sur_en_precios.use_cases.evaluate_basket_evolution import (
    EvaluateBasketEvolutionUseCase,
)


def _write_config(workdir: Path, region: str = "AR-U") -> Config:
    workdir.mkdir(parents=True, exist_ok=True)
    cfg_data = AppConfig().model_dump()
    cfg_data["app"]["region"] = region
    (workdir / "config.yaml").write_text(
        yaml.safe_dump(cfg_data, sort_keys=False),
        encoding="utf-8",
    )
    return read_config(workdir_override=workdir, should_create_override=False)


def _populate_full_workdir(tmp_path: Path) -> tuple[Config, dict[str, str]]:
    workdir = tmp_path / "mcp_workdir"
    config = _write_config(workdir)

    # 1. Public catalog database
    pub_db = config.get_public_db_path()
    pub_engine = create_engine(f"sqlite:///{pub_db}")
    PublicBase.metadata.create_all(pub_engine)

    day1 = date(2026, 10, 20)
    day2 = date(2026, 10, 27)

    with Session(pub_engine) as session:
        dept_almacen = Category(name="Almacén", slug="almacen", level=1)
        dept_lacteos = Category(name="Lácteos", slug="lacteos", level=1)
        session.add_all([dept_almacen, dept_lacteos])
        session.flush()

        sub_yerba = Category(
            name="Yerba Mate", slug="yerba-mate", level=2, parent_id=dept_almacen.id
        )
        sub_leche = Category(
            name="Leches", slug="leches", level=2, parent_id=dept_lacteos.id
        )
        session.add_all([sub_yerba, sub_leche])

        b_serenisima = Brand(name="La Serenísima", slug="la-serenisima")
        b_taragui = Brand(name="Taragüi", slug="taragui")
        session.add_all([b_serenisima, b_taragui])
        session.flush()

        art_leche = Article(
            ean="7790001000001",
            name="Leche Entera 1L",
            clean_description="Leche Entera 1L",
            brand_id=b_serenisima.id,
            brand_name="La Serenísima",
            package="1 L",
            package_amount=1.0,
            package_unit="l",
            category_id=sub_leche.id,
        )
        art_yerba = Article(
            ean="7790001000002",
            name="Yerba Mate Tradicional 1kg",
            clean_description="Yerba Mate Tradicional 1kg",
            brand_id=b_taragui.id,
            brand_name="Taragüi",
            package="1 kg",
            package_amount=1.0,
            package_unit="kg",
            category_id=sub_yerba.id,
        )
        art_unpriced = Article(
            ean="7790001000999",
            name="Producto Sin Precio",
            clean_description="Producto Sin Precio",
            brand_id=b_taragui.id,
            brand_name="Taragüi",
            category_id=sub_yerba.id,
        )
        session.add_all([art_leche, art_yerba, art_unpriced])

        s_cr1 = PointOfSale(
            code="CR_01",
            brand_name="Carrefour",
            branch_name="Hiper Centro",
            address="Av. Rivadavia 100",
            city="Comodoro Rivadavia",
            province="Chubut",
            province_code="AR-U",
            store_format="Hipermercado",
        )
        s_cr2 = PointOfSale(
            code="CR_02",
            brand_name="La Anónima",
            branch_name="Sucursal Norte",
            address="Av. Kennedy 200",
            city="Comodoro Rivadavia",
            province="Chubut",
            province_code="AR-U",
            store_format="Supermercado",
        )
        s_tw1 = PointOfSale(
            code="TW_01",
            brand_name="Vea",
            branch_name="Trelew Centro",
            address="25 de Mayo 50",
            city="Trelew",
            province="Chubut",
            province_code="AR-U",
            store_format="Supermercado",
        )
        session.add_all([s_cr1, s_cr2, s_tw1])
        session.flush()

        # Day 1 prices
        session.add_all(
            [
                DailyPrice(
                    date=day1, ean="7790001000001", store_code="CR_01", price=1000
                ),
                DailyPrice(
                    date=day1, ean="7790001000002", store_code="CR_01", price=3000
                ),
                DailyPrice(
                    date=day1, ean="7790001000001", store_code="CR_02", price=1200
                ),
                DailyPrice(
                    date=day1, ean="7790001000002", store_code="CR_02", price=2800
                ),
                DailyPrice(
                    date=day1, ean="7790001000001", store_code="TW_01", price=950
                ),
                DailyPrice(
                    date=day1, ean="7790001000002", store_code="TW_01", price=2700
                ),
            ]
        )
        # Day 2 prices (inflation + different cheapest store per item in CR)
        session.add_all(
            [
                DailyPrice(
                    date=day2, ean="7790001000001", store_code="CR_01", price=1100
                ),
                DailyPrice(
                    date=day2, ean="7790001000002", store_code="CR_01", price=3600
                ),
                DailyPrice(
                    date=day2, ean="7790001000001", store_code="CR_02", price=1300
                ),
                DailyPrice(
                    date=day2, ean="7790001000002", store_code="CR_02", price=3100
                ),
                DailyPrice(
                    date=day2, ean="7790001000001", store_code="TW_01", price=1050
                ),
                DailyPrice(
                    date=day2, ean="7790001000002", store_code="TW_01", price=3000
                ),
            ]
        )
        session.add_all(
            [
                DailyProductMetric(
                    date=day2,
                    ean="7790001000001",
                    city="Comodoro Rivadavia",
                    min_price=1100,
                    max_price=1300,
                    median_price=1196,
                    geo_mean_price=1196,
                ),
                DailyProductMetric(
                    date=day2,
                    ean="7790001000002",
                    city="Comodoro Rivadavia",
                    min_price=3100,
                    max_price=3600,
                    median_price=3341,
                    geo_mean_price=3341,
                ),
            ]
        )
        session.commit()

    # 2. User database with one public and one private basket
    user_db = config.get_user_db_path()
    user_engine = create_engine(f"sqlite:///{user_db}")
    UserBase.metadata.create_all(user_engine)
    public_uuid = "11111111-2222-3333-4444-555555555555"
    private_uuid = "99999999-8888-7777-6666-555555555555"
    with Session(user_engine) as u_session:
        user = User(username="tester", password_hash="not_used")
        u_session.add(user)
        u_session.flush()
        pub_basket = Basket(
            user_id=user.id,
            uuid=public_uuid,
            name="Canasta Pública Test",
            is_public=True,
            items=[
                BasketItem(ean="7790001000001", quantity=2, selected=True),
                BasketItem(ean="7790001000002", quantity=1, selected=True),
            ],
        )
        priv_basket = Basket(
            user_id=user.id,
            uuid=private_uuid,
            name="Canasta Privada Secreta",
            is_public=False,
            items=[BasketItem(ean="7790001000001", quantity=1, selected=True)],
        )
        u_session.add_all([pub_basket, priv_basket])
        u_session.commit()
    user_engine.dispose()

    # 3. Benchmark YAML basket + evolution.sqlite across 2 dates
    baskets_dir = config.baskets_dir
    basket_yaml = """version: "1.0"
basket:
  name: "Canasta Básica Patagónica"
  uuid: "cba-patagonia"
  is_public: true
  items:
    - ean: "7790001000001"
      quantity: 2
      selected: true
    - ean: "7790001000002"
      quantity: 1
      selected: true
"""
    (baskets_dir / "cba.yaml").write_text(basket_yaml, encoding="utf-8")

    evo_db = config.get_evolution_db_path()
    upgrade_evolution_schema(evo_db)
    evo_engine = create_evolution_engine(evo_db)
    with Session(pub_engine) as p_sess, Session(evo_engine) as e_sess:
        cat_repo = SqlAlchemyCatalogRepository(p_sess)
        price_repo = SqlAlchemyPriceRepository(p_sess)
        evo_repo = SqlAlchemyEvolutionRepository(e_sess)
        eval_uc = EvaluateBasketEvolutionUseCase(cat_repo, price_repo, evo_repo)
        eval_uc.execute(region="AR-U", target_date=day1, baskets_dir=baskets_dir)
        eval_uc.execute(region="AR-U", target_date=day2, baskets_dir=baskets_dir)

    pub_engine.dispose()
    evo_engine.dispose()

    return config, {
        "public_uuid": public_uuid,
        "private_uuid": private_uuid,
        "benchmark_key": "cba-patagonia",
        "day1": day1.isoformat(),
        "day2": day2.isoformat(),
    }


def test_catalog_status_departments_stores_search_and_price_stats(
    tmp_path: Path,
) -> None:
    config, meta = _populate_full_workdir(tmp_path)
    ctx = McpDataContext(config)
    svc = SurEnPreciosMcpService(ctx)

    try:
        status = svc.get_catalog_status()
        assert status.public_db_available is True
        assert status.user_db_available is True
        assert status.evolution_db_available is True
        assert status.region == "AR-U"
        assert status.earliest_price_date == meta["day1"]
        assert status.latest_price_date == meta["day2"]
        assert "Comodoro Rivadavia" in status.cities
        assert "Trelew" in status.cities
        assert set(status.chains) == {"Carrefour", "La Anónima", "Vea"}

        depts = svc.list_departments()
        dept_slugs = {d.slug for d in depts.departments}
        assert dept_slugs == {"almacen", "lacteos"}

        stores_cr = svc.list_stores(city="comodoro rivadavia")
        assert stores_cr.city_filter == "Comodoro Rivadavia"
        assert stores_cr.total == 2

        stores_chain = svc.list_stores(city="Comodoro Rivadavia", chain="carrefour")
        assert stores_chain.total == 1
        assert stores_chain.stores[0].code == "CR_01"

        # Multi-criteria search with facets
        search = svc.search_articles(
            query="leche",
            city="Comodoro Rivadavia",
            include_facets=True,
        )
        assert search.total == 1
        assert search.items[0].ean == "7790001000001"
        assert search.items[0].min_price is not None
        assert search.facets is not None
        assert len(search.facets.brands) >= 1

        # Brand suggestion
        brands = svc.suggest_brands(prefix="La", city="Comodoro Rivadavia")
        assert any(b.name == "La Serenísima" for b in brands.suggestions)

        # Article price stats
        stats = svc.get_article_price_stats(
            ean="7790001000001",
            city="Comodoro Rivadavia",
            price_date=meta["day2"],
        )
        assert stats.min_price == 1100
        assert stats.max_price == 1300
        assert stats.stores_count == 2
        assert len(stats.store_prices) == 2

        with pytest.raises(LookupError):
            svc.get_article_price_stats(ean="0000000000000")
    finally:
        ctx.close()


def test_baskets_privacy_and_optimization(tmp_path: Path) -> None:
    config, meta = _populate_full_workdir(tmp_path)
    ctx = McpDataContext(config)
    svc = SurEnPreciosMcpService(ctx)

    try:
        listed = svc.list_baskets()
        keys = {(b.source, b.key_or_uuid) for b in listed.baskets}
        assert ("benchmark_yaml", meta["benchmark_key"]) in keys
        assert ("public_user_db", meta["public_uuid"]) in keys
        # Private basket must NEVER be exposed
        assert ("public_user_db", meta["private_uuid"]) not in keys

        with pytest.raises(LookupError):
            svc.get_basket_details(public_basket_uuid=meta["private_uuid"])

        pub_detail = svc.get_basket_details(public_basket_uuid=meta["public_uuid"])
        assert pub_detail.name == "Canasta Pública Test"
        assert len(pub_detail.items) == 2
        assert pub_detail.items[0].name == "Leche Entera 1L"

        # Optimize ad-hoc items (CR_01: 2*1100 + 3600 = 5800; CR_02: 2*1300 + 3100 = 5700; multi-store: 2*1100 + 3100 = 5300)
        report = svc.optimize_basket(
            city="Comodoro Rivadavia",
            items=[
                BasketItemInput(ean="7790001000001", quantity=2),
                BasketItemInput(ean="7790001000002", quantity=1),
                BasketItemInput(ean="7790001000999", quantity=1),
            ],
            price_date=meta["day2"],
        )
        assert report.summary["best_single_store"] is None  # 999 unpriced -> partial
        assert report.summary["multi_store_optimal_total"] == 5300
        assert len(report.unpriced_articles) == 1
        assert report.unpriced_articles[0]["ean"] == "7790001000999"
        # Compact by default (no item_prices matrix)
        assert "item_prices" not in report.partial_stores[0]

        # Optimize public basket with full matrix
        pub_report = svc.optimize_basket(
            city="Comodoro Rivadavia",
            public_basket_uuid=meta["public_uuid"],
            price_date=meta["day2"],
            include_store_item_matrix=True,
        )
        assert pub_report.summary["best_single_store"]["store_code"] == "CR_02"
        assert pub_report.summary["best_single_store"]["total_price"] == 5700
        assert pub_report.summary["multi_store_optimal_total"] == 5300
        assert pub_report.summary["potential_savings"] == 400
        assert "item_prices" in pub_report.complete_stores[0]

        # Optimize benchmark YAML basket
        bench_report = svc.optimize_basket(
            city="Trelew",
            benchmark_basket_key=meta["benchmark_key"],
            price_date=meta["day2"],
        )
        assert bench_report.summary["best_single_store"]["total_price"] == 5100

        # Private basket cannot be optimized
        with pytest.raises(LookupError):
            svc.optimize_basket(
                city="Comodoro Rivadavia",
                public_basket_uuid=meta["private_uuid"],
            )
    finally:
        ctx.close()


def test_evolution_analytics_tools(tmp_path: Path) -> None:
    config, meta = _populate_full_workdir(tmp_path)
    ctx = McpDataContext(config)
    svc = SurEnPreciosMcpService(ctx)

    try:
        tracked = svc.list_tracked_baskets()
        assert len(tracked.baskets) == 1
        assert tracked.baskets[0].basket_key == meta["benchmark_key"]
        assert tracked.baskets[0].first_date == meta["day1"]
        assert tracked.baskets[0].last_date == meta["day2"]

        trend = svc.get_basket_trend(
            basket_key=meta["benchmark_key"],
            city="Comodoro Rivadavia",
        )
        assert len(trend.points) == 2
        assert trend.points[1].comparable_with_prev is True
        assert trend.points[1].change_prev_pct is not None
        assert trend.points[1].change_prev_pct > 0

        comparison = svc.compare_cities_basket(basket_key=meta["benchmark_key"])
        assert comparison.target_date == meta["day2"]
        assert comparison.regional_reference_total is not None
        assert [c.city for c in comparison.cities] == ["Trelew", "Comodoro Rivadavia"]

        rankings = svc.rank_basket_stores(
            basket_key=meta["benchmark_key"],
            city="Comodoro Rivadavia",
        )
        assert len(rankings.rankings) >= 1

        drivers = svc.get_inflation_drivers(
            basket_key=meta["benchmark_key"],
            city="Comodoro Rivadavia",
        )
        assert drivers.total_drivers == 2
        assert drivers.drivers[0].cost_change is not None
        assert drivers.drivers[0].cost_change > 0
    finally:
        ctx.close()


def test_readonly_enforcement_and_red_green_slot_rebind(tmp_path: Path) -> None:
    workdir = tmp_path / "slot_workdir"
    config = _write_config(workdir)

    def _make_catalog(path: Path, price: int) -> str:
        eng = create_engine(f"sqlite:///{path}")
        PublicBase.metadata.create_all(eng)
        with Session(eng) as sess:
            sess.add(Article(ean="779001", name="Pan 1kg", clean_description="Pan 1kg"))
            sess.add(
                PointOfSale(
                    code="CR_01",
                    brand_name="Carrefour",
                    branch_name="Centro",
                    city="Comodoro Rivadavia",
                    province_code="AR-U",
                )
            )
            sess.flush()
            sess.add(
                DailyPrice(
                    date=date(2026, 10, 27),
                    ean="779001",
                    store_code="CR_01",
                    price=price,
                )
            )
            sess.commit()
        eng.dispose()
        return compute_file_sha256(path)

    red_cand = tmp_path / "cand_red.sqlite"
    red_sha = _make_catalog(red_cand, price=1500)
    activate_slot(config, SLOT_RED, red_cand, db_sha256=red_sha)

    ctx = McpDataContext(config)
    svc = SurEnPreciosMcpService(ctx)
    try:
        # Verify strictly read-only SQLite session
        with pytest.raises(OperationalError):
            with ctx.public_session() as sess:
                sess.execute(text("DELETE FROM articles WHERE ean = '779001'"))

        st1 = svc.get_catalog_status()
        assert st1.active_slot == SLOT_RED
        assert svc.get_article_price_stats(ean="779001").min_price == 1500

        # Flip to Green slot while context stays alive
        green_cand = tmp_path / "cand_green.sqlite"
        green_sha = _make_catalog(green_cand, price=1850)
        activate_slot(config, SLOT_GREEN, green_cand, db_sha256=green_sha)

        st2 = svc.get_catalog_status()
        assert st2.active_slot == SLOT_GREEN
        assert svc.get_article_price_stats(ean="779001").min_price == 1850
    finally:
        ctx.close()


def test_graceful_missing_optional_databases_and_validation_errors(
    tmp_path: Path,
) -> None:
    workdir = tmp_path / "minimal_workdir"
    config = _write_config(workdir)

    ctx = McpDataContext(config)
    svc = SurEnPreciosMcpService(ctx)
    try:
        status = svc.get_catalog_status()
        assert status.public_db_available is False
        assert status.user_db_available is False
        assert status.evolution_db_available is False

        with pytest.raises(FileNotFoundError):
            svc.list_tracked_baskets()

        with pytest.raises(ValueError, match="Invalid ISO date"):
            svc.search_articles(date_from="not-a-date")

        with pytest.raises(ValueError, match="exactly one basket source"):
            svc.optimize_basket(city="Comodoro Rivadavia")

        with pytest.raises(ValueError, match="cannot be after"):
            svc.get_basket_trend(
                basket_key="cba",
                since="2026-10-28",
                until="2026-10-20",
            )
    finally:
        ctx.close()


def test_mcp_new_tools_slots_validation_authoring_and_history(
    tmp_path: Path,
) -> None:
    from sur_en_precios.mcp.schemas import BasketSlotInput
    from tests.unit.test_hybrid_slots_and_history import _make_mini_duckdb_history

    config, meta = _populate_full_workdir(tmp_path)
    # Seed a temporary DuckDB history inside workdir/data/history
    _make_mini_duckdb_history(config.history_dir)

    ctx = McpDataContext(config)
    svc = SurEnPreciosMcpService(ctx)
    try:
        # Strict unknown city raises ValueError with helpful suggestions
        with pytest.raises(ValueError, match="Comodoro Rivadavia"):
            svc.list_stores(city="Comodoro")

        # Accent-insensitive chain filter in list_stores
        la_stores = svc.list_stores(city="Comodoro Rivadavia", chain="La Anonima")
        assert la_stores.total == 1
        assert la_stores.stores[0].code == "CR_02"

        # History coverage status
        h_cov = svc.get_history_coverage_status()
        assert h_cov.duckdb_available is True
        assert h_cov.days_count == 2
        assert h_cov.evolution_db_available is True
        assert meta["benchmark_key"] in h_cov.evolution_tracked_baskets

        # Product slots listing and preview
        slots_list = svc.list_product_slots()
        assert slots_list.total >= 20
        assert any(s.slot_id == "yerba_mate_con_palo" for s in slots_list.slots)

        preview = svc.preview_slot_matches(
            slot_id="yerba_mate_con_palo", city="Comodoro Rivadavia"
        )
        assert preview.slot_id == "yerba_mate_con_palo"
        assert preview.priced_stores_count >= 1

        # Hybrid optimize_basket combining fixed EAN + slot
        hybrid_opt = svc.optimize_basket(
            city="Comodoro Rivadavia",
            items=[BasketItemInput(ean="7790001000001", quantity=2)],
            slots=[BasketSlotInput(slot_id="yerba_mate_con_palo", target_quantity=1.0)],
            price_date=meta["day2"],
        )
        assert hybrid_opt.version == "1.1"
        assert hybrid_opt.summary.best_single_store is not None
        assert any(a.item_kind == "slot" for a in hybrid_opt.articles)

        # Validate basket with hybrid slot + fixed EAN
        val = svc.validate_basket(
            items=[BasketItemInput(ean="7790001000001", quantity=2)],
            slots=[BasketSlotInput(slot_id="yerba_mate_con_palo", target_quantity=1.0)],
            cities=["Comodoro Rivadavia"],
            check_history=True,
        )
        assert val.is_valid is True
        assert val.has_slots is True
        assert val.history_checked is True

        # Build & save benchmark YAML + path traversal / overwrite guards
        built = svc.build_basket_yaml(
            name="Canasta MCP Test",
            items=[BasketItemInput(ean="7790001000001", quantity=2)],
            slots=[BasketSlotInput(slot_id="yerba_mate_con_palo", target_quantity=1.0)],
            basket_uuid="mcp-test-basket",
        )
        assert built.version == "1.1"
        assert "slot_id: yerba_mate_con_palo" in built.yaml_content

        with pytest.raises(ValueError, match="Invalid basket filename"):
            svc.save_benchmark_basket(
                filename="../escape.yaml",
                name="Bad",
                items=[BasketItemInput(ean="7790001000001", quantity=1)],
            )

        saved = svc.save_benchmark_basket(
            filename="mcp_test.yaml",
            name="Canasta MCP Test",
            items=[BasketItemInput(ean="7790001000001", quantity=2)],
            slots=[BasketSlotInput(slot_id="yerba_mate_con_palo", target_quantity=1.0)],
            basket_uuid="mcp-test-basket",
        )
        assert Path(saved.saved_path).is_file()
        assert saved.overwritten is False

        with pytest.raises(ValueError, match="already exists"):
            svc.save_benchmark_basket(
                filename="mcp_test.yaml",
                name="Canasta MCP Test",
                items=[BasketItemInput(ean="7790001000001", quantity=1)],
            )

        # Ad-hoc DuckDB history analysis + article history
        adhoc_hist = svc.analyze_adhoc_basket_history(
            items=[BasketItemInput(ean="7790272001005", quantity=1)],
            slots=[BasketSlotInput(slot_id="carne_asado_vacuno", target_quantity=1.0)],
            city="Trelew",
        )
        assert adhoc_hist.dates_count == 2
        assert len(adhoc_hist.city_series) == 1
        assert adhoc_hist.city_series[0].partial_feed_days_count == 1

        art_hist = svc.get_article_price_history(ean="7790272001005", city="Trelew")
        assert art_hist.days_count == 2
        assert art_hist.cumulative_change_pct is not None
        assert art_hist.cumulative_change_pct > 0
    finally:
        ctx.close()
