"""MCP over OAuth: oauth_clients, oauth_grants, OAuth columns on agent_tokens

Revision ID: 018
Revises: 017
Create Date: 2026-12-23 14:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "018"
down_revision: Union[str, None] = "017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    cols = {c["name"] for c in inspector.get_columns("agent_tokens")}
    if "kind" not in cols:
        op.add_column(
            "agent_tokens",
            sa.Column("kind", sa.String(10), nullable=False, server_default="manual"),
        )
    if "client_id" not in cols:
        op.add_column("agent_tokens", sa.Column("client_id", sa.String(512), nullable=True))
    if "resource" not in cols:
        op.add_column("agent_tokens", sa.Column("resource", sa.String(512), nullable=True))
    if "refresh_hash" not in cols:
        op.add_column("agent_tokens", sa.Column("refresh_hash", sa.String(64), nullable=True))
        op.create_unique_constraint(
            "uq_agent_tokens_refresh_hash", "agent_tokens", ["refresh_hash"]
        )
    if "access_expires_at" not in cols:
        op.add_column("agent_tokens", sa.Column("access_expires_at", sa.DateTime(), nullable=True))

    if "oauth_clients" not in tables:
        op.create_table(
            "oauth_clients",
            sa.Column("client_id", sa.String(64), primary_key=True),
            sa.Column("info", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        )
    if "oauth_grants" not in tables:
        op.create_table(
            "oauth_grants",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("client_id", sa.String(512), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
            sa.Column("browser_hash", sa.String(64), nullable=True),
            sa.Column("owner_email", sa.String(255), nullable=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("oauth_grants")
    op.drop_table("oauth_clients")
    op.drop_constraint("uq_agent_tokens_refresh_hash", "agent_tokens", type_="unique")
    for col in ("access_expires_at", "refresh_hash", "resource", "client_id", "kind"):
        op.drop_column("agent_tokens", col)
