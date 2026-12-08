"""Unit tests for product slots, shopping strategies (S1–S5), and two-way clustered econometrics."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np

from sur_en_precios.domain.data_quality import COMMUTER_CORRIDORS
from sur_en_precios.domain.econometrics import (
    assess_temporal_power,
    assign_payday_bucket,
    estimate_fe_twoway_clustered,
    friedman_city_buckets,
    holm_bonferroni,
    kruskal_wallis_buckets,
)
from sur_en_precios.domain.product_slots import (
    ProductSlotSpec,
    load_slots_yaml,
    match_article_to_slot,
)
from sur_en_precios.domain.strategies import (
    ArticleSizePrice,
    DailyBasketPoint,
    SlotOffer,
    StoreInfo,
    evaluate_city_day_strategies,
    evaluate_commuter_day,
    evaluate_monthly_timing,
    evaluate_package_size_pairs,
)


def _sample_slots() -> list[ProductSlotSpec]:
    return [
        ProductSlotSpec(
            slot_id="aceite_girasol",
            label_es="Aceite de girasol",
            target_quantity=1.8,
            base_unit="L",
            min_pkg_base=0.5,
            max_pkg_base=3.0,
            min_unit_price_ars=1500.0,
            max_unit_price_ars=12000.0,
            is_storable=True,
            allowed_departments=("almacen",),
            include_patterns=(r"\baceite\b", r"\bgirasol\b"),
            exclude_patterns=(
                r"\boliva\b",
                r"\bvinagre\b",
                r"\bcanola\b",
                r"\baerosol\b",
            ),
            leader_ean="7790272001005",
            leader_label="Aceite Girasol Natura 900 ml",
            leader_qty=2,
            economy_ean="7798316700808",
            economy_label="Aceite Girasol Legítimo 900 ml",
            economy_qty=2,
        ),
        ProductSlotSpec(
            slot_id="manteca",
            label_es="Manteca",
            target_quantity=0.4,
            base_unit="kg",
            min_pkg_base=0.1,
            max_pkg_base=0.5,
            min_unit_price_ars=8000.0,
            max_unit_price_ars=50000.0,
            is_storable=False,
            allowed_departments=("lacteos y frescos",),
            include_patterns=(r"\bmanteca\b",),
            exclude_patterns=(r"\bmargarina\b", r"\buntable\b"),
            leader_ean="7793940054006",
            leader_label="Manteca La Serenísima 200 g",
            leader_qty=2,
            economy_ean="7798085370080",
            economy_label="Manteca Primer Premio 200 g",
            economy_qty=2,
        ),
    ]


def test_product_slot_matcher_blocks_vinegar_and_olive_oil(tmp_path: Path) -> None:
    slots = _sample_slots()
    # Sunflower oil matches
    m1 = match_article_to_slot(
        slots,
        ean="7790000000001",
        name="Aceite de Girasol Cocinero 900 ml",
        clean_description="Aceite Girasol",
        brand_name="Cocinero",
        department="Almacén",
        package_amount=900.0,
        package_unit="ml",
    )
    assert m1 is not None and m1.slot_id == "aceite_girasol"

    # Vinegar must NOT match sunflower oil slot
    m2 = match_article_to_slot(
        slots,
        ean="7790000000002",
        name="Vinagre de Alcohol Menoyo 1 L",
        clean_description="Vinagre de Alcohol",
        brand_name="Menoyo",
        department="Almacén",
        package_amount=1.0,
        package_unit="L",
    )
    assert m2 is None

    # Olive oil must NOT match sunflower oil slot
    m3 = match_article_to_slot(
        slots,
        ean="7790000000003",
        name="Aceite de Oliva Extra Virgen 500 ml",
        clean_description="Aceite de Oliva",
        brand_name="Nucete",
        department="Almacén",
        package_amount=500.0,
        package_unit="ml",
    )
    assert m3 is None

    # YAML round-trip test
    yml = tmp_path / "slots.yaml"
    yml.write_text(
        """
