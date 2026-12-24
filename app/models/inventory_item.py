from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.models.product import Product

# 1:1 with Product: each listing has a single stock record. Inventory is
# modeled separately so stock changes do not clutter the product catalog row
# and we can enforce one authoritative quantity per sellable listing.


class InventoryItem(SQLModel, table=True):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint(
            "quantity_available >= 0",
            name="ck_inventory_quantity_non_negative",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(
        sa_column=Column(
            ForeignKey("products.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        )
    )
    quantity_available: int = Field(default=0)
    version: int = Field(default=1)
    updated_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False),
        default_factory=datetime.utcnow,
    )

    product: "Product" = Relationship(back_populates="inventory")
