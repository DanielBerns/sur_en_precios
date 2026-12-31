"""Tracked-series price method: 7-day carry-forward without outliers."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pytest
from sqlalchemy import create_engine, text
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
from sur_en_precios.domain.evolution import (
    EvolutionBasketItem,
    EvolutionBasketSpec,
    EvolutionSummaryRecord,
)
from sur_en_precios.domain.models_public import PublicBase
from sur_en_precios.use_cases.evaluate_basket_evolution import (
    EvaluateBasketEvolutionUseCase,
)

EAN = "7790000000001"
SPEC = EvolutionBasketSpec(
    key="b1", name="Canasta", items=(EvolutionBasketItem(ean=EAN),)
)
CLEAN = "carry7_clean"


def _d(day: int) -> date:
    return date(2026, 11, day)


class History:
    """Minimal history store whose clean prices can change between runs."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()
        self._sql(
            """
            CREATE TABLE v_stores (store_code VARCHAR, branch_name VARCHAR, city VARCHAR);
            INSERT INTO v_stores VALUES
                ('A', 'Uno', 'Trelew'), ('B', 'Dos', 'Trelew'), ('C', 'Tres', 'Esquel');
            CREATE TABLE v_articles (
                ean VARCHAR, name VARCHAR, clean_description VARCHAR, brand_name VARCHAR,
                department VARCHAR, package_amount DOUBLE, package_unit VARCHAR);
            CREATE TABLE v_clean_prices (
                price_date DATE, city VARCHAR, store_code VARCHAR, chain_name VARCHAR,
                ean VARCHAR, price_list_int INTEGER, promo1_price DOUBLE,
                unit_price_list DOUBLE);
            CREATE TABLE v_feed_completeness (
                price_date DATE, city VARCHAR, chain_name VARCHAR, stores_reported INTEGER,
                eans_reported INTEGER, ean_coverage_ratio DOUBLE, partial_feed_day BOOLEAN);
            """
        )

    def _sql(self, sql: str) -> None:
        con = duckdb.connect(str(self.root / "chubut_history.duckdb"))
        con.execute(sql)
        con.close()

    def price(self, day: int, store: str, price: int, ean: str = EAN) -> None:
        self._sql(
            f"INSERT INTO v_clean_prices VALUES (DATE '{_d(day)}', 'Trelew', "
            f"'{store}', 'Cadena', '{ean}', {price}, NULL, NULL)"
        )

    def drop(self, day: int, store: str) -> None:
        self._sql(
            f"DELETE FROM v_clean_prices WHERE price_date = DATE '{_d(day)}' "
            f"AND store_code = '{store}'"
        )


@pytest.fixture
def history(tmp_path: Path) -> History:
    return History(tmp_path / "history")


@pytest.fixture
def evo_session(tmp_path: Path):
    db = tmp_path / "evolution.sqlite"
    upgrade_evolution_schema(db)
    engine = create_evolution_engine(db)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _use_case(evo_session: Session) -> EvaluateBasketEvolutionUseCase:
    engine = create_engine("sqlite:///:memory:")
    PublicBase.metadata.create_all(engine)
    pub = Session(engine)
    return EvaluateBasketEvolutionUseCase(
        catalog_repo=SqlAlchemyCatalogRepository(pub),
        price_repo=SqlAlchemyPriceRepository(pub),
        evolution_repo=SqlAlchemyEvolutionRepository(evo_session),
        public_session=pub,
    )


def _update(evo_session: Session, history: History, **kwargs):
    kwargs.setdefault("only_new_dates", True)
    result = _use_case(evo_session).backfill_from_history(
        region="AR-U",
        history_reader=LocalHistoryReader(history.root),
        basket_specs=[SPEC],
        **kwargs,
    )
    assert result.is_success
    return result


def _rows(
    evo_session: Session, city: str = "Trelew"
) -> dict[int, EvolutionSummaryRecord]:
    rows = SqlAlchemyEvolutionRepository(evo_session).get_summaries(city=city)
    return {r.price_date.day: r for r in rows}


def test_absent_store_keeps_its_price_for_six_days(history, evo_session) -> None:
    history.price(1, "B", 100)
    for day in (1, 2, 7, 8):
        history.price(day, "A", 200)
    _update(evo_session, history)

    rows = _rows(evo_session)
    assert sorted(rows) == [1, 2, 7, 8]
    assert (rows[1].prices_count, rows[1].carried_prices_count) == (2, 0)
    assert (rows[2].prices_count, rows[2].carried_prices_count) == (2, 1)
    assert rows[7].total_min_price == 100  # sixth day after it was observed
    assert rows[8].total_min_price == 200  # expired
    assert (rows[8].prices_count, rows[8].carried_prices_count) == (1, 0)
    assert {r.price_method for r in rows.values()} == {CLEAN}


