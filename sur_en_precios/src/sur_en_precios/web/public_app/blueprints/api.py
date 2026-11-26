import logging
import math

from flask import Blueprint, jsonify, request

from sur_en_precios.domain.models import ArticleSearchHit
from sur_en_precios.use_cases.search_articles import SearchArticlesUseCase
from sur_en_precios.web.public_app.database import (
    get_catalog_repository,
    get_price_repository,
    get_public_session,
)
from sur_en_precios.web.public_app.schemas import (
    ArticlePriceStatsQuery,
    ArticlePriceStatsResponseSchema,
    ArticleSearchFacetsSchema,
    ArticleSearchPaginatedSchema,
    ArticleSearchQuery,
    ArticleSearchResultSchema,
    BrandSuggestionSchema,
    CategoryArticlesQuery,
    EffectiveWindowSchema,
    SearchFacetItemSchema,
    StorePriceItemSchema,
)

logger = logging.getLogger("sur_en_precios.public_app.api")

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _serialize_search_hit(hit: ArticleSearchHit) -> dict:
    """Serializes an ArticleSearchHit into an ArticleSearchResultSchema dict."""
    art = hit.article
    ps = hit.price_summary
    return ArticleSearchResultSchema(
        ean=art.ean,
        name=art.name,
        brand=getattr(art, "brand_name", None) or "",
        category=getattr(art, "category_name", None) or "",
        package=getattr(art, "package", None) or "",
        min_price=ps.min_price if ps else None,
        max_price=ps.max_price if ps else None,
        reference_price=ps.reference_price if ps else None,
        stores_count=ps.stores_count if ps else 0,
        latest_price_date=(
            ps.latest_date.isoformat() if ps and ps.latest_date else None
        ),
    ).model_dump()


@api_bp.route("/articles/search")
def api_search_articles():
    query = ArticleSearchQuery.from_request_args(request.args)
    is_paginated_req = "page" in request.args or request.args.get("paginated") in (
        "1",
        "true",
        "yes",
    )

    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            price_repo = get_price_repository(session)
            use_case = SearchArticlesUseCase(cat_repo, price_repo)

            # Empty request with no filters returns empty cleanly
            explicit_browse = (
                "priced_only" in request.args or "include_unpriced" in request.args
            )
            if not query.has_active_filters and not explicit_browse and not query.city:
                if is_paginated_req:
                    resp = jsonify(
                        ArticleSearchPaginatedSchema(
                            items=[],
                            total=0,
                            page=query.page,
                            per_page=query.per_page,
                            total_pages=1,
                            effective_window=EffectiveWindowSchema(
                                priced_only=query.priced_only,
                                window_days=query.window_days,
                            ),
                        ).model_dump()
                    )
                    resp.headers["X-Total-Count"] = "0"
                    resp.headers["X-Page"] = str(query.page)
                    resp.headers["X-Total-Pages"] = "1"
                    resp.headers["X-Per-Page"] = str(query.per_page)
                    return resp
                resp = jsonify([])
                resp.headers["X-Total-Count"] = "0"
                return resp

            if is_paginated_req:
                criteria = query.to_criteria(include_facets=query.include_facets)
                page_result = use_case.execute(criteria)
                items_payload = [_serialize_search_hit(h) for h in page_result.hits]
                total_pages = max(1, math.ceil(page_result.total / query.per_page))

                facets_schema = None
                if query.include_facets:
                    facets_schema = ArticleSearchFacetsSchema(
                        brands=[
                            SearchFacetItemSchema(
                                value=f.value, label=f.label, count=f.count
                            )
                            for f in page_result.facets.brands
                        ],
                        categories=[
                            SearchFacetItemSchema(
                                value=f.value, label=f.label, count=f.count
                            )
                            for f in page_result.facets.categories
                        ],
                        available_date_min=(
                            page_result.facets.available_date_min.isoformat()
                            if page_result.facets.available_date_min
                            else None
                        ),
                        available_date_max=(
                            page_result.facets.available_date_max.isoformat()
                            if page_result.facets.available_date_max
                            else None
                        ),
                    )

                window_schema = EffectiveWindowSchema(
                    priced_only=query.priced_only,
                    window_days=query.window_days,
                    date_from=(
                        page_result.effective_date_from.isoformat()
                        if page_result.effective_date_from
                        else None
                    ),
                    date_to=(
                        page_result.effective_date_to.isoformat()
                        if page_result.effective_date_to
                        else None
                    ),
                    min_price=query.min_price,
                    max_price=query.max_price,
                )

                resp = jsonify(
                    ArticleSearchPaginatedSchema(
                        items=items_payload,
                        total=page_result.total,
                        page=query.page,
                        per_page=query.per_page,
                        total_pages=total_pages,
                        effective_window=window_schema,
                        facets=facets_schema,
                    ).model_dump()
                )
                resp.headers["X-Total-Count"] = str(page_result.total)
                resp.headers["X-Page"] = str(query.page)
                resp.headers["X-Total-Pages"] = str(total_pages)
                resp.headers["X-Per-Page"] = str(query.per_page)
                return resp
            else:
                per_page = query.limit if query.limit is not None else 1000
                criteria = query.to_criteria(
                    include_facets=False, page_override=1, per_page_override=per_page
                )
                page_result = use_case.execute(criteria)
                payload = [_serialize_search_hit(h) for h in page_result.hits]
                resp = jsonify(payload)
                resp.headers["X-Total-Count"] = str(page_result.total)
                return resp
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.exception(
            "API article search error (q=%r, brands=%r, mode=%s, city=%r): %s",
            query.q,
            query.brands,
            query.mode,
            query.city,
            exc,
        )
        return jsonify([]), 500


