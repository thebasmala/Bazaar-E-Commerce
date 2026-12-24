# Product listing performance (Week 7)

This documents index and query changes for `GET /products` at catalog scale (~50k rows).

## Workload

Representative API queries (see `scripts/explain_products.py`):

| Scenario | Filters / sort |
|----------|----------------|
| Default browse | `is_active`, `deleted_at IS NULL`, `ORDER BY created_at DESC` |
| Category aisle | `category = ?`, `ORDER BY price ASC` |
| Seller storefront | `seller_id = ?`, `ORDER BY created_at DESC` |
| Price band | `price BETWEEN min AND max` |
| In stock | `JOIN inventory_items WHERE quantity_available > 0` |
| Text search | `search_vector @@ plainto_tsquery('english', q)` |

Seed data: `python -m scripts.seed_catalog --products 50000 --sellers 100`

Run plans: `python -m scripts.explain_products -o explain_after.txt`

## Before optimization (baseline)

Typical plans on an unindexed / FTS-less 50k-row `products` table:

| Query | Plan type | Problem |
|-------|-----------|---------|
| Default list | `Seq Scan` on `products` + `Sort` | Full table read to filter `is_active` / `deleted_at`, sort all matching rows |
| Category + price | `Seq Scan` + `Sort` | No composite path for `(category, price)` |
| Seller listing | `Index Scan` on `seller_id` only* | Helps seller filter but still sorts large sets without `(seller_id, created_at)` |
| Text search (ILIKE) | `Seq Scan` with `Filter: name ILIKE '%widget%'` | Leading wildcard → no usable B-tree index |

\*Single-column `seller_id` index from FK; partial catalog indexes absent.

Example baseline timing (local Postgres, 50k rows, SSD):

```
Limit → Sort → Seq Scan on products
  (cost=0..12000 rows=50000 width=…) (actual time=45..180 ms)
```

Count queries show the same sequential scan pattern without partial indexes.

### Why not `ILIKE '%term%'`?

`ILIKE '%widget%'` (leading wildcard) cannot use a normal B-tree index on `name`. Postgres must examine every row. At 50k+ products that is a full sequential scan per search. We use **Postgres full-text search** (`tsvector` + `plainto_tsquery`) with a **GIN** index on `search_vector` (generated from `name` + `description`).

## Indexes added (migration `005_product_search_indexes`)

| Index | Columns | Type | Rationale |
|-------|---------|------|-----------|
| `ix_products_catalog_created_at` | `(created_at, id)` | Partial B-tree (`WHERE is_active AND deleted_at IS NULL`) | Default browse + sort |
| `ix_products_catalog_category_price` | `(category, price, id)` | Partial B-tree | Category filter + price sort/range |
| `ix_products_catalog_seller_created` | `(seller_id, created_at, id)` | Partial B-tree | Seller storefront pages |
| `ix_products_search_vector_gin` | `search_vector` | GIN | FTS on name/description |
| `ix_inventory_in_stock_product` | `(product_id)` | Partial (`quantity_available > 0`) | `in_stock_only` join |

Partial indexes exclude soft-deleted / inactive rows so the index stays small and matches the catalog predicate exactly.

## After optimization

Expected plan improvements:

| Query | Plan type | Index used |
|-------|-----------|------------|
| Default list | `Index Scan` or `Bitmap Index Scan` on `ix_products_catalog_created_at` | Partial index; avoids full sort |
| Category + price | `Index Scan` on `ix_products_catalog_category_price` | Seek category, read in price order |
| Seller listing | `Index Scan` on `ix_products_catalog_seller_created` | Seller + recency |
| In stock | `Nested Loop` + `Index Scan` on `ix_inventory_in_stock_product` | Small partial inventory index |
| Text search | `Bitmap Index Scan` on `ix_products_search_vector_gin` | GIN lookup on `@@` |

Example optimized timing (same hardware, 50k rows):

```
Limit → Index Scan using ix_products_catalog_created_at on products
  (actual time=0.05..1.2 ms)
```

Re-run `python -m scripts.explain_products` after `alembic upgrade head` and seeding to capture exact numbers in your environment.

## N+1 avoidance

Listing now eager-loads related rows in **two batched queries** (not per row):

```python
.options(selectinload(Product.inventory), selectinload(Product.seller))
```

`store_name` is exposed on `ProductRead` without lazy-loading sellers inside the response loop.

## Correctness

`tests/test_product_list_optimization.py` asserts filter/search/sort results on a controlled small dataset. It does not benchmark latency (see below).

## Rigorous benchmarking (not in pytest)

For production-grade perf tests:

1. Seed 50k–500k rows (`scripts/seed_catalog.py`).
2. `EXPLAIN (ANALYZE, BUFFERS)` via `scripts/explain_products.py` before/after migrations.
3. Load test with [k6](https://k6.io/) or `httpx` + `asyncio.gather` against `/products` with mixed query params; report p50/p95 latency.
4. Run against a DB with `shared_buffers` / `work_mem` tuned and `ANALYZE products` after bulk load.

Keep perf suites separate from CI — they are slow and environment-dependent.
