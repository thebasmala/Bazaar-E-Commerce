"""
Pytest fixtures for BazaarAPI.

We use a separate test database (TEST_DATABASE_URL) rather than per-test
transactional rollback. Async SQLAlchemy sessions commit on context exit
and nested savepoint rollback is awkward across connection pooling; a
dedicated test DB keeps fixtures simple and matches how CI/docker will
run integration tests. Schema is created once per session and dropped at
the end.
"""

from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.core.config import settings
from app.core.dependencies import get_db
from app.main import app
from app.models import (  # noqa: F401
    InventoryItem,
    Order,
    OrderItem,
    Payment,
    Product,
    Review,
    SellerProfile,
    User,
)


@pytest_asyncio.fixture(scope="session")
async def test_engine():
    engine = create_async_engine(settings.test_database_url, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture(scope="session")
async def session_factory(test_engine):
    return async_sessionmaker(
        test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@pytest_asyncio.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def concurrent_client(session_factory) -> AsyncGenerator[AsyncClient, None]:
    """One DB session per request — required for real row-level locking tests."""

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac

    app.dependency_overrides.clear()
