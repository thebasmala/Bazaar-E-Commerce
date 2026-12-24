from datetime import timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.models.enums import UserRole
from app.models.user import User
from app.services.auth_service import create_admin_user


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}@example.com"


async def _register_seller(client: AsyncClient, email: str | None = None) -> dict:
    email = email or _email("seller")
    response = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": "securepass1",
            "role": "seller",
            "store_name": "Seller Shop",
        },
    )
    assert response.status_code == 201
    return response.json()


async def _register_buyer(client: AsyncClient, email: str | None = None) -> dict:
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
    return {"user": response.json(), "email": email}


async def _login(client: AsyncClient, email: str, password: str) -> str:
    response = await client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


@pytest.mark.asyncio
async def test_login_success(client: AsyncClient):
    registered = await _register_buyer(client)
    response = await client.post(
        "/auth/login",
        json={"email": registered["email"], "password": "securepass1"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient):
    registered = await _register_buyer(client)
    response = await client.post(
        "/auth/login",
        json={"email": registered["email"], "password": "wrongpassword"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


@pytest.mark.asyncio
async def test_malformed_token_returns_401(client: AsyncClient):
    response = await client.post(
        "/products",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Could not validate credentials"


@pytest.mark.asyncio
async def test_expired_token_returns_401(client: AsyncClient, db_session):
    user = User(
        email=_email("expired"),
        hashed_password="unused",
        role=UserRole.BUYER,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    expired_token = create_access_token(
        str(user.id),
        expires_delta=timedelta(minutes=-1),
    )
    response = await client.post(
        "/products",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Could not validate credentials"


@pytest.mark.asyncio
async def test_unauthenticated_product_create_returns_401(client: AsyncClient):
    response = await client.post("/products")
    assert response.status_code == 401
    assert response.json()["detail"] == "Could not validate credentials"


@pytest.mark.asyncio
async def test_buyer_cannot_create_product_returns_403(client: AsyncClient):
    registered = await _register_buyer(client)
    token = await _login(client, registered["email"], "securepass1")
    response = await client.post(
        "/products",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Buyer Widget",
            "price": "9.99",
            "category": "gadgets",
            "initial_quantity": 1,
        },
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Insufficient permissions"


@pytest.mark.asyncio
async def test_seller_can_create_product(client: AsyncClient):
    email = _email("seller")
    await _register_seller(client, email=email)
    token = await _login(client, email, "securepass1")
    response = await client.post(
        "/products",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Seller Widget",
            "price": "19.99",
            "category": "gadgets",
            "initial_quantity": 5,
        },
    )
    assert response.status_code == 201
    assert response.json()["name"] == "Seller Widget"


@pytest.mark.asyncio
async def test_admin_cannot_create_product_returns_403(client: AsyncClient, db_session):
    admin_email = _email("admin")
    await create_admin_user(
        db_session,
        email=admin_email,
        password="adminpassword",
    )
    token = await _login(client, admin_email, "adminpassword")
    response = await client.post(
        "/products",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Admin Widget",
            "price": "19.99",
            "category": "gadgets",
            "initial_quantity": 1,
        },
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_role_not_self_registerable(client: AsyncClient):
    response = await client.post(
        "/auth/register",
        json={
            "email": _email("fakeadmin"),
            "password": "securepass1",
            "role": "admin",
        },
    )
    assert response.status_code == 422
