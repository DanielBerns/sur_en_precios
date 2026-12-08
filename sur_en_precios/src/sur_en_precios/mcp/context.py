"""Read-only database session provider for the Sur en Precios MCP adapter.

Automatically follows Red/Green catalog slot cutovers and daily SQLite file
replacements without holding write locks or mutating any database on disk.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from sur_en_precios.adapters.database.catalog_slots import (
    VALID_SLOTS,
    SlotName,
    build_readonly_immutable_uri,
    resolve_active_public_db,
)
from sur_en_precios.adapters.history_reader import LocalHistoryReader
from sur_en_precios.config import Config, read_config
from sur_en_precios.domain.product_slots import (
    ProductSlotSpec,
    default_slots_path,
    load_slots_yaml,
)

logger = logging.getLogger(__name__)

__all__ = ["McpDataContext", "build_readonly_sqlite_engine"]


def build_readonly_sqlite_engine(db_path: Path, *, immutable: bool = False) -> Engine:
    """Creates a strictly read-only NullPool SQLAlchemy engine for a SQLite file."""
    resolved = Path(db_path).expanduser().resolve()
    uri = (
        build_readonly_immutable_uri(resolved)
        if immutable
        else f"{resolved.as_uri()}?mode=ro"
    )

    def _connect_readonly() -> sqlite3.Connection:
        return sqlite3.connect(
            uri,
            uri=True,
            timeout=30.0,
            check_same_thread=False,
        )

    return create_engine(
        "sqlite://",
        creator=_connect_readonly,
        poolclass=NullPool,
    )


class McpDataContext:
    """Manages read-only SQLite sessions for public, user, and evolution databases."""

    def __init__(self, config: Config) -> None:
        self._config = config

        self._public_bound_key: tuple[Path, SlotName | None, int, int] | None = None
        self._public_engine: Engine | None = None
        self._public_session_factory: sessionmaker[Session] | None = None

        self._user_bound_key: tuple[Path, int] | None = None
        self._user_engine: Engine | None = None
        self._user_session_factory: sessionmaker[Session] | None = None

        self._evolution_bound_key: tuple[Path, int] | None = None
        self._evolution_engine: Engine | None = None
        self._evolution_session_factory: sessionmaker[Session] | None = None

        self._slots_cache_key: tuple[Path, int] | None = None
        self._slots_cache: list[ProductSlotSpec] | None = None

    @classmethod
    def from_workdir(cls, workdir: Path | None = None) -> McpDataContext:
        """Loads Config from explicit workdir, WORKING_DIRECTORY, or default path."""
        resolved = Path(workdir).expanduser().resolve() if workdir is not None else None
        config = read_config(workdir_override=resolved, should_create_override=False)
        return cls(config)

    @property
    def config(self) -> Config:
        return self._config

    def get_public_db_info(self) -> tuple[Path, SlotName | None, bool]:
        """Returns (active_path, active_slot, is_populated) for the public catalog."""
        active_path, active_slot = resolve_active_public_db(self._config)
        is_populated = active_path.exists() and active_path.stat().st_size > 0
        return active_path, active_slot, is_populated

    @property
    def has_public_db(self) -> bool:
        _, _, is_populated = self.get_public_db_info()
        return is_populated

    @property
    def has_user_db(self) -> bool:
        db_path = self._config.get_user_db_path()
        return db_path.exists() and db_path.stat().st_size > 0

    @property
    def has_evolution_db(self) -> bool:
        db_path = self._config.get_evolution_db_path()
        return db_path.exists() and db_path.stat().st_size > 0

    @property
    def history_dir(self) -> Path:
        return (
            self._config.workdir / self._config.settings.history.history_dir
        ).resolve()

    @property
    def raw_dir(self) -> Path:
        return (
            self._config.workdir / self._config.settings.scraper.raw_storage_dir
        ).resolve()

    @property
    def baskets_dir(self) -> Path:
        return (
            self._config.workdir / self._config.settings.evolution.baskets_dir
        ).resolve()

    @property
    def has_history_db(self) -> bool:
        return LocalHistoryReader(self.history_dir).is_available

    def get_history_reader(self) -> LocalHistoryReader:
        """Returns a strictly read-only LocalHistoryReader for DuckDB/Parquet history."""
        return LocalHistoryReader(self.history_dir)

    @property
    def slots_path(self) -> Path:
        """Resolves the active Product Slots YAML (workdir override or package default)."""
        workdir_override = (
            self._config.workdir / "data" / "slots" / "chubut_slots_v1.yaml"
        )
        if workdir_override.is_file():
            return workdir_override.resolve()
        return default_slots_path()

    def load_slots(self) -> list[ProductSlotSpec]:
        """Loads and caches ProductSlotSpec definitions, refreshing if file mtime changes."""
        path = self.slots_path
        if not path.is_file():
            return []
        mtime_ns = path.stat().st_mtime_ns
        key = (path, mtime_ns)
        if self._slots_cache_key == key and self._slots_cache is not None:
            return list(self._slots_cache)
        loaded = load_slots_yaml(path)
        self._slots_cache_key = key
        self._slots_cache = loaded
        return list(loaded)

    def _ensure_public_session_factory(self) -> sessionmaker[Session]:
        active_path, active_slot, is_populated = self.get_public_db_info()
        if not is_populated:
            raise FileNotFoundError(
                f"Public catalog database not found or empty at '{active_path}'. "
                "Run the ETL pipeline or pass the correct --workdir."
            )

        stat = active_path.stat()
        desired_key = (active_path, active_slot, stat.st_ino, stat.st_mtime_ns)
        if (
            self._public_bound_key == desired_key
            and self._public_session_factory is not None
        ):
            return self._public_session_factory

        if self._public_engine is not None:
            self._public_engine.dispose()

        is_slot = active_slot in VALID_SLOTS
        engine = build_readonly_sqlite_engine(active_path, immutable=is_slot)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        if self._public_bound_key is not None:
            logger.info(
                "MCP context rebound public catalog engine",
                extra={"file": active_path.name, "slot": active_slot or "legacy"},
            )

        self._public_engine = engine
        self._public_session_factory = factory
        self._public_bound_key = desired_key
        return factory

    def _ensure_user_session_factory(self) -> sessionmaker[Session]:
        db_path = self._config.get_user_db_path()
        if not db_path.exists() or db_path.stat().st_size == 0:
            raise FileNotFoundError(f"User database not found or empty at '{db_path}'.")

        stat = db_path.stat()
        desired_key = (db_path, stat.st_ino)
        if (
            self._user_bound_key == desired_key
            and self._user_session_factory is not None
        ):
            return self._user_session_factory

        if self._user_engine is not None:
            self._user_engine.dispose()

        engine = build_readonly_sqlite_engine(db_path, immutable=False)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        self._user_engine = engine
        self._user_session_factory = factory
        self._user_bound_key = desired_key
        return factory

    def _ensure_evolution_session_factory(self) -> sessionmaker[Session]:
        db_path = self._config.get_evolution_db_path()
        if not db_path.exists() or db_path.stat().st_size == 0:
            raise FileNotFoundError(
                f"Evolution database not found or empty at '{db_path}'. "
                "Run 'sur_en_precios.tools.run_basket_evolution' to populate it."
            )

        stat = db_path.stat()
        desired_key = (db_path, stat.st_ino)
        if (
            self._evolution_bound_key == desired_key
            and self._evolution_session_factory is not None
        ):
            return self._evolution_session_factory

        if self._evolution_engine is not None:
            self._evolution_engine.dispose()

        engine = build_readonly_sqlite_engine(db_path, immutable=False)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        self._evolution_engine = engine
        self._evolution_session_factory = factory
        self._evolution_bound_key = desired_key
        return factory

    @contextmanager
    def public_session(self) -> Generator[Session, None, None]:
        """Yields a read-only SQLAlchemy session for the active public catalog."""
        factory = self._ensure_public_session_factory()
        with factory() as session:
            yield session

    @contextmanager
    def user_session(self) -> Generator[Session, None, None]:
        """Yields a read-only SQLAlchemy session for user_data.sqlite."""
        factory = self._ensure_user_session_factory()
        with factory() as session:
            yield session

    @contextmanager
    def evolution_session(self) -> Generator[Session, None, None]:
        """Yields a read-only SQLAlchemy session for evolution.sqlite."""
        factory = self._ensure_evolution_session_factory()
        with factory() as session:
            yield session

    def close(self) -> None:
        """Disposes all open SQLAlchemy engines."""
        for engine in (
            self._public_engine,
            self._user_engine,
            self._evolution_engine,
        ):
            if engine is not None:
                engine.dispose()
        self._public_engine = None
        self._public_session_factory = None
        self._public_bound_key = None
        self._user_engine = None
        self._user_session_factory = None
        self._user_bound_key = None
        self._evolution_engine = None
        self._evolution_session_factory = None
        self._evolution_bound_key = None
