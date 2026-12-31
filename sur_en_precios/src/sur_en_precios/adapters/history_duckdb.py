"""DuckDB + Parquet immutable historical store for regional SEPA daily archives (AR-U).

Extracts exact-date regional observations (zero 7-day carry-forward) from either
local raw SEPA zip archives or a remote read-only host over SSH, applies
deterministic normalization and promo classification, and builds an auditable
DuckDB analytical catalog with automated Data Quality gating.
"""

from __future__ import annotations

import csv
import gzip
import io
import logging
import os
import shlex
import sqlite3
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import duckdb

from sur_en_precios.domain.cleaner.article_cleaner import ArticleCleaner
from sur_en_precios.domain.data_quality import (
    CHUBUT_CITY_METADATA,
    DQ_BOUNCE_BACK_OUTLIER,
    DQ_CLEAN,
    DQ_CROSS_STORE_OUTLIER,
    classify_promo,
    normalize_unit_price,
)
from sur_en_precios.domain.normalizers import (
    normalize_branch_name,
    normalize_chain_name,
    normalize_city,
)
from sur_en_precios.domain.taxonomy.classifier import TaxonomyClassifier

logger = logging.getLogger(__name__)

__all__ = [
    "ArticleMeta",
    "DayExtractionStats",
    "DuckDbHistoryStore",
    "REMOTE_STREAM_ARU_SCRIPT",
    "discover_local_raw_dates",
    "discover_remote_raw_dates",
    "load_public_article_cache",
]

# Pure Python 3 stdlib script executed strictly read-only on a remote archive host.
# Uses C-speed bytes prefix filtering on productos.csv to skip non-region rows without
# UTF-8 decoding or dict allocation, streaming gzipped AR-U TSV to stdout.
REMOTE_STREAM_ARU_SCRIPT = r"""
import csv
import gzip
import io
import sys
import zipfile
from pathlib import Path

if len(sys.argv) != 4:
    sys.stderr.write("Usage: remote_stream <raw_dir> <date_str> <region>\n")
    raise SystemExit(2)

raw_dir = Path(sys.argv[1]).expanduser().resolve()
date_str = sys.argv[2]
target_region = sys.argv[3].strip().upper()

zip_path = raw_dir / date_str / f"sepa_{date_str}.zip"
if not zip_path.is_file():
    sys.stderr.write(f"Archive not found: {zip_path}\n")
    raise SystemExit(3)

def clean_cell(val):
    if not val:
        return ""
    return val.replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()

gz_out = gzip.GzipFile(fileobj=sys.stdout.buffer, mode="wb", compresslevel=5)
text_out = io.TextIOWrapper(gz_out, encoding="utf-8", newline="\n")

try:
    with zipfile.ZipFile(zip_path, "r") as outer:
        inner_zips = sorted(n for n in outer.namelist() if n.lower().endswith(".zip"))
        for inner_name in inner_zips:
            short_name = Path(inner_name).name
            try:
                raw_bytes = outer.read(inner_name)
                with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as inner:
                    names = inner.namelist()
                    suc_name = next((m for m in names if Path(m).name.lower() == "sucursales.csv"), None)
                    prod_name = next((m for m in names if Path(m).name.lower() == "productos.csv"), None)
                    com_name = next((m for m in names if Path(m).name.lower() == "comercio.csv"), None)
                    if not suc_name or not prod_name:
                        text_out.write(f"A\t{short_name}\tMISSING_CSV\t0\t0\t0\n")
                        continue

                    comercio_map = {}
                    if com_name:
                        com_txt = inner.read(com_name).decode("utf-8-sig", errors="replace")
                        for row in csv.DictReader(io.StringIO(com_txt), delimiter="|"):
                            ic = (row.get("id_comercio") or "").strip()
                            ib = (row.get("id_bandera") or "").strip()
                            bn = clean_cell(row.get("comercio_bandera_nombre"))
                            if ic and ib:
                                comercio_map[(ic, ib)] = bn

                    valid_stores = {}
                    suc_txt = inner.read(suc_name).decode("utf-8-sig", errors="replace")
                    for row in csv.DictReader(io.StringIO(suc_txt), delimiter="|"):
                        prov = (row.get("sucursales_provincia") or "").strip().upper()
                        if target_region != "ALL" and prov != target_region:
                            continue
                        ic = (row.get("id_comercio") or "").strip()
                        ib = (row.get("id_bandera") or "").strip()
                        isuc = (row.get("id_sucursal") or "").strip()
                        if not ic or not ib or not isuc:
                            continue
                        code = f"{ic}-{ib}-{isuc}"
                        valid_stores[(ic, ib, isuc)] = code
                        chain = comercio_map.get((ic, ib)) or "Supermercado"
                        branch = clean_cell(row.get("sucursales_nombre")) or "Sucursal"
                        city = clean_cell(row.get("sucursales_localidad")) or "General"
                        calle = clean_cell(row.get("sucursales_calle"))
                        num = clean_cell(row.get("sucursales_numero"))
                        addr = f"{calle} {num}".strip()
                        lat = clean_cell(row.get("sucursales_latitud"))
                        lon = clean_cell(row.get("sucursales_longitud"))
                        text_out.write(f"S\t{code}\t{chain}\t{branch}\t{addr}\t{city}\t{lat}\t{lon}\n")

                    if not valid_stores:
                        text_out.write(f"A\t{short_name}\tNO_REGION_STORES\t0\t0\t0\n")
                        continue

                    seen_keys = set()
                    rows_out = 0
                    promo1_rows = 0
                    with inner.open(prod_name, "r") as pf:
                        header_bytes = pf.readline()
                        cols = [c.strip() for c in header_bytes.decode("utf-8-sig", errors="replace").strip().split("|")]
                        col_idx = {c: i for i, c in enumerate(cols)}
                        i_ic = col_idx.get("id_comercio", -1)
                        i_ib = col_idx.get("id_bandera", -1)
                        i_isuc = col_idx.get("id_sucursal", -1)
                        i_ean = col_idx.get("id_producto", -1)
                        i_pl = col_idx.get("productos_precio_lista", -1)
                        i_pr = col_idx.get("productos_precio_referencia", -1)
                        i_qr = col_idx.get("productos_cantidad_referencia", -1)
                        i_ur = col_idx.get("productos_unidad_medida_referencia", -1)
                        i_p1 = col_idx.get("productos_precio_unitario_promo1", -1)
                        i_l1 = col_idx.get("productos_leyenda_promo1", -1)
                        i_p2 = col_idx.get("productos_precio_unitario_promo2", -1)
                        i_l2 = col_idx.get("productos_leyenda_promo2", -1)
                        i_desc = col_idx.get("productos_descripcion", -1)
                        i_brand = col_idx.get("productos_marca", -1)
                        i_qp = col_idx.get("productos_cantidad_presentacion", -1)
                        i_up = col_idx.get("productos_unidad_medida_presentacion", -1)
                        if i_ic < 0 or i_ib < 0 or i_isuc < 0 or i_ean < 0 or i_pl < 0:
                            text_out.write(f"A\t{short_name}\tMISSING_COLS\t{len(valid_stores)}\t0\t0\n")
                            continue

                        fast_prefix = (i_ic == 0 and i_ib == 1 and i_isuc == 2)
                        prefix_tuple = tuple(
                            f"{ic}|{ib}|{isuc}|".encode("utf-8")
                            for (ic, ib, isuc) in valid_stores
                        ) if fast_prefix else ()

                        for b_line in pf:
                            if fast_prefix and not b_line.startswith(prefix_tuple):
                                continue
                            parts = b_line.decode("utf-8", errors="replace").rstrip("\r\n").split("|")
                            n_parts = len(parts)
                            if n_parts <= max(i_ic, i_ib, i_isuc, i_ean, i_pl):
                                continue
                            store_code = valid_stores.get((parts[i_ic].strip(), parts[i_ib].strip(), parts[i_isuc].strip()))
                            if store_code is None:
                                continue
                            ean = clean_cell(parts[i_ean])
                            if not ean:
                                continue
                            key = (store_code, ean)
                            if key in seen_keys:
                                continue
                            seen_keys.add(key)

                            def g(idx):
                                return clean_cell(parts[idx]) if (0 <= idx < n_parts) else ""

                            p_list = g(i_pl)
                            p1 = g(i_p1)
                            l1 = g(i_l1)
                            if p1 or l1:
                                promo1_rows += 1
                            rows_out += 1
                            text_out.write(
                                f"P\t{store_code}\t{ean}\t{p_list}\t{g(i_pr)}\t{g(i_qr)}\t{g(i_ur)}\t"
                                f"{p1}\t{l1}\t{g(i_p2)}\t{g(i_l2)}\t{g(i_desc)}\t{g(i_brand)}\t{g(i_qp)}\t{g(i_up)}\n"
                            )
                    text_out.write(
                        f"A\t{short_name}\tOK\t{len(valid_stores)}\t{rows_out}\t{promo1_rows}\n"
                    )
            except zipfile.BadZipFile:
                text_out.write(f"A\t{short_name}\tCORRUPT_ZIP\t0\t0\t0\n")
            except Exception as exc:
                err_msg = clean_cell(str(exc))[:120]
                text_out.write(f"A\t{short_name}\tERROR:{err_msg}\t0\t0\t0\n")
finally:
    text_out.flush()
    text_out.close()
    gz_out.close()
"""