version: "1.0"
slots:
  - slot_id: aceite_girasol
    label_es: Aceite de girasol
    target_quantity: 1.8
    base_unit: L
    min_pkg_base: 0.5
    max_pkg_base: 3.0
    min_unit_price_ars: 1500
    max_unit_price_ars: 12000
    is_storable: true
    allowed_departments: ["Almacén"]
    include_patterns: ["\\\\baceite\\\\b", "\\\\bgirasol\\\\b"]
    exclude_patterns: ["\\\\bvinagre\\\\b"]
    leader_ean: "7790272001005"
    leader_label: "Natura 900 ml"
    leader_qty: 2
    economy_ean: "7798316700808"
    economy_label: "Legítimo 900 ml"
    economy_qty: 2
""",
        encoding="utf-8",
    )
    loaded = load_slots_yaml(yml)
    assert len(loaded) == 1
    assert loaded[0].slot_id == "aceite_girasol"


def test_city_day_strategies_two_store_and_commuter() -> None:
    slots = _sample_slots()
    trelew_stores = {
        "10-1-162": StoreInfo(
            "10-1-162", "Hipermercado Carrefour", "Trelew", "Trelew", -43.2575, -65.3055
        ),
        "2-1-12": StoreInfo(
            "2-1-12", "La Anonima", "Centro", "Trelew", -43.2470, -65.3107
        ),
        "9-1-752": StoreInfo("9-1-752", "Vea", "Ruta 7", "Trelew", -43.2648, -65.2797),
    }
    trelew_offers = {
        "aceite_girasol": [
            SlotOffer("10-1-162", "7790272001005", 4500.0, 5000.0, 0.9),
            SlotOffer("2-1-12", "7790272001005", 5000.0, 5555.56, 0.9),
            SlotOffer("9-1-752", "7790272001005", 5200.0, 5777.78, 0.9),
            SlotOffer("10-1-162", "7798316700808", 4000.0, 4444.44, 0.9),
            SlotOffer("2-1-12", "7798316700808", 3800.0, 4222.22, 0.9),
            SlotOffer(
                "9-1-752", "7790000000099", 3600.0, 4000.0, 0.9
            ),  # agnostic cheapest
        ],
        "manteca": [
            SlotOffer("10-1-162", "7793940054006", 4600.0, 23000.0, 0.2),
            SlotOffer("2-1-12", "7793940054006", 4200.0, 21000.0, 0.2),
            SlotOffer("9-1-752", "7793940054006", 4800.0, 24000.0, 0.2),
            SlotOffer("10-1-162", "7798085370080", 3400.0, 17000.0, 0.2),
            SlotOffer("2-1-12", "7798085370080", 3600.0, 18000.0, 0.2),
        ],
    }

    res_tw = evaluate_city_day_strategies(
        price_date=date(2026, 11, 10),
        city="Trelew",
        slots=slots,
        stores=trelew_stores,
        slot_offers=trelew_offers,
    )
    assert res_tw.leader_complete_strict is True
    # Best single store for leader: Carrefour (2*4500 + 2*4600 = 18200) vs La Anonima (2*5000 + 2*4200 = 18400)
    assert res_tw.leader_best_single_strict == 18200.0
    # 2-store split (Carrefour oil 9000 + La Anonima butter 8400 = 17400)
    assert res_tw.leader_two_store_opt == 17400.0
    assert res_tw.leader_multi_opt_strict == 17400.0
    assert (
        res_tw.s2_leader_two_store_saving_pct is not None
        and res_tw.s2_leader_two_store_saving_pct > 4.0
    )
    assert res_tw.leader_storable_fallback is not None
    assert res_tw.leader_perishable_fallback is not None

    # Rawson (Tier 2a, single store La Anonima) — multi-store metrics must be None
    rawson_stores = {
        "2-1-15": StoreInfo("2-1-15", "La Anonima", "Rawson", "Rawson", -43.30, -65.10),
    }
    rawson_offers = {
        "aceite_girasol": [
            SlotOffer("2-1-15", "7790272001005", 5300.0, 5888.89, 0.9),
            SlotOffer("2-1-15", "7798316700808", 4100.0, 4555.56, 0.9),
        ],
        "manteca": [
            SlotOffer("2-1-15", "7793940054006", 4700.0, 23500.0, 0.2),
            SlotOffer("2-1-15", "7798085370080", 3800.0, 19000.0, 0.2),
        ],
    }
    res_rw = evaluate_city_day_strategies(
        price_date=date(2026, 11, 10),
        city="Rawson",
        slots=slots,
        stores=rawson_stores,
        slot_offers=rawson_offers,
    )
    assert res_rw.is_multi_chain is False
    assert res_rw.leader_two_store_opt is None
    assert res_rw.s2_leader_two_store_saving_pct is None

    # Commuter arbitrage Rawson -> Trelew: 20000 - 18200 = 1800 ARS (9.0%)
    corridor = next(c for c in COMMUTER_CORRIDORS if c.origin_city == "Rawson")
    comm = evaluate_commuter_day(
        corridor=corridor, origin=res_rw, hub=res_tw, basket_tier="leader"
    )
    assert comm.gross_saving_single_ars == 1800.0
    assert comm.gross_saving_single_pct == 9.0
    assert (
        comm.breakeven_spend_bus_ars is not None
        and comm.breakeven_spend_bus_ars > 30000.0
    )


def test_package_size_pairs_and_timing() -> None:
    arts = [
        ArticleSizePrice(
            "1",
            "Arroz Largo Fino Molinos Ala 500 g",
            "Arroz Largo Fino 500 g",
            "Molinos Ala",
            "Almacén",
            "Arroz y Legumbres",
            0.5,
            "kg",
            1400.0,
            1300.0,
            2800.0,
            2600.0,
            4,
        ),
        ArticleSizePrice(
            "2",
            "Arroz Largo Fino Molinos Ala 1 kg",
            "Arroz Largo Fino 1 kg",
            "Molinos Ala",
            "Almacén",
            "Arroz y Legumbres",
            1.0,
            "kg",
            1600.0,
            1500.0,
            1600.0,
            1500.0,
            4,
        ),
        ArticleSizePrice(
            "3",
            "Aceite Girasol Cocinero 900 ml",
            "Aceite Girasol 900 ml",
            "Cocinero",
            "Almacén",
            "Aceites y Vinagres",
            0.9,
            "L",
            4050.0,
            3960.0,
            4500.0,
            4400.0,
            4,
        ),
        ArticleSizePrice(
            "4",
            "Aceite Girasol Cocinero 1.5 L",
            "Aceite Girasol 1.5 L",
            "Cocinero",
            "Almacén",
            "Aceites y Vinagres",
            1.5,
            "L",
            7500.0,
            7350.0,
            5000.0,
            4900.0,
            4,
        ),
    ]
    pairs = evaluate_package_size_pairs(arts)
    assert len(pairs) == 2
    assert pairs[0].brand_name == "Molinos Ala" and pairs[0].is_poverty_penalty
    assert pairs[0].penalty_ref_pct == 75.0
    assert pairs[1].brand_name == "Cocinero" and pairs[1].is_quantity_surcharge
    assert pairs[1].penalty_ref_pct == -10.0

    # Timing test: linear 3% monthly inflation + zero cyclical noise
    pts = [
        DailyBasketPoint(date(2026, 11, d), 50000.0 * (1.0 + 0.03 * (d - 1) / 29.0))
        for d in range(1, 29)
    ]
    timing = evaluate_monthly_timing(
        city="Trelew",
        year_month="2026-11",
        basket_label="A",
        sub_basket="storable",
        series=pts,
    )
    assert timing is not None
    assert (
        timing.nominal_end_vs_payday_pct is not None
        and timing.nominal_end_vs_payday_pct > 2.0
    )
    assert (
        timing.detrended_payday_pct is not None
        and abs(timing.detrended_payday_pct) < 0.05
    )


def test_econometrics_fe_recovery_and_power_gate() -> None:
    # Power gate: 53 days across 2 partial months -> EXPLORATORY
    dates_2m = [date(2026, 10, d) for d in range(7, 32)] + [
        date(2026, 11, d) for d in range(1, 28)
    ]
    pa = assess_temporal_power(dates_2m)
    assert pa.power_status == "EXPLORATORY"
    assert pa.distinct_months == 2

    # 3 complete months -> CONFIRMATORY
    dates_3m = (
        [date(2026, 9, d) for d in range(1, 30)]
        + [date(2026, 10, d) for d in range(1, 31)]
        + [date(2026, 11, d) for d in range(1, 30)]
    )
    assert assess_temporal_power(dates_3m).power_status == "CONFIRMATORY"

    # Synthetic panel recovery: true +2% markup in days 1–5 (so days 6–15, 16–25, 26–31 are -0.02)
    rng = np.random.default_rng(42)
    n_items = 40
    all_dates = [date(2026, 9, 1) + timedelta(days=i) for i in range(90)]
    y_list, x_rows, fe_ids, ca_ids, cb_ids = [], [], [], [], []
    for item_id in range(n_items):
        base_alpha = rng.normal(7.5, 0.5)
        for d_idx, d in enumerate(all_dates):
            bkt = assign_payday_bucket(d)
            d6_15 = 1.0 if bkt == "days_06_15" else 0.0
            d16_25 = 1.0 if bkt == "days_16_25" else 0.0
            d26_31 = 1.0 if bkt == "days_26_31" else 0.0
            trend = 0.001 * d.day
            y_val = (
                base_alpha
                + 0.03 * (d.month - 9)
                + trend
                - 0.020 * d6_15
                - 0.025 * d16_25
                - 0.030 * d26_31
                + rng.normal(0.0, 0.003)
            )
            y_list.append(y_val)
            x_rows.append([d6_15, d16_25, d26_31, float(d.day)])
            fe_ids.append(item_id * 100 + d.month)
            ca_ids.append(d_idx)
            cb_ids.append(item_id)

    res = estimate_fe_twoway_clustered(
        model_name="synthetic_dom",
        y=np.array(y_list),
        x=np.array(x_rows),
        x_names=["days_06_15", "days_16_25", "days_26_31", "dom_trend"],
        fe_group_ids=np.array(fe_ids, dtype=np.int64),
        cluster_a_ids=np.array(ca_ids, dtype=np.int64),
        cluster_b_ids=np.array(cb_ids, dtype=np.int64),
        joint_test_params=["days_06_15", "days_16_25", "days_26_31"],
    )
    assert abs(res.coefficients["days_06_15"].coef - (-0.020)) < 0.002
    assert abs(res.coefficients["days_26_31"].coef - (-0.030)) < 0.002
    assert res.joint_wald_p is not None and res.joint_wald_p < 1e-6

    # Holm-Bonferroni & non-parametric tests
    assert holm_bonferroni([0.01, 0.04, 0.20]) == [0.03, 0.08, 0.2]
    kw = kruskal_wallis_buckets(
        "test",
        {
            "days_01_05": [1.0, 1.2, 1.1, 1.3],
            "days_06_15": [0.0, 0.1, -0.1, 0.2],
            "days_16_25": [-0.2, -0.1, 0.0, -0.3],
            "days_26_31": [-0.5, -0.4, -0.6, -0.5],
        },
    )
    assert kw.p_value is not None and kw.p_value < 0.05
    fr = friedman_city_buckets(
        "test",
        {
            f"City{i}": {
                "days_01_05": 1.0 + i * 0.01,
                "days_06_15": 0.2 + i * 0.01,
                "days_16_25": -0.2 + i * 0.01,
                "days_26_31": -0.6 + i * 0.01,
            }
            for i in range(6)
        },
    )
    assert fr.p_value is not None and fr.p_value < 0.05
