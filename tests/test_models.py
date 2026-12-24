from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import (
    InventoryItem,
    Order,
    OrderItem,
    OrderStatus,
    Payment,
    Product,
    Review,
    SellerProfile,
    User,
    UserRole,
)


async def _create_buyer(db_session, email: str = "buyer@example.com") -> User:
    buyer = User(
        email=email,
        hashed_password="hashed",
        role=UserRole.BUYER,
    )
    db_session.add(buyer)
    await db_session.commit()
    await db_session.refresh(buyer)
    return buyer


async def _create_seller_with_product(
    db_session,
    *,
    seller_email: str = "seller@example.com",
    product_price: Decimal = Decimal("19.99"),
) -> tuple[SellerProfile, Product]:
    seller_user = User(
        email=seller_email,
        hashed_password="hashed",
        role=UserRole.SELLER,
    )
    db_session.add(seller_user)
    await db_session.commit()
    await db_session.refresh(seller_user)

    profile = SellerProfile(user_id=seller_user.id, store_name="Test Store")
    db_session.add(profile)
    await db_session.commit()
    await db_session.refresh(profile)

    product = Product(
        seller_id=profile.id,
        name="Widget",
        price=product_price,
        category="test",
    )
    db_session.add(product)
    await db_session.commit()
    await db_session.refresh(product)
    return profile, product


async def _create_order_with_item(
    db_session,
    buyer: User,
    product: Product,
    *,
    quantity: int = 1,
    unit_price: Decimal = Decimal("19.99"),
) -> tuple[Order, OrderItem]:
    order = Order(buyer_id=buyer.id, status=OrderStatus.PAID)
    db_session.add(order)
    await db_session.commit()
    await db_session.refresh(order)

    item = OrderItem(
        order_id=order.id,
        product_id=product.id,
        quantity=quantity,
        unit_price=unit_price,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)
    return order, item


@pytest.mark.asyncio
async def test_product_rejects_negative_price(db_session):
    _, product = await _create_seller_with_product(db_session)
    product.price = Decimal("-1.00")
    db_session.add(product)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_inventory_rejects_negative_quantity(db_session):
    _, product = await _create_seller_with_product(db_session)
    inventory = InventoryItem(product_id=product.id, quantity_available=-1)
    db_session.add(inventory)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_order_item_rejects_negative_unit_price(db_session):
    buyer = await _create_buyer(db_session)
    _, product = await _create_seller_with_product(db_session)
    order = Order(buyer_id=buyer.id, status=OrderStatus.PENDING)
    db_session.add(order)
    await db_session.commit()
    await db_session.refresh(order)

    item = OrderItem(
        order_id=order.id,
        product_id=product.id,
        quantity=1,
        unit_price=Decimal("-5.00"),
    )
    db_session.add(item)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_order_item_rejects_zero_quantity(db_session):
    buyer = await _create_buyer(db_session)
    _, product = await _create_seller_with_product(db_session)
    order = Order(buyer_id=buyer.id, status=OrderStatus.PENDING)
    db_session.add(order)
    await db_session.commit()
    await db_session.refresh(order)

    item = OrderItem(
        order_id=order.id,
        product_id=product.id,
        quantity=0,
        unit_price=Decimal("10.00"),
    )
    db_session.add(item)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_payment_rejects_negative_amount(db_session):
    buyer = await _create_buyer(db_session)
    order = Order(buyer_id=buyer.id, status=OrderStatus.PENDING)
    db_session.add(order)
    await db_session.commit()
    await db_session.refresh(order)

    payment = Payment(order_id=order.id, amount=Decimal("-1.00"))
    db_session.add(payment)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_review_rejects_rating_out_of_range(db_session):
    buyer = await _create_buyer(db_session)
    _, product = await _create_seller_with_product(db_session)
    _, item = await _create_order_with_item(db_session, buyer, product)

    review = Review(
        buyer_id=buyer.id,
        product_id=product.id,
        order_item_id=item.id,
        rating=6,
    )
    db_session.add(review)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_review_enforces_one_per_buyer_per_product(db_session):
    buyer = await _create_buyer(db_session)
    _, product = await _create_seller_with_product(db_session)
    _, first_item = await _create_order_with_item(db_session, buyer, product)

    first = Review(
        buyer_id=buyer.id,
        product_id=product.id,
        order_item_id=first_item.id,
        rating=5,
    )
    db_session.add(first)
    await db_session.commit()

    # Second purchase of the same product — still only one review allowed.
    _, second_item = await _create_order_with_item(db_session, buyer, product)
    duplicate = Review(
        buyer_id=buyer.id,
        product_id=product.id,
        order_item_id=second_item.id,
        rating=4,
    )
    db_session.add(duplicate)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_payment_enforces_one_per_order(db_session):
    buyer = await _create_buyer(db_session)
    order = Order(buyer_id=buyer.id, status=OrderStatus.PAID)
    db_session.add(order)
    await db_session.commit()
    await db_session.refresh(order)

    first = Payment(order_id=order.id, amount=Decimal("25.00"))
    db_session.add(first)
    await db_session.commit()

    duplicate = Payment(order_id=order.id, amount=Decimal("25.00"))
    db_session.add(duplicate)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_inventory_enforces_one_per_product(db_session):
    _, product = await _create_seller_with_product(db_session)

    first = InventoryItem(product_id=product.id, quantity_available=10)
    db_session.add(first)
    await db_session.commit()

    duplicate = InventoryItem(product_id=product.id, quantity_available=5)
    db_session.add(duplicate)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_order_item_price_snapshot_persists_after_product_price_change(
    db_session,
):
    buyer = await _create_buyer(db_session)
    _, product = await _create_seller_with_product(
        db_session, product_price=Decimal("10.00")
    )
    _, item = await _create_order_with_item(
        db_session, buyer, product, unit_price=Decimal("10.00")
    )

    product.price = Decimal("99.99")
    db_session.add(product)
    await db_session.commit()
    await db_session.refresh(item)

    assert item.unit_price == Decimal("10.00")
