from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user, require_role
from app.core.dependencies import get_db
from app.models.enums import OrderStatus, UserRole
from app.models.user import User
from app.schemas.order import OrderCreate, OrderRead
from app.schemas.payment import PaymentRequest
from app.services.notifications import send_order_confirmation_notification
from app.services.order_common import InsufficientStockError, ProductUnavailableError
from app.services.order_service import create_order
from app.services.order_state_machine import (
    ForbiddenTransitionError,
    InvalidTransitionError,
    OrderNotFoundError,
    transition_order,
)
from app.services.payment_provider import PaymentProviderError
from app.services.payment_service import PaymentForbiddenError, process_order_payment
from app.services.product_service import (
    SellerProfileNotFoundError,
    get_seller_profile_id,
)

router = APIRouter()


def _to_order_read(order) -> OrderRead:
    return OrderRead.model_validate(order)


async def _seller_profile_id_for_actor(
    db: AsyncSession,
    actor: User,
) -> int | None:
    if actor.role != UserRole.SELLER:
        return None
    try:
        return await get_seller_profile_id(db, actor.id)
    except SellerProfileNotFoundError:
        return None


def _transition_http_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, OrderNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, ForbiddenTransitionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, InvalidTransitionError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    raise exc


async def _buyer_email(db: AsyncSession, buyer_id: int) -> str:
    buyer = await db.get(User, buyer_id)
    if buyer is None:
        return ""
    return buyer.email


@router.post(
    "",
    response_model=OrderRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_order_endpoint(
    body: OrderCreate,
    current_user: Annotated[User, Depends(require_role(UserRole.BUYER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OrderRead:
    try:
        order = await create_order(db, buyer_id=current_user.id, data=body)
    except InsufficientStockError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ProductUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return _to_order_read(order)


@router.post("/{order_id}/pay", response_model=OrderRead)
async def pay_order(
    order_id: int,
    background_tasks: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    body: PaymentRequest | None = None,
) -> OrderRead:
    """
    Simulated payment provider call (webhook-style confirmation).

    On success the DB transaction commits first; only then is the confirmation
    notification scheduled via BackgroundTasks so we never notify for uncommitted
    orders.
    """
    request = body or PaymentRequest()
    try:
        result = await process_order_payment(
            db,
            order_id=order_id,
            actor=current_user,
            simulate_failure=request.simulate_failure,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except PaymentForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except PaymentProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)
        ) from exc
    except (ForbiddenTransitionError, InvalidTransitionError) as exc:
        raise _transition_http_errors(exc) from exc

    # Schedule only after process_order_payment has committed.
    if result.newly_paid:
        email = await _buyer_email(db, result.order.buyer_id)
        background_tasks.add_task(
            send_order_confirmation_notification,
            result.order.id,
            email,
        )

    return _to_order_read(result.order)


@router.post("/{order_id}/cancel", response_model=OrderRead)
async def cancel_order(
    order_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OrderRead:
    try:
        order = await transition_order(
            db,
            order_id=order_id,
            target=OrderStatus.CANCELLED,
            actor=current_user,
        )
    except (OrderNotFoundError, ForbiddenTransitionError, InvalidTransitionError) as exc:
        raise _transition_http_errors(exc) from exc
    return _to_order_read(order)


@router.post("/{order_id}/ship", response_model=OrderRead)
async def ship_order(
    order_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OrderRead:
    seller_profile_id = await _seller_profile_id_for_actor(db, current_user)
    try:
        order = await transition_order(
            db,
            order_id=order_id,
            target=OrderStatus.SHIPPED,
            actor=current_user,
            seller_profile_id=seller_profile_id,
        )
    except (OrderNotFoundError, ForbiddenTransitionError, InvalidTransitionError) as exc:
        raise _transition_http_errors(exc) from exc
    return _to_order_read(order)


@router.post("/{order_id}/deliver", response_model=OrderRead)
async def deliver_order(
    order_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> OrderRead:
    try:
        order = await transition_order(
            db,
            order_id=order_id,
            target=OrderStatus.DELIVERED,
            actor=current_user,
        )
    except (OrderNotFoundError, ForbiddenTransitionError, InvalidTransitionError) as exc:
        raise _transition_http_errors(exc) from exc
    return _to_order_read(order)
