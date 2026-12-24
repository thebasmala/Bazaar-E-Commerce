from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OrderStatus
from app.models.inventory_item import InventoryItem
from app.services.auth_service import create_admin_user
from tests.test_orders import place_order, register_buyer
from tests.test_products import create_product_via_api, login, register_seller


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}@example.com"


async def _admin_token(client: AsyncClient, db_session: AsyncSession) -> str:
    email = _email("admin")
    await create_admin_user(db_session, email=email, password="adminpassword")
    return await login(client, email)


async def _setup_order(
    client: AsyncClient,
    *,
    initial_quantity: int = 10,
    order_quantity: int = 2,
) -> dict:
    seller = await register_seller(client)
    seller_token = await login(client, seller["email"])
    product = await create_product_via_api(
        client,
        seller_token,
        name="SM Product",
        price="20.00",
        initial_quantity=initial_quantity,
    )
    buyer_email = await register_buyer(client)
    buyer_token = await login(client, buyer_email)
    order_response = await place_order(
        client, buyer_token, product["id"], quantity=order_quantity
    )
    assert order_response.status_code == 201
    order = order_response.json()
    return {
        "buyer_token": buyer_token,
        "seller_token": seller_token,
        "product_id": product["id"],
        "order_id": order["id"],
        "order_quantity": order_quantity,
        "initial_quantity": initial_quantity,
    }


async def _transition(client, token: str, order_id: int, action: str):
    return await client.post(
        f"/orders/{order_id}/{action}",
        headers={"Authorization": f"Bearer {token}"},
    )


@pytest.mark.asyncio
async def test_happy_path_pending_to_delivered(
    client: AsyncClient, db_session: AsyncSession
):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)

    assert (await _transition(client, admin_token, ctx["order_id"], "pay")).status_code == 200
    assert (
        await _transition(client, ctx["seller_token"], ctx["order_id"], "ship")
    ).status_code == 200
    response = await _transition(client, ctx["buyer_token"], ctx["order_id"], "deliver")
    assert response.status_code == 200
    assert response.json()["status"] == OrderStatus.DELIVERED.value


@pytest.mark.parametrize(
    ("action", "token_key"),
    [
        ("pay", "admin"),
        ("cancel", "buyer"),
    ],
)
@pytest.mark.asyncio
async def test_valid_transitions_from_pending(
    client: AsyncClient,
    db_session: AsyncSession,
    action: str,
    token_key: str,
):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)
    token = admin_token if token_key == "admin" else ctx["buyer_token"]
    response = await _transition(client, token, ctx["order_id"], action)
    assert response.status_code == 200
    if action == "pay":
        assert response.json()["status"] == OrderStatus.PAID.value
    else:
        assert response.json()["status"] == OrderStatus.CANCELLED.value


@pytest.mark.asyncio
async def test_valid_paid_to_shipped(client: AsyncClient, db_session: AsyncSession):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)
    await _transition(client, admin_token, ctx["order_id"], "pay")
    response = await _transition(client, ctx["seller_token"], ctx["order_id"], "ship")
    assert response.status_code == 200
    assert response.json()["status"] == OrderStatus.SHIPPED.value


@pytest.mark.asyncio
async def test_valid_paid_to_cancelled_restock(
    client: AsyncClient, db_session: AsyncSession
):
    ctx = await _setup_order(client, initial_quantity=10, order_quantity=3)
    admin_token = await _admin_token(client, db_session)
    await _transition(client, admin_token, ctx["order_id"], "pay")

    inventory_before = await db_session.scalar(
        select(InventoryItem).where(InventoryItem.product_id == ctx["product_id"])
    )
    assert inventory_before.quantity_available == 7

    response = await _transition(client, admin_token, ctx["order_id"], "cancel")
    assert response.status_code == 200
    assert response.json()["status"] == OrderStatus.CANCELLED.value

    await db_session.refresh(inventory_before)
    assert inventory_before.quantity_available == 10


@pytest.mark.asyncio
async def test_pending_cancel_restock(client: AsyncClient, db_session: AsyncSession):
    ctx = await _setup_order(client, initial_quantity=8, order_quantity=3)
    inventory = await db_session.scalar(
        select(InventoryItem).where(InventoryItem.product_id == ctx["product_id"])
    )
    assert inventory.quantity_available == 5

    await _transition(client, ctx["buyer_token"], ctx["order_id"], "cancel")

    await db_session.refresh(inventory)
    assert inventory.quantity_available == 8


