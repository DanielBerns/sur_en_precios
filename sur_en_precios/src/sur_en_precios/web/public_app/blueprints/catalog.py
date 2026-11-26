import json
import logging
from datetime import date
from typing import Any

from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_babel import gettext as _
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from sur_en_precios.domain.cleaner.text_utils import strip_accents
from sur_en_precios.domain.models import ArticleSearchFacets, ArticleSearchHit
from sur_en_precios.domain.models_public import Category
from sur_en_precios.use_cases.search_articles import SearchArticlesUseCase
from sur_en_precios.web.public_app.database import (
    get_catalog_repository,
    get_price_repository,
    get_public_session,
    get_user_repository,
    get_user_session,
)
from sur_en_precios.web.public_app.schemas import (
    ArticlePriceStatsQuery,
    ArticleSearchQuery,
    Pagination,
)

logger = logging.getLogger("sur_en_precios.public_app.catalog")

catalog_bp = Blueprint("catalog", __name__)


def _resolve_search_cities(cat_repo, req_city: str | None) -> tuple[list[str], str]:
    """Returns available region cities and the canonical selected city ('' for all cities)."""
    config = current_app.config["APP_CONFIG"]
    cities = list(cat_repo.get_cities_for_region(config.get_region()))
    if not req_city:
        return cities, ""

    req_lower = req_city.lower()
    matching_city = next((c for c in cities if c.lower() == req_lower), None)
    if matching_city:
        return cities, matching_city

    req_unaccent = strip_accents(req_lower)
    matching_unaccent = next(
        (c for c in cities if strip_accents(c.lower()) == req_unaccent),
        None,
    )
    if matching_unaccent:
        return cities, matching_unaccent

    cities.append(req_city)
    return cities, req_city


def _parse_search_params() -> ArticleSearchQuery:
    """Parses and clamps multi-criteria search parameters from the current Flask request."""
    return ArticleSearchQuery.from_request_args(request.args)


def _render_search_page(
    params: ArticleSearchQuery,
    *,
    form_endpoint: str,
    run_search: bool,
) -> str:
    """Executes SearchArticlesUseCase and renders catalog/index.html with facets and filter context."""
    hits: list[ArticleSearchHit] = []
    products = []
    total_count = 0
    cities: list[str] = []
    selected_city = params.city or ""
    departments: list[Category] = []
    departments_data: list[dict[str, Any]] = []
    chains: list[str] = []
    package_units: list[str] = []
    facets = ArticleSearchFacets()
    effective_date_from: date | None = None
    effective_date_to: date | None = None
    available_date_min: date | None = None
    available_date_max: date | None = None
    category_label_map: dict[str, str] = {}
    department_label_map: dict[str, str] = {}

    try:
        with get_public_session() as pub_session:
            cat_repo = get_catalog_repository(pub_session)
            price_repo = get_price_repository(pub_session)

            cities, selected_city = _resolve_search_cities(cat_repo, params.city)
            departments = cat_repo.get_departments()
            departments_data = [
                {
                    "name": d.name,
                    "slug": d.slug,
                    "children": [
                        {"name": c.name, "slug": c.slug} for c in (d.children or [])
                    ],
                }
                for d in departments
            ]
            for d in departments:
                department_label_map[d.slug] = d.name
                for c in d.children or []:
                    category_label_map[c.slug] = c.name

            chains = cat_repo.get_available_chains(city=selected_city or None)
            package_units = cat_repo.get_available_package_units()
            available_date_min, available_date_max = price_repo.get_price_date_bounds()

            if run_search:
                use_case = SearchArticlesUseCase(cat_repo, price_repo)
                criteria = params.to_criteria(
                    city_override=selected_city or "",
                    include_facets=True,
                )
                page_result = use_case.execute(criteria)
                hits = list(page_result.hits)
                products = page_result.articles
                total_count = page_result.total
                facets = page_result.facets
                effective_date_from = page_result.effective_date_from
                effective_date_to = page_result.effective_date_to
    except ValueError as val_err:
        logger.warning("Invalid search filter bounds: %s", val_err)
        flash(
            _(
                "Los rangos de precios o fechas son inválidos (el valor mínimo no puede superar al máximo)."
            ),
            "error",
        )
    except Exception as exc:
        logger.exception("Error searching articles: %s", exc)
        flash(_("Ocurrió un error al realizar la búsqueda."), "error")

    pagination = Pagination(
        page=params.page,
        per_page=params.per_page,
        total_items=total_count,
        items=hits,
    )

    def build_search_url(**overrides: Any) -> str:
        url_kwargs = params.to_url_kwargs(
            city_override=selected_city,
            **overrides,
        )
        return url_for(form_endpoint, **url_kwargs)

    return render_template(
        "catalog/index.html",
        query=params.q,
        mode=params.mode,
        params=params,
        cities=cities,
        selected_city=selected_city,
        departments=departments,
        departments_data=departments_data,
        departments_json=json.dumps(departments_data),
        department_label_map=department_label_map,
        category_label_map=category_label_map,
        chains=chains,
        package_units=package_units,
        hits=hits,
        products=products,
        facets=facets,
        effective_date_from=effective_date_from,
        effective_date_to=effective_date_to,
        available_date_min=available_date_min,
        available_date_max=available_date_max,
        pagination=pagination,
        search_executed=run_search,
        form_endpoint=form_endpoint,
        build_search_url=build_search_url,
    )


