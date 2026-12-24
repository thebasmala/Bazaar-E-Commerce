from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.enums import UserRole
from app.models.seller_profile import SellerProfile
from app.models.user import User
from app.schemas.auth import RegisterRole, UserRegister


class AuthError(Exception):
    pass


class DuplicateEmailError(AuthError):
    pass


class InvalidCredentialsError(AuthError):
    pass


async def register_user(db: AsyncSession, data: UserRegister) -> User:
    existing = await db.scalar(select(User).where(User.email == data.email))
    if existing is not None:
        raise DuplicateEmailError("Email already registered")

    user = User(
        email=data.email,
        hashed_password=hash_password(data.password),
        role=UserRole(data.role.value),
    )
    db.add(user)
    await db.flush()

    if data.role == RegisterRole.SELLER:
        db.add(
            SellerProfile(
                user_id=user.id,
                store_name=data.store_name,  # type: ignore[arg-type]
            )
        )

    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(
    db: AsyncSession,
    email: str,
    password: str,
) -> User:
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(password, user.hashed_password):
        raise InvalidCredentialsError("Invalid email or password")
    if not user.is_active:
        raise InvalidCredentialsError("Invalid email or password")
    return user


async def create_admin_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
) -> User:
    existing = await db.scalar(select(User).where(User.email == email))
    if existing is not None:
        return existing

    user = User(
        email=email,
        hashed_password=hash_password(password),
        role=UserRole.ADMIN,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user
