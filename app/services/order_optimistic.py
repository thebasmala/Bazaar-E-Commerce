from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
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


class OptimisticLockConflictError(Exception):
    """Version mismatch on conditional inventory update — retry the transaction."""


async def create_order_optimistic(
    db: AsyncSession,
    *,
    buyer_id: int,
    data: OrderCreate,
) -> Order:
    """
    Optimistic locking: read inventory version, then UPDATE ... WHERE version = X.
    On conflict (rowcount 0), retry the whole transaction up to max_retries.
  """
    sorted_lines = sorted(data.items, key=lambda item: item.product_id)
    max_retries = settings.inventory_optimistic_max_retries

    for attempt in range(max_retries):
        try:
            async with db.begin():
                resolved: list[ResolvedLine] = []
                for line in sorted_lines:
                    inventory = await db.scalar(
                        select(InventoryItem).where(
                            InventoryItem.product_id == line.product_id
                        )
                    )
                    if inventory is None:
                        raise InsufficientStockError(
                            f"Product {line.product_id} is out of stock"
                        )
                    product = await _load_product(db, line.product_id)
                    resolved.append(
                        ResolvedLine(
                            line=line,
                            product=product,
                            inventory=inventory,
                        )
                    )

                _ensure_stock_available(resolved)

                now = datetime.now(timezone.utc)
                for entry in resolved:
                    new_quantity = (
                        entry.inventory.quantity_available - entry.line.quantity
                    )
                    result = await db.execute(
                        update(InventoryItem)
                        .where(InventoryItem.id == entry.inventory.id)
                        .where(InventoryItem.version == entry.inventory.version)
                        .values(
                            quantity_available=new_quantity,
                            version=entry.inventory.version + 1,
                            updated_at=now,
                        )
                    )
                    if result.rowcount != 1:
                        raise OptimisticLockConflictError()

                    entry.inventory.quantity_available = new_quantity
                    entry.inventory.version += 1

                order = await _persist_order(
                    db,
                    buyer_id=buyer_id,
                    resolved=resolved,
                    adjust_inventory=False,
                )
                order_id = order.id

            return await fetch_order(db, order_id)
        except OptimisticLockConflictError:
            if attempt == max_retries - 1:
                raise InsufficientStockError(
                    "Could not reserve inventory due to concurrent updates"
                ) from None
            continue

    raise InsufficientStockError("Could not reserve inventory")
