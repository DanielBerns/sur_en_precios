"""Database ORM adapters and models package (SQLAlchemy 2.0+)."""

from sur_en_precios.adapters.database.catalog_slots import (
    build_readonly_immutable_uri,
    resolve_active_public_db,
)

__all__ = [
    "build_readonly_immutable_uri",
    "resolve_active_public_db",
]
