from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import InventoryLockStrategy, settings
from app.models.order import Order
from app.schemas.order import OrderCreate

from app.services.order_optimistic import create_order_optimistic
from app.services.order_pessimistic import create_order_pessimistic


async def create_order(
    db: AsyncSession,
    *,
    buyer_id: int,
    data: OrderCreate,
) -> Order:
    if settings.inventory_lock_strategy == InventoryLockStrategy.OPTIMISTIC:
        return await create_order_optimistic(db, buyer_id=buyer_id, data=data)
    return await create_order_pessimistic(db, buyer_id=buyer_id, data=data)
