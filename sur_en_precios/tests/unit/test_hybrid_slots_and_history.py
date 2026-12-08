"""Unit & integration tests for catalog repair, search fixes, hybrid slots, and DuckDB history reader."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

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
from sur_en_precios.adapters.history_reader import LocalHistoryReader
from sur_en_precios.adapters.slot_resolver import PublicDbSlotResolver
from sur_en_precios.domain.evolution import EvolutionBasketItem, EvolutionBasketSpec
from sur_en_precios.domain.models import ArticleSearchCriteria, PriceWindow
from sur_en_precios.domain.models_public import (
    Article,
    Brand,
    Category,
    DailyPrice,
    PointOfSale,
    PublicBase,
)
from sur_en_precios.domain.product_slots import ProductSlotSpec
from sur_en_precios.domain.services import BasketYamlService, ParsedBasketItem
from sur_en_precios.tools.repair_catalog import repair_public_catalog
from sur_en_precios.use_cases.evaluate_basket_evolution import (
    EvaluateBasketEvolutionUseCase,
)
from sur_en_precios.use_cases.search_articles import SearchArticlesUseCase


def _make_mini_duckdb_history(history_dir: Path) -> LocalHistoryReader:
    """Builds a minimal DuckDB + Parquet historical store with 2 days and 2 cities."""
    history_dir.mkdir(parents=True, exist_ok=True)
    db_path = history_dir / "chubut_history.duckdb"
    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE v_stores (
                store_code VARCHAR,
                chain_name VARCHAR,
                branch_name VARCHAR,
                city VARCHAR
            );
            INSERT INTO v_stores VALUES
                ('LA_01', 'La Anonima', 'Sucursal 1', 'Trelew'),
                ('CF_01', 'Carrefour', 'Hiper Trelew', 'Trelew'),
                ('LA_02', 'La Anonima', 'Sucursal Playa', 'Playa Unión');

            CREATE TABLE v_articles (
                ean VARCHAR,
                name VARCHAR,
                clean_description VARCHAR,
                brand_name VARCHAR,
                department VARCHAR,
                package_amount DOUBLE,
                package_unit VARCHAR
            );
            INSERT INTO v_articles VALUES
                ('7790272001005', 'Aceite de Girasol Natura 900 ml', 'aceite de girasol', 'Natura', 'Almacén', 900.0, 'ml'),
                ('2065927000005', 'Asado C/hueso Fb Meats 1 kg', 'asado c/hueso', 'Fb Meats', 'Carnes y Pescados', 1.0, 'kg'),
                ('2506101000003', 'Asado Novillo X Kg Bulnez 1 kg', 'asado novillo x kg', 'Bulnez', 'Carnes y Pescados', 1.0, 'kg');

            CREATE TABLE v_clean_prices (
                price_date DATE,
                city VARCHAR,
                store_code VARCHAR,
                chain_name VARCHAR,
                ean VARCHAR,
                price_list_int INTEGER,
                promo1_price DOUBLE,
                unit_price_list DOUBLE
            );
            INSERT INTO v_clean_prices VALUES
                (DATE '2026-10-01', 'Trelew', 'LA_01', 'La Anonima', '7790272001005', 4000, NULL, 4444.44),
                (DATE '2026-10-01', 'Trelew', 'LA_01', 'La Anonima', '2065927000005', 12000, NULL, 12000.0),
                (DATE '2026-10-01', 'Trelew', 'CF_01', 'Carrefour', '7790272001005', 4200, 3800.0, 4666.67),
                (DATE '2026-10-01', 'Trelew', 'CF_01', 'Carrefour', '2506101000003', 11500, NULL, 11500.0),
                (DATE '2026-10-01', 'Playa Unión', 'LA_02', 'La Anonima', '7790272001005', 4100, NULL, 4555.56),
                (DATE '2026-10-01', 'Playa Unión', 'LA_02', 'La Anonima', '2065927000005', 12200, NULL, 12200.0),
                (DATE '2026-10-15', 'Trelew', 'LA_01', 'La Anonima', '7790272001005', 4400, NULL, 4888.89),
                (DATE '2026-10-15', 'Trelew', 'LA_01', 'La Anonima', '2065927000005', 13200, NULL, 13200.0),
                (DATE '2026-10-15', 'Trelew', 'CF_01', 'Carrefour', '7790272001005', 4600, 4100.0, 5111.11),
                (DATE '2026-10-15', 'Trelew', 'CF_01', 'Carrefour', '2506101000003', 12800, NULL, 12800.0),
                (DATE '2026-10-15', 'Playa Unión', 'LA_02', 'La Anonima', '7790272001005', 4500, NULL, 5000.0),
                (DATE '2026-10-15', 'Playa Unión', 'LA_02', 'La Anonima', '2065927000005', 13500, NULL, 13500.0);

            CREATE TABLE v_feed_completeness (
                price_date DATE,
                city VARCHAR,
                chain_name VARCHAR,
                stores_reported INTEGER,
                eans_reported INTEGER,
                ean_coverage_ratio DOUBLE,
                partial_feed_day BOOLEAN
            );
            INSERT INTO v_feed_completeness VALUES
                (DATE '2026-10-01', 'Trelew', 'La Anonima', 1, 2, 1.0, FALSE),
                (DATE '2026-10-15', 'Trelew', 'Carrefour', 1, 2, 0.5, TRUE);
            """
        )
    finally:
        con.close()
    return LocalHistoryReader(history_dir)


