# 🛒 Sur en Precios — Supermarket Price Harvester & Optimizer

> **Clean, Hexagonal Architecture System for harvesting, processing, analyzing, and querying daily supermarket prices from Argentina's official SEPA (*Precios Claros*) dataset (`datos.produccion.gob.ar/dataset/sepa-precios`).**

---

## 🏛️ System Architecture Overview

**Sur en Precios** isolates core domain logic from framework, storage, and scraper details following **Hexagonal Architecture (Ports and Adapters)**:

```mermaid
graph TD
    subgraph Driving Adapters [Driving Adapters]
        WebPublic["Public Web Portal (Flask + Jinja2)"]
        AdminPortal["Admin Management (/admin)"]
        WebControl["Control Dashboard (:5001)"]
        CLI["CLI Tools (run_daily_update, create_admin, run_etl)"]
    end

    subgraph Domain Core [Pure Domain Core]
        DomainModels["Models: Product, Store, Price, User, Basket"]
        Cleaner["Article & Brand Cleaner / Normalizer"]
        Taxonomy["Taxonomy Classifier (Dept > Family > Cat)"]
        Stats["Stats (Geometric Mean Ref Price, Dispersion)"]
        Optimizer["Multi-Store Basket Optimizer"]
        AuthService["Auth Service (OWASP Rules, Bcrypt)"]
    end

    subgraph Driven Adapters [Driven Adapters]
        PublicDB[("public.sqlite (Catalog & Daily Prices)")]
        UserDB[("user_data.sqlite (Users & Baskets)")]
        ControlDB[("control.sqlite (Logs & Telemetry)")]
        Scraper["Async Scraper (aiohttp)"]
        Logger["Structured JSON Logger"]
    end

    DrivingAdapters --> DomainCore
    DomainCore --> DrivenAdapters
```

- **Pure Domain Core** (`sur_en_precios.domain`):
  - **Models**: Framework-free domain models (`Product`, `Store`, `DailyPrice`, `User`, `Basket`, `BasketItem`).
  - **Cleaning & Normalization** (`cleaner`): Standardizes raw supermarket text, isolates brands, and parses metric package sizes.
  - **Taxonomy Engine** (`taxonomy`): Classifies articles into a 3-tier hierarchy (*Department* &rarr; *Family* &rarr; *Category*).
  - **Price Analytics**: Reference Price via Geometric Mean, price dispersion indices, and regional basket optimization across nearby supermarkets.
  - **Security & Authentication** (`AuthService`): OWASP password validation, Bcrypt hashing (cost factor 12), and timing-attack resistant verification.
- **Driving Adapters** (`sur_en_precios.web` & `sur_en_precios.tools`):
  - **Public Web Portal** (`public_app`): Product catalog search, category navigation, basket building, store price comparison, and user accounts.
  - **Admin Management Portal** (`/admin` within `public_app`): Single-admin management of users, basket inspection, catalog health metrics, and manual update triggers.
  - **Control Dashboard** (`control_app`): Service telemetry and harvest execution tracking.
  - **CLI Tools**: Single-admin bootstrap (`create_admin`), daily harvest + ETL orchestrator (`run_daily_update`), stand-alone scraper (`run_harvest`), regional processor (`run_etl`), and log analyzer (`log_analyzer`).
- **Driven Adapters** (`sur_en_precios.adapters`):
  - **Multi-Database SQLite Architecture**: Decoupled database architecture with SQLite WAL mode and foreign key enforcement.
  - **SQLAlchemy 2.0 Repositories**: Type-safe data mapping, indexed queries, and cascade deletions.
  - **Async HTTP Scraper**: Automated remote discovery and download of daily SEPA archives via `aiohttp`.

---

## 🗄️ Database Architecture & Decoupled Storage

All persistent data and configuration are housed by default in `~/Info/sur_en_precios/`. The system uses three independent SQLite databases to guarantee isolation and zero data loss:

