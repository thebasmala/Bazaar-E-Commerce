from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Self

from pydantic import BaseModel, Field, model_validator


class ProductSortField(str, Enum):
    PRICE = "price"
    CREATED_AT = "created_at"


class SortOrder(str, Enum):
    ASC = "asc"
    DESC = "desc"


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    price: Decimal = Field(ge=0)
    category: str = Field(min_length=1, max_length=100)
    initial_quantity: int = Field(ge=0, default=0)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    price: Decimal | None = Field(default=None, ge=0)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None


class ProductRead(BaseModel):
    id: int
    seller_id: int
    name: str
    description: str | None
    price: Decimal
    category: str
    is_active: bool
    quantity_available: int
    store_name: str | None = None
    created_at: datetime
    deleted_at: datetime | None = None

    model_config = {"from_attributes": True}


class PaginationMeta(BaseModel):
    total: int
    offset: int
    limit: int
    has_next: bool


class ProductListResponse(BaseModel):
    items: list[ProductRead]
    pagination: PaginationMeta


class ProductListParams(BaseModel):
    """Offset/limit pagination: simple page windows, total count, and arbitrary sort."""

    category: str | None = None
    q: str | None = Field(default=None, min_length=1, max_length=200)
    min_price: Decimal | None = Field(default=None, ge=0)
    max_price: Decimal | None = Field(default=None, ge=0)
    seller_id: int | None = Field(default=None, ge=1)
    in_stock_only: bool = False
    sort_by: ProductSortField = ProductSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_price_range(self) -> Self:
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price must be less than or equal to max_price")
        return self
