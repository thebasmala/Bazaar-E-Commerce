from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.models.seller_profile import SellerProfile


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}@example.com"


async def register_seller(client: AsyncClient, email: str | None = None) -> dict:
    email = email or _email("seller")
    response = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": "securepass1",
            "role": "seller",
            "store_name": f"Shop-{uuid4().hex[:6]}",
        },
    )
    assert response.status_code == 201
    return {"email": email, "user": response.json()}


async def login(client: AsyncClient, email: str) -> str:
    response = await client.post(
        "/auth/login",
        json={"email": email, "password": "securepass1"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


async def create_product_via_api(
    client: AsyncClient,
    token: str,
    *,
    name: str,
    price: str,
    category: str = "electronics",
    initial_quantity: int = 10,
) -> dict:
    response = await client.post(
        "/products",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": name,
            "description": f"Description for {name}",
            "price": price,
            "category": category,
            "initial_quantity": initial_quantity,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest_asyncio.fixture
async def seller_with_products(client: AsyncClient, db_session: AsyncSession):
    seller = await register_seller(client)
    token = await login(client, seller["email"])
    profile = await db_session.scalar(
        select(SellerProfile).where(SellerProfile.user_id == seller["user"]["id"])
    )
    products = []
    catalog = [
        ("Cheap Widget", "5.00", "gadgets", 0),
        ("Mid Widget", "25.00", "gadgets", 5),
        ("Premium Widget", "100.00", "premium", 3),
        ("Budget Tool", "15.00", "tools", 8),
        ("Pro Tool", "75.00", "tools", 0),
        ("Starter Kit", "30.00", "kits", 12),
        ("Deluxe Kit", "120.00", "kits", 1),
    ]
    for name, price, category, qty in catalog:
        products.append(
            await create_product_via_api(
                client,
                token,
                name=name,
                price=price,
                category=category,
                initial_quantity=qty,
            )
        )
    return {
        "token": token,
        "seller_profile_id": profile.id,
        "products": products,
    }


@pytest.mark.asyncio
async def test_create_product_with_inventory(client: AsyncClient):
    seller = await register_seller(client)
    token = await login(client, seller["email"])
    product = await create_product_via_api(
        client, token, name="New Item", price="42.50", initial_quantity=7
    )
    assert product["quantity_available"] == 7
    assert product["price"] == "42.50"


@pytest.mark.asyncio
async def test_filter_by_category(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"category": "tools"})
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    assert all(item["category"] == "tools" for item in body["items"])


@pytest.mark.asyncio
async def test_filter_by_min_price(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"min_price": 30})
    assert response.status_code == 200
    prices = [Decimal(item["price"]) for item in response.json()["items"]]
    assert prices
    assert all(price >= Decimal("30") for price in prices)


@pytest.mark.asyncio
async def test_filter_by_max_price(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"max_price": 20})
    assert response.status_code == 200
    prices = [Decimal(item["price"]) for item in response.json()["items"]]
    assert len(prices) == 2
    assert all(price <= Decimal("20") for price in prices)


@pytest.mark.asyncio
async def test_filter_by_seller_id(client: AsyncClient, seller_with_products):
    seller_id = seller_with_products["seller_profile_id"]
    response = await client.get("/products", params={"seller_id": seller_id})
    assert response.status_code == 200
    assert len(response.json()["items"]) == 7


@pytest.mark.asyncio
async def test_filter_in_stock_only(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"in_stock_only": True})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 4
    assert all(item["quantity_available"] > 0 for item in items)


@pytest.mark.asyncio
async def test_combined_filters(client: AsyncClient, seller_with_products):
    response = await client.get(
        "/products",
        params={
            "category": "kits",
            "min_price": 25,
            "max_price": 150,
            "in_stock_only": True,
        },
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 2
    assert {item["name"] for item in items} == {"Starter Kit", "Deluxe Kit"}


@pytest.mark.asyncio
async def test_sort_by_price_ascending(client: AsyncClient, seller_with_products):
    response = await client.get(
        "/products",
        params={"sort_by": "price", "sort_order": "asc", "limit": 100},
    )
    prices = [Decimal(item["price"]) for item in response.json()["items"]]
    assert prices == sorted(prices)


@pytest.mark.asyncio
async def test_sort_by_price_descending(client: AsyncClient, seller_with_products):
    response = await client.get(
        "/products",
        params={"sort_by": "price", "sort_order": "desc", "limit": 100},
    )
    prices = [Decimal(item["price"]) for item in response.json()["items"]]
    assert prices == sorted(prices, reverse=True)


@pytest.mark.asyncio
async def test_sort_by_created_at(client: AsyncClient, seller_with_products):
    response = await client.get(
        "/products",
        params={"sort_by": "created_at", "sort_order": "asc", "limit": 100},
    )
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == sorted(ids)


@pytest.mark.asyncio
async def test_pagination_first_page(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"limit": 3, "offset": 0})
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 3
    assert body["pagination"]["total"] == 7
    assert body["pagination"]["has_next"] is True


@pytest.mark.asyncio
async def test_pagination_last_partial_page(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"limit": 5, "offset": 5})
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    assert body["pagination"]["has_next"] is False


@pytest.mark.asyncio
async def test_pagination_empty_page(client: AsyncClient, seller_with_products):
    response = await client.get("/products", params={"limit": 10, "offset": 100})
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["pagination"]["total"] == 7
    assert body["pagination"]["has_next"] is False


@pytest.mark.asyncio
async def test_pagination_rejects_zero_limit(client: AsyncClient):
    response = await client.get("/products", params={"limit": 0})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_pagination_rejects_negative_limit(client: AsyncClient):
    response = await client.get("/products", params={"limit": -1})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_invalid_price_range_returns_422(client: AsyncClient):
    response = await client.get(
        "/products",
        params={"min_price": 100, "max_price": 10},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_get_product_by_id(client: AsyncClient, seller_with_products):
    product_id = seller_with_products["products"][0]["id"]
    response = await client.get(f"/products/{product_id}")
    assert response.status_code == 200
    assert response.json()["id"] == product_id


@pytest.mark.asyncio
async def test_patch_product_by_owner(client: AsyncClient, seller_with_products):
    product = seller_with_products["products"][0]
    token = seller_with_products["token"]
    response = await client.patch(
        f"/products/{product['id']}",
        headers={"Authorization": f"Bearer {token}"},
        json={"price": "9.99", "name": "Renamed Widget"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Renamed Widget"
    assert body["price"] == "9.99"


@pytest.mark.asyncio
async def test_soft_delete_hides_from_catalog(
    client: AsyncClient,
    seller_with_products,
    db_session: AsyncSession,
):
    product = seller_with_products["products"][0]
    token = seller_with_products["token"]
    delete_response = await client.delete(
        f"/products/{product['id']}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert delete_response.status_code == 200
    assert delete_response.json()["deleted_at"] is not None
    assert delete_response.json()["is_active"] is False

    get_response = await client.get(f"/products/{product['id']}")
    assert get_response.status_code == 404

    list_response = await client.get("/products", params={"limit": 100})
    listed_ids = {item["id"] for item in list_response.json()["items"]}
    assert product["id"] not in listed_ids

    row = await db_session.get(Product, product["id"])
    assert row is not None
    assert row.deleted_at is not None
