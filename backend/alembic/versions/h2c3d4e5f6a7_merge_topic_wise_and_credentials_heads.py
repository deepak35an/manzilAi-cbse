"""merge topic-wise plans and student credentials heads

Revision ID: h2c3d4e5f6a7
Revises: g1a2b3c4d5e6, c1d2e3f4a5b6
Create Date: 2026-10-23 14:35:00.000000

"""
from typing import Sequence, Union

revision: str = "h2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = ("g1a2b3c4d5e6", "c1d2e3f4a5b6")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
