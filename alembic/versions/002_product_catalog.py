"""Add product category and soft-delete timestamp

Revision ID: 002_product_catalog
Revises: 001_core_marketplace
Create Date: 2026-06-29

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002_product_catalog"
down_revision: Union[str, None] = "001_core_marketplace"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("category", sa.String(length=100), nullable=False, server_default="general"),
    )
    op.alter_column("products", "category", server_default=None)
    op.create_index(op.f("ix_products_category"), "products", ["category"], unique=False)
    op.add_column(
        "products",
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("products", "deleted_at")
    op.drop_index(op.f("ix_products_category"), table_name="products")
    op.drop_column("products", "category")
