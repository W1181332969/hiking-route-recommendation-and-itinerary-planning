"""Introduce accounts, session storage, and ownership."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("username", sa.String(32), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(128), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
    )
    op.create_table(
        "login_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(32), sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index("ix_login_sessions_expiry", "login_sessions", ["expires_at"])
    # SQLite supports adding a nullable REFERENCES column without rebuilding the table.
    op.execute("ALTER TABLE itineraries ADD COLUMN owner_id VARCHAR(32) REFERENCES accounts(id) ON DELETE RESTRICT")
    op.execute("ALTER TABLE route_feedback ADD COLUMN reporter_id VARCHAR(32) REFERENCES accounts(id) ON DELETE RESTRICT")
    op.create_index("ix_itineraries_owner", "itineraries", ["owner_id"])


def downgrade():
    raise RuntimeError("回退账户迁移会丢失存档归属，请从升级前的数据库备份恢复。")
