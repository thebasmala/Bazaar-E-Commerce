from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import OrderStatus
from app.models.inventory_item import InventoryItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.product import Product
from app.schemas.order import OrderCreate, OrderLineCreate


class InsufficientStockError(Exception):
    """Raised when inventory cannot satisfy the requested cart."""


class ProductUnavailableError(Exception):
    """Raised when a product is missing or not purchasable."""


@dataclass
class ResolvedLine:
    line: OrderLineCreate
    product: Product
    inventory: InventoryItem


async def _load_product(
    db: AsyncSession,
    product_id: int,
) -> Product:
    product = await db.scalar(
        select(Product).where(
            Product.id == product_id,
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
        )
    )
    if product is None:
        raise ProductUnavailableError(f"Product {product_id} is not available")
    return product


def _ensure_stock_available(resolved: list[ResolvedLine]) -> None:
    for entry in resolved:
        if entry.inventory.quantity_available < entry.line.quantity:
            raise InsufficientStockError(
                f"Insufficient stock for product {entry.line.product_id}"
            )


async def _persist_order(
    db: AsyncSession,
    *,
    buyer_id: int,
    resolved: list[ResolvedLine],
    adjust_inventory: bool = True,
) -> Order:
    now = datetime.now(timezone.utc)
    order = Order(
        buyer_id=buyer_id,
        status=OrderStatus.PENDING,
        created_at=now,
        updated_at=now,
    )
    db.add(order)
    await db.flush()

    for entry in resolved:
        if adjust_inventory:
            entry.inventory.quantity_available -= entry.line.quantity
            entry.inventory.updated_at = now
            db.add(entry.inventory)
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=entry.line.product_id,
                quantity=entry.line.quantity,
                unit_price=Decimal(str(entry.product.price)),
            )
        )

    await db.flush()
    return order


async def fetch_order(db: AsyncSession, order_id: int) -> Order:
    order = await db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.items))
    )
    if order is None:
        raise RuntimeError("Order missing immediately after creation")
    return order