@api_bp.route("/brands/suggest")
def api_suggest_brands():
    query = ArticleSearchQuery.from_request_args(request.args)
    limit = query.limit if query.limit is not None else 20
    limit = max(1, min(50, limit))
    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            price_repo = get_price_repository(session)
            use_case = SearchArticlesUseCase(cat_repo, price_repo)
            criteria = query.to_criteria()
            suggestions = use_case.suggest_brands(
                prefix=query.q,
                limit=limit,
                price_window=criteria.price_window,
            )
            payload = [
                BrandSuggestionSchema(name=name, count=cnt).model_dump()
                for name, cnt in suggestions
            ]
            return jsonify(payload)
    except ValueError as val_err:
        return jsonify({"error": str(val_err)}), 400
    except Exception as exc:
        logger.exception("API brand suggest error (q=%r): %s", query.q, exc)
        return jsonify([]), 500


@api_bp.route("/categories/<slug>/articles")
def api_category_articles(slug: str):
    try:
        query = CategoryArticlesQuery(limit=request.args.get("limit", 150, type=int))
    except Exception:
        query = CategoryArticlesQuery(limit=150)

    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            articles = cat_repo.get_articles_by_subcategory(slug, limit=query.limit)
            payload = [
                ArticleSearchResultSchema(
                    ean=r.ean,
                    name=r.name,
                    brand=getattr(r, "brand_name", None) or "",
                    category=getattr(r, "category_name", None) or "",
                ).model_dump()
                for r in articles
            ]
            return jsonify(payload)
    except Exception as exc:
        logger.error("API category articles error (slug=%s): %s", slug, exc)
        return jsonify([]), 500


@api_bp.route("/articles/<ean>/price-stats")
def api_article_price_stats(ean: str):
    query = ArticlePriceStatsQuery.from_request(
        city=request.args.get("city"),
        date_str=request.args.get("date"),
    )

    try:
        with get_public_session() as session:
            price_repo = get_price_repository(session)
            stats = price_repo.get_article_price_stats(
                ean=ean, city=query.city, price_date=query.date
            )
            if not stats:
                return jsonify({"error": "Artículo no encontrado"}), 404

            store_prices = [
                StorePriceItemSchema(
                    chain_name=st.chain_name,
                    branch_name=st.branch_name,
                    city=st.city,
                    price=st.price,
                    unit_price=st.unit_price,
                    unit=st.unit,
                    date=st.date.isoformat() if st.date else None,
                )
                for st in stats.store_prices
            ]

            response = ArticlePriceStatsResponseSchema(
                ean=stats.ean,
                name=stats.name,
                clean_description=stats.clean_description,
                brand_name=stats.brand_name,
                package=stats.package,
                category_name=stats.category_name,
                date=stats.date.isoformat() if stats.date else None,
                city=stats.city,
                min_price=stats.min_price,
                max_price=stats.max_price,
                reference_price=stats.reference_price,
                price_dispersion=stats.price_dispersion,
                cheapest_store=stats.cheapest_store,
                most_expensive_store=stats.most_expensive_store,
                stores_count=stats.stores_count,
                store_prices=store_prices,
            )

            return jsonify(response.model_dump())
    except Exception as exc:
        logger.error("API article price stats error (ean=%s): %s", ean, exc)
        return jsonify({"error": "Error interno del servidor"}), 500
