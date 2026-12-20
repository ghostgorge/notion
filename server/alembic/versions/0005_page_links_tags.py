"""page links (backlinks / graph) and tags

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "page_links",
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["source_id"], ["pages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_id"], ["pages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("source_id", "target_id"),
    )
    op.create_index("ix_page_links_target_id", "page_links", ["target_id"])
    op.create_table(
        "page_tags",
        sa.Column("page_id", sa.UUID(), nullable=False),
        sa.Column("tag", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(["page_id"], ["pages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("page_id", "tag"),
    )
    op.create_index("ix_page_tags_tag", "page_tags", ["tag"])


def downgrade() -> None:
    op.drop_index("ix_page_tags_tag", table_name="page_tags")
    op.drop_table("page_tags")
    op.drop_index("ix_page_links_target_id", table_name="page_links")
    op.drop_table("page_links")
