from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user, require_role
from app.core.dependencies import get_db
from app.models.enums import UserRole
from app.models.product import Product
from app.models.user import User
from app.schemas.product import (
    ProductCreate,
    ProductListParams,
    ProductListResponse,
    ProductRead,
    ProductUpdate,
)
from app.services.product_service import (
    ProductNotFoundError,
    SellerProfileNotFoundError,
    _to_product_read,
    create_product,
    get_product_by_id,
    get_seller_profile_id,
    list_products,
    soft_delete_product,
    update_product,
)

router = APIRouter()


async def require_product_owner_or_admin(
    product_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Product:
    try:
        product = await get_product_by_id(db, product_id, include_deleted=True)
    except ProductNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if current_user.role == UserRole.ADMIN:
        return product

    try:
        profile_id = await get_seller_profile_id(db, current_user.id)
    except SellerProfileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions",
        ) from exc

    if product.seller_id != profile_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions",
        )
    return product


@router.post(
    "",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_product_endpoint(
    body: ProductCreate,
    current_user: Annotated[User, Depends(require_role(UserRole.SELLER))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProductRead:
    try:
        seller_profile_id = await get_seller_profile_id(db, current_user.id)
    except SellerProfileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    product = await create_product(
        db,
        seller_profile_id=seller_profile_id,
        data=body,
    )
    return _to_product_read(product)


@router.get("", response_model=ProductListResponse)
async def list_products_endpoint(
    params: Annotated[ProductListParams, Query()],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProductListResponse:
    return await list_products(db, params)


@router.get("/{product_id}", response_model=ProductRead)
async def get_product_endpoint(
    product_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProductRead:
    try:
        product = await get_product_by_id(db, product_id)
    except ProductNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return _to_product_read(product)


@router.patch("/{product_id}", response_model=ProductRead)
async def update_product_endpoint(
    body: ProductUpdate,
    product: Annotated[Product, Depends(require_product_owner_or_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProductRead:
    updated = await update_product(db, product, body)
    return _to_product_read(updated)


@router.delete("/{product_id}", response_model=ProductRead)
async def delete_product_endpoint(
    product: Annotated[Product, Depends(require_product_owner_or_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ProductRead:
    deleted = await soft_delete_product(db, product)
    return _to_product_read(deleted)
