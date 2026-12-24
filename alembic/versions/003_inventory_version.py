"""Add optimistic-lock version column to inventory_items

Revision ID: 003_inventory_version
Revises: 002_product_catalog
Create Date: 2026-06-29

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003_inventory_version"
down_revision: Union[str, None] = "002_product_catalog"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "inventory_items",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.alter_column("inventory_items", "version", server_default=None)


def downgrade() -> None:
    op.drop_column("inventory_items", "version")