def _asado_slot() -> ProductSlotSpec:
    return ProductSlotSpec(
        slot_id="carne_asado_vacuno",
        label_es="Asado vacuno (1 kg)",
        target_quantity=1.0,
        base_unit="kg",
        min_pkg_base=0.4,
        max_pkg_base=3.0,
        min_unit_price_ars=6000.0,
        max_unit_price_ars=30000.0,
        is_storable=False,
        allowed_departments=(),
        include_patterns=(r"\basado\b",),
        exclude_patterns=(r"cerdo|pollo",),
        slot_group="carnes",
        is_fresh_variable_weight=True,
    )


def test_repair_public_catalog_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "public.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    PublicBase.metadata.create_all(engine)

    with Session(engine) as sess:
        dept = Category(name="Almacén", slug="almacen", level=1)
        sess.add(dept)
        sess.flush()
        sub = Category(
            name="Aceites y Vinagres",
            slug="almacen-aceites-y-vinagres",
            level=2,
            parent_id=dept.id,
        )
        sess.add(sub)
        b_na = Brand(name="No Aplica Marca", slug="no-aplica-marca")
        sess.add(b_na)
        sess.flush()

        # Broken package, unbranded placeholder, misclassified motor oil, and eggs
        sess.add_all(
            [
                Article(
                    ean="7790001111111",
                    name="Huevos Blancos Maple 12 ea",
                    clean_description="huevos blancos maple",
                    raw_description="HUEVOS BLANCOS MAPLE 12 EA",
                    brand_id=b_na.id,
                    brand_name="No Aplica Marca",
                    package="12 ea",
                    package_amount=12.0,
                    package_unit="ea",
                    category_id=sub.id,
                ),
                Article(
                    ean="7790002222222",
                    name="Harina Pureza .48 gr.",
                    clean_description="harina pureza",
                    raw_description="HARINA PUREZA 480 GR",
                    package=".48 gr.",
                    package_amount=0.48,
                    package_unit="gr",
                    category_id=sub.id,
                ),
                PointOfSale(
                    code="TW_1",
                    brand_name="La Anonima",
                    branch_name="Centro",
                    city="Trelew",
                    province_code="AR-U",
                ),
            ]
        )
        sess.flush()
        sess.add_all(
            [
                DailyPrice(
                    date=date(2026, 12, 6),
                    ean="7790001111111",
                    store_code="TW_1",
                    price=3600,
                    unit_price=None,
                ),
                DailyPrice(
                    date=date(2026, 12, 6),
                    ean="7790002222222",
                    store_code="TW_1",
                    price=0,
                    unit_price=None,
                ),
            ]
        )
        sess.commit()
    engine.dispose()

    s1 = repair_public_catalog(db_path)
    assert s1.categories_added >= 2
    assert s1.packages_repaired >= 2
    assert s1.brands_repaired >= 1
    assert s1.zero_prices_purged == 1
    assert s1.unit_prices_updated >= 1

    # Verify repaired values
    eng2 = create_engine(f"sqlite:///{db_path}")
    with Session(eng2) as sess:
        eggs = sess.scalars(select(Article).where(Article.ean == "7790001111111")).one()
        assert eggs.package == "12 u"
        assert eggs.brand_name is None
        assert eggs.category is not None
        assert eggs.category.name == "Huevos"

        flour = sess.scalars(
            select(Article).where(Article.ean == "7790002222222")
        ).one()
        assert flour.package == "480 g"
        assert flour.package_amount == 480.0

        remaining_prices = sess.scalars(select(DailyPrice)).all()
        assert len(remaining_prices) == 1
        assert remaining_prices[0].unit_price == 300.0
    eng2.dispose()

    # Second run is completely idempotent
    s2 = repair_public_catalog(db_path)
    assert s2.packages_repaired == 0
    assert s2.brands_repaired == 0
    assert s2.zero_prices_purged == 0
    assert s2.unit_prices_updated == 0


