"""partner contact

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21 15:25:59.969192
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('partners', sa.Column('contact_phone', sa.String(length=50), nullable=True))
    op.add_column('partners', sa.Column('contact_email', sa.String(length=200), nullable=True))
    # 품목 단위·규격은 대문자로 통일한다(기존 데이터 포함)
    op.execute("UPDATE items SET unit = upper(unit), spec = upper(spec)")


def downgrade() -> None:
    # 대문자 변환은 원래 값을 알 수 없으므로 되돌리지 않는다
    op.drop_column('partners', 'contact_email')
    op.drop_column('partners', 'contact_phone')
