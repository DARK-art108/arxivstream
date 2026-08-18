"""initial persistence schema

Revision ID: 0001
Revises:
Create Date: 2026-08-18
"""

from alembic import op

from arxivstream.infrastructure.database.models import Base

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=False)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), checkfirst=False)
