# BazaarAPI Learning Roadmap

BazaarAPI is a marketplace backend: sellers list products, buyers place orders, inventory is reserved at checkout, payments confirm orders, and the catalog is searchable at scale. The stack is FastAPI, async Postgres (SQLModel), Alembic, JWT auth, and pytest.

## How to use this document

Read one week's section **before** opening the code for that week. Try to implement the described behavior from the explanations alone — data model, endpoints, algorithms, tests. When you are done (or stuck), compare your work against the repository.

This is not a code walkthrough. It is a design brief plus interview prep. The goal is to internalize *why* each decision was made, not to memorize file paths.

---

## Week 1: Marketplace Data Modeling

### Core Concept

Relational schema design for a multi-sided marketplace: entity relationships, normalization choices, and **database constraints as correctness guarantees** (not only application validation).

### Why This Approach (with trade-offs)

**Chosen:** SQLModel entities with foreign keys, `CHECK` constraints, and unique constraints enforced in Postgres; Alembic for versioned migrations; price snapshotted on `OrderItem` at purchase time.

**Alternative — JSON blob “cart” or document store:** Faster to prototype, but you lose join integrity, constraint enforcement, and clean reporting. Refunds, reviews tied to purchases, and seller analytics become application-level nightmares.

**Alternative — denormalize everything onto `Product` (stock count on the product row):** Fewer joins, but inventory updates and catalog metadata evolve on different lifecycles. A separate `InventoryItem` (1:1 with product) keeps stock changes isolated and makes concurrency locking a single-row problem later.

**Trade-off accepted:** More tables and migrations upfront in exchange for the database rejecting invalid states even if a future API bug slips through.

### Logic Flow (prose/pseudocode only)

1. Model **User** with a `role` enum (buyer, seller, admin). Email is unique.
2. **SellerProfile** is 1:1 with User (unique `user_id`); only sellers have one.
3. **Product** belongs to a seller profile; price must be ≥ 0 (`CHECK`).
4. **InventoryItem** is 1:1 with Product (unique `product_id`); `quantity_available` ≥ 0. Justification: one authoritative stock row per listing.
5. **Order** belongs to a buyer; **OrderItem** joins order ↔ product with `quantity` > 0 and a **snapshot** `unit_price` copied from the product at order time (comment why: prices change; history must not).
6. **Payment** is 1:1 with Order (unique `order_id`).
7. **Review** links buyer + product + `order_item_id` (proves purchase); unique (buyer, product); rating 1–5 (`CHECK`).
8. Write an Alembic migration creating all tables and constraints.
9. Tests insert **invalid** rows directly (negative price, duplicate review) and assert Postgres raises `IntegrityError` — proving constraints live in the DB.

### Interview Talking Points

- “I put `CHECK (price >= 0)` and unique constraints in the database because the API is not the only writer — migrations, admin scripts, and future workers could bypass Pydantic.”
- “Order line items store `unit_price` at purchase time so we never rewrite financial history when a seller reprices.”
- “I chose 1:1 inventory per product because our listing model is one sellable SKU per row; multi-warehouse would flip that to 1:many with a warehouse id in the key.”

### Edge Case or Extension

**Edge case:** A buyer buys the same product twice in two orders — reviews are unique per (buyer, product), not per order line, so the second purchase cannot spawn a second review. **Extension:** Soft-delete products (`deleted_at`) while preserving order history — orders reference products with `ON DELETE RESTRICT` so you cannot hard-delete a sold product.

### DSA Connection

Schema relationships are a **directed graph**: foreign keys are edges; uniqueness constraints are cardinality rules. Reasoning about “can this review exist?” is **reachability** — buyer must have an `order_item` path to the product. Normalization is structurally similar to avoiding redundant state in graph representations.

---

## Week 2: Authentication & RBAC

### Core Concept

**Authentication** (who are you) vs **authorization** (what may you do), implemented as separate layers with **composable FastAPI dependencies** for role checks.

### Why This Approach (with trade-offs)

**Chosen:** JWT access tokens (stateless), bcrypt password hashing, `get_current_user` dependency, and `require_role(...)` factory used in route signatures. Admin is seeded, not self-registerable.

