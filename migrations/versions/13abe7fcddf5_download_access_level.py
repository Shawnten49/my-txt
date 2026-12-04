"""download access level

Revision ID: 13abe7fcddf5
Revises: ecbb5423395f
Create Date: 2026-11-24 16:01:17.357241
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa



revision: str = '13abe7fcddf5'
down_revision: Union[str, None] = 'ecbb5423395f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('download_main', schema=None) as batch_op:
        batch_op.add_column(sa.Column('access_level', sa.Integer(), server_default='0', nullable=False))
        batch_op.create_check_constraint(
            'ck_download_main_access_level',
            'access_level IN (0, 1, 2)',
        )


def downgrade() -> None:
    with op.batch_alter_table('download_main', schema=None) as batch_op:
        batch_op.drop_constraint(
            'ck_download_main_access_level',
            type_='check',
        )
        batch_op.drop_column('access_level')