def test_search_word_boundary_umbrella_and_no_junk_or_fallback(tmp_path: Path) -> None:
    db_path = tmp_path / "search_test.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    PublicBase.metadata.create_all(engine)

    with Session(engine) as sess:
        d_fv = Category(name="Frutas y Verduras", slug="frutas-y-verduras", level=1)
        d_bebe = Category(name="Bebé y Maternidad", slug="bebe-y-maternidad", level=1)
        d_masc = Category(name="Mascotas", slug="mascotas", level=1)
        d_carnes = Category(name="Carnes y Pescados", slug="carnes-y-pescados", level=1)
        sess.add_all([d_fv, d_bebe, d_masc, d_carnes])
        sess.flush()

        c_frutas = Category(
            name="Frutas", slug="frutas-frescas", level=2, parent_id=d_fv.id
        )
        c_panales = Category(
            name="Pañales", slug="bebe-panales", level=2, parent_id=d_bebe.id
        )
        c_gatos = Category(
            name="Alimento para Gatos",
            slug="mascotas-gatos",
            level=2,
            parent_id=d_masc.id,
        )
        c_vacuna = Category(
            name="Carne Vacuna", slug="carnes-vacuna", level=2, parent_id=d_carnes.id
        )
        sess.add_all([c_frutas, c_panales, c_gatos, c_vacuna])
        sess.flush()

        sess.add_all(
            [
                Article(
                    ean="1001",
                    name="Pan Lactal Blanco Fargo 500 g",
                    clean_description="pan lactal blanco",
                    category_id=c_vacuna.id,
                ),
                Article(
                    ean="1002",
                    name="Pañal Huggies Protect G 30 u",
                    clean_description="panal huggies protect",
                    category_id=c_panales.id,
                ),
                Article(
                    ean="1003",
                    name="Manzana Roja Comercial 1 kg",
                    clean_description="manzana roja comercial",
                    category_id=c_frutas.id,
                ),
                Article(
                    ean="1004",
                    name="Carne Picada Especial 1 kg",
                    clean_description="carne picada especial",
                    category_id=c_vacuna.id,
                ),
                Article(
                    ean="1005",
                    name="Alimento Gatos Carne Whiskas 1 kg",
                    clean_description="alimento gatos carne",
                    category_id=c_gatos.id,
                ),
                PointOfSale(
                    code="TW_1",
                    brand_name="La Anonima",
                    branch_name="Centro",
                    city="Trelew",
                    province_code="AR-U",
                ),
            ]
        )
        sess.flush()
        for ean, p in [
            ("1001", 3000),
            ("1002", 12000),
            ("1003", 3500),
            ("1004", 13000),
            ("1005", 5000),
        ]:
            sess.add(
                DailyPrice(date=date(2026, 12, 6), ean=ean, store_code="TW_1", price=p)
            )
        sess.commit()

        uc = SearchArticlesUseCase(
            SqlAlchemyCatalogRepository(sess), SqlAlchemyPriceRepository(sess)
        )

        # "pan" must match Pan Lactal and NOT Pañal
        pan_res = uc.execute(
            ArticleSearchCriteria(
                query="pan", price_window=PriceWindow(priced_only=True)
            )
        )
        assert [h.article.ean for h in pan_res.hits] == ["1001"]

        # Umbrella query "fruta" must surface Manzana via Frutas category
        fruta_res = uc.execute(
            ArticleSearchCriteria(
                query="fruta", price_window=PriceWindow(priced_only=True)
            )
        )
        assert "1003" in [h.article.ean for h in fruta_res.hits]

        # Multi-token AND "carne picada" must NOT leak cat food via OR fallback
        picada_res = uc.execute(
            ArticleSearchCriteria(
                query="carne picada", price_window=PriceWindow(priced_only=True)
            )
        )
        assert [h.article.ean for h in picada_res.hits] == ["1004"]
    engine.dispose()