**Alternative — server-side sessions (Redis):** Instant revocation and simpler logout; requires session store and breaks horizontal scaling unless sticky sessions or shared Redis.

**Alternative — OAuth2 only (no local passwords):** Great for social login; overkill for a learning marketplace and complicates seller onboarding.

**Alternative — role checks inside every route body (`if user.role != ...`):** Works once; rots quickly. Dependencies make required roles visible in the signature and testable in isolation.

**Trade-off accepted:** JWTs cannot be revoked until expiry without a denylist (not built here).

### Logic Flow (prose/pseudocode only)

1. **Register:** Accept email, password, role ∈ {buyer, seller}. Reject admin at validation layer. Hash password with bcrypt. If seller, create `SellerProfile` in the same transaction.
2. **Login:** Verify password; return JWT with `sub` = user id.
3. **`get_current_user`:** Extract Bearer token; decode JWT; load user from DB; 401 if missing, invalid, expired, or inactive. Use `auto_error=False` on the bearer scheme so missing token returns **401**, not FastAPI’s default 403.
4. **`require_role("seller", "admin")`:** Depends on `get_current_user`; if role ∉ allowed set → **403**.
5. Placeholder **POST /products** stub guarded by seller/admin role to prove RBAC wiring.
6. Tests: happy login; wrong password → 401; malformed/expired token → 401; buyer on seller route → 403; unauthenticated → 401 (distinct from 403).

### Interview Talking Points

- “I return 401 for bad/missing identity and 403 for authenticated but unauthorized — interviewers probe whether you know the difference.”
- “RBAC lives in dependencies, not inline `if` statements, so OpenAPI and type hints document who can call each endpoint.”
- “Admin accounts are seed-only so privilege escalation via public registration is impossible by construction.”

### Edge Case or Extension

**Edge case:** Seller registers without `store_name` — rejected at schema validation, not at DB insert. **Extension:** Organization-level roles (staff user acting for a seller account) would need a membership table, not a single `User.role` enum.

### DSA Connection

Role checks are **set membership** (is `user.role` in allowed roles?). JWT validation is a **pipeline**: decode → extract `sub` → lookup — O(1) hash lookup for user id if indexed.

---

## Week 3: Product Catalog (Pagination, Filtering, Sorting)

### Core Concept

REST **collection resource** design: pagination as a windowing problem; filters and sorts as **composable query building**, not a growing list of optional parameters in one SQL string.

### Why This Approach (with trade-offs)

**Chosen:** Offset/limit pagination with total count and `has_next`; filter registry pattern; soft delete via `is_active` + `deleted_at`; seller-only create with initial inventory row.

**Alternative — cursor pagination:** Stable under concurrent inserts; no cheap “page 47 of 200” without extra work; awkward with arbitrary multi-column sorts unless the cursor encodes sort keys.

**Alternative — offset pagination:** Simple total count and random page access; **degrades** on deep offsets (large `OFFSET` scans) at very large scale.

**Alternative — giant `if/elif` in the route:** Each new filter duplicates join logic; composable filter functions each return a condition or `None`.

**Trade-off accepted:** Offset/limit for catalog UX and explainability; revisit cursors if deep-pagination latency becomes a metric.

### Logic Flow (prose/pseudocode only)

1. **POST /products** (seller): Create product + `InventoryItem` with `initial_quantity` in one transaction.
2. **GET /products/{id}:** Return product or 404 if soft-deleted/inactive (public catalog rules).
3. **PATCH/DELETE:** Owner seller or admin; DELETE sets `is_active=false` and `deleted_at=now()` — no hard delete.
4. **GET /products** list:
   - Parse query params: `category`, `min_price`, `max_price`, `seller_id`, `in_stock_only`, `sort_by`, `sort_order`, `offset`, `limit`.
   - Validate: `limit` capped (e.g. 1–100); `min_price <= max_price` → else 422.
   - Build base `SELECT` on products; apply filters from a **registry** (each function adds a `WHERE` clause or nothing).
   - `in_stock_only` adds `JOIN inventory` where `quantity_available > 0`.
   - Always exclude inactive / soft-deleted from public catalog.
   - Apply `ORDER BY` sort column + `id` tie-breaker for stable pages.
   - Run count query with same filters; return `{ items, pagination: { total, offset, limit, has_next } }`.