| Database | File | Purpose | Persistence Lifecycle |
| :--- | :--- | :--- | :--- |
| **Public Catalog** | `public_red.sqlite` / `public_green.sqlite` *(local build: `public.sqlite`)* | Stores regional stores, products, daily prices, and reference prices. | **Swapped atomically daily** via zero-downtime **Red / Green** slot rotation (`catalog_state.json`). |
| **Price Evolution** | `evolution.sqlite` | Permanent historical time-series of basket min, reference, max, and store prices across regional cities. | **Permanent historical database**. Managed by Alembic; never wiped. Resides on UNPSJB server. |
| **User Data** | `user_data.sqlite` | Stores user credentials, hashed passwords, shopping baskets, and saved items. | **Permanent**. Never touched or wiped during catalog updates. |
| **Control / Audit** | `control.sqlite` | Records pipeline execution timings, download sizes, error traces, and audit logs. | **Permanent** append-only operational telemetry. |

> [!IMPORTANT]
> **EAN-Decoupled Baskets**: To allow daily catalog regeneration without breaking saved baskets, `BasketItem` references items by standard **`ean` (barcode)** rather than internal database foreign keys. Even when the active catalog switches between `public_red.sqlite` and `public_green.sqlite`, user baskets seamlessly link to the newest product data.

Active Red/Green catalog slots on the public web server are opened in lock-free **read-only immutable URI mode** (`file:///...?mode=ro&immutable=1`) to eliminate NFS `fcntl` lock contention across multi-worker uWSGI processes, while mutable SQLite databases (`user_data.sqlite`, `control.sqlite`, and local ETL builds) enforce rollback journal mode and busy timeouts:
```sql
PRAGMA journal_mode = DELETE;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 30000;
```

---

## 🔐 Authentication & Security Model

The web application is engineered for exposure on the public internet (e.g., PythonAnywhere) following strict zero-trust security practices:

### 1. Single Administrator Bootstrap
- The system enforces a **strict single-admin policy** (`count_admins() >= 1` prevents registering or promoting any additional administrator).
- The admin account **cannot be created via the web interface**; it must be provisioned during server deployment using the CLI bootstrap tool (`sur_en_precios.tools.create_admin`).
- The admin has exclusive access to the `/admin` portal to delete users, inspect all public and private baskets, and manage catalog updates.

### 2. Zero-Recovery User Accounts
- **Privacy First**: No email addresses, phone numbers, or PII (Personally Identifiable Information) are ever collected or stored.
- Accounts consist solely of a pseudonymous **`username`** and a secure **`password`**.
- **No Password Recovery**: Users cannot recover lost credentials. Registration requires explicit confirmation of this disclaimer via a mandatory acknowledgment checkbox.

### 3. Password Standards & Protection
- **OWASP Compliance**: Minimum 10 characters, requiring both letters and digits or symbols. Rejects passwords containing the username, reversed username, or entries found on common password blacklists.
- **Bcrypt Work Factor 12**: Strong, salted password hashing.
- **Anti-Timing Attack Protection**: Authentication runs constant-time dummy verification on invalid usernames to prevent user enumeration via timing discrepancies.
- **Session & CSRF Security**: Signed session cookies and CSRF tokens across all form submissions and state mutations.

---

## ⚡ Requirements & Prerequisites

- **Python 3.12+**
- **`uv`** (fast Python package and project manager)

To verify `uv` installation:
```bash
uv --version
```
If missing, install `uv` via:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## ⚙️ Installation

Clone the repository and install all dependencies in the local virtual environment using `uv`:

```bash
git clone https://github.com/DanielBerns/sur_en_precios.git
cd sur_en_precios/sur_en_precios
uv sync
```

This automatically locks dependencies and installs the `sur-en-precios` package in editable mode.

---

## 🔧 Configuration

The application resolves its working directory and configuration dynamically using a 3-tier hierarchy:

1. **CLI Argument**: `--workdir /path/to/workdir`
2. **Environment Variable**: `WORKING_DIRECTORY=/path/to/workdir`
3. **Fallback Default**: `~/Info/sur_en_precios`

### Initializing Workdir and Configuration (`config.yaml`)

Run the `start` tool to generate the default `config.yaml`, set up required directories, and initialize the SQLite databases:

```bash
uv run python -m sur_en_precios.tools.start --workdir /path/to/workdir
```

### Configuration Schema (`config.yaml`)

