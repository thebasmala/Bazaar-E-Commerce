from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Numeric
from sqlmodel import Field, Relationship, SQLModel

if TYPE_CHECKING:
    from app.models.order import Order


class Payment(SQLModel, table=True):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_payments_amount_non_negative"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: int = Field(
        sa_column=Column(
            ForeignKey("orders.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        )
    )
    amount: Decimal = Field(
        sa_column=Column(Numeric(12, 2), nullable=False),
    )
    currency: str = Field(default="USD", max_length=3)
    provider_reference: str | None = Field(default=None, max_length=255)
    paid_at: Optional[datetime] = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )

    order: "Order" = Relationship(back_populates="payment")
