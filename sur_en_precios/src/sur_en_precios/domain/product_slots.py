"""Curated homogeneous product slots for cross-city strategy comparison and stockout fallback.

Prevents coarse taxonomy mismatches (e.g., substituting vinegar for sunflower oil
inside 'Aceites y Vinagres') by pairing strict include/exclude regexes with physical
unit and package-size guardrails.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Literal, Optional, Sequence, Tuple

import yaml

from sur_en_precios.domain.normalizers import strip_accents

logger = logging.getLogger(__name__)

__all__ = [
    "ProductSlotSpec",
    "load_slots_yaml",
    "match_article_to_slot",
    "package_to_base_amount",
]


@dataclass(frozen=True)
class ProductSlotSpec:
    """Specification of a single homogeneous staple slot with fixed-EAN anchors."""

    slot_id: str
    label_es: str
    target_quantity: float
    base_unit: Literal["kg", "L", "u"]
    min_pkg_base: float
    max_pkg_base: float
    min_unit_price_ars: float
    max_unit_price_ars: float
    is_storable: bool
    allowed_departments: Tuple[str, ...]
    include_patterns: Tuple[str, ...]
    exclude_patterns: Tuple[str, ...]
    leader_ean: str
    leader_label: str
    leader_qty: int
    economy_ean: str
    economy_label: str
    economy_qty: int
    leader_numerator: int = 1
    leader_denominator: int = 1
    economy_numerator: int = 1
    economy_denominator: int = 1

    def compiled_includes(self) -> Tuple[re.Pattern[str], ...]:
        return tuple(re.compile(p, re.IGNORECASE) for p in self.include_patterns)

    def compiled_excludes(self) -> Tuple[re.Pattern[str], ...]:
        return tuple(re.compile(p, re.IGNORECASE) for p in self.exclude_patterns)


def package_to_base_amount(
    pkg_amount: Optional[float], pkg_unit: Optional[str]
) -> Tuple[Optional[float], Optional[str]]:
    """Converts ``(pkg_amount, pkg_unit)`` into canonical ``(amount, base_unit)``."""
    if pkg_amount is None or pkg_amount <= 0 or not pkg_unit:
        return None, None
    u = strip_accents(str(pkg_unit).strip().lower()).rstrip(".")
    if u in ("ml", "cc", "cm3", "cm"):
        return pkg_amount / 1000.0, "L"
    if u in ("g", "gr", "grm", "gramo", "gramos"):
        return pkg_amount / 1000.0, "kg"
    if u in ("l", "lt", "ltr", "litro", "litros"):
        return float(pkg_amount), "L"
    if u in ("kg", "kgr", "kilo", "kilos"):
        return float(pkg_amount), "kg"
    if u in ("u", "un", "uni", "cu", "c/u", "unidad", "unidades"):
        return float(pkg_amount), "u"
    return None, None


def load_slots_yaml(path: Path) -> List[ProductSlotSpec]:
    """Loads and validates curated product slots from a YAML specification file."""
    resolved = path.expanduser().resolve()
    raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("slots"), list):
        raise ValueError(f"Invalid slots YAML structure in {resolved}")

    slots: List[ProductSlotSpec] = []
    seen_ids: set[str] = set()
    for item in raw["slots"]:
        slot_id = str(item["slot_id"]).strip()
        if not slot_id or slot_id in seen_ids:
            raise ValueError(f"Duplicate or empty slot_id '{slot_id}' in {resolved}")
        seen_ids.add(slot_id)
        base_unit = str(item["base_unit"]).strip()
        if base_unit not in ("kg", "L", "u"):
            raise ValueError(f"Unsupported base_unit '{base_unit}' for slot '{slot_id}'")
        slots.append(
            ProductSlotSpec(
                slot_id=slot_id,
                label_es=str(item["label_es"]).strip(),
                target_quantity=float(item["target_quantity"]),
                base_unit=base_unit,  # type: ignore[arg-type]
                min_pkg_base=float(item["min_pkg_base"]),
                max_pkg_base=float(item["max_pkg_base"]),
                min_unit_price_ars=float(item["min_unit_price_ars"]),
                max_unit_price_ars=float(item["max_unit_price_ars"]),
                is_storable=bool(item["is_storable"]),
                allowed_departments=tuple(
                    strip_accents(str(d)).lower()
                    for d in item.get("allowed_departments", [])
                ),
                include_patterns=tuple(str(p) for p in item.get("include_patterns", [])),
                exclude_patterns=tuple(str(p) for p in item.get("exclude_patterns", [])),
                leader_ean=str(item["leader_ean"]).strip(),
                leader_label=str(item["leader_label"]).strip(),
                leader_qty=int(item["leader_qty"]),
                economy_ean=str(item["economy_ean"]).strip(),
                economy_label=str(item["economy_label"]).strip(),
                economy_qty=int(item["economy_qty"]),
                leader_numerator=int(item.get("leader_numerator", 1)),
                leader_denominator=int(item.get("leader_denominator", 1)),
                economy_numerator=int(item.get("economy_numerator", 1)),
                economy_denominator=int(item.get("economy_denominator", 1)),
            )
        )
    return slots


def match_article_to_slot(
    slots: Sequence[ProductSlotSpec],
    *,
    ean: str,
    name: str,
    clean_description: str,
    brand_name: str,
    department: str,
    package_amount: Optional[float],
    package_unit: Optional[str],
    compiled_cache: Optional[
        Dict[str, Tuple[Tuple[re.Pattern[str], ...], Tuple[re.Pattern[str], ...]]]
    ] = None,
) -> Optional[ProductSlotSpec]:
    """Maps a cleaned article to at most one homogeneous product slot.

    Fixed anchor EANs always match their declared slot; other articles must satisfy
    department, physical unit/size bounds, and all include/exclude patterns.
    """
    ean_clean = ean.strip()
    for slot in slots:
        if ean_clean in (slot.leader_ean, slot.economy_ean):
            return slot

    base_amt, base_unit = package_to_base_amount(package_amount, package_unit)
    if base_amt is None or base_unit is None:
        return None

    dept_norm = strip_accents(department or "").lower()
    text_norm = strip_accents(f"{name} {clean_description} {brand_name}").lower()

    for slot in slots:
        if base_unit != slot.base_unit:
            continue
        if not (slot.min_pkg_base <= base_amt <= slot.max_pkg_base):
            continue
        if slot.allowed_departments and dept_norm not in slot.allowed_departments:
            continue

        if compiled_cache is not None and slot.slot_id in compiled_cache:
            inc_res, exc_res = compiled_cache[slot.slot_id]
        else:
            inc_res = slot.compiled_includes()
            exc_res = slot.compiled_excludes()
            if compiled_cache is not None:
                compiled_cache[slot.slot_id] = (inc_res, exc_res)

        if inc_res and not all(rx.search(text_norm) for rx in inc_res):
            continue
        if exc_res and any(rx.search(text_norm) for rx in exc_res):
            continue
        return slot
    return None
