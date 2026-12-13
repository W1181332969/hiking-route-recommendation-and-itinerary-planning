"""Store small search inputs separately from full route tracks."""

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"


def upgrade():
    op.create_table(
        "route_segment_search",
        sa.Column("route_id", sa.String(80), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("osm_nodes", sa.Text()),
        sa.ForeignKeyConstraint(
            ["route_id", "position"], ["route_segments.route_id", "route_segments.position"], ondelete="CASCADE",
        ),
    )
    op.create_table(
        "route_catalog_revision",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.execute("INSERT INTO route_catalog_revision (id, revision) VALUES (1, 0)")
    for table in ("routes", "route_nodes", "route_segments", "overnight_options"):
        for event in ("INSERT", "UPDATE", "DELETE"):
            op.execute(f"""
                CREATE TRIGGER bump_{table}_{event.lower()} AFTER {event} ON {table}
                BEGIN
                    UPDATE route_catalog_revision SET revision = revision + 1 WHERE id = 1;
                END
            """)
    metrics = "json_remove({details}, '$.geometry', '$.osm_node_ids')"
    nodes = "CASE WHEN json_array_length({details}, '$.osm_node_ids') >= 2 THEN json_extract({details}, '$.osm_node_ids') END"
    op.execute(
        "INSERT INTO route_segment_search (route_id, position, metrics, osm_nodes) "
        f"SELECT route_id, position, {metrics.format(details='details')}, {nodes.format(details='details')} "
        "FROM route_segments"
    )
    for action in ("INSERT", "UPDATE OF details"):
        event = action.split()[0].lower()
        op.execute(f"""
            CREATE TRIGGER refresh_segment_search_{event} AFTER {action} ON route_segments
            BEGIN
                INSERT INTO route_segment_search (route_id, position, metrics, osm_nodes)
                VALUES (NEW.route_id, NEW.position, {metrics.format(details='NEW.details')},
                        {nodes.format(details='NEW.details')})
                ON CONFLICT(route_id, position) DO UPDATE SET
                    metrics=excluded.metrics, osm_nodes=excluded.osm_nodes;
            END
        """)


def downgrade():
    op.execute("DROP TRIGGER refresh_segment_search_update")
    op.execute("DROP TRIGGER refresh_segment_search_insert")
    for table in ("routes", "route_nodes", "route_segments", "overnight_options"):
        for event in ("insert", "update", "delete"):
            op.execute(f"DROP TRIGGER bump_{table}_{event}")
    op.drop_table("route_catalog_revision")
    op.drop_table("route_segment_search")
