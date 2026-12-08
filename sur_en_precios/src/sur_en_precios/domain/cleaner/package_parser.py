"""Package parsing and standardization utilities."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from sur_en_precios.domain.cleaner.text_utils import normalize_nfc

UNIT_CANONICAL_MAP = {
    "cc": "ml",
    "cm3": "ml",
    "ml": "ml",
    "mlt": "ml",
    "mi": "ml",
    "lt": "L",
    "ltr": "L",
    "lts": "L",
    "l": "L",
    "litro": "L",
    "litros": "L",
    "gr": "g",
    "g": "g",
    "grs": "g",
    "grm": "g",
    "gramo": "g",
    "gramos": "g",
    "kg": "kg",
    "k": "kg",
    "kgs": "kg",
    "kgr": "kg",
    "kgm": "kg",
    "kilo": "kg",
    "kilos": "kg",
    "un": "u",
    "u": "u",
    "und": "u",
    "unid": "u",
    "uni": "u",
    "unidad": "u",
    "unidades": "u",
    "ea": "u",
    "cu": "u",
    "c/u": "u",
    "pck": "u",
    "cj": "u",
    "mt": "m",
    "m": "m",
    "mts": "m",
    "metro": "m",
    "metros": "m",
}

_DESC_MASS_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(?:g|gr|grs|grm|gramos?)\.?\b", re.IGNORECASE
)
_DESC_VOL_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(?:ml|cc|cm3|mlt)\.?\b", re.IGNORECASE
)


def _repair_fractional_small_unit(
    amount: float, unit: str, raw_pkg: str, raw_description: str | None
) -> float:
    """Repairs SEPA fractional-kg/L artifacts like '.48 gr.' (480 g) or '.41 ml.' (410 ml).

    Some SEPA feeds report package weight/volume in fractional kg/L while stamping
    the unit column as 'gr.'/'ml.'/'cc.' (e.g. '480 Gr' -> '.48 gr.'). When the
    raw description explicitly states the integer gram/ml value matching
    ``round(desc_val / 1000, 2) == round(amount, 2)``, adopt the exact value.
    """
    if not (0.0 < amount < 1.0) or unit not in ("g", "ml"):
        return amount

    if raw_description:
        pattern = _DESC_MASS_RE if unit == "g" else _DESC_VOL_RE
        for m in pattern.finditer(normalize_nfc(raw_description)):
            try:
                desc_val = float(m.group(1).replace(",", "."))
            except ValueError:
                continue
            if (
                10.0 <= desc_val <= 5000.0
                and abs((desc_val / 1000.0) - amount) <= 0.015
            ):
                return desc_val

    if raw_pkg.lstrip().startswith("."):
        return round(amount * 1000.0, 4)

    return amount


@dataclass(frozen=True)
class PackageInfo:
    """Structured representation of an article's package."""

    raw: str
    amount: Optional[float]
    unit: Optional[str]
    display: Optional[str]

    @property
    def is_valid(self) -> bool:
        return self.amount is not None and self.unit is not None


def parse_package(
    pkg_str: str | None, raw_description: str | None = None
) -> PackageInfo:
    """Parse a package string into amount, standardized unit, and clean display format.

    Examples:
        '500.0 ml'   -> PackageInfo(amount=500.0, unit='ml', display='500 ml')
        '1.5 lt'     -> PackageInfo(amount=1.5, unit='L', display='1.5 L')
        '1000.00 cm3'-> PackageInfo(amount=1000.0, unit='ml', display='1000 ml')
        '.48 gr.'    -> PackageInfo(amount=480.0, unit='g', display='480 g')
    """
    if not pkg_str:
        return PackageInfo(raw="", amount=None, unit=None, display=None)

    raw = normalize_nfc(pkg_str).strip()
    match = re.match(r"^(\d*(?:[.,]\d+)?)\s*([a-zA-Z0-9/]+)\.?\s*$", raw)
    if not match or not match.group(1) or match.group(1) in (".", ","):
        return PackageInfo(raw=raw, amount=None, unit=None, display=raw or None)

    try:
        amount = float(match.group(1).replace(",", "."))
    except ValueError:
        return PackageInfo(raw=raw, amount=None, unit=None, display=raw)

    if amount <= 0:
        return PackageInfo(raw=raw, amount=None, unit=None, display=raw)

    raw_unit = match.group(2).lower().rstrip(".")
    unit = UNIT_CANONICAL_MAP.get(raw_unit, raw_unit)
    amount = _repair_fractional_small_unit(amount, unit, raw, raw_description)

    # Format amount cleanly (e.g. 500 instead of 500.0, 1.5 instead of 1.50)
    amt_str = f"{int(amount)}" if amount.is_integer() else f"{amount:g}"
    display = f"{amt_str} {unit}"

    return PackageInfo(raw=raw, amount=amount, unit=unit, display=display)


def build_package_patterns(amount: float | None, unit: str | None) -> List[re.Pattern]:
    """Build regex patterns that match the package within a raw description text.

    Matches patterns like '500 ml', '500ml', '500 cc', '1.5 lt', '1,5lt', 'x 500 g', etc.
    """
    if amount is None or not unit:
        return []

    val_float = amount
    val_int = int(val_float) if val_float.is_integer() else None

    val_strs = [str(val_float)]
    if val_int is not None:
        val_strs.append(str(val_int))
    else:
        val_strs.append(str(val_float).replace(".", ","))

    # Unit variations in descriptions
    u_lower = unit.lower()
    unit_variants = [u_lower]
    if u_lower in ("ml", "cc"):
        unit_variants.extend(["ml", "cc", "cm3", "ml.", "cc.", "mlt"])
    elif u_lower in ("l", "lt"):
        unit_variants.extend(["lt", "l", "lts", "ltr", "lt.", "l.", "litro", "litros"])
    elif u_lower in ("g", "gr"):
        unit_variants.extend(["gr", "g", "grs", "grm", "gr.", "g.", "gramo", "gramos"])
    elif u_lower == "kg":
        unit_variants.extend(["kg", "k", "kgs", "kgr", "kgm", "kg.", "kilos", "kilo"])
    elif u_lower in ("u", "un"):
        unit_variants.extend(
            [
                "un",
                "u",
                "und",
                "unid",
                "uni",
                "un.",
                "u.",
                "unidades",
                "unidad",
                "ea",
                "cu",
            ]
        )
    elif u_lower in ("m", "mt"):
        unit_variants.extend(["mt", "m", "mts", "mt.", "m.", "metros", "metro"])

    patterns: List[re.Pattern] = []
    for vs in val_strs:
        vs_esc = re.escape(vs)
        for uv in set(unit_variants):
            uv_esc = re.escape(uv)
            # e.g. 500 ml, 500ml, x500 ml, x 500ml
            pat = rf"(?:\bx\s*)?{vs_esc}\s*{uv_esc}\b"
            patterns.append(re.compile(pat, re.IGNORECASE))

    return patterns
