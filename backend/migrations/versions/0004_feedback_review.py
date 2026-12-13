"""Add optimistic versions and a date interval for reviewed route reports."""

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"


def upgrade():
    op.add_column("route_feedback", sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.add_column("route_feedback", sa.Column("valid_from", sa.String(10), nullable=True))
    op.add_column("route_feedback", sa.Column("valid_through", sa.String(10), nullable=True))
    op.create_index("ix_route_feedback_active", "route_feedback", ["status", "valid_through"])


def downgrade():
    op.drop_index("ix_route_feedback_active", table_name="route_feedback")
    with op.batch_alter_table("route_feedback") as batch:
        for name in ("valid_through", "valid_from", "revision"):
            batch.drop_column(name)
