from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, Computed, DateTime, ForeignKey, Numeric, Text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.models.inventory_item import InventoryItem
    from app.models.order_item import OrderItem
    from app.models.review import Review
    from app.models.seller_profile import SellerProfile


class Product(SQLModel, table=True):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_products_price_non_negative"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    seller_id: int = Field(
        sa_column=Column(
            ForeignKey("seller_profiles.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(max_length=255)
    description: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    price: Decimal = Field(
        sa_column=Column(Numeric(12, 2), nullable=False),
    )
    category: str = Field(max_length=100, index=True)
    # Postgres FTS vector (GENERATED STORED). Indexed with GIN — see migration 005.
    search_vector: Optional[object] = Field(
        default=None,
        sa_column=Column(
            TSVECTOR,
            Computed(
                "to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    is_active: bool = Field(default=True)
    deleted_at: Optional[datetime] = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
        default_factory=datetime.utcnow,
    )

    seller: "SellerProfile" = Relationship(back_populates="products")
    inventory: Optional["InventoryItem"] = Relationship(back_populates="product")
    order_items: list["OrderItem"] = Relationship(back_populates="product")
    reviews: list["Review"] = Relationship(back_populates="product")