5. Tests: each filter alone, combined filters, both sort directions, empty page, last partial page, invalid limit/price range.

### Interview Talking Points

- “I used offset pagination because buyers need total count and page numbers; I’d switch to keyset cursors if profiling showed deep-offset pain.”
- “Filters are a list of functions returning SQL fragments — adding `brand=` is one function plus registry entry, not a 200-line route.”
- “Soft delete preserves order history FK integrity; the catalog query always filters `deleted_at IS NULL`.”

### Edge Case or Extension

**Edge case:** Duplicate `product_id` in one cart/order payload — reject at validation with 422 before touching inventory. **Extension:** Cursor-based “infinite scroll” feed using `(created_at, id)` as the cursor tuple.

### DSA Connection

Pagination is a **sliding window** over a sorted array (NeetCode: sliding window / two pointers mentally — `offset` and `limit` bound the window). Filtering is **pruning a search space**; each predicate shrinks the candidate set like compound conditions in array problems.

---

## Week 4: Inventory Concurrency

### Core Concept

**Race conditions under concurrent writes**; pessimistic vs optimistic locking to prevent inventory oversell when two buyers hit “buy” on the last unit simultaneously.

### Why This Approach (with trade-offs)

**Chosen:** `POST /orders` in a **single transaction**: lock/check/decrement inventory, then create order + line items (status `pending`). Primary path: **`SELECT … FOR UPDATE`** on inventory rows (lock in `product_id` order to avoid deadlocks). Alternate path: **optimistic locking** via `version` column + conditional `UPDATE … WHERE version = X` with bounded retries. Insufficient stock → **409 Conflict**.

**Alternative — `SERIALIZABLE` isolation only:** Correct but higher abort rate and harder to reason about under load; still need retry logic.

**Alternative — pessimistic only:** Simple correctness story; contended hot SKUs serialize writers (latency spikes).

**Alternative — optimistic only:** Better read throughput; under flash-sale contention many retries or user-visible failures unless tuned.

**Alternative — reserve at “add to cart”:** Reduces checkout races but needs TTL, sweeper jobs, and “held” quantity semantics.

**Trade-off accepted:** Both strategies in codebase behind a feature flag for comparison; pessimistic as default.

### Logic Flow (prose/pseudocode only)

1. Authenticated **buyer** submits cart: list of `{ product_id, quantity }` (unique product ids).
2. Begin database transaction.
3. Sort line items by `product_id` (deadlock prevention).
4. For each line, **`SELECT inventory FOR UPDATE`** where `product_id` matches.
5. If any row missing or `quantity_available < requested` → roll back, return **409** (request is valid but conflicts with current stock — not 422).
6. Decrement inventory (pessimistic) OR conditional update on `version` (optimistic); on version conflict, retry whole transaction up to N times, then 409.
7. Create `Order` (`pending`) and `OrderItem` rows with **snapshotted** `unit_price` from product.
8. Commit.
9. Concurrency test: product with `quantity=1`; N parallel checkout requests; assert exactly **one** 201 and the rest 409; final stock = 0. Use **one DB session per HTTP request** in tests so locking is real.

### Interview Talking Points

- “409 means ‘your request made sense but the world changed’ — stock race — whereas 422 is malformed input.”
- “I lock inventory rows in sorted `product_id` order so two multi-item carts don’t deadlock acquiring locks in different orders.”
- “I kept both pessimistic and optimistic implementations to articulate latency vs retry trade-offs in interviews.”

### Edge Case or Extension

**Edge case:** Optimistic path must not decrement twice in application code *and* again in a shared “persist order” helper — double decrement is a subtle bug class. **Extension:** **Cart reservation TTL** (hold stock for 10 minutes) — requires `reserved_quantity` and a background sweeper; changes the locking story from checkout-only to lease-based.

### DSA Connection

Inventory locking is **mutual exclusion** on a shared resource (conceptually aligned with producer–consumer synchronization: only one checkout “wins” the last unit). Optimistic retries resemble **compare-and-swap** loops. Deadlock avoidance by ordering locks is the standard “ordered mutex acquisition” pattern.

---

## Week 5: Order State Machine

### Core Concept

