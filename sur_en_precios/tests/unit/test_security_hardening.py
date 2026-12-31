"""Secrets, account deactivation, input validation and download retries."""

from __future__ import annotations

import asyncio
import stat
from pathlib import Path

import pytest
from flask.sessions import SecureCookieSessionInterface
from sqlalchemy import update

from sur_en_precios.adapters.harvester import (
    AiohttpScraperAdapter,
    TransientHarvestError,
)
from sur_en_precios.config import DEFAULT_SYNC_TOKEN
from sur_en_precios.domain.models_user import User
from sur_en_precios.domain.services import AuthService
from sur_en_precios.web.public_app.app import create_public_app
from sur_en_precios.web.public_app.database import (
    get_user_repository,
    get_user_session,
)
from sur_en_precios.web.public_app.security import resolve_secret_key

PUBLISHED_KEY = "sur_precios_public_secret_key_production_2026"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    app = create_public_app(workdir=tmp_path)
    app.config["CSRF_ENABLED"] = False
    with app.app_context(), get_user_session() as session:
        get_user_repository(session).create_user(
            username="jefa", password_hash=AuthService.hash_password("Clave-123")
        ).is_admin = True
        session.commit()
    return app


def _login(client):
    return client.post(
        "/auth/login", data={"username": "jefa", "password": "Clave-123"}
    )


def _deactivate(app) -> None:
    with app.app_context(), get_user_session() as session:
        session.execute(
            update(User).where(User.username == "jefa").values(is_active=False)
        )
        session.commit()


@pytest.mark.parametrize("env_key", [None, "", PUBLISHED_KEY])
def test_secret_key_is_generated_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_key: str | None
) -> None:
    monkeypatch.delenv("SECRET_KEY", raising=False)
    if env_key is not None:
        monkeypatch.setenv("SECRET_KEY", env_key)
    key = resolve_secret_key(tmp_path)
    assert len(key) > 60 and key != PUBLISHED_KEY
    assert resolve_secret_key(tmp_path) == key
    assert [p.name for p in tmp_path.iterdir()] == ["secret_key"]
    assert stat.S_IMODE((tmp_path / "secret_key").stat().st_mode) == 0o600


def test_secret_key_from_environment_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SECRET_KEY", "propia")
    assert resolve_secret_key(tmp_path) == "propia"
    assert list(tmp_path.iterdir()) == []


def test_cookie_signed_with_published_key_is_rejected(app) -> None:
    real_key, app.secret_key = app.secret_key, PUBLISHED_KEY
    serializer = SecureCookieSessionInterface().get_signing_serializer(app)
    assert serializer is not None
    forged = serializer.dumps({"user_id": 1, "is_admin": True})
    app.secret_key = real_key
    client = app.test_client()
    client.set_cookie("session", forged)
    assert client.get("/admin/users").status_code == 302


def test_deactivated_user_cannot_log_in(app) -> None:
    _deactivate(app)
    client = app.test_client()
    _login(client)
    assert client.get("/admin/users").status_code == 302


def test_deactivation_ends_open_session(app) -> None:
    client = app.test_client()
    _login(client)
    assert client.get("/admin/users").status_code == 200
    _deactivate(app)
    assert client.get("/admin/users").status_code == 302


def test_unknown_basket_redirects_to_admin_list(app) -> None:
    client = app.test_client()
    _login(client)
    response = client.get("/admin/baskets/no-existe")
    assert response.status_code == 302
    assert response.location.endswith("/admin/baskets")


def _set_token(app, token: str) -> dict[str, str]:
    app.config["APP_CONFIG"].get_sync_settings().api_token = token
    return {"Authorization": f"Bearer {token}"}


def test_published_sync_token_is_rejected(app) -> None:
    headers = _set_token(app, DEFAULT_SYNC_TOKEN)
    response = app.test_client().get("/api/admin/sync/status", headers=headers)
    assert response.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [{"expected_chunks": "x"}, {"expected_size_bytes": None}, ["lista"], "texto"],
)
def test_malformed_sync_start_is_a_client_error(app, payload) -> None:
    headers = _set_token(app, "propio")
    response = app.test_client().post(
        "/api/admin/sync/start", json=payload, headers=headers
    )
    assert response.status_code == 400


def _scraper(outcomes: list[object], attempts: int = 3) -> AiohttpScraperAdapter:
    scraper = AiohttpScraperAdapter(
        "https://example.invalid", max_attempts=attempts, retry_wait_seconds=0
    )

    async def fetch(url: str) -> str:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return str(outcome)

    scraper._fetch_webpage_once = fetch  # type: ignore[method-assign]
    return scraper


def test_portal_timeouts_are_retried() -> None:
    outcomes: list[object] = [
        TransientHarvestError("t"),
        TransientHarvestError("t"),
        "ok",
    ]
    assert asyncio.run(_scraper(outcomes).fetch_webpage()) == "ok"


def test_retries_are_bounded_and_skip_permanent_errors() -> None:
    outcomes: list[object] = [TransientHarvestError("t")] * 5
    with pytest.raises(TransientHarvestError):
        asyncio.run(_scraper(outcomes).fetch_webpage())
    assert len(outcomes) == 2

    outcomes = [RuntimeError("404"), "ok"]
    with pytest.raises(RuntimeError, match="404"):
        asyncio.run(_scraper(outcomes).fetch_webpage())
    assert outcomes == ["ok"]