```yaml
app:
  name: "Sur en Precios"
  region: "AR-U"               # ISO 3166-2 Argentine Province Code (e.g. AR-U for Chubut, AR-B for Buenos Aires)
  debug: false

database:
  public_db_filename: "public.sqlite"      # Daily swapped region price DB
  user_db_filename: "user_data.sqlite"   # User accounts & saved shopping lists DB
  control_db_filename: "control.sqlite"   # System execution & audit logs DB

etl:
  generate_sample_data: false   # Feature flag: set true to generate mock CSVs when raw SEPA data is missing
  insert_batch_size: 10000      # Rows per bulk upsert batch
  temp_dir: "data/tmp"          # Directory for temporary extraction

scraper:
  sepa_url: "https://datos.produccion.gob.ar/dataset/sepa-precios"
  raw_storage_dir: "data/raw"
  timeout_seconds: 120
  max_attempts: 4             # Portal attempts before giving up
  retry_wait_seconds: 30      # Doubles after each failed attempt

logging:
  level: "INFO"
  log_dir: "logs"
  max_bytes: 10485760          # 10MB rotation
  backup_count: 5

raw_archive:
  archive_dir: "~/Archive/datasets/sur_en_precios/raw"   # Cold per-day .tar.gz + .sha256 store
  auto_archive_older_than_days: null                      # Opt-in retention for run_daily_update (disabled by default)
  compress_level: 1                                       # Fast gzip (inner SEPA chain zips are already DEFLATE-compressed)
  require_history_ingested: false                         # Set true to skip dates not yet in data/history
```

---

## 🛡️ Initial Server Deployment: Create Single Admin

Before launching the web portal or exposing it to users, initialize the single administrator account via CLI:

```bash
uv run python -m sur_en_precios.tools.create_admin --username <admin_username>
```

The tool will securely prompt for the administrator password with confirmation and enforce OWASP security requirements.

> [!NOTE]
> If an administrator account already exists in `user_data.sqlite`, subsequent execution of `create_admin` will be rejected.

---

## 🔄 Daily Database Updates & Architecture (UNPSJB &rarr; PythonAnywhere)

Due to resource, CPU execution, and storage quotas (512 MB free tier) on PythonAnywhere, daily dataset harvesting, heavy regional ETL transformations, and deduplication **do not run directly on PythonAnywhere**.

Instead, the system employs an off-host batch processing architecture with **zero-downtime Red / Green slot updates** and progressive chunk streaming:

```mermaid
flowchart LR
    subgraph IngestionServer ["Servidor de Ingesta (UNPSJB)"]
        SEPA["SEPA Precios Claros"] --> Harvest["1. run_harvest (Descarga remota)"]
        Harvest --> ETL["2. run_etl (Limpieza y Taxonomía)"]
        ETL --> Window["3. Ventana 7 Días, Deduplicación y VACUUM"]
        Window --> LocalDB[("public.sqlite (~114 MB)")]
    end

    subgraph ProductionHost ["Servidor Web (PythonAnywhere)"]
        LocalDB -->|4. Handshake SHA-256 y API Chunks| RemoteSync["/api/admin/sync (Red / Green)"]
        RemoteSync --> SlotRed[("public_red.sqlite")]
        RemoteSync --> SlotGreen[("public_green.sqlite")]
        SlotRed -.->|catalog_state.json| WebApp["Public Web App (Flask, mode=ro&immutable=1)"]
        SlotGreen -.->|catalog_state.json| WebApp
        UserDB[("user_data.sqlite (Usuarios y Listas)")] --> WebApp
        WebApp --> AdminView["/admin/system (Slots, Rollback y SHA-256)"]
    end
```

---

### 🧩 The 5 Pipeline Phases of `run_daily_update`

When `sur_en_precios.tools.run_daily_update` runs, it executes five specialized phases sequentially:

1. **Harvest Phase (`run_harvest`)**:
   - Queries `datos.produccion.gob.ar/dataset/sepa-precios` for new compressed archives.
   - **Smart Skip Optimization**: If today's archives have no new files and `public.sqlite` is already present, the pipeline automatically skips local ETL regeneration while still verifying remote synchronization so previously failed uploads self-heal automatically. (Use `--force` to bypass this check).

2. **Regional ETL & Data Normalization (`run_etl`)**:
   - Filters the national dataset down to the configured target province (e.g. `AR-U` for Chubut).
   - Standardizes messy supermarket product descriptions, extracts brand names, parses metric package sizes, and categorizes products into the 3-tier taxonomy (*Department* &rarr; *Family* &rarr; *Category*).

