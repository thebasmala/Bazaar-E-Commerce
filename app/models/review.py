from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Text, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.models.order_item import OrderItem
    from app.models.product import Product
    from app.models.user import User


class Review(SQLModel, table=True):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint(
            "rating >= 1 AND rating <= 5",
            name="ck_reviews_rating_range",
        ),
        UniqueConstraint("buyer_id", "product_id", name="uq_reviews_buyer_product"),
        UniqueConstraint("order_item_id", name="uq_reviews_order_item"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    buyer_id: int = Field(
        sa_column=Column(
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    product_id: int = Field(
        sa_column=Column(
            ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    # Ties review to a purchase line; DB guarantees the line exists (purchase proof).
    order_item_id: int = Field(
        sa_column=Column(
            ForeignKey("order_items.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    rating: int
    comment: Optional[str] = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    created_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
        default_factory=datetime.utcnow,
    )

    buyer: "User" = Relationship(back_populates="reviews")
    product: "Product" = Relationship(back_populates="reviews")
    order_item: "OrderItem" = Relationship(back_populates="review")
