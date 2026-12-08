"""Unit tests for the Layer A <-> Layer B Evidence-Parity Validator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from sur_en_precios.adapters.reports.evidence_validator import (
    EvidenceParityError,
    validate_conclusions_parity,
)


def _setup_mock_package(
    tmp_path: Path, power_status: str = "EXPLORATORY"
) -> tuple[Path, Path]:
    dp = tmp_path / "data_package"
    tables = dp / "tables"
    tables.mkdir(parents=True)
    csv_file = tables / "city_monthly_summary.csv"
    csv_file.write_text("city,saving_pct\nTrelew,26.8\n", encoding="utf-8")
    sha = hashlib.sha256(csv_file.read_bytes()).hexdigest()

    manifest = {
        "power": {"power_status": power_status, "total_days": 53},
        "table_checksums": {"tables/city_monthly_summary.csv": sha},
        "kpi_registry": {
            "power.total_days": 53,
            "trelew.s1_brand_saving_pct": 26.8,
        },
    }
    (dp / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    md = tmp_path / "conclusions.md"
    return dp, md


def test_parity_validator_passes_clean_report(tmp_path: Path) -> None:
    dp, md = _setup_mock_package(tmp_path, power_status="EXPLORATORY")
    md.write_text(
        "# Conclusiones\n"
        "> Estado estadístico: **EXPLORATORIO** (<!-- DP:power.total_days=53 -->53 días).\n"
        "Ahorro en Trelew: <!-- DP:trelew.s1_brand_saving_pct=26.8 -->26,8%.\n",
        encoding="utf-8",
    )
    rep = validate_conclusions_parity(data_package_dir=dp, conclusions_md_path=md)
    assert rep.status == "PASS"
    assert rep.checked_claims == 2
    assert rep.checked_tables == 1
    assert rep.power_guard_ok is True


def test_parity_validator_catches_drift_and_power_violation(tmp_path: Path) -> None:
    dp, md = _setup_mock_package(tmp_path, power_status="EXPLORATORY")
    md.write_text(
        "# Conclusiones\n"
        "Ahorro en Trelew: <!-- DP:trelew.s1_brand_saving_pct=31.5 -->31,5%.\n"
        "| **Confirmado** | Efecto día del mes en precios de lista |\n",
        encoding="utf-8",
    )
    with pytest.raises(EvidenceParityError):
        validate_conclusions_parity(data_package_dir=dp, conclusions_md_path=md)

    rep = validate_conclusions_parity(
        data_package_dir=dp, conclusions_md_path=md, fail_on_error=False
    )
    assert rep.status == "FAIL"
    assert rep.power_guard_ok is False
    assert len(rep.errors) >= 3