3. **7-Day Rolling Window, Deduplication & Physical Compaction**:
   - **7-Day Purge**: Deletes price observations older than 7 days (`delete_prices_before_date`) to maintain a lean, current price catalog.
   - **Latest-Price Deduplication**: Deduplicates `DailyPrice` records using SQLite window functions (`deduplicate_prices_keep_latest`), keeping only the single most recent price observation per `(ean, store_code)` within that 7-day window.
   - **Reference Price Recalculation**: Recomputes geometric mean reference prices and price dispersion metrics across all active store prices in the city.
   - **SQLite `VACUUM` Compaction**: Reclaims deleted disk pages in SQLite. This reduces `public.sqlite` from **>296 MB down to ~114 MB** (~29 MB gzipped), keeping dual-slot Red/Green storage (`~228 MB` peak) safely within PythonAnywhere's 512 MB quota.

4. **Zero-Downtime Red / Green Web Synchronization (`sync_client`)**:
   - Governed entirely by the `sync.sync_to_web` flag in `config.yaml` (**zero CLI flags required** for automated sync).
   - **Local Preparation & Pre-Flight SHA-256 Handshake**: Enforces `PRAGMA journal_mode = DELETE` locally, verifies `PRAGMA integrity_check`, and queries `GET /api/admin/sync/status` on PythonAnywhere. If the remote active slot SHA-256 matches the local database, upload is skipped (`SKIPPED_IDENTICAL_HASH`).
   - **Zero-Downtime Session Start (`POST /api/admin/sync/start`)**: Selects the inactive slot (`red` if `green` is active, or `green` if `red` is active) and reclaims any prior file in that inactive slot while the active slot continues serving live public traffic (`HTTP 200`, no `503` maintenance lock).
   - **Chunked Transfer (`PUT /api/admin/sync/chunk/<upload_id>/<idx>`)**: Streams compressed chunks (default 2 MB) with automatic retry/backoff into an isolated staging directory.
   - **Single-Pass Streaming Cutover (`POST /api/admin/sync/finish/<upload_id>`)**: Stream-decompresses chunks while unlinking each `.part` file on EOF (eliminating temporary archive peak overhead), verifies both compressed and uncompressed SHA-256 digests, runs lock-free read-only `PRAGMA integrity_check` (`mode=ro&immutable=1`), atomically renames the candidate into `public_<slot>.sqlite`, and atomically flips `catalog_state.json`. All uWSGI workers automatically rebind to the new slot on their next request without server reload.

5. **Regional Basket Price Evolution (`run_basket_evolution`)**:
   - Evaluates all benchmark shopping baskets downloaded from PythonAnywhere (or placed in `data/baskets/*.yaml`) against the local price history (`data/history`), or against `public.sqlite` if there is no history.
   - Computes for every regional city:
     - **Minimum Total** (multi-store optimal basket).
     - **Reference Total** (geometric mean reference prices).
     - **Maximum Total** (multi-store highest prices).
     - **Best & Worst Single-Store Totals** (cheapest and most expensive single supermarkets carrying 100% of the basket).
   - **Price method**: each store's latest price from the last 7 days, without outliers. Cities with no matches are recorded with an empty total. Daily updates and backfills share this method, and each row stores its `price_method`, how many prices it used and how many were carried forward from earlier days.
   - Each daily run evaluates every date missed since the last one, and refreshes the last 10 days because some outliers are only recognizable once later prices arrive. Rows without a recorded `price_method` are only replaced by an explicit `--backfill-history`.
   - Records the evaluation into `evolution.sqlite` with idempotent upsert, preserving full time-series history for inflation and inter-city price gap analysis.

---

### 💻 How to Run the Daily Update Manually

From the `sur_en_precios/sur_en_precios` directory on the UNPSJB computer:

#### 1. Standard Run
Executes the full pipeline, automatically skipping redundant local ETL if no new SEPA files exist and skipping remote upload if the active remote slot SHA-256 already matches:
```bash
uv run python -m sur_en_precios.tools.run_daily_update
```

#### 2. Forced Regeneration
Forces re-download of SEPA archives, full ETL processing, 7-day window deduplication, and upload regardless of cache status:
```bash
uv run python -m sur_en_precios.tools.run_daily_update --force
```

#### 3. Custom Working Directory
```bash
uv run python -m sur_en_precios.tools.run_daily_update --workdir ~/Info/sur_en_precios
```