@pytest.mark.parametrize(
    ("from_status", "action", "token_key"),
    [
        ("pending", "ship", "seller"),
        ("pending", "deliver", "buyer"),
        ("paid", "deliver", "buyer"),
        ("shipped", "cancel", "buyer"),
        ("shipped", "pay", "admin"),
        ("delivered", "cancel", "buyer"),
        ("delivered", "ship", "seller"),
        ("cancelled", "pay", "admin"),
        ("cancelled", "ship", "seller"),
    ],
)
@pytest.mark.asyncio
async def test_invalid_transitions_return_409(
    client: AsyncClient,
    db_session: AsyncSession,
    from_status: str,
    action: str,
    token_key: str,
):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)

    if from_status in ("paid", "shipped", "delivered", "cancelled"):
        await _transition(client, admin_token, ctx["order_id"], "pay")
    if from_status in ("shipped", "delivered"):
        await _transition(client, ctx["seller_token"], ctx["order_id"], "ship")
    if from_status == "delivered":
        await _transition(client, ctx["buyer_token"], ctx["order_id"], "deliver")
    if from_status == "cancelled":
        await _transition(client, admin_token, ctx["order_id"], "cancel")

    token = {
        "admin": admin_token,
        "buyer": ctx["buyer_token"],
        "seller": ctx["seller_token"],
    }[token_key]
    response = await _transition(client, token, ctx["order_id"], action)
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_buyer_can_pay_own_order(client: AsyncClient, db_session: AsyncSession):
    ctx = await _setup_order(client)
    await _admin_token(client, db_session)
    response = await _transition(client, ctx["buyer_token"], ctx["order_id"], "pay")
    assert response.status_code == 200
    assert response.json()["status"] == OrderStatus.PAID.value


@pytest.mark.asyncio
async def test_seller_cannot_pay(client: AsyncClient):
    ctx = await _setup_order(client)
    response = await _transition(client, ctx["seller_token"], ctx["order_id"], "pay")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_buyer_cannot_ship(client: AsyncClient, db_session: AsyncSession):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)
    await _transition(client, admin_token, ctx["order_id"], "pay")
    response = await _transition(client, ctx["buyer_token"], ctx["order_id"], "ship")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_seller_cannot_cancel_other_buyers_pending_order(
    client: AsyncClient,
):
    ctx = await _setup_order(client)
    other_seller = await register_seller(client)
    other_seller_token = await login(client, other_seller["email"])
    response = await _transition(
        client, other_seller_token, ctx["order_id"], "cancel"
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_buyer_cannot_cancel_paid_order(
    client: AsyncClient, db_session: AsyncSession
):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)
    await _transition(client, admin_token, ctx["order_id"], "pay")
    response = await _transition(client, ctx["buyer_token"], ctx["order_id"], "cancel")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_double_cancel_is_idempotent_no_double_restock(
    client: AsyncClient, db_session: AsyncSession
):
    ctx = await _setup_order(client, initial_quantity=6, order_quantity=2)
    inventory = await db_session.scalar(
        select(InventoryItem).where(InventoryItem.product_id == ctx["product_id"])
    )
    assert inventory.quantity_available == 4

    first = await _transition(client, ctx["buyer_token"], ctx["order_id"], "cancel")
    assert first.status_code == 200
    await db_session.refresh(inventory)
    assert inventory.quantity_available == 6

    second = await _transition(client, ctx["buyer_token"], ctx["order_id"], "cancel")
    assert second.status_code == 200
    assert second.json()["status"] == OrderStatus.CANCELLED.value
    await db_session.refresh(inventory)
    assert inventory.quantity_available == 6


@pytest.mark.asyncio
async def test_repeat_pay_is_idempotent(client: AsyncClient, db_session: AsyncSession):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)
    first = await _transition(client, admin_token, ctx["order_id"], "pay")
    second = await _transition(client, admin_token, ctx["order_id"], "pay")
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == OrderStatus.PAID.value


@pytest.mark.asyncio
async def test_repeat_ship_is_idempotent(client: AsyncClient, db_session: AsyncSession):
    ctx = await _setup_order(client)
    admin_token = await _admin_token(client, db_session)
    await _transition(client, admin_token, ctx["order_id"], "pay")
    first = await _transition(client, ctx["seller_token"], ctx["order_id"], "ship")
    second = await _transition(client, ctx["seller_token"], ctx["order_id"], "ship")
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == OrderStatus.SHIPPED.value
