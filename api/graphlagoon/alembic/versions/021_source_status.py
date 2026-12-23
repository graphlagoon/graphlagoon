"""how the last question to each registered source of a context went

Revision ID: 021
Revises: 020
Create Date: 2026-12-23 22:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "021"
down_revision: Union[str, None] = "020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "source_status" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "source_status",
        sa.Column("context_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("graph_contexts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("source", sa.String(50), primary_key=True),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("last_ok_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(60)),
        sa.Column("data_until", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float),
    )


def downgrade() -> None:
    op.drop_table("source_status")
