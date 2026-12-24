from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, DateTime, Enum as SAEnum
from sqlmodel import Field, Relationship, SQLModel

from app.models.enums import UserRole

if TYPE_CHECKING:
    from app.models.order import Order
    from app.models.review import Review
    from app.models.seller_profile import SellerProfile


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True, max_length=255)
    hashed_password: str = Field(max_length=255)
    role: UserRole = Field(
        sa_column=Column(
            SAEnum(UserRole, name="user_role", native_enum=False),
            nullable=False,
        )
    )
    is_active: bool = Field(default=True)
    created_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
        default_factory=datetime.utcnow,
    )

    seller_profile: Optional["SellerProfile"] = Relationship(back_populates="user")
    orders: list["Order"] = Relationship(back_populates="buyer")
    reviews: list["Review"] = Relationship(back_populates="buyer")
