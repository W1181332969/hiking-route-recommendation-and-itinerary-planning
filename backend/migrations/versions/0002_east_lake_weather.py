"""Add the shared East Lake forecast point to existing published seeds."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"

IDS = ("east-lake-huzhong", "east-lake-hushan")
POINT = {"latitude": 30.539828, "longitude": 114.405643, "timezone": "Asia/Shanghai"}


def upgrade():
    routes = sa.table("routes", sa.column("id", sa.String()), sa.column("details", sa.JSON()))
    connection = op.get_bind()
    rows = connection.execute(sa.select(routes).where(routes.c.id.in_(IDS))).all()
    for row in rows:
        if _needs_point(row.details):
            details = {**row.details, "weather_point": POINT}
            connection.execute(routes.update().where(routes.c.id == row.id).values(details=details))

    itineraries = sa.table(
        "itineraries", sa.column("id", sa.String()), sa.column("route_id", sa.String()),
        sa.column("route_snapshot", sa.JSON()),
    )
    old_plans = connection.execute(sa.select(itineraries).where(itineraries.c.route_id.in_(IDS))).all()
    for row in old_plans:
        if _needs_point(row.route_snapshot):
            snapshot = {**row.route_snapshot, "weather_point": POINT}
            connection.execute(itineraries.update().where(itineraries.c.id == row.id).values(route_snapshot=snapshot))


def _needs_point(details):
    return details.get("source_kind") == "published" and not details.get("weather_point")


def downgrade():
    # The data-only migration preserves any configured forecast coordinates.
    pass