def test_hybrid_yaml_roundtrip_and_duckdb_history_backfill(tmp_path: Path) -> None:
    # 1. Hybrid v1.1 YAML export + import round-trip
    yaml_str = BasketYamlService.export_hybrid_to_yaml(
        name="Canasta Híbrida Test",
        basket_uuid="hybrid-test-1",
        is_public=True,
        items=[
            ParsedBasketItem(ean="7790272001005", quantity=1, name="Aceite Natura"),
            ParsedBasketItem(
                ean="slot:carne_asado_vacuno",
                item_kind="slot",
                slot_id="carne_asado_vacuno",
                target_quantity=1.5,
                base_unit="kg",
                selection_policy="cheapest_unit_price",
                name="Asado vacuno",
            ),
        ],
    )
    parsed = BasketYamlService.import_from_yaml(yaml_str)
    assert parsed.name == "Canasta Híbrida Test"
    assert len(parsed.items) == 2
    assert parsed.items[1].item_kind == "slot"
    assert parsed.items[1].slot_id == "carne_asado_vacuno"
    assert parsed.items[1].target_quantity == 1.5

    # 2. LocalHistoryReader over temporary DuckDB (accent-insensitive city + hybrid slot)
    history_reader = _make_mini_duckdb_history(tmp_path / "history")
    cov = history_reader.get_coverage_status()
    assert cov.duckdb_available is True
    assert cov.days_count == 2
    assert cov.partial_feed_warnings_count == 1

    spec = EvolutionBasketSpec(
        key="hybrid-test-1",
        name="Canasta Híbrida Test",
        items=(
            EvolutionBasketItem(ean="7790272001005", quantity=1),
            EvolutionBasketItem(
                ean="slot:carne_asado_vacuno",
                quantity=1,
                item_kind="slot",
                slot_id="carne_asado_vacuno",
                target_quantity=1.0,
                base_unit="kg",
                selection_policy="cheapest_unit_price",
                name="Asado vacuno (1 kg)",
            ),
        ),
    )
    slot = _asado_slot()

    # Accent-insensitive city filter ("Playa Union" -> "Playa Unión")
    playa_analysis = history_reader.evaluate_basket_across_history(
        spec, slots=[slot], city="Playa Union"
    )
    assert len(playa_analysis.dates_evaluated) == 2
    assert "Playa Unión" in playa_analysis.trend_by_city

    # Multi-chain Trelew evaluation (LA_01 + CF_01 both complete via slot!)
    tw_analysis = history_reader.evaluate_basket_across_history(
        spec, slots=[slot], city="Trelew"
    )
    day1_ev = tw_analysis.daily_evaluations[(date(2026, 10, 1), "Trelew")]
    assert day1_ev.complete_stores_count == 2
    assert day1_ev.best_store_code == "CF_01"
    assert day1_ev.best_store_total == 15700  # 4200 + 11500
    assert (date(2026, 10, 15), "Trelew") in tw_analysis.partial_feed_keys

    # Promo pricing mode lowers Carrefour oil from 4200 -> 3800
    promo_analysis = history_reader.evaluate_basket_across_history(
        spec, slots=[slot], city="Trelew", pricing_mode="promo"
    )
    assert (
        promo_analysis.daily_evaluations[(date(2026, 10, 1), "Trelew")].best_store_total
        == 15300
    )

    # 3. Backfill into evolution.sqlite (verifies Alembic 0002_slot_items migration too!)
    evo_db = tmp_path / "evolution.sqlite"
    upgrade_evolution_schema(evo_db)
    evo_engine = create_evolution_engine(evo_db)
    pub_engine = create_engine("sqlite:///:memory:")
    PublicBase.metadata.create_all(pub_engine)

    with Session(pub_engine) as p_sess, Session(evo_engine) as e_sess:
        uc = EvaluateBasketEvolutionUseCase(
            catalog_repo=SqlAlchemyCatalogRepository(p_sess),
            price_repo=SqlAlchemyPriceRepository(p_sess),
            evolution_repo=SqlAlchemyEvolutionRepository(e_sess),
            slots=[slot],
        )
        bf = uc.backfill_from_history(
            region="AR-U",
            history_reader=history_reader,
            basket_specs=[spec],
        )
        assert bf.is_success is True
        assert bf.baskets_evaluated == 1
        assert bf.dates_count == 2
        assert bf.evaluations_count == 4  # 2 days x 2 cities

        # Accent-insensitive query back from evolution.sqlite
        evo_repo = SqlAlchemyEvolutionRepository(e_sess)
        playa_rows = evo_repo.get_summaries(
            basket_key="hybrid-test-1", city="Playa Union"
        )
        assert len(playa_rows) == 2

        # PublicDbSlotResolver sanity test on empty catalog raises LookupError for unknown slot
        resolver = PublicDbSlotResolver(p_sess, [slot])
        with pytest.raises(LookupError):
            resolver.get_slot("nonexistent_slot")

    pub_engine.dispose()
    evo_engine.dispose()
