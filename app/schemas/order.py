from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, model_validator

from app.models.enums import OrderStatus


class OrderLineCreate(BaseModel):
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1)


class OrderCreate(BaseModel):
    items: list[OrderLineCreate] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_product_ids(self) -> "OrderCreate":
        product_ids = [line.product_id for line in self.items]
        if len(product_ids) != len(set(product_ids)):
            raise ValueError("duplicate product_id in order items")
        return self


class OrderItemRead(BaseModel):
    id: int
    product_id: int
    quantity: int
    unit_price: Decimal

    model_config = {"from_attributes": True}


class OrderRead(BaseModel):
    id: int
    buyer_id: int
    status: OrderStatus
    items: list[OrderItemRead]
    created_at: datetime

    model_config = {"from_attributes": True}