#### 4. Standalone Catalog Upload (Push Existing Database)
If `public.sqlite` has already been generated and you only need to push it to PythonAnywhere:
```bash
uv run python -m sur_en_precios.tools.sync_client
```

#### 5. Instant Remote Rollback (Revert to Previous Slot)
If `retain_previous_slot: true` (default), you can atomically switch PythonAnywhere back to the previous validated Red/Green slot in milliseconds (also available via `/admin/system` in the browser):
```bash
uv run python -m sur_en_precios.tools.sync_client --rollback
```

---

### ⏰ Automating Daily Updates via Cron (UNPSJB Ingestion Server)

To run the update automatically every morning, add a cron job on the UNPSJB server:

1. Open crontab:
   ```bash
   crontab -e
   ```

2. Add the scheduled execution entry (for example, daily at 06:00 AM):
   ```cron
   # Sur en Precios — Daily Price Harvest, ETL and Sync to PythonAnywhere
   0 6 * * * cd /home/dberns/Projects/github/DanielBerns/sur_en_precios/sur_en_precios && /home/dberns/.local/bin/uv run python -m sur_en_precios.tools.run_daily_update >> /home/dberns/Info/sur_en_precios/logs/cron_sync.log 2>&1
   ```

> [!TIP]
> Always use the absolute path to the `uv` executable (run `which uv` to find it, typically `~/.local/bin/uv` or `~/.cargo/bin/uv`) so that cron's restricted environment can locate it.

---

### ⚙️ Sync Configuration (`config.yaml`)

Synchronization to the public server requires matching secret API tokens in `config.yaml` on both machines:

#### 1. Generating a Secure API Token
Run this in Python to create a secure 64-character token:
```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

The default `api_token` is published in this repository, so the web server rejects it: both sides need your own.

#### 2. On the UNPSJB Server (`~/Info/sur_en_precios/config.yaml`)
Set the target region (`AR-U` for Chubut), enable `sync_to_web`, and configure the target server and credentials:
```yaml
app:
  region: "AR-U"                                # Chubut (ISO 3166-2)

sync:
  sync_to_web: true                             # Enable remote synchronization
  server_url: "https://<tu_usuario>.pythonanywhere.com"
  api_token: "TU_TOKEN_SECRETO_GENERADO_DE_64_CARACTERES"
  chunk_size_bytes: 2097152                    # 2 MB per stream chunk
  timeout_seconds: 900                         # 15 minutes max
```

#### 3. On the PythonAnywhere Server (`~/Info/sur_en_precios/config.yaml`)
On the receiving server, set matching `app.region` (`AR-U`) and keep `sync_to_web` set to `false`:
```yaml
app:
  region: "AR-U"                                # Chubut (ISO 3166-2)

sync:
  sync_to_web: false                            # Web host is receiver only
  api_token: "TU_TOKEN_SECRETO_GENERADO_DE_64_CARACTERES"
  retain_previous_slot: true                    # Keep standby slot for instant rollback (set false to delete immediately after cutover)
```

> [!NOTE]
> Automated sync activation is controlled **strictly via `config.yaml`** (`sync.sync_to_web: true`).

---

### 📊 Monitoring, Logs & Verification

#### 1. Checking the Cron Execution Log
```bash
tail -n 50 ~/Info/sur_en_precios/logs/cron_sync.log
```

#### 2. Querying Structured Telemetry (`log_analyzer`)
All pipeline executions and sync results are recorded in `control.sqlite`. Inspect them using the built-in analyzer:
```bash
# Print summary of recent harvest and sync jobs
uv run python -m sur_en_precios.tools.log_analyzer --summary

# Tail recent execution log entries
uv run python -m sur_en_precios.tools.log_analyzer --tail 25
```

#### 3. Remote Verification & Rollback in Web Dashboard
Log in as administrator and visit `/admin/system` (e.g., `https://<tu_usuario>.pythonanywhere.com/admin/system`):
- **Red / Green Slot Status**: Displays the active slot (`RED` or `GREEN`), standby slot availability, file size, last modification time, and read-only immutable SQLite mode.
- **Instant Rollback**: One-click button to atomically revert to the standby slot when available.
- **SHA-256 Checksum**: Displays the active remote database hash matching the local catalog.
- **Catalog Metrics**: Total products, active stores, and regional price counts.
- **Sync History**: Audit trail of recent remote uploads and rollbacks with timestamps and durations.