Model **valid state transitions explicitly** rather than allowing arbitrary status patches; make transitions **idempotent** so retried requests do not double-apply side effects.

### Why This Approach (with trade-offs)

**Chosen:** Explicit `allowed_transitions[current] → {next states}` map; **action endpoints** (`POST …/pay`, `/cancel`, `/ship`, `/deliver`) instead of generic `PATCH status`; 409 on illegal transitions; restock on cancel from `pending` or `paid`; natural idempotency when already in target state.

**Alternative — generic `PATCH /orders/{id}` with `status` field:** Flexible UI-wise; one line of bad code allows `pending → delivered`; authorization and side effects differ per transition but look the same in the API.

**Alternative — event sourcing:** Perfect audit trail; heavy operational complexity for this scope.

**Alternative — idempotency-key header only:** Works for payments industry-wide; complementary to state idempotency, not a substitute for “cancel twice must not restock twice.”

**Trade-off accepted:** More routes; clearer contracts and safer side effects.

### Logic Flow (prose/pseudocode only)

1. Define states: `pending → paid | cancelled`; `paid → shipped | cancelled`; `shipped → delivered`; terminal: `delivered`, `cancelled`.
2. Define who may fire each action:
   - **Pay:** admin only (stands in for payment webhook in Week 5; buyer payment comes Week 6).
   - **Cancel pending:** buyer (own order) or admin → **restock** all line quantities.
   - **Cancel paid:** admin only → **restock**.
   - **Ship:** seller who owns all products in the order, or admin.
   - **Deliver:** buyer (own order) or admin.
3. On action request: load order; if **already in target state**, return success **without** side effects (idempotent).
4. If transition not in `allowed_transitions[current]` → **409**.
5. If actor not permitted → **403**.
6. Begin transaction; lock order row `FOR UPDATE`; re-check state; if cancelling, lock inventory rows and increment quantities; update status; commit.
7. Tests: every legal transition; representative illegal transitions → 409; role matrix; **double cancel** does not double-restock.

### Interview Talking Points

- “Illegal transitions return 409 — same family as stock conflicts: valid request, impossible state change.”
- “I used action endpoints because pay, cancel, and ship have different auth and side effects — a single PATCH hides that.”
- “Idempotency is ‘if already cancelled, return cancelled’ before restock logic — not only an HTTP Idempotency-Key header.”

### Edge Case or Extension

**Edge case:** Concurrent double-cancel — order row `FOR UPDATE` ensures only one restock runs; the second call hits idempotent path. **Extension:** Partial shipment / split orders would break “one status per order” and need line-item-level state or child shipments.

### DSA Connection

The state machine is a **directed graph**: states are nodes, allowed transitions are edges; illegal transitions are edges that don’t exist (**reachability**). Idempotency is a **fixed point**: applying the transition when already there changes nothing.

---

## Week 6: Payments & Background Tasks

### Core Concept

**Decouple slow or external work** (email/SMS notifications) from the request cycle; **simulated payment** with webhook-style confirmation that reuses the state machine without duplicating transition rules.

### Why This Approach (with trade-offs)

**Chosen:** Mock payment provider; on success create `Payment` row + transition to `paid` via shared state-machine primitive in **one transaction**; schedule confirmation email with FastAPI **BackgroundTasks** only **after** commit; 402 on provider decline.

**Alternative — Celery/RQ/SQS:** Durable queue, retries, survives process crash; more infra and deployment surface.

**Alternative — BackgroundTasks only at scale:** Tasks die if the process exits after commit but before send — **notification loss** risk.

**Alternative — synchronous SendGrid in the request:** Simple; adds hundreds of ms and couples availability to a third party.

**Trade-off accepted:** BackgroundTasks for learning and low volume; document when to graduate to a real queue.

### Logic Flow (prose/pseudocode only)

1. **POST /orders/{id}/pay** (buyer on own order or admin): optional `simulate_failure` for tests.
2. Load order; if already `paid`, return idempotently (`newly_paid=false`).
3. Call mock provider with order total; on decline → **402**, no DB mutation, no background work.
4. On success, open transaction: lock order; apply `paid` transition via shared helper (same rules as Week 5); insert `Payment` (amount, currency, provider reference, `paid_at`).
5. Commit.
6. **Only if newly paid:** `background_tasks.add_task(send_confirmation, order_id, buyer_email)`.
7. Notification function is a stub (TODO SendGrid/Twilio) but wiring is real.
8. Tests: success → paid + payment row + task scheduled (spy `add_task`); failure → still `pending`, no payment, no task; repeat pay does not reschedule notification.

