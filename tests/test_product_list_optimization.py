from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import UserRole
from app.models.inventory_item import InventoryItem
from app.models.product import Product
from app.models.seller_profile import SellerProfile
from app.models.user import User
from app.schemas.product import ProductListParams, ProductSortField, SortOrder
from app.services.product_query import build_count_query, build_list_query
from app.services.product_service import list_products


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}@example.com"


async def _seed_search_fixtures(db_session: AsyncSession) -> dict:
    now = datetime.now(timezone.utc)
    user = User(
        email=_email("seller"),
        hashed_password="hashed",
        role=UserRole.SELLER,
    )
    db_session.add(user)
    await db_session.flush()
    profile = SellerProfile(user_id=user.id, store_name="Alpha Shop")
    db_session.add(profile)
    await db_session.flush()

    products = [
        Product(
            seller_id=profile.id,
            name="Ultra Widget Pro",
            description="electronics widget for smart homes",
            price=Decimal("25.00"),
            category="electronics",
            is_active=True,
            created_at=now,
        ),
        Product(
            seller_id=profile.id,
            name="Budget Tool",
            description="basic hand tool for kits",
            price=Decimal("8.00"),
            category="tools",
            is_active=True,
            created_at=now,
        ),
        Product(
            seller_id=profile.id,
            name="Hidden Gadget",
            description="inactive listing",
            price=Decimal("99.00"),
            category="gadgets",
            is_active=False,
            created_at=now,
        ),
    ]
    for product in products:
        db_session.add(product)
    await db_session.flush()

    for product, qty in zip(products, [5, 0, 3], strict=True):
        db_session.add(
            InventoryItem(
                product_id=product.id,
                quantity_available=qty,
                version=1,
                updated_at=now,
            )
        )
    await db_session.commit()
    return {
        "seller_profile_id": profile.id,
        "widget_id": products[0].id,
        "tool_id": products[1].id,
    }


@pytest.mark.asyncio
async def test_search_returns_matching_active_products(
    client: AsyncClient,
    db_session: AsyncSession,
):
    ctx = await _seed_search_fixtures(db_session)
    response = await client.get("/products", params={"q": "widget"})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == ctx["widget_id"]
    assert items[0]["store_name"] == "Alpha Shop"


@pytest.mark.asyncio
async def test_category_and_price_filters_combine(
    client: AsyncClient,
    db_session: AsyncSession,
):
    await _seed_search_fixtures(db_session)
    response = await client.get(
        "/products",
        params={
            "category": "electronics",
            "min_price": 20,
            "max_price": 30,
            "sort_by": "price",
            "sort_order": "asc",
        },
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == "Ultra Widget Pro"


@pytest.mark.asyncio
async def test_in_stock_filter_excludes_zero_quantity(
    client: AsyncClient,
    db_session: AsyncSession,
):
    await _seed_search_fixtures(db_session)
    response = await client.get("/products", params={"in_stock_only": True})
    assert response.status_code == 200
    names = {item["name"] for item in response.json()["items"]}
    assert "Ultra Widget Pro" in names
    assert "Budget Tool" not in names


@pytest.mark.asyncio
async def test_list_service_matches_count_and_list_queries(
    db_session: AsyncSession,
):
    """Sanity: ORM list path agrees with composed SQL filters."""
    await _seed_search_fixtures(db_session)
    params = ProductListParams(
        category="tools",
        sort_by=ProductSortField.PRICE,
        sort_order=SortOrder.ASC,
        limit=100,
    )
    result = await list_products(db_session, params)
    assert result.pagination.total == 1
    assert len(result.items) == 1
    assert result.items[0].name == "Budget Tool"
    assert result.items[0].store_name == "Alpha Shop"

    count = await db_session.scalar(build_count_query(params))
    listed = await db_session.scalars(build_list_query(params))
    assert count == 1
    assert len(list(listed.all())) == 1


@pytest.mark.asyncio
async def test_seller_filter_via_api(client: AsyncClient, db_session: AsyncSession):
    ctx = await _seed_search_fixtures(db_session)
    response = await client.get(
        "/products",
        params={"seller_id": ctx["seller_profile_id"]},
    )
    assert response.status_code == 200
    assert response.json()["pagination"]["total"] == 2
