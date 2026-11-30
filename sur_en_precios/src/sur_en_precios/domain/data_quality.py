"""Pure domain rules for SEPA data quality gating, promo classification, and Chubut city tiers.

All functions in this module are deterministic, framework-free, and unit-testable.
"""

from __future__ import annotations

import logging
import math
import re
import statistics
from dataclasses import dataclass
from datetime import date
from typing import Dict, Literal, Mapping, Optional, Sequence, Tuple

from sur_en_precios.domain.normalizers import strip_accents

logger = logging.getLogger(__name__)

__all__ = [
    "CHUBUT_CITY_METADATA",
    "COMMUTER_CORRIDORS",
    "DQ_BOUNCE_BACK_OUTLIER",
    "DQ_CLEAN",
    "DQ_CROSS_STORE_OUTLIER",
    "DQ_INVALID_UNIT_PRICE",
    "DQ_PROMO_ANOMALY",
    "CityTierInfo",
    "CommuterCorridor",
    "PromoType",
    "classify_promo",
    "detect_bounce_back_outliers",
    "detect_cross_store_outliers",
    "haversine_km",
    "normalize_unit_price",
]

# Bitmask flags stored in `dq_flags`
DQ_CLEAN: int = 0
DQ_CROSS_STORE_OUTLIER: int = 1
DQ_BOUNCE_BACK_OUTLIER: int = 2
DQ_INVALID_UNIT_PRICE: int = 4
DQ_PROMO_ANOMALY: int = 8

PromoType = Literal[
    "none",
    "unconditional",
    "multi_unit_conditional",
    "payment_restricted",
    "other",
]

_MULTI_UNIT_RE = re.compile(
    r"(?:llevando\s+\d+|2da\s+unidad|segunda\s+unidad|3ra\s+unidad|tercera\s+unidad|"
    r"\b\d+\s*x\s*\d+\b|a\s+partir\s+de\s+\d+|comprando\s+\d+|"
    r"por\s+\d+\s+u(?:nid)?|\bx\s*\d+\s*u(?:nid)?\b|unidad(?:es)?\s+al\s+\d+%)",
    re.IGNORECASE,
)

_ANY_PAYMENT_RE = re.compile(
    r"cualquier\s+medio\s+de\s+pago|todos\s+los\s+medios\s+de\s+pago",
    re.IGNORECASE,
)

_PAYMENT_RESTRICTED_RE = re.compile(
    r"(?:tarjeta|banco|\bmodo\b|mercado\s*pago|\bbna\b|macro|galicia|santander|"
    r"nacion|patagonia|provincia|\bvisa\b|mastercard|cabal|amex|mi\s+carrefour|"
    r"la\s+anonima\s+plus|club\s+la\s+nacion|clar[oi]\s+pay|socios|jubilad|anses|"
    r"cuenta\s+dni|billetera|exclusivo\s+online|app\s+)",
    re.IGNORECASE,
)

_UNCONDITIONAL_RE = re.compile(
    r"(?:cualquier\s+medio\s+de\s+pago|promo\s+[a-z0-9]+\s+valida|"
    r"vigencia\s+desde|hasta\s+agotar\s+stock|precio\s+especial|"
    r"oferta|descuento|ahorro|oportunidad|rebaja)",
    re.IGNORECASE,
)


def classify_promo(
    promo_price: Optional[float],
    list_price: float,
    legend: Optional[str],
) -> Tuple[Optional[float], PromoType, int]:
    """Validates and classifies a raw SEPA promo price and legend.

    Returns ``(clean_promo_price, promo_type, dq_flag_bits)``.
    Promos with non-positive prices are ignored; promos with
    ``promo_price >= list_price`` are rejected and flagged with ``DQ_PROMO_ANOMALY``.
    """
    if promo_price is None or math.isnan(promo_price) or promo_price <= 0:
        return None, "none", DQ_CLEAN

    if list_price <= 0 or promo_price >= list_price:
        return None, "none", DQ_PROMO_ANOMALY

    clean_legend = strip_accents((legend or "").strip()).lower()
    if not clean_legend:
        return round(promo_price, 2), "unconditional", DQ_CLEAN

    if _MULTI_UNIT_RE.search(clean_legend):
        return round(promo_price, 2), "multi_unit_conditional", DQ_CLEAN

    if not _ANY_PAYMENT_RE.search(clean_legend) and _PAYMENT_RESTRICTED_RE.search(
        clean_legend
    ):
        return round(promo_price, 2), "payment_restricted", DQ_CLEAN

    if _UNCONDITIONAL_RE.search(clean_legend):
        return round(promo_price, 2), "unconditional", DQ_CLEAN

    return round(promo_price, 2), "other", DQ_CLEAN


