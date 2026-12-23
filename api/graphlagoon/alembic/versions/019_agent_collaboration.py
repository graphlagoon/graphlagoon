"""agents working together: who (by name) wrote each item, version and annotation,
and what each version was based on

Revision ID: 019
Revises: 018
Create Date: 2026-12-23 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "019"
down_revision: Union[str, None] = "018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NAME = ("agent_name", sa.String(100), None)
COLUMNS = {
    "case_items": (_NAME,),
    "case_annotations": (_NAME,),
    "case_item_versions": (
        _NAME,
        ("agent_token_id", postgresql.UUID(as_uuid=True), None),
        ("based_on", postgresql.JSON(), "[]"),
        ("checked_sources", postgresql.JSON(), "[]"),
    ),
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, columns in COLUMNS.items():
        existing = {c["name"] for c in inspector.get_columns(table)}
        for name, type_, default in columns:
            if name not in existing:
                op.add_column(table, sa.Column(name, type_, nullable=default is None, server_default=default))
    # The journal always kept the agent's name; versions never kept the token, so old ones stay unnamed.
    for table in ("case_items", "case_annotations"):
        op.execute(
            f"UPDATE {table} t SET agent_name = e.agent_name FROM "
            "(SELECT agent_token_id, max(agent_name) AS agent_name FROM investigation_events "
            "WHERE agent_token_id IS NOT NULL GROUP BY agent_token_id) e "
            "WHERE t.agent_token_id = e.agent_token_id AND t.agent_name IS NULL"
        )


def downgrade() -> None:
    for table, columns in COLUMNS.items():
        for name, _, _ in columns:
            op.drop_column(table, name)