---

## 🚀 Running the Web Applications

### 1. Launch the Public Web Portal

Full-featured web application with product search, category navigation, basket optimization, and user authentication:

```bash
uv run python -m sur_en_precios.web.public_app.app
```
Open browser at: `http://localhost:5000`

- **Catalog & Search**: Search products by description, filter by brand, browse categories (*Department &rarr; Family &rarr; Category*).
- **User Authentication**: Register (`/auth/register`), Log In (`/auth/login`), Log Out (`/auth/logout`).
- **Shopping Baskets**: Create personal baskets, add items by barcode (EAN), toggle public/private sharing, and run multi-store price optimization.

### 2. Admin Management Portal (`/admin`)

When logged in with the administrator account, the navigation bar displays a direct link to the **Admin Portal**:

- **Dashboard (`/admin`)**: System overview, active users, total baskets, catalog status.
- **User Management (`/admin/users`)**: Inspect all registered users and last login timestamps; delete users with cascade removal of their baskets.
- **Basket Audit (`/admin/baskets`)**: Audit and inspect all shopping lists (both public and private) and review item contents.
- **Estado del Catálogo (`/admin/system`)**: Diagnóstico de slots Red / Green (`public_red.sqlite` / `public_green.sqlite`), rollback instantáneo al slot anterior, métricas del catálogo público e historial de telemetría.

### 3. Launch the Private Control Dashboard

Standalone dashboard monitoring ETL job execution status, file sizes, and errors:

```bash
uv run python -m sur_en_precios.web.control_app.app
```
Open browser at: `http://localhost:5001`  
Set `CONTROL_PASSWORD` (and optionally `CONTROL_USERNAME`, default `admin`) before launching. Without a password, a random one is printed for that run.

### 4. Deploying to PythonAnywhere (Virtualenv & `pip`)

PythonAnywhere uses `pip` inside virtual environments. The production `requirements.txt` is exported directly via `uv`:

```bash
# Generated using uv:
# uv export --no-dev --no-emit-project --no-hashes -o requirements.txt

# In PythonAnywhere Bash Console (Python 3.10):
mkvirtualenv --python=python3.10 sur-en-precios-env
pip install -r requirements.txt
pip install -e ./sur_en_precios
```

In the PythonAnywhere **Web** tab:
1. Set **Virtualenv** to: `/home/<your-username>/.virtualenvs/sur-en-precios-env`
2. In the **WSGI configuration file** (`/var/www/<your-username>_pythonanywhere_com_wsgi.py`):

```python
import sys

project_home = "/home/<your-username>/sur_en_precios/sur_en_precios/src"
if project_home not in sys.path:
    sys.path.insert(0, project_home)

from sur_en_precios.web.public_app.app import create_app

application = create_app()
```

3. **Session signing key**: set a private `SECRET_KEY` environment variable before the import above (generate one with `python -c "import secrets; print(secrets.token_urlsafe(64))"`). If it is missing, the application generates one and keeps it in `<workdir>/data/secret_key`, readable only by its owner. Never commit either.

---

## 🛠️ CLI Tools Reference