def normalize_unit_price(
    price: float,
    pkg_amount: Optional[float],
    pkg_unit: Optional[str],
) -> Tuple[Optional[float], Optional[str]]:
    """Computes normalized unit price in ARS per ``kg``, ``L``, or ``u``.

    Handles raw SEPA unit variants including ``cm3``, ``cc``, ``kgr``, ``grm``, ``cu``.
    """
    if (
        price <= 0
        or pkg_amount is None
        or math.isnan(pkg_amount)
        or pkg_amount <= 0
        or not pkg_unit
    ):
        return None, None

    unit = strip_accents(str(pkg_unit).strip().lower()).rstrip(".")
    if unit in ("ml", "cc", "cm3", "cm"):
        base_amt = pkg_amount / 1000.0
        return (round(price / base_amt, 2), "L") if base_amt > 0 else (None, None)
    if unit in ("g", "gr", "grm", "gramo", "gramos"):
        base_amt = pkg_amount / 1000.0
        return (round(price / base_amt, 2), "kg") if base_amt > 0 else (None, None)
    if unit in ("l", "lt", "ltr", "litro", "litros"):
        return round(price / pkg_amount, 2), "L"
    if unit in ("kg", "kgr", "kilo", "kilos"):
        return round(price / pkg_amount, 2), "kg"
    if unit in ("u", "un", "uni", "cu", "c/u", "unidad", "unidades"):
        return round(price / pkg_amount, 2), "u"
    return None, None


def detect_cross_store_outliers(
    prices_by_store: Mapping[str, float],
    *,
    min_stores: int = 3,
    max_ratio: float = 3.0,
    min_ratio: float = 1.0 / 3.0,
) -> Dict[str, Tuple[float, float]]:
    """Detects extreme single-store price anomalies relative to the city median.

    Returns ``{store_code: (city_median, ratio)}`` for stores violating bounds.
    """
    valid = {s: p for s, p in prices_by_store.items() if p > 0}
    if len(valid) < min_stores:
        return {}
    med = statistics.median(valid.values())
    if med <= 0:
        return {}
    flagged: Dict[str, Tuple[float, float]] = {}
    for store_code, price in valid.items():
        ratio = price / med
        if ratio > max_ratio or ratio < min_ratio:
            flagged[store_code] = (med, round(ratio, 4))
    return flagged


def detect_bounce_back_outliers(
    series: Sequence[Tuple[date, float]],
    *,
    spike_ratio: float = 2.0,
    revert_tol: float = 0.10,
    max_gap_days: int = 3,
) -> list[Tuple[date, float, float, float]]:
    """Detects temporary single-day loading errors that spike and quickly revert.

    Args:
        series: Chronologically ordered ``(price_date, price)`` observations for one
            ``(store_code, ean)``.
        spike_ratio: Minimum upward jump ratio (or inverse downward ratio) vs. ``t-1``.
        revert_tol: Maximum relative distance from ``P_{t-1}`` at ``t+1`` or ``t+2``
            to classify the spike as a transient data-entry error.
        max_gap_days: Maximum calendar gap allowed between adjacent points.

    Returns:
        List of ``(flagged_date, observed_price, baseline_price, ratio)``.
    """
    ordered = sorted((d, p) for d, p in series if p > 0)
    n = len(ordered)
    if n < 3:
        return []

    flagged: list[Tuple[date, float, float, float]] = []
    for i in range(1, n - 1):
        d_prev, p_prev = ordered[i - 1]
        d_curr, p_curr = ordered[i]
        if (d_curr - d_prev).days > max_gap_days:
            continue
        ratio = p_curr / p_prev
        if not (ratio >= spike_ratio or ratio <= (1.0 / spike_ratio)):
            continue

        # Check t+1 and optional t+2 for reversion near p_prev
        reverted = False
        for j in (i + 1, i + 2):
            if j >= n:
                break
            d_next, p_next = ordered[j]
            if (d_next - d_curr).days > max_gap_days:
                break
            if abs(p_next - p_prev) / p_prev <= revert_tol:
                reverted = True
                break
        if reverted:
            flagged.append((d_curr, p_curr, p_prev, round(ratio, 4)))
    return flagged


