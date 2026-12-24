# BazaarAPI

A marketplace backend where sellers list products, buyers place orders, and inventory is reserved at checkout. Built with **FastAPI**, **async Postgres** (SQLModel), **Alembic**, and **pytest** — structured as an eight-week learning project covering data modeling, auth, catalog search, concurrency, state machines, payments, and query optimization.

## Features

- JWT authentication with role-based access (buyer, seller, admin)
- Product catalog with filtering, sorting, offset pagination, and full-text search
- Order creation with pessimistic or optimistic inventory locking
- Explicit order state machine (pay → ship → deliver, cancel with restock)
- Simulated payment flow with post-commit background notifications
- Postgres-backed integration tests (constraints, concurrency, search)

## Architecture

Requests flow through thin routers into a service layer that owns business rules and transactions. SQLModel entities map to Postgres; Pydantic schemas define API boundaries.

```
Client
  │
  ▼
┌─────────────────────────────────────────┐
│  api/v1/          HTTP routers          │  auth, products, orders, health
└─────────────────┬───────────────────────┘
                  │ Depends()
                  ▼
┌─────────────────────────────────────────┐
│  core/            cross-cutting           │  config, JWT, RBAC dependencies
└─────────────────┬───────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────┐
│  services/        business logic        │  orders, payments, catalog queries,
│                                         │  state machine, notifications
└─────────────────┬───────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────┐
│  models/ + db/    persistence           │  SQLModel entities, async session
└─────────────────┬───────────────────────┘
                  │
                  ▼
              PostgreSQL
```

| Layer | Responsibility |
|-------|----------------|
| **`api/v1/`** | Route definitions, request/response mapping, HTTP status codes |
| **`schemas/`** | Pydantic models for input validation and API output |
| **`services/`** | Transactions, domain rules, query composition, external integrations |
| **`models/`** | Tables, relationships, DB-level constraints |
| **`core/`** | Settings, password hashing, JWT, reusable FastAPI dependencies |
| **`db/`** | Async engine, session factory, metadata registration |
| **`alembic/`** | Versioned schema migrations (async) |

## Setup

**Requirements:** Python 3.11+, Docker (for Postgres).

```bash
cd bazaar
cp .env.example .env
docker compose up -d postgres
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

- API: [http://localhost:8000](http://localhost:8000)
- Docs: [http://localhost:8000/docs](http://localhost:8000/docs)
- Health: [http://localhost:8000/health](http://localhost:8000/health)

**Full stack (app + Postgres in Docker):**

```bash
docker compose up --build
```

**Seed catalog for performance work (optional, ~50k products):**

```bash
python -m scripts.seed_catalog --products 50000
python -m scripts.explain_products
```

**Admin user (not self-registerable):**

```bash
python -m scripts.seed_admin
```

## Tests

Postgres must be running. `bazaar_test` is created automatically via `docker/init-test-db.sql` when using compose.

```bash
pytest
pytest tests/test_orders.py -v          # concurrency
pytest tests/test_order_transitions.py  # state machine
```