@dataclass(frozen=True)
class ArticleMeta:
    """Cleaned metadata cached per EAN for fast historical enrichment."""

    ean: str
    name: str
    clean_description: str
    brand_name: str
    package: Optional[str]
    package_amount: Optional[float]
    package_unit: Optional[str]
    department: str
    subcategory: str


@dataclass(frozen=True)
class DayExtractionStats:
    """Summary metrics produced after extracting a single daily SEPA archive."""

    price_date: date
    source: str
    stores_count: int
    prices_count: int
    promo1_count: int
    corrupt_zips: int
    parquet_path: Path


def _parse_float(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    txt = raw.strip().replace(",", ".")
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError:
        return None


def load_public_article_cache(public_db_path: Optional[Path]) -> Dict[str, ArticleMeta]:
    """Preloads cleaned article metadata and taxonomy from ``public.sqlite`` if available."""
    cache: Dict[str, ArticleMeta] = {}
    if public_db_path is None or not public_db_path.is_file():
        return cache

    uri = f"{public_db_path.resolve().as_uri()}?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        cur = con.cursor()
        sql = """
            SELECT
                a.ean,
                COALESCE(a.name, ''),
                COALESCE(a.clean_description, ''),
                COALESCE(a.brand_name, ''),
                a.package,
                a.package_amount,
                a.package_unit,
                COALESCE(p.name, 'Almacén') AS department,
                COALESCE(c.name, 'Almacén General') AS subcategory
            FROM articles a
            LEFT JOIN categories c ON a.category_id = c.id
            LEFT JOIN categories p ON c.parent_id = p.id
        """
        for row in cur.execute(sql):
            ean = str(row[0]).strip()
            if not ean:
                continue
            cache[ean] = ArticleMeta(
                ean=ean,
                name=str(row[1]),
                clean_description=str(row[2]),
                brand_name=str(row[3]),
                package=str(row[4]) if row[4] is not None else None,
                package_amount=float(row[5]) if row[5] is not None else None,
                package_unit=str(row[6]) if row[6] is not None else None,
                department=str(row[7]),
                subcategory=str(row[8]),
            )
    finally:
        con.close()
    logger.info("Preloaded %d articles from %s", len(cache), public_db_path)
    return cache


class _RawStreamParser:
    """Consumes TSV records (local or remote SSH) and enriches articles/promos/unit prices."""

    def __init__(
        self,
        price_date: date,
        article_cache: Dict[str, ArticleMeta],
        article_cleaner: ArticleCleaner,
        taxonomy_classifier: TaxonomyClassifier,
    ) -> None:
        self._price_date = price_date
        self._price_date_iso = price_date.isoformat()
        self._article_cache = article_cache
        self._cleaner = article_cleaner
        self._classifier = taxonomy_classifier
        self.stores: Dict[str, Tuple[Any, ...]] = {}
        self.prices: Dict[Tuple[str, str], Tuple[Any, ...]] = {}
        self.articles_seen: Dict[str, ArticleMeta] = {}
        self.audits: List[Tuple[Any, ...]] = []
        self.promo1_count: int = 0
        self.corrupt_zips: int = 0

    def _resolve_article(
        self,
        ean: str,
        raw_desc: str,
        raw_brand: str,
        raw_q: str,
        raw_u: str,
    ) -> ArticleMeta:
        meta = self._article_cache.get(ean)
        if meta is not None:
            if meta.package_amount is None or not meta.package_unit:
                q_val = _parse_float(raw_q)
                if q_val and q_val > 0 and raw_u:
                    meta = ArticleMeta(
                        ean=meta.ean,
                        name=meta.name,
                        clean_description=meta.clean_description,
                        brand_name=meta.brand_name,
                        package=meta.package or f"{raw_q} {raw_u}".strip(),
                        package_amount=q_val,
                        package_unit=raw_u.lower(),
                        department=meta.department,
                        subcategory=meta.subcategory,
                    )
                    self._article_cache[ean] = meta
            return meta

        raw_pkg = f"{raw_q} {raw_u}".strip()
        cleaned = self._cleaner.process(
            ean=ean,
            raw_description=raw_desc,
            raw_brand=raw_brand,
            raw_package=raw_pkg,
        )
        classification = self._classifier.classify(cleaned)
        pkg_amt = cleaned.package_amount
        pkg_unit = cleaned.package_unit
        if pkg_amt is None or not pkg_unit:
            q_val = _parse_float(raw_q)
            if q_val and q_val > 0 and raw_u:
                pkg_amt = q_val
                pkg_unit = raw_u.lower()

        meta = ArticleMeta(
            ean=ean,
            name=cleaned.name,
            clean_description=cleaned.clean_description,
            brand_name=cleaned.brand_name or "",
            package=cleaned.package or (raw_pkg or None),
            package_amount=pkg_amt,
            package_unit=pkg_unit,
            department=classification.department,
            subcategory=classification.subcategory,
        )
        self._article_cache[ean] = meta
        return meta

    def feed_line(self, line: str) -> None:
        parts = line.rstrip("\n").split("\t")
        if not parts:
            return
        tag = parts[0]
        if tag == "S" and len(parts) >= 8:
            code = parts[1]
            chain = normalize_chain_name(parts[2])
            branch = normalize_branch_name(parts[3])
            addr = parts[4] or ""
            city = normalize_city(parts[5])
            lat = _parse_float(parts[6])
            lon = _parse_float(parts[7])
            self.stores[code] = (
                self._price_date_iso,
                code,
                chain,
                branch,
                addr,
                city,
                "" if lat is None else lat,
                "" if lon is None else lon,
            )
        elif tag == "P" and len(parts) >= 15:
            store_code = parts[1]
            ean = parts[2]
            p_list = _parse_float(parts[3])
            if p_list is None or p_list <= 0:
                return
            store_row = self.stores.get(store_code)
            if store_row is None:
                return
            chain = str(store_row[2])
            city = str(store_row[5])

            p_ref = _parse_float(parts[4])
            q_ref = _parse_float(parts[5])
            u_ref = parts[6] or ""
            raw_p1 = _parse_float(parts[7])
            raw_l1 = parts[8] or ""
            raw_p2 = _parse_float(parts[9])
            raw_l2 = parts[10] or ""

            p1_clean, p1_type, dq1 = classify_promo(raw_p1, p_list, raw_l1 or None)
            p2_clean, p2_type, dq2 = classify_promo(raw_p2, p_list, raw_l2 or None)
            dq_flags = dq1 | dq2
            if p1_clean is not None:
                self.promo1_count += 1

            meta = self._resolve_article(
                ean, parts[11], parts[12], parts[13], parts[14]
            )
            self.articles_seen[ean] = meta

            unit_price, unit_base = normalize_unit_price(
                p_list, meta.package_amount, meta.package_unit
            )
            if unit_price is None and p_ref is not None and p_ref > 0 and u_ref:
                unit_price, unit_base = normalize_unit_price(p_ref, q_ref or 1.0, u_ref)

            self.prices[(store_code, ean)] = (
                self._price_date_iso,
                store_code,
                city,
                chain,
                ean,
                round(p_list, 2),
                int(round(p_list)),
                "" if p1_clean is None else p1_clean,
                raw_l1 if p1_clean is not None else "",
                p1_type,
                "" if p2_clean is None else p2_clean,
                raw_l2 if p2_clean is not None else "",
                p2_type,
                round(p_ref, 2) if (p_ref is not None and p_ref > 0) else "",
                q_ref if (q_ref is not None and q_ref > 0) else "",
                u_ref,
                "" if unit_price is None else unit_price,
                "" if unit_base is None else unit_base,
                dq_flags,
            )
        elif tag == "A" and len(parts) >= 6:
            status = parts[2]
            if status == "CORRUPT_ZIP":
                self.corrupt_zips += 1
            self.audits.append(
                (
                    self._price_date_iso,
                    parts[1],
                    status,
                    int(parts[3] or 0),
                    int(parts[4] or 0),
                    int(parts[5] or 0),
                )
            )


def _iter_local_zip_tsv_lines(zip_path: Path, target_region: str) -> Iterable[str]:
    """Reads a local daily SEPA zip in-memory with C-speed bytes prefix filtering."""
    reg = target_region.strip().upper()

    def clean_cell(val: Optional[str]) -> str:
        if not val:
            return ""
        return val.replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()

    with zipfile.ZipFile(zip_path, "r") as outer:
        inner_zips = sorted(n for n in outer.namelist() if n.lower().endswith(".zip"))
        for inner_name in inner_zips:
            short_name = Path(inner_name).name
            try:
                raw_bytes = outer.read(inner_name)
                with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as inner:
                    names = inner.namelist()
                    suc_name = next(
                        (m for m in names if Path(m).name.lower() == "sucursales.csv"),
                        None,
                    )
                    prod_name = next(
                        (m for m in names if Path(m).name.lower() == "productos.csv"),
                        None,
                    )
                    com_name = next(
                        (m for m in names if Path(m).name.lower() == "comercio.csv"),
                        None,
                    )
                    if not suc_name or not prod_name:
                        yield f"A\t{short_name}\tMISSING_CSV\t0\t0\t0\n"
                        continue

                    comercio_map: Dict[Tuple[str, str], str] = {}
                    if com_name:
                        com_txt = inner.read(com_name).decode(
                            "utf-8-sig", errors="replace"
                        )
                        for row in csv.DictReader(io.StringIO(com_txt), delimiter="|"):
                            ic = (row.get("id_comercio") or "").strip()
                            ib = (row.get("id_bandera") or "").strip()
                            bn = clean_cell(row.get("comercio_bandera_nombre"))
                            if ic and ib:
                                comercio_map[(ic, ib)] = bn

                    valid_stores: Dict[Tuple[str, str, str], str] = {}
                    suc_txt = inner.read(suc_name).decode("utf-8-sig", errors="replace")
                    for row in csv.DictReader(io.StringIO(suc_txt), delimiter="|"):
                        prov = (row.get("sucursales_provincia") or "").strip().upper()
                        if reg != "ALL" and prov != reg:
                            continue
                        ic = (row.get("id_comercio") or "").strip()
                        ib = (row.get("id_bandera") or "").strip()
                        isuc = (row.get("id_sucursal") or "").strip()
                        if not ic or not ib or not isuc:
                            continue
                        code = f"{ic}-{ib}-{isuc}"
                        valid_stores[(ic, ib, isuc)] = code
                        chain = comercio_map.get((ic, ib)) or "Supermercado"
                        branch = clean_cell(row.get("sucursales_nombre")) or "Sucursal"
                        city = clean_cell(row.get("sucursales_localidad")) or "General"
                        calle = clean_cell(row.get("sucursales_calle"))
                        num = clean_cell(row.get("sucursales_numero"))
                        addr = f"{calle} {num}".strip()
                        lat = clean_cell(row.get("sucursales_latitud"))
                        lon = clean_cell(row.get("sucursales_longitud"))
                        yield f"S\t{code}\t{chain}\t{branch}\t{addr}\t{city}\t{lat}\t{lon}\n"

                    if not valid_stores:
                        yield f"A\t{short_name}\tNO_REGION_STORES\t0\t0\t0\n"
                        continue

                    seen_keys: set[Tuple[str, str]] = set()
                    rows_out = 0
                    promo1_rows = 0
                    with inner.open(prod_name, "r") as pf:
                        header_bytes = pf.readline()
                        cols = [
                            c.strip()
                            for c in header_bytes.decode("utf-8-sig", errors="replace")
                            .strip()
                            .split("|")
                        ]
                        col_idx = {c: i for i, c in enumerate(cols)}
                        i_ic = col_idx.get("id_comercio", -1)
                        i_ib = col_idx.get("id_bandera", -1)
                        i_isuc = col_idx.get("id_sucursal", -1)
                        i_ean = col_idx.get("id_producto", -1)
                        i_pl = col_idx.get("productos_precio_lista", -1)
                        i_pr = col_idx.get("productos_precio_referencia", -1)
                        i_qr = col_idx.get("productos_cantidad_referencia", -1)
                        i_ur = col_idx.get("productos_unidad_medida_referencia", -1)
                        i_p1 = col_idx.get("productos_precio_unitario_promo1", -1)
                        i_l1 = col_idx.get("productos_leyenda_promo1", -1)
                        i_p2 = col_idx.get("productos_precio_unitario_promo2", -1)
                        i_l2 = col_idx.get("productos_leyenda_promo2", -1)
                        i_desc = col_idx.get("productos_descripcion", -1)
                        i_brand = col_idx.get("productos_marca", -1)
                        i_qp = col_idx.get("productos_cantidad_presentacion", -1)
                        i_up = col_idx.get("productos_unidad_medida_presentacion", -1)
                        if i_ic < 0 or i_ib < 0 or i_isuc < 0 or i_ean < 0 or i_pl < 0:
                            yield f"A\t{short_name}\tMISSING_COLS\t{len(valid_stores)}\t0\t0\n"
                            continue

                        fast_prefix = i_ic == 0 and i_ib == 1 and i_isuc == 2
                        prefix_tuple = (
                            tuple(
                                f"{ic}|{ib}|{isuc}|".encode("utf-8")
                                for (ic, ib, isuc) in valid_stores
                            )
                            if fast_prefix
                            else ()
                        )

                        for b_line in pf:
                            if fast_prefix and not b_line.startswith(prefix_tuple):
                                continue
                            parts = (
                                b_line.decode("utf-8", errors="replace")
                                .rstrip("\r\n")
                                .split("|")
                            )
                            n_parts = len(parts)
                            if n_parts <= max(i_ic, i_ib, i_isuc, i_ean, i_pl):
                                continue
                            store_code = valid_stores.get(
                                (
                                    parts[i_ic].strip(),
                                    parts[i_ib].strip(),
                                    parts[i_isuc].strip(),
                                )
                            )
                            if store_code is None:
                                continue
                            ean = clean_cell(parts[i_ean])
                            if not ean:
                                continue
                            key = (store_code, ean)
                            if key in seen_keys:
                                continue
                            seen_keys.add(key)

                            def g(idx: int) -> str:
                                return (
                                    clean_cell(parts[idx])
                                    if (0 <= idx < n_parts)
                                    else ""
                                )

                            p1 = g(i_p1)
                            l1 = g(i_l1)
                            if p1 or l1:
                                promo1_rows += 1
                            rows_out += 1
                            yield (
                                f"P\t{store_code}\t{ean}\t{g(i_pl)}\t{g(i_pr)}\t{g(i_qr)}\t{g(i_ur)}\t"
                                f"{p1}\t{l1}\t{g(i_p2)}\t{g(i_l2)}\t{g(i_desc)}\t{g(i_brand)}\t{g(i_qp)}\t{g(i_up)}\n"
                            )
                    yield f"A\t{short_name}\tOK\t{len(valid_stores)}\t{rows_out}\t{promo1_rows}\n"
            except zipfile.BadZipFile:
                yield f"A\t{short_name}\tCORRUPT_ZIP\t0\t0\t0\n"
            except Exception as exc:
                err_msg = clean_cell(str(exc))[:120]
                yield f"A\t{short_name}\tERROR:{err_msg}\t0\t0\t0\n"


def _atomic_copy_parquet(
    con: duckdb.DuckDBPyConnection, query: str, target_path: Path
) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.{os.getpid()}.tmp.parquet")
    try:
        escaped = str(tmp_path).replace("'", "''")
        con.execute(f"COPY ({query}) TO '{escaped}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        tmp_path.replace(target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _rows_to_parquet_fast(
    con: duckdb.DuckDBPyConnection,
    rows: Iterable[Tuple[Any, ...]],
    columns_sql: Dict[str, str],
    order_by: str,
    target_path: Path,
) -> None:
    """Streams rows through a temporary UTF-8 CSV into DuckDB C++ ``read_csv`` -> ZSTD Parquet."""
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".csv", newline="", delete=False
    ) as tf:
        csv_path = Path(tf.name)
        writer = csv.writer(tf, lineterminator="\n")
        writer.writerow(list(columns_sql.keys()))
        writer.writerows(rows)

    try:
        cols_spec = ", ".join(f"'{k}': '{v}'" for k, v in columns_sql.items())
        csv_esc = str(csv_path).replace("'", "''")
        query = (
            f"SELECT * FROM read_csv('{csv_esc}', header=true, delim=',', "
            f"quote='\"', escape='\"', nullstr='', "
            f"columns={{{cols_spec}}}) ORDER BY {order_by}"
        )
        _atomic_copy_parquet(con, query, target_path)
    finally:
        csv_path.unlink(missing_ok=True)