@catalog_bp.route("/")
def index():
    params = _parse_search_params()
    if params.has_active_filters:
        return _render_search_page(
            params,
            form_endpoint="catalog.index",
            run_search=True,
        )

    # When no search criteria are provided, render the rich institutional landing page
    departments = []
    cities = []
    selected_city = params.city or ""
    try:
        with get_public_session() as pub_session:
            cat_repo = get_catalog_repository(pub_session)
            departments = cat_repo.get_departments()
            cities, selected_city = _resolve_search_cities(cat_repo, params.city)
    except Exception as exc:
        logger.debug("Could not load landing page catalog metadata: %s", exc)

    return render_template(
        "catalog/landing.html",
        departments=departments,
        cities=cities,
        selected_city=selected_city,
    )


@catalog_bp.route("/inicio")
@catalog_bp.route("/landing")
def landing():
    params = _parse_search_params()
    departments = []
    cities: list[str] = []
    selected_city = params.city or ""
    try:
        with get_public_session() as pub_session:
            cat_repo = get_catalog_repository(pub_session)
            departments = cat_repo.get_departments()
            cities, selected_city = _resolve_search_cities(cat_repo, params.city)
    except Exception as exc:
        logger.debug("Could not load landing page catalog metadata: %s", exc)

    return render_template(
        "catalog/landing.html",
        departments=departments,
        cities=cities,
        selected_city=selected_city,
    )


@catalog_bp.route("/buscar")
@catalog_bp.route("/productos")
def search_view():
    params = _parse_search_params()
    run_search = params.has_active_filters or bool(request.args)
    return _render_search_page(
        params,
        form_endpoint="catalog.search_view",
        run_search=run_search,
    )


@catalog_bp.route("/help")
@catalog_bp.route("/ayuda")
def help():
    return render_template("catalog/help.html")


@catalog_bp.route("/departments")
def departments():
    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            depts = cat_repo.get_departments()
            return render_template("catalog/departments.html", departments=depts)
    except Exception as exc:
        logger.error("Error loading departments: %s", exc)
        flash(_("Error al cargar las categorías."), "error")
        return render_template("catalog/departments.html", departments=[])


