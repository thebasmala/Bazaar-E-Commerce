from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OrderStatus, UserRole
from app.models.order import Order
from app.models.payment import Payment
from app.models.user import User
from app.services.order_state_machine import (
    ForbiddenTransitionError,
    InvalidTransitionError,
    OrderNotFoundError,
    _assert_actor_may_transition,
    _load_order_for_update,
    apply_transition_within_transaction,
    fetch_order,
    load_order,
)
from app.services.payment_provider import PaymentProviderError, charge_order


class PaymentForbiddenError(Exception):
    pass


@dataclass(frozen=True)
class PaymentResult:
    order: Order
    payment: Payment | None
    newly_paid: bool


def _order_total(order: Order) -> Decimal:
    return sum(
        (item.unit_price * item.quantity for item in order.items),
        start=Decimal("0"),
    )


async def _get_admin_actor(db: AsyncSession) -> User:
    admin = await db.scalar(select(User).where(User.role == UserRole.ADMIN).limit(1))
    if admin is None:
        raise PaymentForbiddenError("No admin available to confirm payment")
    return admin


async def _payment_transition_actor(db: AsyncSession, actor: User) -> User:
    if actor.role == UserRole.ADMIN:
        return actor
    return await _get_admin_actor(db)


async def _get_payment_for_order(db: AsyncSession, order_id: int) -> Payment | None:
    return await db.scalar(select(Payment).where(Payment.order_id == order_id))


def _assert_may_initiate_payment(order: Order, actor: User) -> None:
    if actor.role == UserRole.ADMIN:
        return
    if actor.role == UserRole.BUYER and order.buyer_id == actor.id:
        return
    raise PaymentForbiddenError("Not allowed to pay for this order")


async def process_order_payment(
    db: AsyncSession,
    *,
    order_id: int,
    actor: User,
    simulate_failure: bool = False,
) -> PaymentResult:
    order = await load_order(db, order_id)
    _assert_may_initiate_payment(order, actor)

    existing_payment = await _get_payment_for_order(db, order_id)
    if order.status == OrderStatus.PAID:
        return PaymentResult(order=order, payment=existing_payment, newly_paid=False)

    total = _order_total(order)
    transition_actor = await _payment_transition_actor(db, actor)
    _assert_actor_may_transition(
        order, OrderStatus.PAID, transition_actor, seller_profile_id=None
    )

    try:
        charge = await charge_order(
            order,
            amount=total,
            simulate_failure=simulate_failure,
        )
    except PaymentProviderError as exc:
        raise PaymentProviderError(str(exc)) from exc

    newly_paid = False
    async with db.begin():
        locked = await _load_order_for_update(db, order_id)
        if locked.status != OrderStatus.PAID:
            await apply_transition_within_transaction(db, locked, OrderStatus.PAID)
            now = datetime.now(timezone.utc)
            payment = Payment(
                order_id=order_id,
                amount=charge.amount,
                currency=charge.currency,
                provider_reference=charge.provider_reference,
                paid_at=now,
            )
            db.add(payment)
            newly_paid = True

    paid_order = await fetch_order(db, order_id)
    saved_payment = await _get_payment_for_order(db, order_id)
    return PaymentResult(
        order=paid_order,
        payment=saved_payment,
        newly_paid=newly_paid,
    )
