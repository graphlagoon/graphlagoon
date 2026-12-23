"""an index for searching what was said on the cases (``case_message_search``)

The search is a case-insensitive substring (a phone, part of an account number), which
only ``pg_trgm`` indexes. It is a trusted extension, but a managed database may not offer
it or let this role create it: then there is no index and the search reads the messages
of the cases the person can open, with the same results.

Revision ID: 020
Revises: 019
Create Date: 2026-12-23 21:30:00.000000

"""

import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "020"
down_revision: Union[str, None] = "019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX = "ix_case_annotations_message_text"


def upgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return
    try:
        with conn.begin_nested():  # a refusal must not undo the migration
            conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            conn.execute(sa.text(
                f"CREATE INDEX IF NOT EXISTS {INDEX} ON case_annotations USING gin "
                "(((value ->> 'text') || ' ' || coalesce(value ->> 'title', '')) gin_trgm_ops) WHERE kind = 'message'"
            ))
    except sa.exc.DBAPIError as exc:
        logging.getLogger("alembic").warning("message search stays without an index: %s", exc.orig)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP INDEX IF EXISTS {INDEX}")  # the extension may serve others
