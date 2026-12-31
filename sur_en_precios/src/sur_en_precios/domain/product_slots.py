"""Curated homogeneous product slots for cross-city strategy comparison and stockout fallback.

Prevents coarse taxonomy mismatches (e.g., substituting vinegar for sunflower oil
inside 'Aceites y Vinagres') by pairing strict include/exclude regexes with physical
unit and package-size guardrails.
"""

from __future__ import annotations

import logging
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Literal, Optional, Sequence, Tuple

import yaml

from sur_en_precios.domain.evolution import StorePriceObservation
from sur_en_precios.domain.normalizers import strip_accents

logger = logging.getLogger(__name__)

__all__ = [
    "ProductSlotSpec",
    "SlotPriceCandidate",
    "default_slots_path",
    "load_slots_yaml",
    "match_article_to_slot",
    "package_to_base_amount",
    "resolve_slot_line_observations",
]


def default_slots_path() -> Path:
    """Returns the bundled Chubut homogeneous product slots YAML path."""
    return (
        Path(__file__).resolve().parents[3] / "data" / "slots" / "chubut_slots_v1.yaml"
    )


@dataclass(frozen=True)
class ProductSlotSpec:
    """Specification of a homogeneous staple/fresh slot with optional fixed-EAN anchors."""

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
    leader_ean: str = ""
    leader_label: str = ""
    leader_qty: int = 1
    economy_ean: str = ""
    economy_label: str = ""
    economy_qty: int = 1
    leader_numerator: int = 1
    leader_denominator: int = 1
    economy_numerator: int = 1
    economy_denominator: int = 1
    slot_group: str = "almacen"
    is_fresh_variable_weight: bool = False

    @property
    def has_fixed_anchors(self) -> bool:
        """True when both leader and economy fixed EAN anchors are defined."""
        return bool(self.leader_ean and self.economy_ean)

    def compiled_includes(self) -> Tuple[re.Pattern[str], ...]:
        return tuple(re.compile(p, re.IGNORECASE) for p in self.include_patterns)

    def compiled_excludes(self) -> Tuple[re.Pattern[str], ...]:
        return tuple(re.compile(p, re.IGNORECASE) for p in self.exclude_patterns)


@dataclass(frozen=True)
class SlotPriceCandidate:
    """One store-level priced SKU candidate belonging to a ProductSlotSpec."""

    ean: str
    store_code: str
    store_label: str
    price: int
    unit_price: Optional[float]
    pkg_base_amount: Optional[float]
    price_date: Optional[date] = None


def package_to_base_amount(
    pkg_amount: Optional[float], pkg_unit: Optional[str]
) -> Tuple[Optional[float], Optional[str]]:
    """Converts ``(pkg_amount, pkg_unit)`` into canonical ``(amount, base_unit)``."""
    if pkg_amount is None or pkg_amount <= 0 or not pkg_unit:
        return None, None
    u = strip_accents(str(pkg_unit).strip().lower()).rstrip(".")
    if u in ("ml", "cc", "cm3", "cm", "mlt", "mi"):
        return pkg_amount / 1000.0, "L"
    if u in ("g", "gr", "grs", "grm", "gramo", "gramos"):
        return pkg_amount / 1000.0, "kg"
    if u in ("l", "lt", "ltr", "lts", "litro", "litros"):
        return float(pkg_amount), "L"
    if u in ("kg", "k", "kgs", "kgr", "kgm", "kilo", "kilos"):
        return float(pkg_amount), "kg"
    if u in (
        "u",
        "un",
        "und",
        "unid",
        "uni",
        "cu",
        "c/u",
        "unidad",
        "unidades",
        "ea",
        "pck",
        "cj",
    ):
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
            raise ValueError(
                f"Unsupported base_unit '{base_unit}' for slot '{slot_id}'"
            )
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
                include_patterns=tuple(
                    str(p) for p in item.get("include_patterns", [])
                ),
                exclude_patterns=tuple(
                    str(p) for p in item.get("exclude_patterns", [])
                ),
                leader_ean=str(item.get("leader_ean") or "").strip(),
                leader_label=str(item.get("leader_label") or "").strip(),
                leader_qty=int(item.get("leader_qty", 1) or 1),
                economy_ean=str(item.get("economy_ean") or "").strip(),
                economy_label=str(item.get("economy_label") or "").strip(),
                economy_qty=int(item.get("economy_qty", 1) or 1),
                leader_numerator=int(item.get("leader_numerator", 1) or 1),
                leader_denominator=int(item.get("leader_denominator", 1) or 1),
                economy_numerator=int(item.get("economy_numerator", 1) or 1),
                economy_denominator=int(item.get("economy_denominator", 1) or 1),
                slot_group=str(item.get("slot_group") or "almacen").strip(),
                is_fresh_variable_weight=bool(
                    item.get("is_fresh_variable_weight", False)
                ),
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
        if ean_clean and (
            (slot.leader_ean and ean_clean == slot.leader_ean)
            or (slot.economy_ean and ean_clean == slot.economy_ean)
        ):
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


