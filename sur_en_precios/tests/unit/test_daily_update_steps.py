"""Failure isolation in the daily update."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sur_en_precios.config import read_config
from sur_en_precios.domain.models_public import (
    Article,
    DailyPrice,
    PointOfSale,
    PublicBase,
)
from sur_en_precios.tools import extract_chubut_history, run_daily_update


@pytest.fixture
def daily(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Workdir with a catalog dated 2026-11-01 and every external step faked."""
    config = read_config(workdir_override=tmp_path, should_create_override=True)
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        config_file.read_text().replace("sync_to_web: false", "sync_to_web: true")
    )
    engine = create_engine(f"sqlite:///{config.get_public_db_path()}")
    PublicBase.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(PointOfSale(code="A", city="Trelew", province_code="AR-U"))
        session.add(Article(ean="1", name="x", clean_description="x"))
        session.flush()
        session.add(
            DailyPrice(date=date(2026, 11, 1), ean="1", store_code="A", price=10)
        )
        session.commit()
    engine.dispose()

    calls: list[str] = []
    failing: set[str] = set()

    def fake(name: str, result: Any = None):
        def run(*args: Any, **kwargs: Any) -> Any:
            calls.append(name)
            if name in failing:
                raise RuntimeError(f"{name} caido")
            return result

        return run

    def fake_async(name: str, result: Any):
        inner = fake(name, result)

        async def run(*args: Any, **kwargs: Any) -> Any:
            return inner()

        return run

    history_result = {"extracted_count": 0, "errors": []}
    for name, replacement in {
        "run_harvest": fake_async("harvest", {"new_count": 0, "extracted_files": []}),
        "sync_catalog_to_web": fake_async("sync", {"status": "SUCCESS"}),
        "run_etl_pipeline": fake("etl"),
        "_update_evolution": fake("evolution"),
    }.items():
        monkeypatch.setattr(run_daily_update, name, replacement)
    monkeypatch.setattr(
        extract_chubut_history, "extract_history", fake("history", history_result)
    )

    class Daily:
        workdir = tmp_path
        raw_dir = config.raw_dir

        def run(self) -> dict[str, Any]:
            calls.clear()
            return run_daily_update.run_daily_update_sync(workdir_override=tmp_path)

    d: Any = Daily()
    d.calls, d.failing, d.history_result = calls, failing, history_result
    return d


@pytest.mark.parametrize("broken", ["harvest", "sync", "history"])
def test_failed_step_does_not_stop_later_ones(daily, broken: str) -> None:
    daily.failing.add(broken)
    result = daily.run()
    assert daily.calls == ["harvest", "sync", "history", "evolution"]
    assert result["status"] == "ERROR"
    assert f"{broken} caido" in result["error_message"]


def test_etl_runs_until_catalog_reaches_latest_raw_date(
    daily, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        run_daily_update, "find_latest_raw_date", lambda _: date(2026, 11, 2)
    )
    daily.failing.add("etl")
    assert daily.run()["status"] == "ERROR"
    daily.failing.clear()
    assert daily.run()["status"] == "SUCCESS"
    assert "etl" in daily.calls  # retried although nothing new was downloaded

    monkeypatch.setattr(
        run_daily_update, "find_latest_raw_date", lambda _: date(2026, 11, 1)
    )
    daily.run()
    assert "etl" not in daily.calls


def test_history_extraction_errors_are_reported(daily) -> None:
    daily.history_result["errors"] = ["2026-11-02: zip corrupto"]
    result = daily.run()
    assert result["status"] == "ERROR"
    assert "2026-11-02: zip corrupto" in result["error_message"]
