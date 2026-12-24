"""
Run EXPLAIN ANALYZE on common GET /products query shapes.

Usage (after seeding):
    python -m scripts.explain_products
    python -m scripts.explain_products --output explain_after.txt
"""

import argparse
import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings
from app.schemas.product import ProductListParams, ProductSortField, SortOrder
from app.services.product_query import build_count_query, build_list_query

SCENARIOS: list[tuple[str, ProductListParams]] = [
    (
        "default catalog (created_at DESC)",
        ProductListParams(),
    ),
    (
        "category + price sort",
        ProductListParams(
            category="electronics",
            sort_by=ProductSortField.PRICE,
            sort_order=SortOrder.ASC,
            limit=20,
        ),
    ),
    (
        "seller storefront",
        ProductListParams(seller_id=1, limit=20),
    ),
    (
        "price range filter",
        ProductListParams(min_price=10, max_price=50, limit=20),
    ),
    (
        "in stock only",
        ProductListParams(in_stock_only=True, limit=20),
    ),
    (
        "full-text search",
        ProductListParams(q="widget", limit=20),
    ),
]


def _compile(stmt) -> str:
    compiled = stmt.compile(
        dialect=__import__("sqlalchemy.dialects.postgresql", fromlist=["dialect"]).dialect(),
        compile_kwargs={"literal_binds": True},
    )
    return str(compiled)


async def run_explain(*, output_path: str | None) -> None:
    engine = create_async_engine(settings.database_url, future=True)
    lines: list[str] = []

    async with engine.connect() as conn:
        for label, params in SCENARIOS:
            list_sql = _compile(build_list_query(params))
            count_sql = _compile(build_count_query(params))
            for query_kind, sql in (("list", list_sql), ("count", count_sql)):
                header = f"\n{'=' * 72}\n{label} [{query_kind}]\n{'=' * 72}\n"
                lines.append(header)
                explain = await conn.execute(
                    text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) {sql}")
                )
                plan = "\n".join(row[0] for row in explain.fetchall())
                lines.append(plan + "\n")

    await engine.dispose()
    report = "".join(lines)
    if output_path:
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write(report)
        print(f"Wrote {output_path}")
    else:
        print(report)


def main() -> None:
    parser = argparse.ArgumentParser(description="EXPLAIN ANALYZE product listing queries")
    parser.add_argument(
        "--output",
        "-o",
        help="Optional file to write plans (e.g. explain_after.txt)",
    )
    args = parser.parse_args()
    asyncio.run(run_explain(output_path=args.output))


if __name__ == "__main__":
    main()
