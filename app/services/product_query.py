"""
Composable product catalog queries.

Filters and sort keys are registered in tuples/maps so new dimensions
are added in one place instead of growing if/elif chains in routes.
"""

from collections.abc import Callable
from decimal import Decimal

from sqlalchemy import Select, and_, asc, desc, func, select
from sqlalchemy.sql.elements import ColumnElement

from app.models.inventory_item import InventoryItem
from app.models.product import Product
from app.schemas.product import ProductListParams, ProductSortField, SortOrder

FilterFn = Callable[[ProductListParams], ColumnElement[bool] | None]

SORT_COLUMNS: dict[ProductSortField, object] = {
    ProductSortField.PRICE: Product.price,
    ProductSortField.CREATED_AT: Product.created_at,
}


def _catalog_visible(_: ProductListParams) -> ColumnElement[bool]:
    return and_(Product.is_active.is_(True), Product.deleted_at.is_(None))


def _category(params: ProductListParams) -> ColumnElement[bool] | None:
    if params.category is None:
        return None
    return Product.category == params.category


def _search(params: ProductListParams) -> ColumnElement[bool] | None:
    if not params.q:
        return None
    # Postgres FTS (tsvector @@ plainto_tsquery), not ILIKE '%term%'.
    # ILIKE with a leading wildcard cannot use a B-tree index and devolves
    # to sequential scans — unacceptable at 50k+ rows. GIN on search_vector
    # keeps name/description search index-backed.
    ts_query = func.plainto_tsquery("english", params.q)
    return Product.search_vector.op("@@")(ts_query)


def _min_price(params: ProductListParams) -> ColumnElement[bool] | None:
    if params.min_price is None:
        return None
    return Product.price >= params.min_price


def _max_price(params: ProductListParams) -> ColumnElement[bool] | None:
    if params.max_price is None:
        return None
    return Product.price <= params.max_price


def _seller_id(params: ProductListParams) -> ColumnElement[bool] | None:
    if params.seller_id is None:
        return None
    return Product.seller_id == params.seller_id


def _in_stock(params: ProductListParams) -> ColumnElement[bool] | None:
    if not params.in_stock_only:
        return None
    return InventoryItem.quantity_available > 0


PRODUCT_FILTERS: tuple[FilterFn, ...] = (
    _catalog_visible,
    _category,
    _search,
    _min_price,
    _max_price,
    _seller_id,
    _in_stock,
)


def _collect_conditions(params: ProductListParams) -> list[ColumnElement[bool]]:
    return [cond for fn in PRODUCT_FILTERS if (cond := fn(params)) is not None]


def _needs_inventory_join(params: ProductListParams) -> bool:
    return params.in_stock_only


def apply_filters(stmt: Select, params: ProductListParams) -> Select:
    if _needs_inventory_join(params):
        stmt = stmt.join(InventoryItem, Product.id == InventoryItem.product_id)
    conditions = _collect_conditions(params)
    if conditions:
        stmt = stmt.where(and_(*conditions))
    return stmt


def apply_sort(stmt: Select, params: ProductListParams) -> Select:
    column = SORT_COLUMNS[params.sort_by]
    direction = asc if params.sort_order == SortOrder.ASC else desc
    return stmt.order_by(direction(column), direction(Product.id))


def build_list_query(params: ProductListParams) -> Select:
    stmt = select(Product)
    stmt = apply_filters(stmt, params)
    stmt = apply_sort(stmt, params)
    return stmt.offset(params.offset).limit(params.limit)


def build_count_query(params: ProductListParams) -> Select:
    if _needs_inventory_join(params):
        stmt = select(func.count(func.distinct(Product.id))).select_from(Product)
        stmt = stmt.join(InventoryItem, Product.id == InventoryItem.product_id)
    else:
        stmt = select(func.count()).select_from(Product)
    conditions = _collect_conditions(params)
    if conditions:
        stmt = stmt.where(and_(*conditions))
    return stmt
