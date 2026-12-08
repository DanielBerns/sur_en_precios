"""Fail-fast Evidence-Parity Validator enforcing strict Data vs. Conclusions consistency.

Verifies that every evidence anchor embedded in Layer B (Conclusions Report)
matches the frozen Layer A Data Package (``manifest.json`` + ``tables/*``) and
that exploratory power-gate restrictions are never violated in prose.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

__all__ = [
    "EvidenceParityError",
    "ParityReport",
    "validate_conclusions_parity",
]

# Anchors inserted by conclusions_renderer: <!-- DP:metric_key=rendered_val -->
_EVIDENCE_ANCHOR_RE = re.compile(r"<!--\s*DP:([a-zA-Z0-9_.\-]+)=([^>]+?)\s*-->")
_FORBIDDEN_CONFIRMATORY_RE = re.compile(
    r"\|\s*\*\*Confirmado\*\*\s*\|.*?(?:intramensual|día del mes|payday|promocion)",
    re.IGNORECASE,
)


class EvidenceParityError(ValueError):
    """Raised when Layer B Conclusions drift from Layer A Data Package."""


@dataclass(frozen=True)
class ParityReport:
    status: str
    checked_claims: int
    checked_tables: int
    power_status: str
    power_guard_ok: bool
    errors: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "checked_claims": self.checked_claims,
            "checked_tables": self.checked_tables,
            "power_status": self.power_status,
            "power_guard_ok": self.power_guard_ok,
            "errors": list(self.errors),
        }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(262144):
            h.update(chunk)
    return h.hexdigest()


def _values_match(expected: Any, rendered_raw: str) -> bool:
    rendered = rendered_raw.strip()
    if expected is None:
        return rendered in ("None", "N/D", "N/A", "null", "-")
    if isinstance(expected, bool):
        return rendered.lower() == str(expected).lower()
    if isinstance(expected, (int, float)):
        try:
            # Normalize localized formatting if any (remove $ and thousands separators cautiously)
            cleaned = rendered.replace("%", "").replace("$", "").strip()
            val = float(cleaned)
            return abs(val - float(expected)) <= 0.05
        except ValueError:
            return False
    return rendered == str(expected).strip()


def validate_conclusions_parity(
    *,
    data_package_dir: Path,
    conclusions_md_path: Path,
    fail_on_error: bool = True,
) -> ParityReport:
    """Validates all table checksums, evidence anchors, and power-status guards."""
    dp_dir = data_package_dir.expanduser().resolve()
    md_path = conclusions_md_path.expanduser().resolve()

    manifest_path = dp_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing Data Package manifest: {manifest_path}")
    if not md_path.is_file():
        raise FileNotFoundError(f"Missing Conclusions markdown: {md_path}")

    manifest: Dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    md_text = md_path.read_text(encoding="utf-8")

    errors: List[str] = []

    # 1. Verify SHA-256 checksums of all frozen tables
    table_checksums: Dict[str, str] = manifest.get("table_checksums", {})
    checked_tables = 0
    for rel_path, expected_sha in sorted(table_checksums.items()):
        full = (dp_dir / rel_path).resolve()
        checked_tables += 1
        if not full.is_file():
            errors.append(f"Missing frozen table referenced in manifest: {rel_path}")
            continue
        actual_sha = _sha256_file(full)
        if actual_sha != expected_sha:
            errors.append(
                f"Checksum mismatch for {rel_path}: expected {expected_sha[:12]}, got {actual_sha[:12]}"
            )

    # 2. Verify all <!-- DP:key=val --> anchors against kpi_registry
    kpi_registry: Dict[str, Any] = manifest.get("kpi_registry", {})
    matches = _EVIDENCE_ANCHOR_RE.findall(md_text)
    if not matches:
        errors.append(
            "No <!-- DP:key=val --> evidence anchors found in Conclusions report."
        )

    for key, rendered_val in matches:
        if key not in kpi_registry:
            errors.append(f"Unknown KPI key cited in Conclusions: '{key}'")
            continue
        expected = kpi_registry[key]
        if not _values_match(expected, rendered_val):
            errors.append(
                f"Metric mismatch for '{key}': Conclusions rendered '{rendered_val}', "
                f"Data Package has '{expected}'"
            )

    # 3. Verify Statistical Power Gate compliance
    power_status = str(manifest.get("power", {}).get("power_status", "EXPLORATORY"))
    power_guard_ok = True
    if power_status == "EXPLORATORY":
        if "EXPLORATORIO" not in md_text.upper():
            power_guard_ok = False
            errors.append(
                "Power gate violation: Data Package is EXPLORATORY but Conclusions lack mandatory EXPLORATORIO banner."
            )
        if _FORBIDDEN_CONFIRMATORY_RE.search(md_text):
            power_guard_ok = False
            errors.append(
                "Power gate violation: Conclusions mark an intra-month hypothesis as 'Confirmado' under EXPLORATORY power."
            )

    report = ParityReport(
        status="PASS" if not errors else "FAIL",
        checked_claims=len(matches),
        checked_tables=checked_tables,
        power_status=power_status,
        power_guard_ok=power_guard_ok,
        errors=errors,
    )

    if errors and fail_on_error:
        raise EvidenceParityError(
            f"Evidence-Parity validation FAILED ({len(errors)} errors): "
            + "; ".join(errors[:5])
        )
    return report
