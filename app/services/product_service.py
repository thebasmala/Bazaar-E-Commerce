from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.inventory_item import InventoryItem
from app.models.product import Product
from app.models.seller_profile import SellerProfile
from app.schemas.product import (
    PaginationMeta,
    ProductCreate,
    ProductListParams,
    ProductListResponse,
    ProductRead,
    ProductUpdate,
)
from app.services.product_query import build_count_query, build_list_query


class ProductNotFoundError(Exception):
    pass


class SellerProfileNotFoundError(Exception):
    pass


def _to_product_read(product: Product) -> ProductRead:
    quantity = product.inventory.quantity_available if product.inventory else 0
    store_name = product.seller.store_name if product.seller else None
    return ProductRead(
        id=product.id,
        seller_id=product.seller_id,
        name=product.name,
        description=product.description,
        price=product.price,
        category=product.category,
        is_active=product.is_active,
        quantity_available=quantity,
        store_name=store_name,
        created_at=product.created_at,
        deleted_at=product.deleted_at,
    )


_LIST_EAGER_LOADS = (
    selectinload(Product.inventory),
    selectinload(Product.seller),
)


async def get_seller_profile_id(db: AsyncSession, user_id: int) -> int:
    profile = await db.scalar(
        select(SellerProfile).where(SellerProfile.user_id == user_id)
    )
    if profile is None:
        raise SellerProfileNotFoundError("Seller profile not found")
    return profile.id


async def create_product(
    db: AsyncSession,
    *,
    seller_profile_id: int,
    data: ProductCreate,
) -> Product:
    product = Product(
        seller_id=seller_profile_id,
        name=data.name,
        description=data.description,
        price=data.price,
        category=data.category,
    )
    db.add(product)
    await db.flush()

    inventory = InventoryItem(
        product_id=product.id,
        quantity_available=data.initial_quantity,
    )
    db.add(inventory)
    await db.commit()

    return await get_product_by_id(db, product.id, include_deleted=True)


async def get_product_by_id(
    db: AsyncSession,
    product_id: int,
    *,
    include_deleted: bool = False,
) -> Product:
    stmt = (
        select(Product)
        .where(Product.id == product_id)
        .options(selectinload(Product.inventory))
    )
    if not include_deleted:
        stmt = stmt.where(
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
        )
    product = await db.scalar(stmt)
    if product is None:
        raise ProductNotFoundError("Product not found")
    return product


async def list_products(
    db: AsyncSession,
    params: ProductListParams,
) -> ProductListResponse:
    total = await db.scalar(build_count_query(params)) or 0
    stmt = build_list_query(params).options(*_LIST_EAGER_LOADS)
    result = await db.scalars(stmt)
    products = list(result.all())
    items = [_to_product_read(p) for p in products]
    has_next = params.offset + len(items) < total
    return ProductListResponse(
        items=items,
        pagination=PaginationMeta(
            total=total,
            offset=params.offset,
            limit=params.limit,
            has_next=has_next,
        ),
    )


async def update_product(
    db: AsyncSession,
    product: Product,
    data: ProductUpdate,
) -> Product:
    updates = data.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(product, field, value)
    db.add(product)
    await db.commit()
    return await get_product_by_id(db, product.id, include_deleted=True)


async def soft_delete_product(db: AsyncSession, product: Product) -> Product:
    product.is_active = False
    product.deleted_at = datetime.now(timezone.utc)
    db.add(product)
    await db.commit()
    return await get_product_by_id(db, product.id, include_deleted=True)
