"""save the return window on the order at checkout

Revision ID: e5b8d2a47c10
Revises: 8ba48cae7161
Create Date: 2026-12-03 20:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5b8d2a47c10'
down_revision: Union[str, Sequence[str], None] = '8ba48cae7161'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The platform minimum (services/return_policy.PLATFORM_MIN_RETURN_DAYS) when this was written.
PLATFORM_MIN_RETURN_DAYS = 14


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('orders', sa.Column('return_window_days', sa.Integer(), nullable=True))
    # Orders placed before this change have no saved window. The best that can be known is the
    # seller's setting now, resolved as the code does (never below the platform minimum).
    op.execute(
        sa.text(
            """
            UPDATE orders
            SET return_window_days = GREATEST(
                :minimum, COALESCE(
                    (SELECT s.return_window_days FROM sellers s WHERE s.id = orders.seller_id),
                    :minimum
                )
            )
            """
        ).bindparams(minimum=PLATFORM_MIN_RETURN_DAYS)
    )
    op.alter_column('orders', 'return_window_days', nullable=False)
    # added by hand: autogenerate does not detect check constraints
    op.create_check_constraint(
        op.f('ck_orders_return_window_range'),
        'orders',
        'return_window_days BETWEEN 1 AND 365',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f('ck_orders_return_window_range'), 'orders', type_='check')
    op.drop_column('orders', 'return_window_days')
