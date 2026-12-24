"""Product catalog indexes and full-text search

Revision ID: 005_product_search_indexes
Revises: 004_payment_provider_ref
Create Date: 2026-06-29

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

revision: str = "005_product_search_indexes"
down_revision: Union[str, None] = "004_payment_provider_ref"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Partial index predicate shared by catalog listing indexes.
_CATALOG_WHERE = "is_active = true AND deleted_at IS NULL"


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column(
            "search_vector",
            TSVECTOR,
            sa.Computed(
                "to_tsvector('english', coalesce(name, '') || ' ' || coalesce(description, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_products_search_vector_gin",
        "products",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )
    # Default browse: active catalog sorted by created_at DESC.
    op.create_index(
        "ix_products_catalog_created_at",
        "products",
        ["created_at", "id"],
        unique=False,
        postgresql_where=_CATALOG_WHERE,
    )
    # Category browse + price sort/filter.
    op.create_index(
        "ix_products_catalog_category_price",
        "products",
        ["category", "price", "id"],
        unique=False,
        postgresql_where=_CATALOG_WHERE,
    )
    # Seller storefront listing.
    op.create_index(
        "ix_products_catalog_seller_created",
        "products",
        ["seller_id", "created_at", "id"],
        unique=False,
        postgresql_where=_CATALOG_WHERE,
    )
    # in_stock_only filter joins inventory on product_id where qty > 0.
    op.create_index(
        "ix_inventory_in_stock_product",
        "inventory_items",
        ["product_id"],
        unique=False,
        postgresql_where="quantity_available > 0",
    )


def downgrade() -> None:
    op.drop_index("ix_inventory_in_stock_product", table_name="inventory_items")
    op.drop_index("ix_products_catalog_seller_created", table_name="products")
    op.drop_index("ix_products_catalog_category_price", table_name="products")
    op.drop_index("ix_products_catalog_created_at", table_name="products")
    op.drop_index("ix_products_search_vector_gin", table_name="products")
    op.drop_column("products", "search_vector")
