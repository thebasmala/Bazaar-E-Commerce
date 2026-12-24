"""
Explicit order status state machine.

Action endpoints (POST /orders/{id}/pay|cancel|ship|deliver) are preferred over
PATCH /status because each transition has distinct authorization rules and side
effects; named actions make invalid requests harder and map 1:1 to business events.

Transition permissions:
- pay (pending -> paid): admin only (stands in for payment webhook)
- cancel (pending -> cancelled): buyer on own order, or admin
- cancel (paid -> cancelled): admin only; restocks inventory
- ship (paid -> shipped): seller who owns all products in the order, or admin
- deliver (shipped -> delivered): buyer on own order, or admin
"""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import OrderStatus, UserRole
from app.models.inventory_item import InventoryItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.user import User
from app.services.order_common import fetch_order

ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PENDING: {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.CANCELLED: set(),
}


class OrderNotFoundError(Exception):
    pass


class InvalidTransitionError(Exception):
    pass


class ForbiddenTransitionError(Exception):
    pass


async def load_order(db: AsyncSession, order_id: int) -> Order:
    order = await db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.items).selectinload(OrderItem.product))
    )
    if order is None:
        raise OrderNotFoundError(f"Order {order_id} not found")
    return order


async def _load_order_for_update(db: AsyncSession, order_id: int) -> Order:
    order = await db.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .options(selectinload(Order.items).selectinload(OrderItem.product))
    )
    if order is None:
        raise OrderNotFoundError(f"Order {order_id} not found")
    return order


def _seller_owns_all_items(order: Order, seller_profile_id: int) -> bool:
    return all(item.product.seller_id == seller_profile_id for item in order.items)


def _assert_actor_may_transition(
    order: Order,
    target: OrderStatus,
    actor: User,
    *,
    seller_profile_id: int | None,
) -> None:
    if target == OrderStatus.PAID:
        if actor.role != UserRole.ADMIN:
            raise ForbiddenTransitionError("Only admin can mark an order as paid")

    elif target == OrderStatus.CANCELLED:
        if order.status == OrderStatus.PENDING:
            if actor.role == UserRole.ADMIN:
                return
            if actor.role == UserRole.BUYER and order.buyer_id == actor.id:
                return
            raise ForbiddenTransitionError(
                "Only the buyer or admin can cancel a pending order"
            )
        if order.status == OrderStatus.PAID:
            if actor.role != UserRole.ADMIN:
                raise ForbiddenTransitionError(
                    "Only admin can cancel a paid order"
                )

    elif target == OrderStatus.SHIPPED:
        if actor.role == UserRole.ADMIN:
            return
        if actor.role != UserRole.SELLER:
            raise ForbiddenTransitionError("Only seller or admin can ship an order")
        if seller_profile_id is None or not _seller_owns_all_items(
            order, seller_profile_id
        ):
            raise ForbiddenTransitionError(
                "Seller does not own all products in this order"
            )

    elif target == OrderStatus.DELIVERED:
        if actor.role == UserRole.ADMIN:
            return
        if actor.role == UserRole.BUYER and order.buyer_id == actor.id:
            return
        raise ForbiddenTransitionError(
            "Only the buyer or admin can mark an order as delivered"
        )


async def _restock_items(db: AsyncSession, order: Order) -> None:
    now = datetime.now(timezone.utc)
    for item in sorted(order.items, key=lambda row: row.product_id):
        inventory = await db.scalar(
            select(InventoryItem)
            .where(InventoryItem.product_id == item.product_id)
            .with_for_update()
        )
        if inventory is None:
            continue
        inventory.quantity_available += item.quantity
        inventory.updated_at = now
        db.add(inventory)


async def apply_transition_within_transaction(
    db: AsyncSession,
    locked: Order,
    target: OrderStatus,
) -> None:
    """Apply a status change; caller must hold the order row lock and own the txn."""
    if locked.status == target:
        return
    if target not in ALLOWED_TRANSITIONS.get(locked.status, set()):
        raise InvalidTransitionError(
            f"Cannot transition from {locked.status.value} to {target.value}"
        )
    if target == OrderStatus.CANCELLED:
        await _restock_items(db, locked)
    now = datetime.now(timezone.utc)
    locked.status = target
    locked.updated_at = now
    db.add(locked)


async def transition_order(
    db: AsyncSession,
    *,
    order_id: int,
    target: OrderStatus,
    actor: User,
    seller_profile_id: int | None = None,
) -> Order:
    order = await load_order(db, order_id)

    # Natural idempotency: repeating the same target status is a no-op without
    # re-running side effects (e.g. no double-restock on repeated cancel).
    if order.status == target:
        return order

    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if target not in allowed:
        raise InvalidTransitionError(
            f"Cannot transition from {order.status.value} to {target.value}"
        )

    _assert_actor_may_transition(
        order, target, actor, seller_profile_id=seller_profile_id
    )

    async with db.begin():
        locked = await _load_order_for_update(db, order_id)
        if locked.status == target:
            return locked

        if target not in ALLOWED_TRANSITIONS.get(locked.status, set()):
            raise InvalidTransitionError(
                f"Cannot transition from {locked.status.value} to {target.value}"
            )

        await apply_transition_within_transaction(db, locked, target)

    return await fetch_order(db, order_id)