### Interview Talking Points

- “Notifications run after commit so we never email about an order that rolled back — that bug class happens when you fire-and-forget before the transaction closes.”
- “BackgroundTasks are in-process; I’d move to Celery when I need retries, DLQ, or crash durability.”
- “Payment success uses the same transition primitive as admin pay so we don’t fork business rules.”

### Edge Case or Extension

**Edge case:** Buyer-initiated pay uses an admin actor internally for the state machine because “mark paid” is a trusted confirmation event — document that trust boundary. **Extension:** **Stripe webhooks** with signature verification and idempotent webhook delivery (`event_id` dedup table).

### DSA Connection

Post-commit notification scheduling is a classic **async decoupling** pattern (producer finishes critical path, consumer handles side effect). Payment idempotency keys mirror **at-most-once / exactly-once** processing discussions in stream systems.

---

## Week 7: Search, Filter Optimization & Indexing

### Core Concept

Move from “correct” to “correct **at scale**”: read query plans, add **the right indexes**, eliminate **N+1** queries, and choose index-friendly search over naive string scans.

### Why This Approach (with trade-offs)

**Chosen:** `EXPLAIN ANALYZE` on realistic volume (50k+ seeded products); **partial** composite indexes aligned to catalog filters; **Postgres FTS** (`tsvector` + GIN) for `q` param; `selectinload` for seller + inventory on lists; `PERFORMANCE.md` before/after; correctness tests separate from perf benchmarks.

**Alternative — `ILIKE '%term%'`:** Easy; **cannot use B-tree** with leading wildcard → sequential scan O(n) per search.

**Alternative — `pg_trgm`:** Great for fuzzy/substring; larger indexes; still not identical to ranked FTS.

**Alternative — Elasticsearch/OpenSearch:** Best for complex relevance and facets; ops cost and sync lag from Postgres.

**Alternative — index every column:** Write amplification and planner confusion; indexes chosen from **actual** filter+sort patterns.

**Trade-off accepted:** Postgres-native FTS and partial indexes stay operationally simple until search outgrows the database.

### Logic Flow (prose/pseudocode only)

1. Seed script: tens of thousands of products across categories, prices, sellers, with inventory rows (batched inserts).
2. Run `EXPLAIN ANALYZE` on representative list queries: default sort, category+price, seller storefront, price range, in-stock join, text search.
3. Note baseline: seq scans, sort nodes on large sets, ILIKE filters.
4. Add migrations:
   - Partial index on `(created_at, id)` for active catalog default browse.
   - Partial `(category, price, id)` for aisle + price sort.
   - Partial `(seller_id, created_at, id)` for storefront.
   - GIN on generated `search_vector` from name + description.
   - Partial inventory index where `quantity_available > 0` for in-stock filter.
5. Add `q` filter using `search_vector @@ plainto_tsquery` (comment why not ILIKE).
6. List endpoint: eager-load seller and inventory in **batched** loads (constant query count per page, not per row).
7. Re-run `EXPLAIN ANALYZE`; document index scans, timing delta, in `PERFORMANCE.md`.
8. Pytest: small fixed dataset — search, combined filters, in-stock, seller filter, count/list agreement; no latency assertions in CI.

### Interview Talking Points

- “Partial indexes match our catalog `WHERE` clause exactly, so the index is smaller and the planner can use it for the hot path.”
- “I picked FTS over ILIKE because leading wildcards force heap scans — at 50k rows that’s the difference between milliseconds and full-table reads.”
- “N+1 was avoided with batched eager loading — two extra queries per page, not two per product.”

### Edge Case or Extension

**Edge case:** `count(*)` with the same filters as the list query must share filter logic or pagination totals lie. **Extension:** **Read replicas** for catalog search with replication lag — users might briefly not see new listings; need “search after write” strategy for sellers.

### DSA Connection

