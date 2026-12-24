from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory_item import InventoryItem
from app.models.order import Order
from app.schemas.order import OrderCreate
from app.services.order_common import (
    InsufficientStockError,
    ResolvedLine,
    _ensure_stock_available,
    _load_product,
    _persist_order,
    fetch_order,
)


async def create_order_pessimistic(
    db: AsyncSession,
    *,
    buyer_id: int,
    data: OrderCreate,
) -> Order:
    """
    Pessimistic locking: lock inventory rows with SELECT ... FOR UPDATE before
    decrementing. Locks are taken in product_id order to avoid deadlocks when
    a cart spans multiple products.
    """
    sorted_lines = sorted(data.items, key=lambda item: item.product_id)

    async with db.begin():
        resolved: list[ResolvedLine] = []
        for line in sorted_lines:
            inventory = await db.scalar(
                select(InventoryItem)
                .where(InventoryItem.product_id == line.product_id)
                .with_for_update()
            )
            if inventory is None:
                raise InsufficientStockError(
                    f"Product {line.product_id} is out of stock"
                )
            product = await _load_product(db, line.product_id)
            resolved.append(
                ResolvedLine(line=line, product=product, inventory=inventory)
            )

        _ensure_stock_available(resolved)
        order = await _persist_order(db, buyer_id=buyer_id, resolved=resolved)
        order_id = order.id

    return await fetch_order(db, order_id)