| Tool | Module Path | Purpose | Key Arguments |
| :--- | :--- | :--- | :--- |
| **Start / Init** | `sur_en_precios.tools.start` | Initializes workdir, `config.yaml`, directories, and databases. | `--workdir` |
| **Create Admin** | `sur_en_precios.tools.create_admin` | Bootstraps the unique server administrator. | `--username`, `--password`, `--workdir` |
| **Daily Update** | `sur_en_precios.tools.run_daily_update` | Orchestrates daily harvest + regional ETL + logging + Red/Green sync + basket evolution. | `--workdir`, `--force` |
| **Basket Evolution** | `sur_en_precios.tools.run_basket_evolution` | Evaluates basket min/ref/max prices daily & analyzes inter-city price trends. | `--evaluate`, `--report`, `--list`, `--export`, `--basket`, `--city` |
| **Sync Client** | `sur_en_precios.tools.sync_client` | Streams `public.sqlite` to the inactive Red/Green slot or triggers rollback. | `--workdir`, `--rollback` |
| **Run Harvest** | `sur_en_precios.tools.run_harvest` | Scrapes remote SEPA web portal and downloads archives. | `--workdir`, `--force` |
| **Run ETL** | `sur_en_precios.tools.run_etl` | Processes raw CSV files into regional `public.sqlite`. | `--workdir` (region and date come from `config.yaml`) |
| **Archive / Restore Raw** | `sur_en_precios.tools.archive_raw` | Archives raw SEPA dates older than a cutoff to per-day `.tar.gz` + `.sha256` bundles and restores them on demand. | `archive`, `restore`, `list`, `verify`, `--before`, `--older-than-days`, `--date`, `--from`, `--to`, `--dry-run` |
| **Log Analyzer** | `sur_en_precios.tools.log_analyzer` | Queries and filters structured JSON execution logs. | `--summary`, `--level`, `--search`, `--tail` |
| **MCP Server** | `sur_en_precios.mcp.server` (`sur-en-precios-mcp`) | Runs the local read-only `stdio` Model Context Protocol server for AI assistants. | `--workdir` |
| **Target DB Sync** | `scripts/sync_databases.py` *(standalone stdlib)* | Pulls verified `public.sqlite`, `evolution.sqlite`, `data/baskets/`, and `reports/` from the ingestion host over SSH. | `--source`, `--workdir`, `--dry-run`, `--allow-offline`, `--rollback` |

---

## 📦 Archiving & Restoring Raw SEPA Data (`sur_en_precios.tools.archive_raw`)

Each harvested raw SEPA day under `data/raw/YYYY-MM-DD/` stores both the canonical `sepa_YYYY-MM-DD.zip` (~315 MB) and its extracted subfolder `sepa_YYYY-MM-DD/` (~315 MB). To reclaim disk space while keeping full lossless reproducibility, use `sur_en_precios.tools.archive_raw` to move older dates into verified per-day `.tar.gz` + `.sha256` bundles organized by month (`<archive_dir>/YYYY-MM/sepa_raw_YYYY-MM-DD.tar.gz`) — storing only the canonical zip plus an integrity `manifest.json` (halving cold storage size) and automatically re-extracting `sepa_YYYY-MM-DD/` upon restore.

```bash
cd sur_en_precios

# 1. Inspect raw, archived, and DuckDB history status across all dates
uv run python -m sur_en_precios.tools.archive_raw list

# 2. Preview archiving all raw dates strictly older than 2026-11-01 (no files modified)
uv run python -m sur_en_precios.tools.archive_raw archive --before 2026-11-01 --dry-run

# 3. Archive dates older than 2026-11-01 (only after verifying .tar.gz + .sha256 on disk)
uv run python -m sur_en_precios.tools.archive_raw archive --before 2026-11-01

# Optional safety flags: --older-than-days 30, --require-history, --keep-raw, --keep-latest, --archive-dir /custom/path

# 4. Verify all archived .tar.gz files, GNU sha256sum sidecars, and manifest file hashes
uv run python -m sur_en_precios.tools.archive_raw verify

# 5. Restore specific date(s) or a date range back into data/raw/ for further processing
uv run python -m sur_en_precios.tools.archive_raw restore --date 2026-10-15
uv run python -m sur_en_precios.tools.archive_raw restore --from 2026-10-01 --to 2026-10-07
# Use --no-extract to restore sepa_YYYY-MM-DD.zip only (sufficient for extract_chubut_history)
```

### Opt-In Automatic Retention in `run_daily_update`

Automatic archiving is **disabled by default** (`auto_archive_older_than_days: null`). To enable it on an ingestion host, add to `~/Info/sur_en_precios/config.yaml`:

```yaml
raw_archive:
  archive_dir: "~/Archive/datasets/sur_en_precios/raw"
  auto_archive_older_than_days: 30
  require_history_ingested: true
```

When enabled, `run_daily_update` archives raw dates older than the configured threshold at the end of the pipeline (always keeping the most recent raw date intact).

---

## 🔁 Syncing Databases to Other Computers (`scripts/sync_databases.py`)

To mirror the analytical databases (`public.sqlite`, `evolution.sqlite`), benchmark baskets (`data/baskets/`), and HTML reports (`reports/`) from the ingestion host (`danielwaltherberns@100.124.218.2`) onto any Linux or macOS machine (such as a laptop running `sur-en-precios-mcp`), run the standalone zero-dependency script on the **target** computer:

