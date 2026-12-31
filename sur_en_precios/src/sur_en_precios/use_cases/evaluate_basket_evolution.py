"""Use Case for executing basket evolution evaluations against public.sqlite and DuckDB history."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from sur_en_precios.adapters.basket_files import load_baskets_from_directory
from sur_en_precios.adapters.history_reader import (
    HistoryBasketAnalysis,
    LocalHistoryReader,
)
from sur_en_precios.adapters.slot_resolver import PublicDbSlotResolver
from sur_en_precios.domain.cleaner.text_utils import strip_accents
from sur_en_precios.domain.evolution import (
    CARRY_FORWARD_DAYS,
    PRICE_METHOD_CARRY_CLEAN,
    PRICE_METHOD_CARRY_RAW,
    BasketEvolutionEvaluator,
    CityBasketEvaluation,
    EvolutionBasketSpec,
    StorePriceObservation,
)
from sur_en_precios.domain.ports import CatalogRepositoryPort, PriceRepositoryPort
from sur_en_precios.domain.ports_evolution import EvolutionRepositoryPort
from sur_en_precios.domain.product_slots import (
    ProductSlotSpec,
    default_slots_path,
    load_slots_yaml,
)

logger = logging.getLogger(__name__)

# Bounce-back outliers are only recognizable once the following days arrive, so
# each update also refreshes this many already evaluated days.
_REVISION_DAYS = 10

__all__ = [
    "BackfillExecutionResult",
    "EvaluateBasketEvolutionUseCase",
    "EvolutionExecutionResult",
]


@dataclass
class EvolutionExecutionResult:
    """Summary of the execution of the evolution evaluation pipeline."""

    price_date: Optional[date]
    region: str
    run_id: Optional[int]
    baskets_loaded: int
    baskets_evaluated: int
    baskets_failed: int
    cities_count: int
    evaluations_count: int
    load_errors: List[str] = field(default_factory=list)
    evaluation_errors: List[str] = field(default_factory=list)
    evaluations: Dict[str, List[CityBasketEvaluation]] = field(default_factory=dict)

    @property
    def is_success(self) -> bool:
        return self.baskets_failed == 0 and len(self.evaluation_errors) == 0


@dataclass
class BackfillExecutionResult:
    """Summary of a historical backfill into evolution.sqlite from DuckDB + public.sqlite."""

    region: str
    run_id: Optional[int]
    baskets_loaded: int
    baskets_evaluated: int
    baskets_skipped: int
    baskets_failed: int
    dates_count: int
    earliest_date: Optional[date]
    latest_date: Optional[date]
    evaluations_count: int
    load_errors: List[str] = field(default_factory=list)
    evaluation_errors: List[str] = field(default_factory=list)
    per_basket_dates: Dict[str, int] = field(default_factory=dict)

    @property
    def is_success(self) -> bool:
        return self.baskets_failed == 0 and len(self.evaluation_errors) == 0


class EvaluateBasketEvolutionUseCase:
    """Coordinates evaluating benchmark baskets across cities of a region."""

    def __init__(
        self,
        catalog_repo: CatalogRepositoryPort,
        price_repo: PriceRepositoryPort,
        evolution_repo: EvolutionRepositoryPort,
        *,
        slots: Optional[Sequence[ProductSlotSpec]] = None,
        public_session: Optional[Session] = None,
    ) -> None:
        self._catalog_repo = catalog_repo
        self._price_repo = price_repo
        self._evolution_repo = evolution_repo
        self._slots = list(slots) if slots is not None else None
        self._public_session = public_session

    def _resolve_slots_for_specs(
        self, specs: Sequence[EvolutionBasketSpec]
    ) -> List[ProductSlotSpec]:
        if self._slots is not None:
            return list(self._slots)
        if not any(s.has_slots for s in specs):
            return []
        return load_slots_yaml(default_slots_path())

    @staticmethod
    def _load_specs(
        baskets_dir: Optional[Path],
        basket_specs: Optional[List[EvolutionBasketSpec]],
    ) -> tuple[List[EvolutionBasketSpec], List[str]]:
        specs: List[EvolutionBasketSpec] = []
        load_errors: List[str] = []
        if basket_specs is not None:
            specs = list(basket_specs)
        elif baskets_dir is not None:
            for res in load_baskets_from_directory(baskets_dir):
                if res.ok and res.spec:
                    specs.append(res.spec)
                elif res.error:
                    load_errors.append(f"{res.path.name}: {res.error}")
        return specs, load_errors

    def _analyze_history(
        self,
        spec: EvolutionBasketSpec,
        *,
        history_reader: LocalHistoryReader,
        slots: Sequence[ProductSlotSpec],
        region: str,
        cities: Optional[List[str]],
        since: Optional[date],
        until: Optional[date],
    ) -> tuple[HistoryBasketAnalysis, str]:
        """Evaluates a basket with the tracked-series price method.

        Uses each store's latest non-outlier price from a 7-day window. Without a
        history store, falls back to public.sqlite, where outliers are not marked.
        """
        from_history = history_reader.is_available
        analysis = history_reader.evaluate_basket_across_history(
            spec,
            slots=slots,
            region=region,
            cities=cities,
            since=since,
            until=until,
            pricing_mode="list",
            public_session=None if from_history else self._public_session,
            carry_forward_days=CARRY_FORWARD_DAYS,
            include_unpriced_cities=True,
        )
        return (
            analysis,
            PRICE_METHOD_CARRY_CLEAN if from_history else PRICE_METHOD_CARRY_RAW,
        )

    def _first_date_to_update(self, basket_key: str, last_date: date) -> date:
        """First date an incremental update must evaluate for a tracked basket.

        Goes back over recent days that already record their price method. Older
        rows without one are left alone: replacing them takes an explicit backfill.
        """
        recent = self._evolution_repo.get_summaries(
            basket_key=basket_key, since=last_date - timedelta(days=_REVISION_DAYS - 1)
        )
        revisable = [r.price_date for r in recent if r.price_method is not None]
        return min(revisable, default=last_date + timedelta(days=1))

    def execute(
        self,
        region: str,
        target_date: Optional[date] = None,
        cities: Optional[List[str]] = None,
        baskets_dir: Optional[Path] = None,
        basket_specs: Optional[List[EvolutionBasketSpec]] = None,
        history_reader: Optional[LocalHistoryReader] = None,
    ) -> EvolutionExecutionResult:
        """Executes the daily evaluation of all baskets against the price catalog.

        Args:
            region: ISO region code (e.g. 'AR-U').
            target_date: Date to evaluate. If None, queries latest date in public.sqlite.
            cities: List of cities. If None, queries all cities in the target region.
            baskets_dir: Directory containing basket YAML files.
            basket_specs: In-memory basket specs (overrides baskets_dir if provided).
            history_reader: Price history. When it has the evaluated date, prices come
                from there (outliers removed); otherwise from public.sqlite.
        """
        # 1. Resolve target price date
        history_dates: Sequence[date] = ()
        if history_reader is not None and history_reader.is_available:
            history_dates = history_reader.get_coverage_status().ingested_dates
        resolved_date = target_date or max(
            filter(None, (self._price_repo.get_latest_price_date(), *history_dates)),
            default=None,
        )
        if not resolved_date:
            raise ValueError(
                "No hay fechas de precios disponibles en el catálogo para evaluar."
            )

        # 2. Resolve target cities
        resolved_cities: List[str] = []
        if cities:
            resolved_cities = [c.strip() for c in cities if c.strip()]
        else:
            resolved_cities = self._catalog_repo.get_cities_for_region(region)

        if not resolved_cities:
            raise ValueError(
                f"No se encontraron ciudades activas para la región '{region}'."
            )

        # 3. Load or accept basket specifications
        specs, load_errors = self._load_specs(baskets_dir, basket_specs)

        if not specs:
            logger.warning(
                "No valid basket specifications available for evolution evaluation.",
                extra={"baskets_dir": str(baskets_dir) if baskets_dir else None},
            )
            return EvolutionExecutionResult(
                price_date=resolved_date,
                region=region,
                run_id=None,
                baskets_loaded=0,
                baskets_evaluated=0,
                baskets_failed=0,
                cities_count=len(resolved_cities),
                evaluations_count=0,
                load_errors=load_errors,
            )

        resolved_slots = self._resolve_slots_for_specs(specs)
        slot_resolver: Optional[PublicDbSlotResolver] = None
        matched_slot_cache = None
        use_history = history_reader is not None and resolved_date in history_dates
        if history_reader is not None and not use_history:
            logger.warning(
                "Price history has no data for %s; evaluating public.sqlite without "
                "outlier removal.",
                resolved_date,
            )
        if not use_history and any(s.has_slots for s in specs):
            if self._public_session is None:
                raise RuntimeError(
                    "Evaluar canastas híbridas con slots requiere una sesión de public.sqlite."
                )
            slot_resolver = PublicDbSlotResolver(self._public_session, resolved_slots)
            all_slot_ids = sorted(
                {it.slot_id for s in specs for it in s.slot_items if it.slot_id}
            )
            matched_slot_cache = slot_resolver.match_catalog_articles(all_slot_ids)

        # 4. Start execution run in evolution repository
        run_id = self._evolution_repo.start_run(region=region, price_date=resolved_date)

        baskets_evaluated = 0
        baskets_failed = 0
        evaluations_count = 0
        evaluation_errors: List[str] = []
        all_evaluations: Dict[str, List[CityBasketEvaluation]] = {}

        try:
            for spec in specs:
                try:
                    basket_id = self._evolution_repo.upsert_basket(spec)
                    fixed_eans = [it.ean for it in spec.ean_items]
                    basket_evals: List[CityBasketEvaluation] = []
                    price_method = PRICE_METHOD_CARRY_RAW
                    history_evals: Dict[str, CityBasketEvaluation] = {}
                    if use_history and history_reader is not None:
                        analysis, price_method = self._analyze_history(
                            spec,
                            history_reader=history_reader,
                            slots=resolved_slots,
                            region=region,
                            cities=resolved_cities,
                            since=resolved_date,
                            until=resolved_date,
                        )
                        history_evals = {
                            strip_accents(c.lower()): ev
                            for (_, c), ev in analysis.daily_evaluations.items()
                        }

                    for city in resolved_cities:
                        observations: List[StorePriceObservation] = []

                        if fixed_eans and not use_history:
                            daily_prices = self._price_repo.get_prices_for_basket(
                                city=city, price_date=resolved_date, eans=fixed_eans
                            )
                            for dp in daily_prices:
                                pos = dp.point_of_sale
                                if pos:
                                    label = f"{pos.chain_name} {pos.store_name}".strip()
                                else:
                                    label = dp.store_code

                                observations.append(
                                    StorePriceObservation(
                                        ean=dp.ean,
                                        store_code=dp.store_code,
                                        store_label=label,
                                        price=dp.price,
                                        price_date=dp.date,
                                    )
                                )

                        if spec.has_slots and slot_resolver is not None:
                            slot_obs, _ = slot_resolver.resolve_city_slot_observations(
                                city=city,
                                price_date=resolved_date,
                                slot_items=spec.slot_items,
                                matched_articles_cache=matched_slot_cache,
                            )
                            observations.extend(slot_obs)

                        # Evaluate city
                        eval_res = history_evals.get(
                            strip_accents(city.lower())
                        ) or BasketEvolutionEvaluator.evaluate_city(
                            city=city,
                            basket=spec,
                            observations=observations,
                            price_date=resolved_date,
                        )

                        # Persist evaluation
                        self._evolution_repo.replace_city_evaluation(
                            basket_id=basket_id,
                            run_id=run_id,
                            price_date=resolved_date,
                            region=region,
                            composition_hash=spec.composition_hash,
                            evaluation=eval_res,
                            price_method=price_method,
                        )

                        basket_evals.append(eval_res)
                        evaluations_count += 1

                    self._evolution_repo.commit()
                    all_evaluations[spec.key] = basket_evals
                    baskets_evaluated += 1

                except Exception as exc:
                    self._evolution_repo.rollback()
                    baskets_failed += 1
                    err_msg = f"Error evaluando canasta '{spec.key}': {exc}"
                    logger.exception(err_msg)
                    evaluation_errors.append(err_msg)

            # 5. Finish run audit
            final_status = "SUCCESS" if baskets_failed == 0 else "PARTIAL_ERROR"
            self._evolution_repo.finish_run(
                run_id=run_id,
                status=final_status,
                baskets_evaluated=baskets_evaluated,
                baskets_failed=baskets_failed,
                message="; ".join(evaluation_errors) if evaluation_errors else None,
            )

        except Exception as exc:
            self._evolution_repo.rollback()
            try:
                self._evolution_repo.finish_run(
                    run_id=run_id,
                    status="FAILED",
                    baskets_evaluated=baskets_evaluated,
                    baskets_failed=baskets_failed + 1,
                    message=str(exc),
                )
            except Exception:
                pass
            raise

        return EvolutionExecutionResult(
            price_date=resolved_date,
            region=region,
            run_id=run_id,
            baskets_loaded=len(specs),
            baskets_evaluated=baskets_evaluated,
            baskets_failed=baskets_failed,
            cities_count=len(resolved_cities),
            evaluations_count=evaluations_count,
            load_errors=load_errors,
            evaluation_errors=evaluation_errors,
            evaluations=all_evaluations,
        )

    def backfill_from_history(
        self,
        *,
        region: str,
        history_reader: LocalHistoryReader,
        cities: Optional[List[str]] = None,
        baskets_dir: Optional[Path] = None,
        basket_specs: Optional[List[EvolutionBasketSpec]] = None,
        basket_key_filter: Optional[str] = None,
        since: Optional[date] = None,
        until: Optional[date] = None,
        only_missing_baskets: bool = False,
        only_new_dates: bool = False,
        include_new_baskets: bool = True,
    ) -> BackfillExecutionResult:
        """Backfills historical evaluations for benchmark baskets into evolution.sqlite.

        Reads the daily snapshots in ``chubut_history.duckdb`` (or the latest one in
        ``public.sqlite`` when there is no history), writing idempotently via
        ``replace_city_evaluation``.

        ``only_new_dates`` is the daily update: every date after each basket's last
        evaluated one, however many days were missed, plus a refresh of recent days
        (see ``_first_date_to_update``). Baskets never evaluated before get their full
        history, or just the latest date when ``include_new_baskets`` is False.
        """
        specs, load_errors = self._load_specs(baskets_dir, basket_specs)
        if basket_key_filter:
            needle = basket_key_filter.strip().lower()
            specs = [
                s
                for s in specs
                if s.key.lower() == needle
                or (s.source_file and Path(s.source_file).stem.lower() == needle)
            ]

        if not specs:
            return BackfillExecutionResult(
                region=region,
                run_id=None,
                baskets_loaded=0,
                baskets_evaluated=0,
                baskets_skipped=0,
                baskets_failed=0,
                dates_count=0,
                earliest_date=None,
                latest_date=None,
                evaluations_count=0,
                load_errors=load_errors,
            )

        baskets_skipped = 0
        since_by_basket: Dict[str, Optional[date]] = {}
        if only_new_dates:
            latest_history = (
                history_reader.get_coverage_status().latest_date
                if history_reader.is_available
                else self._price_repo.get_latest_price_date()
            )
            last_dates = {
                b.basket_key: b.last_date for b in self._evolution_repo.list_baskets()
            }
            pending_specs = []
            for s in specs:
                last_date = last_dates.get(s.key)
                if latest_history is None or (
                    last_date is not None and last_date >= latest_history
                ):
                    baskets_skipped += 1
                    continue
                if last_date is not None:
                    since_by_basket[s.key] = self._first_date_to_update(
                        s.key, last_date
                    )
                elif not include_new_baskets:
                    since_by_basket[s.key] = latest_history
                pending_specs.append(s)
            specs = pending_specs
        elif only_missing_baskets:
            already_tracked = {
                b.basket_key
                for b in self._evolution_repo.list_baskets()
                if b.last_date is not None
            }
            filtered_specs = []
            for s in specs:
                if s.key in already_tracked:
                    baskets_skipped += 1
                else:
                    filtered_specs.append(s)
            specs = filtered_specs

        if not specs:
            return BackfillExecutionResult(
                region=region,
                run_id=None,
                baskets_loaded=baskets_skipped,
                baskets_evaluated=0,
                baskets_skipped=baskets_skipped,
                baskets_failed=0,
                dates_count=0,
                earliest_date=None,
                latest_date=None,
                evaluations_count=0,
                load_errors=load_errors,
            )

        resolved_slots = self._resolve_slots_for_specs(specs)
        latest_available = (
            history_reader.get_coverage_status().latest_date
            if history_reader.is_available
            else self._price_repo.get_latest_price_date()
        )
        run_id = self._evolution_repo.start_run(
            region=region, price_date=latest_available
        )

        baskets_evaluated = 0
        baskets_failed = 0
        evaluations_count = 0
        evaluation_errors: List[str] = []
        all_dates: set[date] = set()
        per_basket_dates: Dict[str, int] = {}

        try:
            for spec in specs:
                try:
                    analysis, price_method = self._analyze_history(
                        spec,
                        history_reader=history_reader,
                        slots=resolved_slots,
                        region=region,
                        cities=cities,
                        since=since_by_basket.get(spec.key, since),
                        until=until,
                    )
                    basket_id = self._evolution_repo.upsert_basket(spec)
                    for (price_date, _city_name), eval_res in sorted(
                        analysis.daily_evaluations.items()
                    ):
                        self._evolution_repo.replace_city_evaluation(
                            basket_id=basket_id,
                            run_id=run_id,
                            price_date=price_date,
                            region=region,
                            composition_hash=spec.composition_hash,
                            evaluation=eval_res,
                            price_method=price_method,
                        )
                        evaluations_count += 1
                        all_dates.add(price_date)

                    self._evolution_repo.commit()
                    per_basket_dates[spec.key] = len(analysis.dates_evaluated)
                    baskets_evaluated += 1
                except Exception as exc:
                    self._evolution_repo.rollback()
                    baskets_failed += 1
                    err_msg = f"Error en backfill de canasta '{spec.key}': {exc}"
                    logger.exception(err_msg)
                    evaluation_errors.append(err_msg)

            final_status = "SUCCESS" if baskets_failed == 0 else "PARTIAL_ERROR"
            self._evolution_repo.finish_run(
                run_id=run_id,
                status=final_status,
                baskets_evaluated=baskets_evaluated,
                baskets_failed=baskets_failed,
                message="; ".join(evaluation_errors) if evaluation_errors else None,
            )
        except Exception as exc:
            self._evolution_repo.rollback()
            try:
                self._evolution_repo.finish_run(
                    run_id=run_id,
                    status="FAILED",
                    baskets_evaluated=baskets_evaluated,
                    baskets_failed=baskets_failed + 1,
                    message=str(exc),
                )
            except Exception:
                pass
            raise

        sorted_dates = sorted(all_dates)
        return BackfillExecutionResult(
            region=region,
            run_id=run_id,
            baskets_loaded=len(specs) + baskets_skipped,
            baskets_evaluated=baskets_evaluated,
            baskets_skipped=baskets_skipped,
            baskets_failed=baskets_failed,
            dates_count=len(sorted_dates),
            earliest_date=sorted_dates[0] if sorted_dates else None,
            latest_date=sorted_dates[-1] if sorted_dates else None,
            evaluations_count=evaluations_count,
            load_errors=load_errors,
            evaluation_errors=evaluation_errors,
            per_basket_dates=per_basket_dates,
        )