def haversine_km(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    r_earth = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    )
    return 2.0 * r_earth * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


@dataclass(frozen=True)
class CityTierInfo:
    """Geographic and market-structure classification for a Chubut locality."""

    city: str
    tier: Literal["Tier 1", "Tier 2a", "Tier 2b", "Tier 2c"]
    tier_label_es: str
    zone_es: str
    is_multi_chain: bool
    hub_city: Optional[str] = None
    approx_road_km_to_hub: Optional[float] = None
    notes_es: str = ""


@dataclass(frozen=True)
class CommuterCorridor:
    """Configured inter-urban shopping arbitrage pair."""

    origin_city: str
    hub_city: str
    corridor_type: Literal["multi_chain_arbitrage", "assortment_only"]
    one_way_road_km: float
    default_bus_roundtrip_ars: int
    default_fuel_roundtrip_ars: int
    notes_es: str = ""


CHUBUT_CITY_METADATA: Dict[str, CityTierInfo] = {
    "Comodoro Rivadavia": CityTierInfo(
        city="Comodoro Rivadavia",
        tier="Tier 1",
        tier_label_es="Nivel 1 — Hub multicanal competitivo",
        zone_es="Corredor Sur / Golfo San Jorge",
        is_multi_chain=True,
    ),
    "Puerto Madryn": CityTierInfo(
        city="Puerto Madryn",
        tier="Tier 1",
        tier_label_es="Nivel 1 — Hub multicanal competitivo",
        zone_es="Corredor Costero / VIRCH-Norte",
        is_multi_chain=True,
    ),
    "Trelew": CityTierInfo(
        city="Trelew",
        tier="Tier 1",
        tier_label_es="Nivel 1 — Hub multicanal competitivo",
        zone_es="VIRCH (Valle Inferior del Río Chubut)",
        is_multi_chain=True,
    ),
    "Rada Tilly": CityTierInfo(
        city="Rada Tilly",
        tier="Tier 1",
        tier_label_es="Nivel 1 — Multicanal acotado (2 cadenas) + corredor a Comodoro",
        zone_es="Corredor Sur / Golfo San Jorge",
        is_multi_chain=True,
        hub_city="Comodoro Rivadavia",
        approx_road_km_to_hub=14.0,
    ),
    "Rawson": CityTierInfo(
        city="Rawson",
        tier="Tier 2a",
        tier_label_es="Nivel 2a — Monocadena SEPA con corredor conmutador corto",
        zone_es="VIRCH (Valle Inferior del Río Chubut)",
        is_multi_chain=False,
        hub_city="Trelew",
        approx_road_km_to_hub=18.0,
    ),
    "Playa Unión": CityTierInfo(
        city="Playa Unión",
        tier="Tier 2a",
        tier_label_es="Nivel 2a — Monocadena SEPA con corredor conmutador corto",
        zone_es="VIRCH (Valle Inferior del Río Chubut)",
        is_multi_chain=False,
        hub_city="Trelew",
        approx_road_km_to_hub=24.0,
    ),
    "Gaiman": CityTierInfo(
        city="Gaiman",
        tier="Tier 2a",
        tier_label_es="Nivel 2a — Monocadena SEPA con corredor conmutador corto",
        zone_es="VIRCH (Valle Inferior del Río Chubut)",
        is_multi_chain=False,
        hub_city="Trelew",
        approx_road_km_to_hub=16.0,
    ),
    "Esquel": CityTierInfo(
        city="Esquel",
        tier="Tier 2b",
        tier_label_es="Nivel 2b — Clúster cordillerano monocadena (3 sucursales La Anónima)",
        zone_es="Cordillera",
        is_multi_chain=False,
        notes_es="Tres sucursales de La Anónima; permite testear uniform pricing intrarred pero no competencia intercadena.",
    ),
    "Trevelin": CityTierInfo(
        city="Trevelin",
        tier="Tier 2b",
        tier_label_es="Nivel 2b — Clúster cordillerano monocadena (acceso a surtido en Esquel)",
        zone_es="Cordillera",
        is_multi_chain=False,
        hub_city="Esquel",
        approx_road_km_to_hub=22.0,
        notes_es="Tanto Trevelin como Esquel operan únicamente La Anónima en SEPA; el contraste evalúa surtido y quiebres de stock.",
    ),
    "Sarmiento": CityTierInfo(
        city="Sarmiento",
        tier="Tier 2c",
        tier_label_es="Nivel 2c — Localidad monocadena aislada",
        zone_es="Interior / Meseta Sur",
        is_multi_chain=False,
        notes_es="A ~155 km de Comodoro Rivadavia; mercado formal aislado sin arbitraje cotidiano factible.",
    ),
    "Lago Puelo": CityTierInfo(
        city="Lago Puelo",
        tier="Tier 2c",
        tier_label_es="Nivel 2c — Localidad cordillerana monocadena (frontera interprovincial)",
        zone_es="Comarca Andina / Cordillera Norte",
        is_multi_chain=False,
        notes_es="A ~155 km de Esquel y contigua a El Bolsón (Río Negro, AR-R, fuera del alcance AR-U).",
    ),
}