```bash
# Preview changes without modifying any files
python3 scripts/sync_databases.py --dry-run

# Synchronize ~/Info/sur_en_precios (auto-bootstraps safe config.yaml if missing)
python3 scripts/sync_databases.py

# First-time run on a brand-new machine whose known_hosts does not yet trust the host
python3 scripts/sync_databases.py --accept-new-hostkey

# Atomically roll back to the previous verified .bak snapshot(s)
python3 scripts/sync_databases.py --rollback
```

### Cron / Unattended Scheduling (Target Machines)
Run shortly after the 17:50 ingestion cron (e.g., 18:15 daily). `--allow-offline` exits `0` cleanly when the target laptop is offline or disconnected from Tailscale, while still failing loudly on host-key or integrity errors:

```cron
15 18 * * * /usr/bin/python3 /path/to/sur_en_precios/scripts/sync_databases.py --allow-offline --json >> ~/Info/sur_en_precios/logs/db_sync.log 2>&1
```

### Safety Guarantees
- **Strict allowlist**: Never touches local `user_data.sqlite`, `control.sqlite`, existing `config.yaml`, `data/raw/`, `data/tmp/`, or `logs/`. Extra local files in `data/baskets/` and `reports/` are preserved (additive sync).
- **Consistent remote snapshots**: Polls/waits up to `--wait-busy 300` seconds if `run_daily_update` / `run_etl` / `run_basket_evolution` is running on the source host, runs read-only `sqlite3.Connection.backup()` in remote `/tmp` with guaranteed cleanup, streams compressed (`pigz`/`gzip`) over SSH, and re-checks remote state after transfer to prevent cross-file skew.
- **Verification & atomic cutover**: Verifies SHA-256, SQLite `PRAGMA integrity_check(1)`, required table presence, and anti-shrink/date-regression guards before creating zero-gap `.bak` backups and atomically replacing files (rotating inodes cleanly for live `sur-en-precios-mcp` readers).
- **Guards**: Single-instance `flock`, self-sync guard (blocks accidental execution on the ingestion host itself), non-empty local `-wal` protection, and `catalog_state.json` Red/Green slot detection (`--clear-slots` to clear).

---

## 🤖 Local MCP Server (`stdio`)

Sur en Precios ships a local, strictly read-only **Model Context Protocol (MCP)** adapter (`sur_en_precios.mcp`) that lets MCP-compatible AI assistants (Antigravity, Claude Desktop, Cursor, etc.) query regional SEPA prices, optimize shopping baskets across supermarkets, and analyze historical inflation directly from local SQLite databases.

```bash
cd sur_en_precios
uv sync --extra mcp
uv run sur-en-precios-mcp --workdir ~/Info/sur_en_precios
```

Example MCP client config:

```json
{
  "mcpServers": {
    "sur-en-precios": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/sur_en_precios/sur_en_precios",
        "sur-en-precios-mcp",
        "--workdir",
        "/home/<user>/Info/sur_en_precios"
      ]
    }
  }
}
```

- **Tools (14 read-only)**: `get_catalog_status`, `list_departments`, `list_stores`, `search_articles`, `suggest_brands`, `get_article_price_stats`, `list_baskets`, `get_basket_details`, `optimize_basket`, `list_tracked_baskets`, `get_basket_trend`, `compare_cities_basket`, `rank_basket_stores`, `get_inflation_drivers`.
- **Resources (3)**: `surenprecios://catalog/status`, `surenprecios://catalog/departments`, `surenprecios://baskets/public/{basket_uuid}`.
- **Prompts (2)**: `plan_weekly_shopping`, `analyze_basket_inflation`.
- **Safety**: Strictly read-only SQLite URI connections, automatic Red/Green slot rebinding, private baskets excluded, and `stderr`-only logging so `stdio` JSON-RPC framing stays clean.

---

## 🧪 Testing & Code Quality Assurance

Run the complete verification suite using `uv`:

```bash
# 1. Linting & Import Sorting Check
uv run ruff check .

# 2. Code Formatting Check
uv run ruff format --check .

# 3. Static Type Analysis
uv run mypy src/

# 4. Automated Pytest Test Suite
uv run pytest
```

---

## 📄 License

Distributed under the MIT License. See `LICENSE` for details.
