# Kactus Monorepo

## Architecture

Unified monorepo. Fintech platform for financial data (gold prices, stocks, financial reports).

- **`backend/`** — the Python **uv workspace** (FastAPI services + libs). All `uv`/`pytest`/`manage.py` commands run from here.
- **`frontend/`** — the TypeScript **bun + turborepo workspace** (`packages/bloom-app` SPA + `packages/bloom-ui` shared lib). All `bun` commands run from here.
- **`deploy/`** — Dockerfiles + per-env compose for the whole cluster (backend + frontend).

Within `backend/`, directories express the layering: **`services/` sits above `libs/`, which sits above `libs/domain/`, which sits above `libs/core/`.**
Deeper = lower layer, and a lower layer never imports upward.

**`kactus-common` is pure infrastructure** — DB clients, schemas, auth, generic
registries (settings, sync queue). Domain content (gold/stock/coin: their enums,
schedules, request/read schemas) lives in **`libs/domain/*`** libs that both
`kactus-fin` and `kactus-data` import downward. Never put a domain's settings,
business logic, or scheduler knowledge into core.

| Path | Package | Import As | Purpose | Port |
|------|---------|-----------|---------|------|
| `backend/libs/core/kactus-common` | `kactus-common` | `kactus_common` | Shared infrastructure (DB, schemas, auth, events) | - |
| `backend/libs/domain/kactus-gold` | `kactus-gold` | `kactus_gold` | Gold domain (availability schedule, sync contract, read schemas) | - |
| `backend/libs/domain/kactus-stock-vn` | `kactus-stock-vn` | `kactus_stock_vn` | VN stock domain (interval enums, read schemas, DNSE OpenAPI client) | - |
| `backend/libs/kactus-data` | `kactus-data` | `kactus_data` | Data ETL (gold scraping, DNSE stock crawl) | - |
| `backend/libs/kactus-notification` | `kactus-notification` | `kactus_notification` | Notification domain (channels, templates, delivery) | - |
| `backend/services/kactus-fin` | `kactus-fin` | `kactus_fin` | Main API server — **control plane** (FastAPI) | 17600 |
| `backend/services/kactus-fin-gateway` | `kactus-fin-gateway` | `kactus_fin_gateway` | Public API gateway (FastAPI) | 17601 |
| `backend/services/kactus-data-plane` | `kactus-data-plane` | `kactus_data_plane` | ETL + DuckDB + crawl scheduler — **data plane** (FastAPI) | 17602 |
| `frontend/packages/bloom-app` | `bloom-app` | - | React SPA (served by nginx in deploy) | 17630 |
| `frontend/packages/bloom-ui` | `@kactus-bloom/ui` | - | Shared component library (source-only) | - |
| `deploy/` | - | - | Dockerfiles + per-env compose (not a package) | - |

`services/` are the only deployable Python units; nothing imports *into* them.

### Dependency Flow (one-way)

```
services  (kactus-fin | kactus-fin-gateway | kactus-data-plane)
   ▼
libs      (kactus-data | kactus-notification)
   ▼
libs/domain  (kactus-gold | kactus-stock-vn | future kactus-coin)
   ▼
libs/core    (kactus-common)

services/kactus-data-plane ──▶ libs/kactus-data         ──▶ domain libs ──▶ kactus-common
services/kactus-fin         ──▶ libs/kactus-notification ──▶ kactus-common
services/kactus-fin         ──▶ kactus-gold, kactus-stock-vn (contracts, no ETL)

services/kactus-fin ──HTTP──▶ services/kactus-data-plane   (no import, ever)
```

`kactus-data` and `kactus-notification` are **siblings** — neither imports the
other; likewise the domain libs never import each other. `kactus-fin` **does not
import `kactus-data` at all**: a second `forbidden` contract (`kactus_fin` ✗→
`kactus_data`, `duckdb`) fails the build if the dependency comes back, because
the layered contract alone would allow it. The domain tier exists precisely for
that split: gold/stock contracts must be importable by **both** kactus-fin and
kactus-data, and neither core (no domain content) nor kactus-data (fin may not
import it) can hold them.

Never import from app packages into `kactus-common`.