def test_newer_price_replaces_carried_one(history, evo_session) -> None:
    history.price(1, "A", 100)
    history.price(2, "A", 150)
    _update(evo_session, history)
    assert _rows(evo_session)[2].total_max_price == 150


def test_range_start_still_sees_earlier_prices(history, evo_session) -> None:
    history.price(1, "B", 100)
    history.price(3, "A", 200)
    _update(evo_session, history, only_new_dates=False, since=_d(3))
    rows = _rows(evo_session)
    assert sorted(rows) == [3]
    assert rows[3].total_min_price == 100


def test_unpriced_city_and_unpriced_day_are_recorded(history, evo_session) -> None:
    history.price(1, "A", 100)
    history.price(20, "A", 999, ean="other")
    _update(evo_session, history)
    assert _rows(evo_session)[20].total_min_price is None
    esquel = _rows(evo_session, "Esquel")
    assert sorted(esquel) == [1, 20]
    assert esquel[1].matched_items_count == 0


def test_update_catches_up_every_missed_day(history, evo_session) -> None:
    history.price(1, "A", 100)
    _update(evo_session, history)
    for day in (2, 3, 4):
        history.price(day, "A", 100 + day)
    assert _update(evo_session, history).is_success
    assert sorted(_rows(evo_session)) == [1, 2, 3, 4]

    again = _update(evo_session, history)
    assert again.run_id is None  # nothing new: no work, no database write
    assert again.baskets_skipped == 1


def test_update_revises_outlier_recognized_later(history, evo_session) -> None:
    history.price(1, "A", 100)
    history.price(2, "A", 900)
    _update(evo_session, history)
    assert _rows(evo_session)[2].total_min_price == 900

    history.drop(2, "A")
    history.price(2, "B", 110)
    history.price(3, "A", 100)
    _update(evo_session, history)
    assert _rows(evo_session)[2].total_min_price == 100


def test_update_leaves_rows_without_method_untouched(history, evo_session) -> None:
    for day in (1, 2):
        history.price(day, "A", 100)
    _update(evo_session, history)
    evo_session.execute(
        text(
            "UPDATE evolution_daily_summaries SET price_method = NULL, total_min_price = 7"
        )
    )
    evo_session.execute(
        text("DELETE FROM evolution_daily_summaries WHERE price_date = '2026-11-01'")
    )
    evo_session.commit()
    history.price(3, "A", 100)
    _update(evo_session, history)

    rows = _rows(evo_session)
    assert sorted(rows) == [2, 3]
    assert (rows[2].total_min_price, rows[2].price_method) == (7, None)
    assert rows[3].price_method == CLEAN

    _update(evo_session, history, only_new_dates=False)  # explicit full backfill
    assert {r.price_method for r in _rows(evo_session).values()} == {CLEAN}


def test_new_basket_history_is_optional(history, evo_session) -> None:
    for day in (1, 2):
        history.price(day, "A", 100)
    _update(evo_session, history, include_new_baskets=False)
    assert sorted(_rows(evo_session)) == [2]


def test_single_date_matches_backfill(history, evo_session) -> None:
    history.price(1, "B", 100)
    history.price(2, "A", 200)
    _update(evo_session, history)
    expected = _rows(evo_session)[2]
    result = _use_case(evo_session).execute(
        region="AR-U",
        cities=["Trelew"],
        basket_specs=[SPEC],
        history_reader=LocalHistoryReader(history.root),
    )
    assert result.price_date == _d(2)
    assert _rows(evo_session)[2] == expected


def test_summaries_readable_before_migration(tmp_path: Path) -> None:
    from alembic import command

    from sur_en_precios.adapters.database.evolution_db import build_alembic_config

    db = tmp_path / "old.sqlite"
    command.upgrade(build_alembic_config(db), "0002_slot_items")
    engine = create_evolution_engine(db)
    with Session(engine) as session:
        session.execute(
            text(
                "INSERT INTO evolution_baskets (id, basket_key, name, composition_hash, "
                "items_count, first_seen_at, last_seen_at) VALUES (1, 'b1', 'x', 'h', 1, "
                "'2026-11-01 00:00:00', '2026-11-01 00:00:00')"
            )
        )
        session.execute(
            text(
                "INSERT INTO evolution_daily_summaries (price_date, basket_id, region, city, "
                "composition_hash, requested_items_count, matched_items_count, "
                "active_stores_count, complete_stores_count, evaluated_at) VALUES "
                "('2026-11-01', 1, 'AR-U', 'Trelew', 'h', 1, 0, 0, 0, '2026-11-01 00:00:00')"
            )
        )
        session.commit()
        repo = SqlAlchemyEvolutionRepository(session)
        assert repo.get_summaries()[0].price_method is None
        assert repo.get_item_rows() == []
    engine.dispose()
    upgrade_evolution_schema(db)
    engine = create_evolution_engine(db)
    with Session(engine) as session:
        assert len(SqlAlchemyEvolutionRepository(session).get_summaries()) == 1
    engine.dispose()
