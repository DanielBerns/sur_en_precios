"""Backward-compatibility re-export of Red/Green catalog slot helpers.

Canonical implementation lives in ``sur_en_precios.adapters.database.catalog_slots``
so non-web driving adapters (such as the MCP server) can reuse slot resolution
without depending on the Flask web layer.
"""

from __future__ import annotations

from sur_en_precios.adapters.database.catalog_slots import (
    _STATE_CACHE,
    SLOT_GREEN,
    SLOT_RED,
    SQLITE_MAGIC_HEADER,
    VALID_SLOTS,
    CatalogState,
    SlotMetadata,
    SlotName,
    activate_slot,
    build_readonly_immutable_uri,
    choose_target_slot,
    cleanup_orphan_nfs_files,
    compute_file_sha256,
    get_catalog_meta_path,
    get_catalog_state_path,
    get_slot_db_path,
    get_slots_diagnostics,
    has_populated_active_catalog,
    load_catalog_state,
    resolve_active_public_db,
    rollback_slot,
    safe_remove_sqlite_files,
    save_catalog_state,
    validate_candidate_sqlite,
)

__all__ = [
    "_STATE_CACHE",
    "SLOT_GREEN",
    "SLOT_RED",
    "SQLITE_MAGIC_HEADER",
    "VALID_SLOTS",
    "CatalogState",
    "SlotMetadata",
    "SlotName",
    "activate_slot",
    "build_readonly_immutable_uri",
    "choose_target_slot",
    "cleanup_orphan_nfs_files",
    "compute_file_sha256",
    "get_catalog_meta_path",
    "get_catalog_state_path",
    "get_slot_db_path",
    "get_slots_diagnostics",
    "has_populated_active_catalog",
    "load_catalog_state",
    "resolve_active_public_db",
    "rollback_slot",
    "safe_remove_sqlite_files",
    "save_catalog_state",
    "validate_candidate_sqlite",
]
