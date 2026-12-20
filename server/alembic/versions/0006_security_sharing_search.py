"""security (lockout, 2FA, token version), system settings, share links, trigram search indexes

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# 关键词搜索（ILIKE '%词%'）使用的三元组索引；CONCURRENTLY 不能在事务里执行，数据量不大时普通创建即可
TRGM_INDEXES = [
    ("ix_pages_title_trgm", "pages", "title"),
    ("ix_page_contents_text_trgm", "page_contents", "text"),
    ("ix_files_name_trgm", "files", "name"),
    ("ix_files_extracted_text_trgm", "files", "extracted_text"),
    ("ix_chunks_text_trgm", "chunks", "text"),
]


def upgrade() -> None:
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("totp_secret", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("totp_recovery", postgresql.JSONB(), nullable=True))

    op.create_table(
        "login_throttle",
        sa.Column("key", sa.String(length=300), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(length=100), primary_key=True),
        sa.Column("value", postgresql.JSONB(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_table(
        "share_links",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("page_id", sa.UUID(), sa.ForeignKey("pages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("include_children", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allow_download", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("view_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_viewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_share_links_page_id", "share_links", ["page_id"])
    op.create_index("ix_share_links_token", "share_links", ["token"], unique=True)

    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for name, table, column in TRGM_INDEXES:
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} USING gin ({column} gin_trgm_ops)")


def downgrade() -> None:
    for name, _, _ in TRGM_INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    op.drop_table("share_links")
    op.drop_table("system_settings")
    op.drop_table("login_throttle")
    for col in ("totp_recovery", "totp_enabled", "totp_secret", "password_changed_at", "token_version"):
        op.drop_column("users", col)
