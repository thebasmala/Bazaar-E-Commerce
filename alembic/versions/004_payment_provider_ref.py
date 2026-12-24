"""Add payment provider reference

Revision ID: 004_payment_provider_ref
Revises: 003_inventory_version
Create Date: 2026-06-29

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004_payment_provider_ref"
down_revision: Union[str, None] = "003_inventory_version"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("provider_reference", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("payments", "provider_reference")
