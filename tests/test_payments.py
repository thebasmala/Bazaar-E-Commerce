from uuid import uuid4

import pytest
from fastapi import BackgroundTasks
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OrderStatus
from app.models.payment import Payment
from app.services.auth_service import create_admin_user
from tests.test_orders import place_order, register_buyer
from tests.test_products import create_product_via_api, login, register_seller


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}@example.com"


async def _admin_token(client: AsyncClient, db_session: AsyncSession) -> str:
    email = _email("admin")
    await create_admin_user(db_session, email=email, password="adminpassword")
    return await login(client, email)


async def _pending_order(client: AsyncClient, db_session: AsyncSession) -> dict:
    await _admin_token(client, db_session)
    seller = await register_seller(client)
    seller_token = await login(client, seller["email"])
    product = await create_product_via_api(
        client,
        seller_token,
        name="Payable",
        price="15.00",
        initial_quantity=5,
    )
    buyer_email = await register_buyer(client)
    buyer_token = await login(client, buyer_email)
    order_response = await place_order(client, buyer_token, product["id"], quantity=2)
    assert order_response.status_code == 201
    return {
        "buyer_token": buyer_token,
        "order_id": order_response.json()["id"],
        "buyer_email": buyer_email,
    }


@pytest.fixture
def spy_background_tasks(monkeypatch):
    scheduled: list[tuple] = []

    def capture_add_task(self, func, *args, **kwargs):
        scheduled.append((func, args, kwargs))

    monkeypatch.setattr(BackgroundTasks, "add_task", capture_add_task)
    return scheduled


@pytest.fixture
def spy_notification(monkeypatch):
    calls: list[tuple[int, str]] = []

    async def fake_send(order_id: int, buyer_email: str) -> None:
        calls.append((order_id, buyer_email))

    monkeypatch.setattr(
        "app.api.v1.orders.send_order_confirmation_notification",
        fake_send,
    )
    return calls


@pytest.mark.asyncio
async def test_payment_success_transitions_order_and_creates_payment(
    client: AsyncClient,
    db_session: AsyncSession,
    spy_background_tasks,
    spy_notification,
):
    ctx = await _pending_order(client, db_session)
    response = await client.post(
        f"/orders/{ctx['order_id']}/pay",
        headers={"Authorization": f"Bearer {ctx['buyer_token']}"},
        json={"simulate_failure": False},
    )
    assert response.status_code == 200
    assert response.json()["status"] == OrderStatus.PAID.value

    payment = await db_session.scalar(
        select(Payment).where(Payment.order_id == ctx["order_id"])
    )
    assert payment is not None
    assert payment.amount == 30  # 2 x 15.00
    assert payment.provider_reference is not None
    assert payment.paid_at is not None

    assert len(spy_background_tasks) == 1
    func, args, _kwargs = spy_background_tasks[0]
    assert func.__name__ == "send_order_confirmation_notification"
    assert args[0] == ctx["order_id"]
    assert args[1] == ctx["buyer_email"]

    await func(*args)
    assert spy_notification == [(ctx["order_id"], ctx["buyer_email"])]


@pytest.mark.asyncio
async def test_payment_failure_does_not_transition_or_notify(
    client: AsyncClient,
    db_session: AsyncSession,
    spy_background_tasks,
    spy_notification,
):
    ctx = await _pending_order(client, db_session)
    response = await client.post(
        f"/orders/{ctx['order_id']}/pay",
        headers={"Authorization": f"Bearer {ctx['buyer_token']}"},
        json={"simulate_failure": True},
    )
    assert response.status_code == 402

    payment = await db_session.scalar(
        select(Payment).where(Payment.order_id == ctx["order_id"])
    )
    assert payment is None
    assert spy_background_tasks == []
    assert spy_notification == []

    from app.services.order_state_machine import load_order

    order = await load_order(db_session, ctx["order_id"])
    assert order.status == OrderStatus.PENDING


@pytest.mark.asyncio
async def test_repeat_pay_does_not_reschedule_notification(
    client: AsyncClient,
    db_session: AsyncSession,
    spy_background_tasks,
):
    ctx = await _pending_order(client, db_session)
    headers = {"Authorization": f"Bearer {ctx['buyer_token']}"}
    first = await client.post(
        f"/orders/{ctx['order_id']}/pay",
        headers=headers,
        json={"simulate_failure": False},
    )
    assert first.status_code == 200
    assert len(spy_background_tasks) == 1

    second = await client.post(
        f"/orders/{ctx['order_id']}/pay",
        headers=headers,
        json={"simulate_failure": False},
    )
    assert second.status_code == 200
    assert len(spy_background_tasks) == 1