**This is enforced, not just documented.** The 4-tier layer contract
(`kactus_fin | kactus_fin_gateway | kactus_data_plane` → `kactus_data |
kactus_notification` → `kactus_gold | kactus_stock_vn` → `kactus_common`) lives
in `backend/pyproject.toml` (`[tool.importlinter]`); run `uv run lint-imports`
from `backend/` — it fails the build on an upward import. Directory depth alone
enforces nothing (Python import does not care), which is why the contract exists.

### Redis — coordination only

`kactus_common/redis/` (`client` pool + `namespaced()`, `lock`, `cache`). Redis
coordinates **processes**; it is never a source of truth and never a job queue.

| Concern | Where | Why |
|---|---|---|
| Audit (`SyncJob`, `NotificationLog`) | **Postgres** | Redis can be flushed or lost on failover |
| Commands between services | **HTTP** | status codes, timeouts, tracing |
| Event fan-out that may be dropped (SSE nudges) | **Redis pub/sub** | client refetches; loss is harmless |
| Delivery that must **not** be dropped | **Redis Streams** (not built yet) | pub/sub does not persist |
| Locks, cache, TTL session stores | **Redis + TTL** | what it is for |

One switch governs it: **`KACTUS_COORDINATION_BACKEND`** (`memory` | `redis`),
covering both the SSE broker and the Zalo QR session store. Deliberately not two
knobs — enabling one and forgetting the other breaks QR login in a way nothing
reports. `redis` also requires `KACTUS_ENCRYPTION_KEY` (Zalo sessions are
Fernet-encrypted before they are written). `memory` is correct only at
`--workers 1`. There is **no** silent fallback: an unreachable Redis on the
`redis` backend surfaces as `{"status": "degraded"}` on `/health`.

Every key goes through `namespaced()` so one Redis can host several
environments. `cache_*` degrades to a miss on failure — a cache outage must not
become a 500. `distributed_lock` releases with a compare-and-delete Lua script,
so an expired holder cannot delete the next holder's lock.

### Data plane / control plane split (✅ implemented)

`services/kactus-data-plane` (port 17602) owns the **DuckDB write handle**, the
`AssetProvider` registry, the DNSE client and the crawl `AsyncIOScheduler`.
`kactus-fin` owns users, portfolios, authorization and the browser-facing API,
and reaches market data over HTTP through `kactus_fin/data_client.py`.

DuckDB permits one read-write process **or** several read-only ones, never both
across processes — so there is no "read it directly, just this once" option. That
is the real cost of the split, and it is paid in `data_client.py`.

| Surface | Data plane | Replaces |
|---|---|---|
| `GET /internal/market/*` | 7 endpoints | the 7 `MarketService` reads |
| `GET /internal/assets/{asset_type}/{kind}?code=` | 1 endpoint | all 3 `provider.read(...)` call sites |
| `POST /internal/crawl`, `/internal/catalog/sync` | queue + return | `background.add_task(run_crawl, ...)` |
| `GET /internal/scheduler/status` | scheduler snapshot | the scheduler half of `crawl_status` |

Rules that hold the split together:

- **Commands over HTTP, events over Redis, audit in Postgres.** A crawl trigger
  has a caller who wants a status code; the SSE nudge is fire-and-forget.
- **`/internal` requires `X-Service-Token`** (`KACTUS_INTERNAL_SERVICE_TOKEN`,
  `hmac.compare_digest`), and an **unset** token fails every request rather than
  making the surface anonymous. Health is the one unauthenticated route.
- **No per-user authorization on the data plane.** Ownership rules live in
  kactus-fin, in one place; what reaches the data plane is already authorized.
- **The data plane returns `null`/`[]`, never 404.** Whether an unknown symbol is
  an error is a product decision, and it stays with the user-facing message.
- **The in-flight crawl guard stays in kactus-fin** — same Postgres, so a
  duplicate refresh costs no round trip.