COMMUTER_CORRIDORS: Tuple[CommuterCorridor, ...] = (
    CommuterCorridor(
        origin_city="Rawson",
        hub_city="Trelew",
        corridor_type="multi_chain_arbitrage",
        one_way_road_km=18.0,
        default_bus_roundtrip_ars=3000,
        default_fuel_roundtrip_ars=4200,
        notes_es="Corredor interurbano RN 25 (36 km ida y vuelta). Costo de referencia configurable.",
    ),
    CommuterCorridor(
        origin_city="Playa Unión",
        hub_city="Trelew",
        corridor_type="multi_chain_arbitrage",
        one_way_road_km=24.0,
        default_bus_roundtrip_ars=3600,
        default_fuel_roundtrip_ars=5600,
        notes_es="Corredor costero-valle (48 km ida y vuelta). Costo de referencia configurable.",
    ),
    CommuterCorridor(
        origin_city="Gaiman",
        hub_city="Trelew",
        corridor_type="multi_chain_arbitrage",
        one_way_road_km=16.0,
        default_bus_roundtrip_ars=2800,
        default_fuel_roundtrip_ars=3700,
        notes_es="Corredor VIRCH oeste (32 km ida y vuelta). Costo de referencia configurable.",
    ),
    CommuterCorridor(
        origin_city="Rada Tilly",
        hub_city="Comodoro Rivadavia",
        corridor_type="multi_chain_arbitrage",
        one_way_road_km=14.0,
        default_bus_roundtrip_ars=2600,
        default_fuel_roundtrip_ars=3300,
        notes_es="Corredor sur RN 3 (28 km ida y vuelta); Rada Tilly cuenta además con 2 cadenas locales.",
    ),
    CommuterCorridor(
        origin_city="Trevelin",
        hub_city="Esquel",
        corridor_type="assortment_only",
        one_way_road_km=22.0,
        default_bus_roundtrip_ars=3200,
        default_fuel_roundtrip_ars=5100,
        notes_es="Par monocadena (ambas con La Anónima en SEPA): mide resiliencia de surtido y quiebres de stock.",
    ),
)