class DuckDbHistoryStore:
    """Manages the immutable Parquet + DuckDB historical store for Chubut SEPA prices."""

    def __init__(self, history_dir: Path) -> None:
        self.history_dir = history_dir.expanduser().resolve()
        self.prices_dir = self.history_dir / "prices"
        self.audit_dir = self.history_dir / "ingest_audit"
        self.daily_stores_dir = self.history_dir / "daily_stores"
        self.daily_articles_dir = self.history_dir / "daily_articles"
        self.duckdb_path = self.history_dir / "chubut_history.duckdb"
        for d in (
            self.history_dir,
            self.prices_dir,
            self.audit_dir,
            self.daily_stores_dir,
            self.daily_articles_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

    def day_price_path(self, price_date: date) -> Path:
        return (
            self.prices_dir
            / f"year={price_date.year:04d}"
            / f"month={price_date.month:02d}"
            / f"day={price_date.isoformat()}.parquet"
        )

    def day_audit_path(self, price_date: date) -> Path:
        return self.audit_dir / f"day={price_date.isoformat()}.parquet"

    def day_stores_path(self, price_date: date) -> Path:
        return self.daily_stores_dir / f"day={price_date.isoformat()}.parquet"

    def day_articles_path(self, price_date: date) -> Path:
        return self.daily_articles_dir / f"day={price_date.isoformat()}.parquet"

    def list_ingested_dates(self) -> List[date]:
        dates: List[date] = []
        for p in sorted(self.prices_dir.glob("year=*/month=*/day=*.parquet")):
            stem = p.stem
            if stem.startswith("day="):
                try:
                    dates.append(date.fromisoformat(stem[4:]))
                except ValueError:
                    continue
        return sorted(set(dates))

    def _persist_parsed_day(
        self, parser: _RawStreamParser, price_date: date, source_label: str
    ) -> DayExtractionStats:
        con = duckdb.connect(":memory:")
        try:
            price_target = self.day_price_path(price_date)
            _rows_to_parquet_fast(
                con,
                parser.prices.values(),
                {
                    "price_date": "DATE",
                    "store_code": "VARCHAR",
                    "city": "VARCHAR",
                    "chain_name": "VARCHAR",
                    "ean": "VARCHAR",
                    "price_list": "DOUBLE",
                    "price_list_int": "INTEGER",
                    "promo1_price": "DOUBLE",
                    "promo1_legend": "VARCHAR",
                    "promo1_type": "VARCHAR",
                    "promo2_price": "DOUBLE",
                    "promo2_legend": "VARCHAR",
                    "promo2_type": "VARCHAR",
                    "sepa_ref_price": "DOUBLE",
                    "sepa_ref_qty": "DOUBLE",
                    "sepa_ref_unit": "VARCHAR",
                    "unit_price_list": "DOUBLE",
                    "unit_base": "VARCHAR",
                    "dq_flags": "USMALLINT",
                },
                "city, store_code, ean",
                price_target,
            )

            _rows_to_parquet_fast(
                con,
                parser.stores.values(),
                {
                    "price_date": "DATE",
                    "store_code": "VARCHAR",
                    "chain_name": "VARCHAR",
                    "branch_name": "VARCHAR",
                    "address": "VARCHAR",
                    "city": "VARCHAR",
                    "latitude": "DOUBLE",
                    "longitude": "DOUBLE",
                },
                "store_code",
                self.day_stores_path(price_date),
            )

            art_rows = (
                (
                    m.ean,
                    m.name,
                    m.clean_description,
                    m.brand_name,
                    "" if m.package is None else m.package,
                    "" if m.package_amount is None else m.package_amount,
                    "" if m.package_unit is None else m.package_unit,
                    m.department,
                    m.subcategory,
                )
                for m in parser.articles_seen.values()
            )
            _rows_to_parquet_fast(
                con,
                art_rows,
                {
                    "ean": "VARCHAR",
                    "name": "VARCHAR",
                    "clean_description": "VARCHAR",
                    "brand_name": "VARCHAR",
                    "package": "VARCHAR",
                    "package_amount": "DOUBLE",
                    "package_unit": "VARCHAR",
                    "department": "VARCHAR",
                    "subcategory": "VARCHAR",
                },
                "ean",
                self.day_articles_path(price_date),
            )

            _rows_to_parquet_fast(
                con,
                parser.audits,
                {
                    "price_date": "DATE",
                    "archive_name": "VARCHAR",
                    "status": "VARCHAR",
                    "stores_count": "INTEGER",
                    "rows_extracted": "INTEGER",
                    "promo1_rows": "INTEGER",
                },
                "archive_name",
                self.day_audit_path(price_date),
            )
        finally:
            con.close()

        return DayExtractionStats(
            price_date=price_date,
            source=source_label,
            stores_count=len(parser.stores),
            prices_count=len(parser.prices),
            promo1_count=parser.promo1_count,
            corrupt_zips=parser.corrupt_zips,
            parquet_path=price_target,
        )

    def ingest_local_zip(
        self,
        zip_path: Path,
        price_date: date,
        *,
        region: str = "AR-U",
        article_cache: Optional[Dict[str, ArticleMeta]] = None,
    ) -> DayExtractionStats:
        """Extracts a single local raw SEPA zip archive into immutable daily Parquet."""
        cache = article_cache if article_cache is not None else {}
        parser = _RawStreamParser(
            price_date=price_date,
            article_cache=cache,
            article_cleaner=ArticleCleaner(),
            taxonomy_classifier=TaxonomyClassifier(),
        )
        for line in _iter_local_zip_tsv_lines(zip_path, region):
            parser.feed_line(line)
        return self._persist_parsed_day(parser, price_date, f"local:{zip_path.name}")

    def ingest_remote_ssh_day(
        self,
        ssh_target: str,
        remote_raw_dir: str,
        price_date: date,
        *,
        region: str = "AR-U",
        article_cache: Optional[Dict[str, ArticleMeta]] = None,
        ssh_timeout: int = 30,
    ) -> DayExtractionStats:
        """Streams a single day's regional SEPA records strictly read-only over SSH."""
        cache = article_cache if article_cache is not None else {}
        parser = _RawStreamParser(
            price_date=price_date,
            article_cache=cache,
            article_cleaner=ArticleCleaner(),
            taxonomy_classifier=TaxonomyClassifier(),
        )
        remote_cmd = (
            f"python3 - {shlex.quote(remote_raw_dir)} "
            f"{shlex.quote(price_date.isoformat())} {shlex.quote(region)}"
        )
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={ssh_timeout}",
            ssh_target,
            remote_cmd,
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        assert proc.stdout is not None
        assert proc.stderr is not None

        proc.stdin.write(REMOTE_STREAM_ARU_SCRIPT.encode("utf-8"))
        proc.stdin.close()

        with gzip.GzipFile(fileobj=proc.stdout, mode="rb") as gz_in:
            with io.TextIOWrapper(gz_in, encoding="utf-8", errors="replace") as txt_in:
                for line in txt_in:
                    parser.feed_line(line)

        stderr_data = proc.stderr.read().decode("utf-8", errors="replace").strip()
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(
                f"Remote SSH stream failed for {price_date.isoformat()} "
                f"(exit={ret}): {stderr_data}"
            )
        return self._persist_parsed_day(parser, price_date, f"ssh:{ssh_target}")

    def finalize_catalog_and_dq(
        self,
        *,
        memory_limit: str = "2GB",
        threads: int = 2,
    ) -> Dict[str, int]:
        """Materializes dimension tables, cross-store & bounce-back DQ anomalies, and DuckDB views."""
        if threads < 1:
            raise ValueError(f"threads must be >= 1, got {threads}")

        ingested = self.list_ingested_dates()
        if not ingested:
            raise ValueError(f"No daily Parquet partitions found in {self.prices_dir}")

        prices_glob = str(self.prices_dir / "year=*/month=*/day=*.parquet").replace(
            "'", "''"
        )
        stores_glob = str(self.daily_stores_dir / "day=*.parquet").replace("'", "''")
        articles_glob = str(self.daily_articles_dir / "day=*.parquet").replace(
            "'", "''"
        )
        audit_glob = str(self.audit_dir / "day=*.parquet").replace("'", "''")

        spill_dir = self.history_dir / "chubut_history.duckdb.tmp"
        spill_dir.mkdir(parents=True, exist_ok=True)
        spill_esc = str(spill_dir).replace("'", "''")
        mem_esc = memory_limit.strip().replace("'", "''")

        con = duckdb.connect(str(self.duckdb_path))
        try:
            con.execute(f"SET memory_limit = '{mem_esc}'")
            con.execute(f"SET threads = {int(threads)}")
            con.execute("SET preserve_insertion_order = false")
            con.execute(f"SET temp_directory = '{spill_esc}'")

            tier_rows = [
                (
                    info.city,
                    info.tier,
                    info.tier_label_es,
                    info.zone_es,
                    info.is_multi_chain,
                    info.hub_city,
                    info.approx_road_km_to_hub,
                )
                for info in CHUBUT_CITY_METADATA.values()
            ]
            con.execute(
                """
                CREATE OR REPLACE TEMP TABLE tmp_city_tiers (
                    city VARCHAR,
                    city_tier VARCHAR,
                    tier_label_es VARCHAR,
                    zone_es VARCHAR,
                    is_multi_chain BOOLEAN,
                    hub_city VARCHAR,
                    approx_road_km_to_hub DOUBLE
                )
                """
            )
            con.executemany(
                "INSERT INTO tmp_city_tiers VALUES (?,?,?,?,?,?,?)", tier_rows
            )

            dim_stores_path = self.history_dir / "dim_stores.parquet"
            _atomic_copy_parquet(
                con,
                f"""
                WITH raw_s AS (
                    SELECT * FROM read_parquet('{stores_glob}')
                ),
                latest_s AS (
                    SELECT
                        store_code,
                        arg_max(chain_name, price_date) AS chain_name,
                        arg_max(branch_name, price_date) AS branch_name,
                        arg_max(address, price_date) AS address,
                        arg_max(city, price_date) AS city,
                        arg_max(latitude, price_date) AS latitude,
                        arg_max(longitude, price_date) AS longitude,
                        MIN(price_date) AS first_seen_date,
                        MAX(price_date) AS last_seen_date,
                        COUNT(DISTINCT price_date) AS active_days
                    FROM raw_s
                    GROUP BY store_code
                ),
                promo_stats AS (
                    SELECT
                        store_code,
                        COUNT(*) AS total_price_rows,
                        SUM(CASE WHEN promo1_price IS NOT NULL THEN 1 ELSE 0 END) AS promo1_rows,
                        COUNT(DISTINCT CASE WHEN promo1_price IS NOT NULL THEN price_date END) AS promo1_days
                    FROM read_parquet('{prices_glob}', hive_partitioning=true)
                    GROUP BY store_code
                )
                SELECT
                    l.*,
                    COALESCE(p.total_price_rows, 0) AS total_price_rows,
                    COALESCE(p.promo1_rows, 0) AS promo1_rows,
                    COALESCE(p.promo1_days, 0) AS promo1_days,
                    (COALESCE(p.promo1_rows, 0) > 0) AS reports_promo1,
                    COALESCE(t.city_tier, 'Tier 2c') AS city_tier,
                    COALESCE(t.tier_label_es, 'Sin clasificar') AS tier_label_es,
                    COALESCE(t.zone_es, 'Chubut') AS zone_es,
                    COALESCE(t.is_multi_chain, FALSE) AS is_multi_chain,
                    t.hub_city,
                    t.approx_road_km_to_hub
                FROM latest_s l
                LEFT JOIN promo_stats p ON l.store_code = p.store_code
                LEFT JOIN tmp_city_tiers t ON l.city = t.city
                ORDER BY l.city, l.chain_name, l.store_code
                """,
                dim_stores_path,
            )

            dim_articles_path = self.history_dir / "dim_articles.parquet"
            _atomic_copy_parquet(
                con,
                f"""
                SELECT
                    ean,
                    ANY_VALUE(name) AS name,
                    ANY_VALUE(clean_description) AS clean_description,
                    ANY_VALUE(brand_name) AS brand_name,
                    ANY_VALUE(package) AS package,
                    ANY_VALUE(package_amount) AS package_amount,
                    ANY_VALUE(package_unit) AS package_unit,
                    ANY_VALUE(department) AS department,
                    ANY_VALUE(subcategory) AS subcategory
                FROM read_parquet('{articles_glob}')
                GROUP BY ean
                ORDER BY ean
                """,
                dim_articles_path,
            )

            dq_anomalies_path = self.history_dir / "dq_anomalies.parquet"
            con.execute(
                """
                CREATE OR REPLACE TEMP TABLE tmp_dq_anomalies (
                    price_date DATE,
                    store_code VARCHAR,
                    city VARCHAR,
                    chain_name VARCHAR,
                    ean VARCHAR,
                    anomaly_flag USMALLINT,
                    reason VARCHAR,
                    observed_price DOUBLE,
                    baseline_price DOUBLE,
                    ratio DOUBLE
                )
                """
            )
            # Run each DQ detector sequentially over independent partitions so peak
            # memory stays bounded on low-RAM hosts without spilling gigabytes to disk.
            date_batch_size = 15
            for idx in range(0, len(ingested), date_batch_size):
                batch_paths = [
                    str(self.day_price_path(d)).replace("'", "''")
                    for d in ingested[idx : idx + date_batch_size]
                ]
                files_sql = ", ".join(f"'{p}'" for p in batch_paths)
                con.execute(
                    f"""
                    INSERT INTO tmp_dq_anomalies
                    WITH p AS (
                        SELECT
                            price_date,
                            store_code,
                            city,
                            chain_name,
                            ean,
                            price_list
                        FROM read_parquet([{files_sql}])
                    ),
                    city_med AS (
                        SELECT
                            price_date,
                            city,
                            ean,
                            MEDIAN(price_list) AS med_price
                        FROM p
                        GROUP BY price_date, city, ean
                        HAVING COUNT(*) >= 3
                    )
                    SELECT
                        p.price_date,
                        p.store_code,
                        p.city,
                        p.chain_name,
                        p.ean,
                        {DQ_CROSS_STORE_OUTLIER}::USMALLINT AS anomaly_flag,
                        'CROSS_STORE_OUTLIER' AS reason,
                        p.price_list AS observed_price,
                        cm.med_price AS baseline_price,
                        ROUND(p.price_list / cm.med_price, 4) AS ratio
                    FROM p
                    JOIN city_med cm
                      ON p.price_date = cm.price_date
                     AND p.city = cm.city
                     AND p.ean = cm.ean
                    WHERE cm.med_price > 0
                      AND (p.price_list / cm.med_price > 3.0 OR p.price_list / cm.med_price < 0.333333)
                    """
                )

            stores_esc_early = str(dim_stores_path).replace("'", "''")
            store_codes = [
                str(row[0])
                for row in con.execute(
                    f"SELECT store_code FROM read_parquet('{stores_esc_early}') ORDER BY city, store_code"
                ).fetchall()
            ]
            store_batch_size = 4
            for idx in range(0, len(store_codes), store_batch_size):
                batch_codes = store_codes[idx : idx + store_batch_size]
                codes_sql = ", ".join(
                    "'" + code.replace("'", "''") + "'" for code in batch_codes
                )
                con.execute(
                    f"""
                    INSERT INTO tmp_dq_anomalies
                    WITH seq AS (
                        SELECT
                            price_date,
                            store_code,
                            city,
                            chain_name,
                            ean,
                            price_list,
                            LAG(price_date) OVER w AS prev_date,
                            LAG(price_list) OVER w AS prev_price,
                            LEAD(price_date, 1) OVER w AS next1_date,
                            LEAD(price_list, 1) OVER w AS next1_price,
                            LEAD(price_date, 2) OVER w AS next2_date,
                            LEAD(price_list, 2) OVER w AS next2_price
                        FROM read_parquet('{prices_glob}', hive_partitioning=true)
                        WHERE store_code IN ({codes_sql})
                        WINDOW w AS (PARTITION BY store_code, ean ORDER BY price_date)
                    )
                    SELECT
                        price_date,
                        store_code,
                        city,
                        chain_name,
                        ean,
                        {DQ_BOUNCE_BACK_OUTLIER}::USMALLINT AS anomaly_flag,
                        'BOUNCE_BACK_OUTLIER' AS reason,
                        price_list AS observed_price,
                        prev_price AS baseline_price,
                        ROUND(price_list / prev_price, 4) AS ratio
                    FROM seq
                    WHERE prev_price IS NOT NULL
                      AND prev_price > 0
                      AND date_diff('day', prev_date, price_date) <= 3
                      AND (price_list / prev_price >= 2.0 OR price_list / prev_price <= 0.5)
                      AND (
                          (
                              next1_price IS NOT NULL
                              AND date_diff('day', price_date, next1_date) <= 3
                              AND ABS(next1_price - prev_price) / prev_price <= 0.10
                          )
                          OR (
                              next2_price IS NOT NULL
                              AND date_diff('day', price_date, next2_date) <= 4
                              AND ABS(next2_price - prev_price) / prev_price <= 0.10
                          )
                      )
                    """
                )

            con.execute(
                f"""
                INSERT INTO tmp_dq_anomalies
                SELECT
                    price_date,
                    store_code,
                    city,
                    chain_name,
                    ean,
                    dq_flags AS anomaly_flag,
                    'PROMO_ANOMALY' AS reason,
                    price_list AS observed_price,
                    price_list AS baseline_price,
                    1.0 AS ratio
                FROM read_parquet('{prices_glob}', hive_partitioning=true)
                WHERE dq_flags != {DQ_CLEAN}
                """
            )
            _atomic_copy_parquet(
                con,
                """
                SELECT * FROM tmp_dq_anomalies
                ORDER BY price_date, city, store_code, ean
                """,
                dq_anomalies_path,
            )
            con.execute("DROP TABLE IF EXISTS tmp_dq_anomalies")

            feed_comp_path = self.history_dir / "feed_completeness.parquet"
            _atomic_copy_parquet(
                con,
                f"""
                WITH daily_counts AS (
                    SELECT
                        price_date,
                        city,
                        chain_name,
                        COUNT(DISTINCT store_code) AS stores_reported,
                        COUNT(DISTINCT ean) AS eans_reported,
                        COUNT(*) AS rows_reported,
                        SUM(CASE WHEN promo1_price IS NOT NULL THEN 1 ELSE 0 END) AS promo1_rows
                    FROM read_parquet('{prices_glob}', hive_partitioning=true)
                    GROUP BY price_date, city, chain_name
                ),
                baseline AS (
                    SELECT
                        city,
                        chain_name,
                        MEDIAN(stores_reported) AS med_stores,
                        MEDIAN(eans_reported) AS med_eans
                    FROM daily_counts
                    GROUP BY city, chain_name
                )
                SELECT
                    d.*,
                    b.med_stores,
                    b.med_eans,
                    ROUND(d.eans_reported / NULLIF(b.med_eans, 0), 4) AS ean_coverage_ratio,
                    (
                        d.stores_reported < b.med_stores
                        OR d.eans_reported < 0.5 * b.med_eans
                    ) AS partial_feed_day
                FROM daily_counts d
                JOIN baseline b ON d.city = b.city AND d.chain_name = b.chain_name
                ORDER BY d.price_date, d.city, d.chain_name
                """,
                feed_comp_path,
            )

            dq_esc = str(dq_anomalies_path).replace("'", "''")
            stores_esc = str(dim_stores_path).replace("'", "''")
            articles_esc = str(dim_articles_path).replace("'", "''")
            feed_esc = str(feed_comp_path).replace("'", "''")

            con.execute(
                f"""
                CREATE OR REPLACE VIEW v_raw_prices AS
                SELECT * FROM read_parquet('{prices_glob}', hive_partitioning=true)
                """
            )
            con.execute(
                f"""
                CREATE OR REPLACE VIEW v_dq_anomalies AS
                SELECT * FROM read_parquet('{dq_esc}')
                """
            )
            con.execute(
                f"""
                CREATE OR REPLACE VIEW v_stores AS
                SELECT * FROM read_parquet('{stores_esc}')
                """
            )
            con.execute(
                f"""
                CREATE OR REPLACE VIEW v_articles AS
                SELECT * FROM read_parquet('{articles_esc}')
                """
            )
            con.execute(
                f"""
                CREATE OR REPLACE VIEW v_ingest_audit AS
                SELECT * FROM read_parquet('{audit_glob}')
                """
            )
            con.execute(
                f"""
                CREATE OR REPLACE VIEW v_feed_completeness AS
                SELECT * FROM read_parquet('{feed_esc}')
                """
            )
            con.execute(
                """
                CREATE OR REPLACE VIEW v_clean_prices AS
                WITH bad_price_keys AS (
                    SELECT DISTINCT price_date, store_code, ean
                    FROM v_dq_anomalies
                    WHERE reason IN ('CROSS_STORE_OUTLIER', 'BOUNCE_BACK_OUTLIER')
                )
                SELECT p.*
                FROM v_raw_prices p
                ANTI JOIN bad_price_keys b
                  ON p.price_date = b.price_date
                 AND p.store_code = b.store_code
                 AND p.ean = b.ean
                WHERE p.price_list_int > 0
                """
            )

            summary = con.execute(
                """
                SELECT
                    (SELECT COUNT(DISTINCT price_date) FROM v_raw_prices),
                    (SELECT COUNT(*) FROM v_raw_prices),
                    (SELECT COUNT(*) FROM v_clean_prices),
                    (SELECT COUNT(*) FROM v_dq_anomalies),
                    (SELECT COUNT(*) FROM v_stores),
                    (SELECT COUNT(*) FROM v_articles)
                """
            ).fetchone()
            assert summary is not None
            return {
                "days": int(summary[0]),
                "raw_rows": int(summary[1]),
                "clean_rows": int(summary[2]),
                "dq_anomalies": int(summary[3]),
                "stores": int(summary[4]),
                "articles": int(summary[5]),
            }
        finally:
            con.close()


def discover_local_raw_dates(raw_dir: Path) -> List[Tuple[date, Path]]:
    """Lists ``(price_date, zip_path)`` pairs available in a local raw SEPA directory."""
    found: List[Tuple[date, Path]] = []
    if not raw_dir.is_dir():
        return found
    for entry in sorted(raw_dir.iterdir()):
        if not entry.is_dir():
            continue
        try:
            d = date.fromisoformat(entry.name)
        except ValueError:
            continue
        zip_path = entry / f"sepa_{entry.name}.zip"
        if zip_path.is_file():
            found.append((d, zip_path))
    return found


def discover_remote_raw_dates(
    ssh_target: str, remote_raw_dir: str, ssh_timeout: int = 15
) -> List[date]:
    """Lists available raw SEPA dates strictly read-only on a remote SSH host."""
    script = (
        "import sys; from pathlib import Path; "
        "raw = Path(sys.argv[1]).expanduser().resolve(); "
        "print('\\n'.join(sorted(p.name for p in raw.iterdir() "
        "if p.is_dir() and (p / f'sepa_{p.name}.zip').is_file())))"
    )
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={ssh_timeout}",
        ssh_target,
        f"python3 -c {shlex.quote(script)} {shlex.quote(remote_raw_dir)}",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Failed to list remote dates on {ssh_target}: {proc.stderr.strip()}"
        )
    dates: List[date] = []
    for line in proc.stdout.splitlines():
        token = line.strip()
        if not token:
            continue
        try:
            dates.append(date.fromisoformat(token))
        except ValueError:
            continue
    return sorted(dates)
