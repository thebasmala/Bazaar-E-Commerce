import asyncio
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import InventoryLockStrategy, settings
from app.models.inventory_item import InventoryItem
from tests.test_products import (
    create_product_via_api,
    login,
    register_seller,
)


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}@example.com"


async def register_buyer(client: AsyncClient, email: str | None = None) -> str:
    email = email or _email("buyer")
    response = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": "securepass1",
            "role": "buyer",
        },
    )
    assert response.status_code == 201
    return email


async def place_order(
    client: AsyncClient,
    token: str,
    product_id: int,
    quantity: int = 1,
):
    return await client.post(
        "/orders",
        headers={"Authorization": f"Bearer {token}"},
        json={"items": [{"product_id": product_id, "quantity": quantity}]},
    )


@pytest.mark.asyncio
async def test_create_order_decrements_inventory(client: AsyncClient):
    seller = await register_seller(client)
    seller_token = await login(client, seller["email"])
    product = await create_product_via_api(
        client, seller_token, name="Orderable", price="12.00", initial_quantity=5
    )
    buyer_email = await register_buyer(client)
    buyer_token = await login(client, buyer_email)

    response = await place_order(client, buyer_token, product["id"], quantity=2)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert len(body["items"]) == 1
    assert body["items"][0]["unit_price"] == "12.00"

    product_response = await client.get(f"/products/{product['id']}")
    assert product_response.json()["quantity_available"] == 3


@pytest.mark.asyncio
async def test_insufficient_stock_returns_409(client: AsyncClient):
    seller = await register_seller(client)
    seller_token = await login(client, seller["email"])
    product = await create_product_via_api(
        client, seller_token, name="Scarce", price="5.00", initial_quantity=1
    )
    buyer_email = await register_buyer(client)
    buyer_token = await login(client, buyer_email)

    first = await place_order(client, buyer_token, product["id"])
    assert first.status_code == 201

    second = await place_order(client, buyer_token, product["id"])
    assert second.status_code == 409
    assert "stock" in second.json()["detail"].lower()


@pytest.mark.asyncio
async def test_concurrent_last_unit_exactly_one_wins_pessimistic(
    concurrent_client: AsyncClient,
    session_factory,
    monkeypatch,
):
    monkeypatch.setattr(
        settings,
        "inventory_lock_strategy",
        InventoryLockStrategy.PESSIMISTIC,
    )

    seller = await register_seller(concurrent_client)
    seller_token = await login(concurrent_client, seller["email"])
    product = await create_product_via_api(
        concurrent_client,
        seller_token,
        name="Last One",
        price="99.00",
        initial_quantity=1,
    )

    buyer_tokens = []
    for _ in range(12):
        email = await register_buyer(concurrent_client)
        buyer_tokens.append(await login(concurrent_client, email))

    results = await asyncio.gather(
        *[place_order(concurrent_client, token, product["id"]) for token in buyer_tokens]
    )
    statuses = [response.status_code for response in results]

    assert statuses.count(201) == 1
    assert statuses.count(409) == len(buyer_tokens) - 1

    async with session_factory() as session:
        inventory = await session.scalar(
            select(InventoryItem).where(InventoryItem.product_id == product["id"])
        )
        assert inventory is not None
        assert inventory.quantity_available == 0


@pytest.mark.asyncio
async def test_concurrent_last_unit_exactly_one_wins_optimistic(
    concurrent_client: AsyncClient,
    session_factory,
    monkeypatch,
):
    monkeypatch.setattr(
        settings,
        "inventory_lock_strategy",
        InventoryLockStrategy.OPTIMISTIC,
    )

    seller = await register_seller(concurrent_client)
    seller_token = await login(concurrent_client, seller["email"])
    product = await create_product_via_api(
        concurrent_client,
        seller_token,
        name="Last One Optimistic",
        price="49.00",
        initial_quantity=1,
    )

    buyer_tokens = []
    for _ in range(12):
        email = await register_buyer(concurrent_client)
        buyer_tokens.append(await login(concurrent_client, email))

    results = await asyncio.gather(
        *[place_order(concurrent_client, token, product["id"]) for token in buyer_tokens]
    )
    statuses = [response.status_code for response in results]

    assert statuses.count(201) == 1
    assert statuses.count(409) == len(buyer_tokens) - 1

    async with session_factory() as session:
        inventory = await session.scalar(
            select(InventoryItem).where(InventoryItem.product_id == product["id"])
        )
        assert inventory is not None
        assert inventory.quantity_available == 0
