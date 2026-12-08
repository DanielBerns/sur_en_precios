"""Idempotent catalog repair & reclassification CLI for Sur en Precios.

Repairs an existing ``public.sqlite`` in place (without re-downloading SEPA
archives):
1. Seeds any newly added taxonomy departments/subcategories (e.g. Huevos,
   Automotor y Lubricantes).
2. Normalizes broken/unnormalized packages (e.g. ``.48 gr.`` -> ``480 g``,
   ``1 kgm`` -> ``1 kg``, ``12 ea`` -> ``12 u``, ``1000.00 cm3`` -> ``1000 ml``).
3. Canonicalizes denormalized ``articles.brand_name`` to ``brands.name`` and
   clears unbranded placeholders such as ``No Aplica Marca``.
4. Re-runs ``TaxonomyClassifier`` across all articles with hardened rules.
5. Purges invalid ``daily_prices`` rows with ``price <= 0``, recomputes missing
   ``unit_price`` values, and refreshes ``daily_product_metrics``.
6. Optionally refreshes ``dim_articles.parquet`` inside ``data/history/``.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import create_engine, delete, select, text, update
from sqlalchemy.orm import Session, joinedload

from sur_en_precios.adapters.database.repositories import SqlAlchemyPriceRepository
from sur_en_precios.adapters.logging import setup_application_logging
from sur_en_precios.config import read_config
from sur_en_precios.domain.cleaner.article_cleaner import CleanedArticleData
from sur_en_precios.domain.cleaner.brand_cleaner import clean_brand_name
from sur_en_precios.domain.cleaner.package_parser import parse_package
from sur_en_precios.domain.cleaner.text_utils import (
    clean_whitespace,
    normalize_nfc,
    slugify,
    title_case_spanish,
)
from sur_en_precios.domain.models_public import (
    Article,
    Brand,
    Category,
    DailyPrice,
    DailyProductMetric,
)
from sur_en_precios.domain.services import (
    PriceMetricsCalculator,
    calculate_unit_price,
)
from sur_en_precios.domain.taxonomy.categories import DEFAULT_TAXONOMY
from sur_en_precios.domain.taxonomy.classifier import TaxonomyClassifier

logger = logging.getLogger("sur_en_precios.repair_catalog")

__all__ = [
    "CatalogRepairStats",
    "ensure_taxonomy_categories",
    "main",
    "repair_public_catalog",
]

_NO_APLICA_RE = re.compile(r"\bno\s+aplica(?:\s+marca)?\b", re.IGNORECASE)


@dataclass(frozen=True)
class CatalogRepairStats:
    """Summary of in-place repairs performed on public.sqlite."""

    categories_added: int
    articles_scanned: int
    packages_repaired: int
    brands_repaired: int
    categories_reclassified: int
    zero_prices_purged: int
    unit_prices_updated: int
    metrics_recomputed: int
    history_articles_refreshed: int
    elapsed_seconds: float


def ensure_taxonomy_categories(
    session: Session,
) -> Tuple[Dict[Tuple[str, str], int], int]:
    """Ensures all DEFAULT_TAXONOMY departments and subcategories exist in DB.

    Returns ``(category_map, added_count)`` where ``category_map`` maps
    ``(department_name, subcategory_name) -> category_id``.
    """
    existing = list(
        session.execute(select(Category).options(joinedload(Category.parent)))
        .scalars()
        .unique()
        .all()
    )
    by_slug: Dict[str, Category] = {c.slug: c for c in existing}
    added = 0

    for dept_def in DEFAULT_TAXONOMY:
        dept_cat = by_slug.get(dept_def.slug)
        if dept_cat is None:
            dept_cat = Category(
                name=dept_def.name,
                slug=dept_def.slug,
                level=1,
                parent_id=None,
            )
            session.add(dept_cat)
            session.flush()
            by_slug[dept_def.slug] = dept_cat
            added += 1

        for sub_def in dept_def.subcategories:
            sub_cat = by_slug.get(sub_def.slug)
            if sub_cat is None:
                sub_cat = Category(
                    name=sub_def.name,
                    slug=sub_def.slug,
                    level=2,
                    parent_id=dept_cat.id,
                )
                session.add(sub_cat)
                session.flush()
                by_slug[sub_def.slug] = sub_cat
                added += 1

    if added > 0:
        session.commit()

    cat_map: Dict[Tuple[str, str], int] = {}
    all_subs = (
        session.execute(
            select(Category)
            .where(Category.level == 2)
            .options(joinedload(Category.parent))
        )
        .scalars()
        .all()
    )
    for cat in all_subs:
        parent_name = cat.parent.name if cat.parent else "Almacén"
        cat_map[(parent_name, cat.name)] = cat.id
    return cat_map, added


def _rebuild_display_name(
    current_name: str,
    clean_description: str,
    old_brand: Optional[str],
    new_brand: Optional[str],
    old_pkg: Optional[str],
    new_pkg: Optional[str],
) -> str:
    """Rebuilds display name cleanly when brand placeholder or package string changed."""
    needs_rebuild = False
    if old_brand != new_brand:
        needs_rebuild = True
    if old_pkg != new_pkg:
        needs_rebuild = True
    if _NO_APLICA_RE.search(current_name or ""):
        needs_rebuild = True

    if not needs_rebuild:
        return current_name

    base_desc = _NO_APLICA_RE.sub(" ", clean_description or "")
    base_desc = clean_whitespace(normalize_nfc(base_desc))
    if not base_desc:
        base_desc = clean_whitespace(_NO_APLICA_RE.sub(" ", current_name or ""))
    title_desc = title_case_spanish(base_desc) if base_desc else ""
    parts = [p for p in (title_desc, new_brand or "", new_pkg or "") if p]
    return " ".join(parts).strip() or current_name


def _refresh_history_dim_articles(history_dir: Path, public_db_path: Path) -> int:
    """Updates dim_articles.parquet in DuckDB history store with repaired metadata."""
    resolved_hist = history_dir.expanduser().resolve()
    dim_path = resolved_hist / "dim_articles.parquet"
    if not resolved_hist.is_dir() or not dim_path.is_file():
        return 0

    import duckdb

    from sur_en_precios.adapters.history_duckdb import (
        DuckDbHistoryStore,
        load_public_article_cache,
    )

    article_cache = load_public_article_cache(public_db_path)
    if not article_cache:
        return 0

    con = duckdb.connect(database=":memory:")
    try:
        rows = con.execute(
            "SELECT ean, name, clean_description, brand_name, package, "
            "package_amount, package_unit, department, subcategory "
            "FROM read_parquet(?)",
            [str(dim_path)],
        ).fetchall()
    finally:
        con.close()

    classifier = TaxonomyClassifier()
    updated_rows: List[Tuple[object, ...]] = []
    changed_count = 0

    for row in rows:
        ean = str(row[0])
        meta = article_cache.get(ean)
        if meta is not None:
            new_row = (
                ean,
                meta.name,
                meta.clean_description,
                meta.brand_name,
                meta.package,
                meta.package_amount,
                meta.package_unit,
                meta.department,
                meta.subcategory,
            )
            if new_row != tuple(row):
                changed_count += 1
            updated_rows.append(new_row)
        else:
            raw_desc = str(row[2] or row[1] or "")
            brand = clean_brand_name(str(row[3]) if row[3] else None)
            pkg_info = parse_package(
                str(row[4]) if row[4] else None, raw_description=raw_desc
            )
            cleaned_data = CleanedArticleData(
                ean=ean,
                name=str(row[1] or ""),
                clean_description=raw_desc,
                raw_description=raw_desc,
                brand_name=brand,
                package=pkg_info.display,
                package_amount=pkg_info.amount,
                package_unit=pkg_info.unit,
            )
            cls_res = classifier.classify(cleaned_data)
            new_name = _rebuild_display_name(
                str(row[1] or ""),
                raw_desc,
                str(row[3]) if row[3] else None,
                brand,
                str(row[4]) if row[4] else None,
                pkg_info.display,
            )
            new_row = (
                ean,
                new_name,
                raw_desc,
                brand or "",
                pkg_info.display,
                pkg_info.amount,
                pkg_info.unit,
                cls_res.department,
                cls_res.subcategory,
            )
            if new_row != tuple(row):
                changed_count += 1
            updated_rows.append(new_row)

    tmp_path = dim_path.with_suffix(".parquet.tmp")
    con = duckdb.connect(database=":memory:")
    try:
        con.execute(
            """
            CREATE TABLE repaired_articles (
                ean VARCHAR,
                name VARCHAR,
                clean_description VARCHAR,
                brand_name VARCHAR,
                package VARCHAR,
                package_amount DOUBLE,
                package_unit VARCHAR,
                department VARCHAR,
                subcategory VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO repaired_articles VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            updated_rows,
        )
        out_esc = str(tmp_path).replace("'", "''")
        con.execute(
            f"COPY repaired_articles TO '{out_esc}' (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
    finally:
        con.close()

    tmp_path.replace(dim_path)
    # Refresh DuckDB catalog views (including v_clean_prices price > 0 filter)
    store = DuckDbHistoryStore(resolved_hist)
    if store.list_ingested_dates():
        store.finalize_catalog_and_dq()
    return changed_count


def repair_public_catalog(
    db_path: Path,
    *,
    refresh_history_dir: Optional[Path] = None,
    recompute_metrics: bool = True,
    vacuum: bool = False,
) -> CatalogRepairStats:
    """Repairs packages, brands, taxonomy, zero prices, and unit prices in place."""
    t0 = time.perf_counter()
    resolved_db = Path(db_path).expanduser().resolve()
    if not resolved_db.is_file():
        raise FileNotFoundError(
            f"Public catalog database not found at '{resolved_db}'."
        )

    engine = create_engine(f"sqlite:///{resolved_db}")
    classifier = TaxonomyClassifier()

    packages_repaired = 0
    brands_repaired = 0
    categories_reclassified = 0
    zero_prices_purged = 0
    unit_prices_updated = 0
    metrics_recomputed = 0
    articles_scanned = 0
    categories_added = 0

    try:
        with Session(engine) as session:
            category_map, categories_added = ensure_taxonomy_categories(session)

            # Canonical Brand lookup by slug
            existing_brands = list(session.execute(select(Brand)).scalars().all())
            brand_by_id: Dict[int, Brand] = {b.id: b for b in existing_brands}
            brand_by_slug: Dict[str, Brand] = {b.slug: b for b in existing_brands}

            # 1. Repair Articles
            articles = list(session.execute(select(Article)).scalars().all())
            articles_scanned = len(articles)
            article_pkg_map: Dict[str, Tuple[Optional[float], Optional[str]]] = {}

            for art in articles:
                old_brand = art.brand_name
                old_pkg = art.package
                old_amt = art.package_amount
                old_unit = art.package_unit
                old_cat_id = art.category_id

                # Brand canonicalization
                cleaned_brand = clean_brand_name(art.brand_name)
                new_brand_id: Optional[int] = None
                new_brand_name: Optional[str] = None
                if cleaned_brand:
                    b_slug = slugify(cleaned_brand)
                    if b_slug and b_slug in brand_by_slug:
                        b_obj = brand_by_slug[b_slug]
                        new_brand_id = b_obj.id
                        new_brand_name = b_obj.name
                    elif art.brand_id is not None and art.brand_id in brand_by_id:
                        b_obj = brand_by_id[art.brand_id]
                        if clean_brand_name(b_obj.name) is not None:
                            new_brand_id = b_obj.id
                            new_brand_name = b_obj.name
                        else:
                            new_brand_name = cleaned_brand
                    else:
                        if b_slug:
                            nb = Brand(name=cleaned_brand, slug=b_slug)
                            session.add(nb)
                            session.flush()
                            brand_by_id[nb.id] = nb
                            brand_by_slug[b_slug] = nb
                            new_brand_id = nb.id
                            new_brand_name = nb.name
                        else:
                            new_brand_name = cleaned_brand

                if new_brand_name != old_brand or new_brand_id != art.brand_id:
                    art.brand_name = new_brand_name
                    art.brand_id = new_brand_id
                    brands_repaired += 1

                # Package normalization & fractional-kg repair
                raw_pkg_str = art.package
                if not raw_pkg_str and art.package_amount and art.package_unit:
                    raw_pkg_str = f"{art.package_amount} {art.package_unit}"
                pkg_info = parse_package(
                    raw_pkg_str, raw_description=art.raw_description
                )
                new_pkg = pkg_info.display
                new_amt = pkg_info.amount
                new_unit = pkg_info.unit

                if (new_pkg, new_amt, new_unit) != (old_pkg, old_amt, old_unit):
                    art.package = new_pkg
                    art.package_amount = new_amt
                    art.package_unit = new_unit
                    packages_repaired += 1

                # Clean display name & clean_description if brand placeholder or pkg changed
                if _NO_APLICA_RE.search(art.clean_description or ""):
                    art.clean_description = clean_whitespace(
                        _NO_APLICA_RE.sub(" ", art.clean_description or "")
                    )
                art.name = _rebuild_display_name(
                    art.name,
                    art.clean_description,
                    old_brand,
                    new_brand_name,
                    old_pkg,
                    new_pkg,
                )

                # Taxonomy reclassification
                cleaned_data = CleanedArticleData(
                    ean=art.ean,
                    name=art.name,
                    clean_description=art.clean_description or "",
                    raw_description=art.raw_description or art.name or "",
                    brand_name=new_brand_name,
                    package=new_pkg,
                    package_amount=new_amt,
                    package_unit=new_unit,
                )
                cls_res = classifier.classify(cleaned_data)
                new_cat_id = category_map.get((cls_res.department, cls_res.subcategory))
                if new_cat_id is not None and new_cat_id != old_cat_id:
                    art.category_id = new_cat_id
                    art.is_reviewed = not (
                        cls_res.department == "Almacén"
                        and cls_res.subcategory == "Almacén General"
                    )
                    categories_reclassified += 1

                article_pkg_map[art.ean] = (art.package_amount, art.package_unit)

            session.commit()

            # 2. Purge daily_prices <= 0
            del_res = session.execute(delete(DailyPrice).where(DailyPrice.price <= 0))
            zero_prices_purged = int(getattr(del_res, "rowcount", 0) or 0)
            session.commit()

            # 3. Backfill / repair unit_price in daily_prices
            price_rows = session.execute(
                select(
                    DailyPrice.date,
                    DailyPrice.ean,
                    DailyPrice.store_code,
                    DailyPrice.price,
                    DailyPrice.unit_price,
                )
            ).all()
            updates: List[Dict[str, object]] = []
            for dp_date, ean, store_code, price_val, cur_unit_price in price_rows:
                pkg_amt, pkg_unit = article_pkg_map.get(ean, (None, None))
                new_uprice, _ = calculate_unit_price(price_val, pkg_amt, pkg_unit)
                if new_uprice != cur_unit_price:
                    updates.append(
                        {
                            "date": dp_date,
                            "ean": ean,
                            "store_code": store_code,
                            "unit_price": new_uprice,
                        }
                    )

            if updates:
                chunk_size = 5000
                for i in range(0, len(updates), chunk_size):
                    session.execute(update(DailyPrice), updates[i : i + chunk_size])
                session.commit()
                unit_prices_updated = len(updates)

            # 4. Recompute daily_product_metrics for latest date (so zero prices are removed)
            if recompute_metrics:
                price_repo = SqlAlchemyPriceRepository(session)
                latest_d: Optional[date] = price_repo.get_latest_price_date()
                if latest_d is not None:
                    price_repo.delete_metrics_before_date(latest_d)
                    price_repo.delete_metrics_for_date(latest_d)
                    active_city_prices = price_repo.get_active_city_prices()
                    metric_entities: List[DailyProductMetric] = []
                    for (ean, city), p_list in active_city_prices.items():
                        valid_p = [p for p in p_list if p > 0]
                        if not valid_p:
                            continue
                        metric_entities.append(
                            PriceMetricsCalculator.calculate_metrics(
                                metric_date=latest_d,
                                ean=ean,
                                city=city,
                                prices=valid_p,
                            )
                        )
                    price_repo.save_metrics(metric_entities)
                    metrics_recomputed = len(metric_entities)

        if vacuum:
            with engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as conn:
                conn.execute(text("VACUUM"))
    finally:
        engine.dispose()

    history_refreshed = 0
    if refresh_history_dir is not None:
        history_refreshed = _refresh_history_dim_articles(
            refresh_history_dir, resolved_db
        )

    elapsed = round(time.perf_counter() - t0, 2)
    stats = CatalogRepairStats(
        categories_added=categories_added,
        articles_scanned=articles_scanned,
        packages_repaired=packages_repaired,
        brands_repaired=brands_repaired,
        categories_reclassified=categories_reclassified,
        zero_prices_purged=zero_prices_purged,
        unit_prices_updated=unit_prices_updated,
        metrics_recomputed=metrics_recomputed,
        history_articles_refreshed=history_refreshed,
        elapsed_seconds=elapsed,
    )
    logger.info("Catalog repair completed", extra={"stats": stats.__dict__})
    return stats


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="Repara paquetes, marcas, taxonomía y precios inválidos en public.sqlite."
    )
    parser.add_argument(
        "--workdir",
        type=str,
        default=None,
        help="Directorio de trabajo (por defecto ~/Info/sur_en_precios).",
    )
    parser.add_argument(
        "--refresh-history-dims",
        action="store_true",
        help="Actualiza dim_articles.parquet y vistas en data/history/ tras reparar public.sqlite.",
    )
    parser.add_argument(
        "--vacuum",
        action="store_true",
        help="Ejecuta SQLite VACUUM al finalizar.",
    )
    args = parser.parse_args(argv)
    workdir = Path(args.workdir).expanduser().resolve() if args.workdir else None
    try:
        config = read_config(workdir_override=workdir, should_create_override=False)
        setup_application_logging(config)
        hist_dir = config.history_dir if args.refresh_history_dims else None
        stats = repair_public_catalog(
            config.get_public_db_path(),
            refresh_history_dir=hist_dir,
            vacuum=args.vacuum,
        )
        print(
            f"Catalog repair completed in {stats.elapsed_seconds}s: "
            f"scanned={stats.articles_scanned}, "
            f"categories_added={stats.categories_added}, "
            f"packages_repaired={stats.packages_repaired}, "
            f"brands_repaired={stats.brands_repaired}, "
            f"reclassified={stats.categories_reclassified}, "
            f"zero_prices_purged={stats.zero_prices_purged}, "
            f"unit_prices_updated={stats.unit_prices_updated}, "
            f"metrics_recomputed={stats.metrics_recomputed}, "
            f"history_articles_refreshed={stats.history_articles_refreshed}"
        )
    except Exception:
        logger.exception("Catalog repair failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
