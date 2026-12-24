"""
Seed the catalog with realistic volume for EXPLAIN ANALYZE / load testing.

Usage:
    python -m scripts.seed_catalog
    python -m scripts.seed_catalog --products 50000 --sellers 100
"""

import argparse
import asyncio
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.security import hash_password
from app.models.enums import UserRole
from app.models.inventory_item import InventoryItem
from app.models.product import Product
from app.models.seller_profile import SellerProfile
from app.models.user import User

CATEGORIES = [
    "electronics",
    "gadgets",
    "tools",
    "kits",
    "premium",
    "home",
    "sports",
    "outdoor",
    "office",
    "toys",
]

NAME_PREFIXES = [
    "Pro",
    "Ultra",
    "Compact",
    "Deluxe",
    "Essential",
    "Smart",
    "Classic",
    "Premium",
    "Budget",
    "Eco",
]

NAME_NOUNS = [
    "Widget",
    "Gadget",
    "Tool",
    "Kit",
    "Device",
    "Module",
    "Adapter",
    "Sensor",
    "Charger",
    "Stand",
]


async def _ensure_sellers(
    session: AsyncSession,
    *,
    seller_count: int,
) -> list[int]:
    existing = list(
        (await session.scalars(select(SellerProfile.id).order_by(SellerProfile.id))).all()
    )
    if len(existing) >= seller_count:
        return existing[:seller_count]

    start = len(existing)
    for index in range(start, seller_count):
        user = User(
            email=f"seed-seller-{index}@bazaar.local",
            hashed_password=hash_password("seedpass"),
            role=UserRole.SELLER,
        )
        session.add(user)
        await session.flush()
        profile = SellerProfile(
            user_id=user.id,
            store_name=f"Seed Store {index}",
        )
        session.add(profile)
        await session.flush()
        existing.append(profile.id)

    await session.commit()
    return existing


async def seed_catalog(*, product_count: int, seller_count: int, batch_size: int) -> None:
    engine = create_async_engine(settings.database_url, future=True)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        seller_ids = await _ensure_sellers(session, seller_count=seller_count)
        print(f"Using {len(seller_ids)} seller profiles")

        now = datetime.now(timezone.utc)
        inserted = 0
        rng = random.Random(42)

        while inserted < product_count:
            batch_n = min(batch_size, product_count - inserted)
            product_rows: list[dict] = []
            for offset in range(batch_n):
                seq = inserted + offset
                category = CATEGORIES[seq % len(CATEGORIES)]
                prefix = NAME_PREFIXES[seq % len(NAME_PREFIXES)]
                noun = NAME_NOUNS[(seq // len(NAME_PREFIXES)) % len(NAME_NOUNS)]
                name = f"{prefix} {noun} {seq}"
                description = (
                    f"Seeded {category} item {seq} for performance testing and search benchmarks."
                )
                product_rows.append(
                    {
                        "seller_id": seller_ids[seq % len(seller_ids)],
                        "name": name,
                        "description": description,
                        "price": Decimal(str(rng.randint(500, 25000) / 100)),
                        "category": category,
                        "is_active": True,
                        "deleted_at": None,
                        "created_at": now - timedelta(seconds=seq),
                    }
                )

            product_objects = [Product(**row) for row in product_rows]
            session.add_all(product_objects)
            await session.flush()
            product_ids = [p.id for p in product_objects]
            inventory_rows = [
                {
                    "product_id": pid,
                    "quantity_available": rng.randint(0, 50),
                    "version": 1,
                    "updated_at": now,
                }
                for pid in product_ids
            ]
            await session.execute(insert(InventoryItem), inventory_rows)
            await session.commit()
            inserted += batch_n
            print(f"Inserted {inserted}/{product_count} products")

    await engine.dispose()
    print("Done.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Bazaar catalog for load testing")
    parser.add_argument("--products", type=int, default=50_000)
    parser.add_argument("--sellers", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=2_000)
    args = parser.parse_args()
    print(f"Database: {settings.database_url}")
    asyncio.run(
        seed_catalog(
            product_count=args.products,
            seller_count=args.sellers,
            batch_size=args.batch_size,
        )
    )


if __name__ == "__main__":
    main()
