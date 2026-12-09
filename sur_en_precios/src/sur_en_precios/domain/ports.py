from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sur_en_precios.domain.models import (
    ArticlePriceStats,
    ArticleSearchCriteria,
    ArticleSearchHit,
    ArticleSearchPage,
    PriceWindow,
)
from sur_en_precios.domain.models_archive import (
    ArchiveDateOutcome,
    ArchivedDateRecord,
    RestoreDateOutcome,
    VerifyDateOutcome,
)
from sur_en_precios.domain.models_public import (
    ArticleCard,
    ArticleMetric,
    Price,
    Store,
)
from sur_en_precios.domain.models_user import (
    Basket,
    User,
)


class ScraperPort(ABC):
    """Port for fetching daily SEPA datasets asynchronously."""

    @abstractmethod
    async def fetch_daily_dataset(self, target_dir: Path) -> Path:
        """Downloads the daily dataset archive into target_dir using pathlib.Path."""
        ...

    @abstractmethod
    async def fetch_webpage(self, url: Optional[str] = None) -> str:
        """Fetches the webpage HTML content asynchronously."""
        ...

    @abstractmethod
    async def download_file(
        self, file_url: str, target_dir: Path, filename: Optional[str] = None
    ) -> Path:
        """Downloads a specific remote file into target_dir."""
        ...

    @abstractmethod
    async def discover_dataset_archives(
        self, url: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Discovers dataset archive resources available on the portal webpage."""
        ...


class RawStoragePort(ABC):
    """Port for managing landed raw daily archive files."""

    @abstractmethod
    def save_raw_archive(self, content: bytes, filename: str) -> Path:
        """Saves raw byte stream using pathlib.Path."""
        ...

    @abstractmethod
    def extract_archive(self, archive_path: Path) -> List[Path]:
        """Extracts archive into daily working folder."""
        ...

    @abstractmethod
    def store_archive(self, source_archive: Path, target_date: date) -> Path:
        """Stores or copies archive to raw/<target_date>/sepa_<target_date>.zip."""
        ...


class SepaDatasetPort(ABC):
    """Port for inspecting and extracting SEPA archive components."""

    @abstractmethod
    def infer_data_date(self, archive_path: Path) -> date:
        """Infers the price date (YYYY-MM-DD) from archive contents or name."""
        ...

    @abstractmethod
    def list_chain_archives(self, raw_date_dir: Path) -> List[Path]:
        """Lists all inner chain archive files or directories within a raw date folder."""
        ...

    @abstractmethod
    def extract_member(
        self, chain_archive: Path, member_name: str, dest_dir: Path
    ) -> Path:
        """Extracts a specific CSV member from a chain archive into dest_dir."""
        ...


class CatalogRepositoryPort(ABC):
    """Port for article and store catalog operations."""

    @abstractmethod
    def save_articles(self, articles: List[ArticleCard]) -> None: ...

    @abstractmethod
    def save_stores(self, stores: List[Store]) -> None: ...

    @abstractmethod
    def search_articles(
        self,
        query: str,
        limit: Optional[int] = None,
        mode: str = "fuzzy",
        city: Optional[str] = None,
    ) -> List[ArticleCard]: ...

    def search_articles_paginated(
        self,
        query: str,
        page: int = 1,
        per_page: int = 20,
        mode: str = "fuzzy",
        city: Optional[str] = None,
    ) -> Tuple[List[ArticleCard], int]:
        """Searches articles with pagination, returning (items_for_page, total_count)."""
        items = self.search_articles(query, limit=per_page, mode=mode, city=city)
        return items, len(items)

    def search_articles_by_criteria(
        self, criteria: ArticleSearchCriteria
    ) -> ArticleSearchPage:
        """Executes a composable multi-criteria article search returning hits and optional facets."""
        items, total = self.search_articles_paginated(
            query=criteria.query,
            page=criteria.page,
            per_page=criteria.per_page,
            mode=criteria.mode,
            city=criteria.price_window.city,
        )
        return ArticleSearchPage(
            hits=tuple(ArticleSearchHit(article=item) for item in items),
            total=total,
            page=criteria.page,
            per_page=criteria.per_page,
            effective_date_from=criteria.price_window.date_from,
            effective_date_to=criteria.price_window.date_to,
        )

    def suggest_brands(
        self,
        prefix: str = "",
        limit: int = 20,
        price_window: Optional[PriceWindow] = None,
    ) -> List[Tuple[str, int]]:
        """Returns matching (brand_name, article_count) pairs for autocomplete."""
        return []

    def get_available_chains(self, city: Optional[str] = None) -> List[str]:
        """Returns distinct supermarket chain names with active points of sale."""
        return []

    def get_available_package_units(self) -> List[str]:
        """Returns distinct standardized package units present in the catalog."""
        return []

    @abstractmethod
    def get_article_by_ean(self, ean: str) -> Optional[ArticleCard]: ...

    @abstractmethod
    def get_stores_by_city(self, city: str) -> List[Store]: ...

    def get_cities_for_region(self, region: str) -> List[str]:
        """Returns distinct cities within the given region code."""
        return []


class PriceRepositoryPort(ABC):
    """Port for daily prices and statistical metrics queries."""

    @abstractmethod
    def save_prices(self, prices: List[Price]) -> None: ...

    @abstractmethod
    def save_metrics(self, metrics: List[ArticleMetric]) -> None: ...

    @abstractmethod
    def delete_prices_for_date(self, price_date: date) -> int: ...

    @abstractmethod
    def delete_metrics_for_date(self, metric_date: date) -> int: ...

    def delete_prices_before_date(self, cutoff_date: date) -> int:
        """Deletes prices older than cutoff_date for rolling window pruning."""
        return 0

    def delete_metrics_before_date(self, cutoff_date: date) -> int:
        """Deletes metrics older than cutoff_date for rolling window pruning."""
        return 0

    def deduplicate_prices_keep_latest(self) -> int:
        """Retains only the latest price observation for each (ean, store_code), removing older duplicates."""
        return 0

    def get_active_city_prices(self) -> Dict[Tuple[str, str], List[int]]:
        """Returns map of (ean, city) -> list of prices across all active stores in the database."""
        return {}

    @abstractmethod
    def get_prices_for_basket(
        self, city: str, price_date: date, eans: List[str]
    ) -> List[Price]: ...

    @abstractmethod
    def get_reference_prices(
        self, city: str, price_date: date, eans: List[str]
    ) -> Dict[str, int]: ...

    def get_latest_price_date(self) -> Optional[date]:
        """Returns the latest date present in daily prices, if available."""
        return None

    def get_price_date_bounds(self) -> Tuple[Optional[date], Optional[date]]:
        """Returns (earliest_date, latest_date) present in daily prices, if available."""
        latest = self.get_latest_price_date()
        return (latest, latest)

    def get_article_price_stats(
        self, ean: str, city: Optional[str] = None, price_date: Optional[date] = None
    ) -> Optional[ArticlePriceStats]:
        """Returns statistical price metrics (min, max, reference price) and store observations for an article."""
        return None


class UserRepositoryPort(ABC):
    """Port for user accounts and basket management."""

    @abstractmethod
    def create_user(
        self, username: str, password_hash: str, is_admin: bool = False
    ) -> User: ...

    def get_user_by_username(self, username: str) -> Optional[User]:
        return self.get_user_by_email(username)

    def get_user_by_id(self, user_id: int) -> Optional[User]:
        return None

    def get_all_users(self) -> List[User]:
        return []

    def delete_user(self, user_id: int) -> bool:
        return False

    def count_admins(self) -> int:
        return 0

    @abstractmethod
    def save_basket(self, basket: Basket) -> Basket: ...

    @abstractmethod
    def get_user_baskets(self, user_id: int) -> List[Basket]: ...

    def get_all_baskets(self) -> List[Basket]:
        return []

    @abstractmethod
    def get_basket_by_uuid(self, uuid_str: str) -> Optional[Basket]: ...

    @abstractmethod
    def delete_basket(self, basket_id: int, user_id: int) -> bool: ...

    def get_user_by_email(self, email: str) -> Optional[User]:
        """Backward-compatible lookup delegating to username."""
        return self.get_user_by_username(email)


class RawArchivePort(ABC):
    """Port for cold-archiving, verifying, and restoring raw daily SEPA datasets."""

    @abstractmethod
    def list_raw_dates(self, raw_dir: Path) -> List[date]:
        """Lists all YYYY-MM-DD raw date directories available in raw_dir."""
        ...

    @abstractmethod
    def list_archived_dates(self, archive_dir: Path) -> List[ArchivedDateRecord]:
        """Lists all archived SEPA dates available in archive_dir."""
        ...

    @abstractmethod
    def archive_date(
        self,
        raw_dir: Path,
        archive_dir: Path,
        target_date: date,
        *,
        keep_raw: bool = False,
        overwrite: bool = False,
        dry_run: bool = False,
        compress_level: int = 1,
    ) -> ArchiveDateOutcome:
        """Archives a single raw SEPA date directory into cold storage."""
        ...

    @abstractmethod
    def restore_date(
        self,
        raw_dir: Path,
        archive_dir: Path,
        target_date: date,
        *,
        extract: bool = True,
        overwrite: bool = False,
        verify: bool = True,
        dry_run: bool = False,
    ) -> RestoreDateOutcome:
        """Restores a single archived SEPA date back into raw_dir for processing."""
        ...

    @abstractmethod
    def verify_date(self, archive_dir: Path, target_date: date) -> VerifyDateOutcome:
        """Verifies sidecar checksum, archive readability, and manifest hashes for a date."""
        ...