def resolve_slot_line_observations(
    slot: ProductSlotSpec,
    candidates: Sequence[SlotPriceCandidate],
    *,
    target_quantity: Optional[float] = None,
    selection_policy: str = "cheapest_unit_price",
) -> Tuple[List[StorePriceObservation], Dict[str, str]]:
    """Resolves store-level SKU/PLU offers for a slot into parity-normalized line observations.

    Each store carrying at least one qualifying SKU inside ``[min_unit_price_ars,
    max_unit_price_ars]`` emits a single ``StorePriceObservation`` with synthetic
    key ``slot:<slot_id>`` priced at ``round(selected_unit_price * qty)``.

    Returns ``(observations, winning_ean_by_store_code)``.
    """
    qty = (
        target_quantity
        if (target_quantity is not None and target_quantity > 0)
        else slot.target_quantity
    )
    policy = (selection_policy or "cheapest_unit_price").strip().lower()
    slot_key = f"slot:{slot.slot_id}"

    by_store: Dict[str, List[Tuple[float, str, str, Optional[date]]]] = defaultdict(
        list
    )
    for cand in candidates:
        if cand.price <= 0:
            continue
        u_price = cand.unit_price
        if u_price is None or u_price <= 0:
            if cand.pkg_base_amount and cand.pkg_base_amount > 0:
                u_price = cand.price / cand.pkg_base_amount
            else:
                continue
        if not (slot.min_unit_price_ars <= u_price <= slot.max_unit_price_ars):
            continue
        by_store[cand.store_code].append(
            (float(u_price), cand.ean, cand.store_label, cand.price_date)
        )

    observations: List[StorePriceObservation] = []
    winning_eans: Dict[str, str] = {}

    for store_code, offers in sorted(by_store.items()):
        offers.sort(key=lambda x: (x[0], x[1]))
        chosen_uprice: float
        chosen_ean: str
        store_label = offers[0][2]
        chosen_date: Optional[date]

        if policy == "leader_fallback" and slot.leader_ean:
            leader_hit = next((o for o in offers if o[1] == slot.leader_ean), None)
            if leader_hit is not None:
                chosen_uprice, chosen_ean, store_label, chosen_date = leader_hit
            else:
                chosen_uprice, chosen_ean, store_label, chosen_date = offers[0]
        elif policy == "median_unit_price":
            chosen_uprice = float(statistics.median(o[0] for o in offers))
            mid_offer = min(offers, key=lambda o: (abs(o[0] - chosen_uprice), o[1]))
            chosen_ean = mid_offer[1]
            store_label = mid_offer[2]
            chosen_date = mid_offer[3]
        else:  # cheapest_unit_price
            chosen_uprice, chosen_ean, store_label, chosen_date = offers[0]

        line_price = round(chosen_uprice * qty)
        if line_price <= 0:
            continue
        observations.append(
            StorePriceObservation(
                ean=slot_key,
                store_code=store_code,
                store_label=store_label,
                price=line_price,
                price_date=chosen_date,
            )
        )
        winning_eans[store_code] = chosen_ean

    return observations, winning_eans
