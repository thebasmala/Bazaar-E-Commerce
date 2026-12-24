"""
Seed a single admin user. Admin accounts are not self-registerable.

Usage:
    python -m scripts.seed_admin
    python -m scripts.seed_admin --email admin@bazaar.local --password 'changeme'
"""

import argparse
import asyncio

from app.core.config import settings
from app.db.session import async_session_factory
from app.services.auth_service import create_admin_user


async def seed_admin(email: str, password: str) -> None:
    async with async_session_factory() as session:
        user = await create_admin_user(session, email=email, password=password)
        if user.role.value == "admin":
            print(f"Admin ready: {user.email} (id={user.id})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Bazaar admin user")
    parser.add_argument(
        "--email",
        default="admin@bazaar.local",
        help="Admin email (default: admin@bazaar.local)",
    )
    parser.add_argument(
        "--password",
        default="adminpassword",
        help="Admin password (default: adminpassword)",
    )
    args = parser.parse_args()
    print(f"Using database: {settings.database_url}")
    asyncio.run(seed_admin(args.email, args.password))


if __name__ == "__main__":
    main()
