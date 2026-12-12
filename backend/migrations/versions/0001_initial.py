"""Create the route catalog and saved itineraries."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "routes",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("region", sa.String(250), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
    )
    op.create_index("ix_routes_region", "routes", ["region"])
    for table in ("route_nodes", "route_segments"):
        op.create_table(
            table,
            sa.Column("route_id", sa.String(80), sa.ForeignKey("routes.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("position", sa.Integer(), primary_key=True),
            sa.Column("details", sa.JSON(), nullable=False),
        )
    op.create_table(
        "overnight_options",
        sa.Column("route_id", sa.String(80), primary_key=True),
        sa.Column("node_position", sa.Integer(), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["route_id", "node_position"], ["route_nodes.route_id", "route_nodes.position"], ondelete="CASCADE"
        ),
    )
    op.create_table(
        "itineraries",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("route_id", sa.String(80), sa.ForeignKey("routes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("route_snapshot", sa.JSON(), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
    )
    op.create_index("ix_itineraries_completed_route", "itineraries", ["completed", "route_id"])


def downgrade():
    for table in ("itineraries", "overnight_options", "route_segments", "route_nodes", "routes"):
        op.drop_table(table)