- `kactus-data-plane` runs **1 worker, 1 replica, permanently** and ships **no
  Alembic** (no ORM models of its own; it shares kactus-fin's migration head).

### Portfolio feature (✅ implemented)

Multi-asset watchlist (STOCK/GOLD; COIN deferred) + scheduled DNSE/SJC/mihong crawl + in-app SSE broadcast. Docs: [docs/04-portfolio-feature.md](docs/04-portfolio-feature.md) (see §16 As-built). ETL/cron/`AssetProvider` registry in `kactus-data`; API/SSE/scheduler wiring + admin in `kactus-fin` (`kactus_fin/portfolio/`); models + service + SSE broker + events in `kactus-common` (`kactus_common/portfolio/`, `kactus_common/sse/`); UI in `frontend/packages/bloom-app` (`modules/portfolio/`). Portfolios are **user-owned** (ownership in service, not Casbin `@permission`). SSE fan-out goes through the **Redis broker** (`coordination_backend=redis`) and the scheduler now lives in `kactus-data-plane`, so **`kactus-fin` is multi-worker again** (4 in prod, 2 in stag); the single-worker constraint moved with the scheduler (cờ `enable_portfolio_scheduler` is now the data plane's). Stocks come from **DNSE OpenAPI V2** (see the next section); the key pair is `KACTUS_DNSE_API_KEY` / `KACTUS_DNSE_API_SECRET`. **Gold quotes need no credential**: `SjcGoldSource` (sjc.com.vn, authoritative SJC reference, Cloudflare → `curl_cffi impersonate=chrome`) is tried first and `MihongGoldSource` (api.mihong.vn, `last=` trailing window) is the fallback — `KACTUS_MIHONG_XSRF_TOKEN` is legacy/unused. World gold (`XAU`) comes from `YahooGoldSource` (`GC=F` — `XAUUSD=X` is delisted; explicit `period1`/`period2` + `interval=1d`, since `range=max` degrades to monthly). `gold_price_board` therefore mixes units and every row carries an explicit **`unit`** (`VND/luong` vs `USD/oz`) — never assume VND. The board is keyed **`(code, source)`**, like `gold_price_history`: SJC and mihong both quote `999` (bar issuer vs dealer) and coexist as separate rows instead of the last writer silently owning `code`. The one place that must collapse to a single quote per code is a portfolio holding — that rule lives in `GoldAssetProvider.read()` (freshest wins, ties by `BOARD_SOURCE_PRIORITY`), never in the write path. Changing a DuckDB PK needs `manage.py data schema recreate <table>` (drops rows); `schema check` now reports PK drift. `DOJI`/`PNJ` stay in the catalog flagged `enabled: false` + tag `disabled` (no free feed wired). Source research + one-off history backfill scripts live in `labenry-lab/gold/`. Blocking calls wrapped in `asyncio.to_thread`; DuckDB writes use `conn.register(df)`.

### Crawl queue & the DNSE stock source (✅ implemented)

**Every crawl is a `SyncJob`** — cron fire, admin run-now, portfolio refresh and
`POST /internal/crawl` all *enqueue* into the shared Postgres `sync_jobs` table
and the single data-plane dispatcher executes them FIFO. `CrawlRun` is
**retired** (table kept for old history, no new writes; `GET
/api/admin/portfolios/crawl-runs` is gone) — one system now captures the whole
lifecycle: enqueue = PENDING ack (`create_time` = trigger instant, `params` =
what + `trigger` + optional `portfolio_id`, `created_by` = who via AuditMixin),
claim = RUNNING (`started_at`), finish = SUCCESS/FAILED with the full reason.
Job naming lives in **`kactus_common/portfolio/crawl_queue.py`** (core, because
both planes enqueue): `{asset}_{kind}` — `stock_quotes`, `gold_quotes`,
`stock_ohlcv`, plus `catalog_sync`. (`stock_news`/`stock_ratios`/
`stock_events` were retired with vnstock: old rows may still hold those
types, and no handler is registered for them.) That prefix is what the queue UI's family filter (`gold\_%` /
`stock\_%`) matches; the exact `job_type` is the `job` filter behind the
Scheduler → Jobs "queue" chips. Dedup is the queue's active-unique `dedup_key`
(`crawl:{asset}:{kind}`), which replaced `CrawlRun.has_inflight`. Handlers live
in `kactus_data/jobs/crawl_handlers.py`; a job enqueued with `codes=None`
resolves the **live** watchlist union at run time, not a snapshot.

**Stocks = DNSE OpenAPI V2 only** (`kactus_stock_vn.dnse.DnseClient`, HMAC-signed,
sync `httpx`; docs in [docs/dnse/](docs/dnse/)). vnstock/vnai are **gone** from the
dependency tree. `kactus_data/sources/stock/dnse.py::DnseStockSource` maps four
endpoints onto three tables: `secdef` + `trades/latest` → `stock_price_board`,
`price/ohlc` (1D + 1W, 3-year re-pull so adjusted history stays consistent) →
`stock_ohlcv`, `market/instruments` (ST + EF on HOSE/HNX/UPCOM) → the
`SupportedAsset` catalog **and** `stock_listing`. Units are normalised once, on
the way in: **every DNSE price is thousands of VND → ×1000**;
`totalVolumeTraded` is in lots → ×`TRADE_VOLUME_LOT` (10, *unverified* — check
against a live board); candle `t` is UTC unix → native `time` = the Vietnam
calendar day for 1D/1W (DNSE stamps them at `00:00Z` or `02:00Z`), `event_dt`
derived from it. News, finance, ratios, events, company profile, daily snapshot
and foreign trade are **not** produced any more; their DuckDB tables stay in old
files, unread. A missing key is not a boot failure: the data plane still serves
gold and every read, and each stock job FAILS with "not configured"
(`/internal/scheduler/status` → `dnse_configured`). Quotas are per key ×
endpoint (secdef/instruments 1k/h, OHLC 50k/h, trades 10k/h); 429 and 403
"Quota exceeded" both map to `DnseRateLimitError`. ⚠️ Showing DNSE data to
other users needs DNSE's written consent (LightSpeed terms).

**`SystemExit` must never leave a worker thread.** vnai (vnstock's guard) used
to signal a rate limit with `sys.exit()`, and `SystemExit` is a `BaseException`
that sails past every `except Exception` — it once killed the data plane's event
loop (container up, serving nothing). The containment stays as cheap defence:
the per-symbol loop raises `RateLimitedError` on a DNSE 429/quota (carrying the
partial DataFrame → the provider stores it before re-raising with
`rows_stored`), `guarded_to_thread` converts any stray `SystemExit` to
`RuntimeError`, and the dispatcher's `except Exception` fails just that job. A
rate-limited crawl is therefore **FAILED with the full reason**
(`DNSE rate limit / daily quota after 12/67 codes — stored N partial rows`) and
the partial data is kept. One symbol failing for any other DNSE reason (404,
5xx) is logged and skipped; an auth error stops the crawl.

### OLAP money columns & schema drift

**Every price/money column in DuckDB is `DECIMAL`** (`DataType.DECIMAL` → `DECIMAL(24,4)` via `Column.sql_type`; override with `precision`/`scale`). `FLOAT` is single-precision and exact only below 2^24 (~16.7M), so it silently rounds VND gold (~1.4e8) and share counts (~1e9) — those non-money counts/volumes are `DOUBLE`. Money stays a `Decimal` end to end: DECIMAL column → `Decimal` in Python → JSON string via **`FancyDecimal`** (`FancyFloat` would coerce back to float and throw the precision away). Mind `Decimal * float` → `TypeError` in any derived arithmetic.

DuckDB has no Alembic: tables are created with `CREATE TABLE IF NOT EXISTS`, so **editing a `Table` definition never reaches an existing database**, and because inserts are positional (`SELECT *` over a registered df) drift misaligns columns rather than erroring cleanly. Register every table in `kactus_data/sources/registry.py`, then:

```bash
python manage.py data schema check              # diff definitions vs the live file
python manage.py data schema recreate [table]   # DROP + rebuild (destroys rows; re-run the crawl)
```

### Notification feature (✅ implemented)

Multi-channel push (Telegram/Slack/**Zalo PA**) as its own library, `libs/kactus-notification` (`kactus_notification/`) — a **sibling of `kactus-data`, not part of `kactus-common`**: channel registry, template rendering, retry policy and QR login are domain logic, and keeping the unofficial `zlapi` down in the core layer forced it onto every consumer (the gateway included, which never sends anything). Settings come from `NotificationSettings`, a mixin merged in by `kactus_fin.config.Settings` — a service that does not send notifications simply does not mix it in. Docs: [docs/06-notification-feature.md](docs/06-notification-feature.md). **One shared `NotificationChannel` "connection" for every platform** — `channel_type` + a `config: dict` on an **`EncryptedJSON`** (Fernet) column, each platform coerced by a per-type Pydantic schema (`TelegramChannelConfig`/`SlackChannelConfig`/`ZaloPAChannelConfig`) via `CHANNEL_CONFIG_SCHEMAS`; secrets masked by `SECRET_FIELDS`+`mask_config`. **No separate Zalo table.** Channels are **user-owned** (ownership in service). Adding a channel type = +1 config schema, +1 `*Channel`, +1 `*EventTemplate`, +1 entry in each registry. `Notifier.send_event(session, channel, event, *, trigger=MANUAL)` renders (per-type template) + delivers via `asyncio.to_thread`, with **synchronous bounded retry** (`notification_max_send_attempts=3`, exp backoff) on `impl.retryable_exceptions` — deterministic `ExternalServiceError` is **not** retried — and writes a `NotificationLog` (append-only audit, mirror `CrawlRun`) on every outcome. **Push-only** (no inbound/webhook). HTTP in `kactus_fin/notification/` (`api.py` generic CRUD/test/send/`GET /{id}/logs`; `zalo_pa_api.py` QR + zalo channel create/reauth). **Zalo PA** = unofficial personal account via PyPI `zlapi` (sync→`to_thread`), 5-step QR login (`zalo_pa.py`, `curl_cffi impersonate=chrome`) held in a **TTL session store** — in-process, or in Redis (Fernet-encrypted, `KACTUS_ENCRYPTION_KEY` required) when `coordination_backend=redis`, which lets the 5 steps land on different workers; the store interface is **async** (`await get_session_store().load(...)`); session lives inside `ZaloPAChannelConfig` (encrypted); recipients from `fetchAllFriends`/`fetchAllGroups`; **residential proxy** (`KACTUS_ZALO_PA_PROXY_URL`) required non-dev; **account-suspension risk**; expired session → non-retryable. UI in `frontend/packages/bloom-app` (`modules/notification/`). Event-driven auto-fire is **deferred** (`trigger=EVENT` already threaded through the log).

**Delivery queue (✅ implemented).** `POST /{channel_id}/send` no longer sends inline — it `XADD`s to a **Redis Stream** (`kactus_notification/queue.py`, key `namespaced("notify","stream")`, group `notifiers`) and returns **202**. **Streams, not pub/sub**: `PUBLISH` has no memory, so a consumer restarting in the same second loses the alert permanently. Ack semantics are the whole design — handler returns → `XACK`; handler *raises* → **no ack**, the entry stays pending and `reclaim_stale()` (XPENDING + XCLAIM) replays it; past `notification_queue_max_deliveries` → acked + logged, or a poison entry loops forever. So raising means *unhandled* (crash, DB down), **not** *the send failed*: a failure already written to `NotificationLog` is handled and must be swallowed (`kactus_fin/notification/consumer.py::deliver`). The consumer runs **one per kactus-fin worker**, not in the data plane as originally planned — a consumer group *distributes* entries, so N workers = N senders with failover, and kactus-data-plane deliberately does not depend on kactus-notification (shipping it there would put `zlapi` back in the ETL image). `POST /{channel_id}/test` stays **synchronous** — the user is waiting on that answer. On `coordination_backend=memory` there is no Redis, so the API sends inline; still 202.

### Action links (✅ implemented)

Actionable notifications, in `kactus_fin/action/`. `NotificationEvent.url` already existed and all 3 templates render it, so the notification layer needed **zero** changes. A token is `<id>.<HMAC-SHA256>` signed over id+user+action+params (`KACTUS_ACTION_TOKEN_SECRET`, **fails closed** when unset — `compare_digest("","")` is True); the `ActionToken` row (Postgres, TTL 15 min) is what makes it one-time, consumed by a **conditional UPDATE** so two simultaneous clicks cannot both execute. ⚠️ **`GET /api/actions/{token}` renders a confirmation page and changes nothing; only `POST` executes** — Telegram/Slack/Zalo prefetch links to build previews, so a `GET` that executed would fire every notification on delivery, correctly signed, with nobody having clicked. Both verbs require a session: the token pre-authorises an action, it does not authenticate whoever holds the link. Errors: bad signature/other user → 403, reused → 409, expired → 410 (`GoneError`). `POST /api/actions` mints a link for the **session user** (never a user_id from the body). Handlers live in `action/registry.py`, gated by the `ActionType` allow-list — **there is deliberately no buy/sell**, because this codebase has no order-execution domain and a link users trust must not lie about what backs it.

### CSRF & CORS (✅ implemented)

`kactus_common/user/csrf.py`, wired by `AppManager.set_auth_dependencies(csrf_dep=verify_csrf)` in kactus-fin only. Token = **`HMAC-SHA256(key=session_id, msg="kactus-csrf-v1")`** — derived from the httpOnly session id, so no secret, no column, no migration, and it rotates at every login. Delivered as the JS-readable **`kactus_xsrf_token`** cookie and echoed as **`X-XSRF-TOKEN`** (axios's `xsrfCookieName`/`xsrfHeaderName` in `apiClient.ts`, plus a retry-once on 403 `CSRF_FAILED` via `GET /api/auth/me`). The cookie is **app-prefixed on purpose**, not axios's default `XSRF-TOKEN`: several `*.labenry.com` apps share `localhost` in dev and cookies ignore the port. The server always **recomputes** the expected value from the session cookie and never trusts the `kactus_xsrf_token` cookie, so a tossed cookie with a matching header still fails. Applied **by route kind**: every `session_routes`/`superuser_routes` router, **after** auth (unauthenticated stays 401); `public_routes` are exempt — no path lists. Safe methods re-issue a missing/stale cookie (heals pre-existing sessions). A plain HTML form cannot set a header, so a urlencoded body may carry `csrf_token` instead — used only by the action-link confirm page. ⚠️ Never return the token in a response body. `/docs` is a custom Swagger page (`kactus_fin/api/docs.py`, FastAPI's `docs_url=None`) whose `requestInterceptor` copies the cookie into the header — Swagger only sends declared headers, so the stock page 403s on every write. CORS is **same-origin by default** (`KACTUS_CORS_ALLOW_ORIGINS`, JSON list, empty = no middleware): `allow_origins=["*"]` + credentials made Starlette echo any Origin. The gateway still has its own open CORS and no session routes.

### Market feature (✅ implemented)

Read-only REST over the **OLAP (DuckDB)** tables the kactus-data ETL writes — no new ETL, no new tables. Lives in `kactus_fin/market/` (`api`/`app` only — the shared `const`/`schema` contracts live in the domain libs `kactus_gold`/`kactus_stock_vn` so both planes import one definition, and `service.py` sits in `kactus_data/market/`; the generic OLAP read cap `MAX_LIMIT` is in `kactus_common.database.duckdb.consts`), registered as `KactusApp(name="market", session_routes=[router])` — session auth, no Casbin/ownership (market data is reference data). Endpoints: `GET /api/market/gold`, `/gold/schedule`, `/stocks` (search), `/stocks/quotes`, `/stocks/{symbol}`, `/stocks/{symbol}/ohlcv` — price and chart only; news/finance were removed with vnstock (a new news source is still to be chosen). After the data-plane split, `kactus_fin/market/api.py` is a thin forwarder: each endpoint awaits the matching `data_client` call. `MarketService` and the one process-wide `DuckDBStorage` now live in `kactus-data-plane` (`DataRuntime.storage`) — never construct a second handle on the same file, in any process. Blocking DuckDB calls are wrapped in `asyncio.to_thread`; caller values are bound as **positional params** (`DuckDBStorage.query(sql, params)`), never interpolated; limits are capped (`MAX_LIMIT=2000`); a table the ETL has not created yet reads as `[]`, not a 500. UI in `frontend/packages/bloom-app` (`modules/market/`: gold board, stock list + detail = quote card + recharts price history, 1D/1W). Market pages are **poll-on-navigate** (no SSE — that is portfolio-only).

## Tech Stack

### Backend
- **Python 3.12+**, **uv** workspaces
- **FastAPI** + **SQLAlchemy 2.0 (async)** + **Pydantic v2** / **pydantic-settings**
- **PostgreSQL** (OLTP) + **DuckDB** (OLAP)
- **Alembic** migrations, **loguru** logging, **Typer** (`AsyncTyper`) CLI
- **Casbin** RBAC, **bcrypt** password hashing, **Fernet** encryption
- **pytest + pytest-asyncio** (in-memory SQLite via aiosqlite)

### Frontend (`frontend/` — bun + turborepo workspace)
- **React 18** + **TypeScript** + **Vite 6**
- **Tailwind CSS v4** + **shadcn/ui** (Radix + CVA)
- **Zustand 5** (client state) + **TanStack Query v5** (server state)
- **i18next** (vi + en)
- **Bun** is the package manager (`bun.lock`); tasks run through **turbo**

## Quick Commands

Backend commands run from `backend/`, frontend commands from `frontend/`.

```bash
# Servers (from backend/)
cd backend
python manage.py fin dev                # dev with hot-reload (port 17600)
python manage.py fin-gw dev             # gateway dev (port 17601)
python manage.py data-plane dev        # data plane (port 17602) — needs the
                                        # same KACTUS_INTERNAL_SERVICE_TOKEN

# Dependencies — plain `uv sync` only syncs the root project and PRUNES the
# workspace members' deps, which breaks the venv. Always pass --all-packages.
uv sync --all-packages                  # sync all deps (from backend/)

# Layer contract (services -> libs -> core), from backend/
uv run lint-imports

# Tests, from backend/
uv run pytest                           # all unit tests
uv run pytest services/kactus-fin/tests # one package
uv run pytest -k "test_login"           # by name

# Frontend (from frontend/)
cd frontend
bun install                             # deps (bun.lock is the lockfile)
bun run dev                             # vite dev server :17630, proxy /api → :17600
                                        # (don't run alongside the dev-compose
                                        # bloom-app container — same port)
bun run build                           # turbo → tsc -b && vite build
bun run lint / bun run test             # eslint / vitest

# Pre-commit (from repo root; owns both backend and frontend hooks)
pre-commit install && pre-commit run --all-files
```

## Testing

### Unit Tests (default — fast, no Docker needed)

```bash
cd backend
uv run pytest                                    # all unit tests
uv run pytest libs/core/kactus-common/tests       # one package
uv run pytest -k "test_login"                    # by name
```

### Coverage Gate (CI)

```bash
cd backend && uv run pytest --cov --cov-fail-under=80
```

Coverage config lives in `backend/pyproject.toml` (`[tool.coverage.*]`).
Frontend tests: `cd frontend && bun run test` (vitest).

### Test Markers

| Marker | Purpose |
|--------|---------|
| `integration` | Real API tests (requires Docker) |
| `slow` | Long-running tests |
| `unit` | Unit tests |

## Skills

| Skill | Description |
|-------|-------------|
| `project-conventions` | Architecture, coding conventions, guardrails |
| `coding-conventions` | Import rules, typing, schema/model patterns |
| `api-conventions` | KactusAPIRouter, response patterns, DB access |
| `database-migration` | Alembic workflow, model checklist |
| `feature-scaffold` | Step-by-step feature creation |
| `model-registration` | MODELS, INSTALLED_PACKAGES, load_models() |
| `testing` | pytest patterns, fixtures, test organization |
| `cli-command` | AsyncTyper, command registration |

## Workflows

| Workflow | Description |
|----------|-------------|
| `/add-feature` | Step-by-step guide for adding a new feature |

## Docker Environments

One compose per env brings up the whole cluster — postgres, redis, the three
backend services **and** `bloom-app` (nginx serving the SPA + same-origin
`/api` reverse proxy to kactus-fin; no `VITE_API_BASE_URL` needed).

```bash
cd deploy/{env}
docker compose up -d

# Migrations
docker compose exec kactus-fin python manage.py fin db upgrade
```

Frontend is at `:17630` (dev/stag) or `:80` (prod); `/api` on that origin is
proxied to kactus-fin, so cookies stay first-party.

## Don't Do This

- ❌ Import inside functions/methods — always at top of file
- ❌ Use `Union[A, B]`, `Optional[X]`, `Dict`, `List` — use `A | B`, `X | None`, `dict`, `list`
- ❌ Return raw dicts from API endpoints — always use Pydantic schemas
- ❌ Use `int` / `float` in API schemas — use `FancyInt` / `FancyFloat`
- ❌ Inherit from `BaseModel` directly — use `BaseSchema`
- ❌ Import app-specific code into `kactus-common`
- ❌ Create circular dependencies between packages
- ❌ Put business logic in `kactus-common` (infrastructure only)
- ❌ Put domain content (gold/stock/coin enums, schedules, schemas) in `kactus-common` — it goes in a `libs/domain/*` lib (`kactus-gold`, `kactus-stock-vn`)
- ❌ Use `fastapi.APIRouter` — use `KactusAPIRouter`
- ❌ Use `import logging` — use `from loguru import logger`
- ❌ Skip tests — every feature needs tests, run `uv run pytest` before committing
- ❌ Manually set `created_by` / `updated_by` — `AuditMixin` auto-populates from ContextVar
- ❌ Store server-local time or overwrite a native VN column — DB is UTC; keep native VN verbatim + derive the reserved `event_dt` (UTC) at ingest; filter/sync on `event_dt`; display converts to `user.timezone`. See [.claude/rules/timezone.md](.claude/rules/timezone.md)
