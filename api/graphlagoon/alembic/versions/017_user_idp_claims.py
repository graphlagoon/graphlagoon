"""users.idp_claims + users.idp_claims_at: last claims from the identity layer

Revision ID: 017
Revises: 016
Create Date: 2026-12-23 10:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "017"
down_revision: Union[str, None] = "016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    user_cols = {c["name"] for c in inspector.get_columns("users")}
    if "idp_claims" not in user_cols:
        op.add_column("users", sa.Column("idp_claims", sa.JSON(), nullable=True))
    if "idp_claims_at" not in user_cols:
        op.add_column(
            "users",
            sa.Column("idp_claims_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("users", "idp_claims_at")
    op.drop_column("users", "idp_claims")