@catalog_bp.route("/department/<slug>")
def department_view(slug: str):
    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            dept = (
                session.execute(
                    select(Category).where(Category.slug == slug, Category.level == 1)
                )
                .scalars()
                .first()
            )
            if not dept:
                flash(_("Departamento no encontrado."), "error")
                return redirect(url_for("catalog.departments"))
            subcategories = cat_repo.get_subcategories(slug)
            return render_template(
                "catalog/department_view.html",
                department=dept,
                subcategories=subcategories,
            )
    except Exception as exc:
        logger.error("Error loading department %s: %s", slug, exc)
        flash(_("Error al cargar el departamento."), "error")
        return redirect(url_for("catalog.departments"))


@catalog_bp.route("/subcategory/<slug>")
def subcategory_view(slug: str):
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1

    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            sub = (
                session.execute(
                    select(Category)
                    .where(Category.slug == slug, Category.level == 2)
                    .options(joinedload(Category.parent))
                )
                .scalars()
                .first()
            )
            if not sub:
                flash(_("Subcategoría no encontrada."), "error")
                return redirect(url_for("catalog.departments"))
            articles, total_count = cat_repo.get_articles_by_subcategory_paginated(
                slug, page=page, per_page=50
            )
            pagination = Pagination(
                page=page,
                per_page=50,
                total_items=total_count,
                items=articles,
            )
            back_url = (
                url_for("catalog.department_view", slug=sub.parent.slug)
                if sub.parent
                else url_for("catalog.departments")
            )
            back_label = sub.parent.name if sub.parent else _("Categorías")
            return render_template(
                "catalog/articles_list.html",
                title=f"{sub.name}",
                subtitle=f"{sub.parent.name if sub.parent else ''} — {total_count} artículos disponibles",
                articles=articles,
                pagination=pagination,
                back_url=back_url,
                back_label=back_label,
            )
    except Exception as exc:
        logger.error("Error loading subcategory %s: %s", slug, exc)
        flash(_("Error al cargar la subcategoría."), "error")
        return redirect(url_for("catalog.departments"))


@catalog_bp.route("/tag/<name>")
def tag_view(name: str):
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1

    try:
        with get_public_session() as session:
            cat_repo = get_catalog_repository(session)
            articles, total_count = cat_repo.get_articles_by_tag_paginated(
                name, page=page, per_page=50
            )
            pagination = Pagination(
                page=page,
                per_page=50,
                total_items=total_count,
                items=articles,
            )
            return render_template(
                "catalog/articles_list.html",
                title=f"Etiqueta #{name}",
                subtitle=f"{total_count} artículos asociados",
                articles=articles,
                pagination=pagination,
                back_url=url_for("catalog.index"),
                back_label=_("Buscar Productos"),
            )
    except Exception as exc:
        logger.error("Error loading tag %s: %s", name, exc)
        flash(_("Error al cargar los artículos por etiqueta."), "error")
        return redirect(url_for("catalog.index"))


@catalog_bp.route("/article/<ean>")
def article_detail(ean: str):
    query = ArticlePriceStatsQuery.from_request(
        city=request.args.get("city"), date_str=request.args.get("date")
    )
    try:
        user_baskets = []
        user_id = session.get("user_id")
        if user_id:
            try:
                with get_user_session() as u_session:
                    user_repo = get_user_repository(u_session)
                    user_baskets = user_repo.get_user_baskets(user_id=user_id)
            except Exception as e:
                logger.error("Error fetching user baskets for article detail: %s", e)

        with get_public_session() as pub_session:
            price_repo = get_price_repository(pub_session)
            stats = price_repo.get_article_price_stats(
                ean=ean, city=query.city, price_date=query.date
            )
            if not stats:
                flash(_("Artículo no encontrado."), "error")
                return redirect(url_for("catalog.index"))

            return render_template(
                "catalog/article_detail.html",
                stats=stats,
                user_baskets=user_baskets,
            )
    except Exception as exc:
        logger.error("Error loading article detail for ean %s: %s", ean, exc)
        flash(_("Error al cargar los datos del artículo."), "error")
        return redirect(url_for("catalog.index"))