Sequential scan vs index seek is **O(n) vs O(log n)** (B-tree) for selective predicates — the same asymptotic intuition as NeetCode array vs binary-search problems. Exact-match filters (`category =`, `seller_id =`) behave like **hash table lookups** when indexed. Pagination window is again a **sliding window** over sorted output.

---

## Week 8: Platform Scaffolding & Test Infrastructure

### Core Concept

**Production-shaped project foundation**: layered architecture, async database access, migration pipeline, containerized dependencies, and an integration-test setup that exercises real Postgres behavior (constraints, locking, FTS).

### Why This Approach (with trade-offs)

**Chosen:** FastAPI app package layout (`api` / `services` / `models` / `schemas`); SQLModel + asyncpg; Alembic async env; pydantic-settings from `.env`; docker-compose Postgres with healthcheck and separate `bazaar_test` DB; pytest-asyncio + httpx `AsyncClient` against ASGI app; dedicated test DB (not SQLite).

**Alternative — sync SQLAlchemy:** Simpler mental model; blocks the event loop under concurrent FastAPI unless thread pools.

**Alternative — SQLite for tests:** Fast CI; diverges from Postgres (no real `FOR UPDATE`, weak FTS, different constraint behavior) — concurrency and Week 7 tests lie.

**Alternative — transactional rollback per test on async sessions:** Tricky with connection pooling and `commit()` in services; separate test DB + truncate/schema per session is simpler here.

**Alternative — monolith single `main.py`:** Fine for 100 lines; unmaintainable by Week 4.

**Trade-off accepted:** More boilerplate early; weeks 1–7 plug into the same rails.

### Logic Flow (prose/pseudocode only)

1. Create package structure: routers thin, services own transactions and rules, models own schema, Pydantic schemas at boundaries.
2. Configure settings object from environment (DB URLs, JWT secret, feature flags).
3. Async engine + session factory; dependency yields one session per request.
4. Alembic async `env.py` targeting SQLModel metadata; migrations versioned per week’s schema changes.
5. `docker-compose`: Postgres service, healthcheck, init script creating `bazaar_test`.
6. `/health` liveness endpoint.
7. Test `conftest`: session-scoped engine creates/drops tables from metadata; per-test session; override `get_db` to inject test session; **separate `concurrent_client` fixture** that opens a new session per request for lock tests.
8. Document quickstart: migrate, run API, run pytest.

### Interview Talking Points

- “I test against Postgres because SQLite wouldn’t validate row locks, partial indexes, or FTS — my Week 4 and 7 tests would be theater.”
- “Routers stay thin so business rules live in services — easier to unit test and reuse from CLI scripts or future workers.”
- “A separate test database avoids fighting async session rollback semantics when services call `commit()`.”

### Edge Case or Extension

**Edge case:** pytest collection with zero tests used to exit non-zero — handle explicitly during scaffolding only, or always have tests. **Extension:** **Testcontainers** in CI so contributors need not run docker manually; trades local simplicity for reproducible pipelines.

### DSA Connection

Layered architecture is **separation of concerns** — each layer exposes a narrow interface (like modularizing a complex algorithm). The dependency-injection graph for FastAPI mirrors **dependency ordering**: settings → engine → session → service → router.

---

## Concept Map

| Week | Core topic | JD skill demonstrated |
|------|------------|------------------------|
| 1 | Relational modeling & DB constraints | Data modeling, integrity, migration discipline |
| 2 | AuthN vs AuthZ, JWT, RBAC dependencies | Security, API design, least privilege |
| 3 | REST collections, composable filters, pagination | REST design, validation, service layering |
| 4 | Concurrency control, transactions, 409 semantics | Distributed-systems basics, correctness under load |
| 5 | Explicit state machines, idempotency | Workflow design, defensive API semantics |
| 6 | External integrations, async side effects | Payment flows, decoupling, reliability trade-offs |
| 7 | Query plans, indexing, FTS, N+1 elimination | Query optimization, performance engineering |
| 8 | Async stack, Docker, integration testing | DevOps awareness, test strategy, maintainable structure |

---

*After working through all eight sections, run the full test suite, seed the catalog, and skim `PERFORMANCE.md` with `EXPLAIN ANALYZE` output from your machine — that closes the loop between design intent and observable behavior.*
