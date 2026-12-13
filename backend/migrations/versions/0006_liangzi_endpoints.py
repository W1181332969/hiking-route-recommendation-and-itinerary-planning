"""Add the forward Liangzi Lake route to existing endpoint lists."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"

routes = sa.table("routes", sa.column("id"), sa.column("region"), sa.column("details", sa.JSON()))


def upgrade():
    connection = op.get_bind()
    target = sa.and_(routes.c.id == "jiangxia-liangzi-chengyi-two-days", routes.c.region == "武汉江夏梁子湖")
    details = connection.scalar(sa.select(routes.c.details).where(target))
    if details is None or details.get("endpoint_pair") or details.get("name") != "梁子湖北岸 · 林语未来村两日线":
        return
    details["endpoint_pair"] = {
        "start_id": "liangzi-lijiadian", "end_id": "liangzi-muchang",
        "start_name": "李家店路方向村道岔口", "end_name": "梁子湖拾光牧场北侧接驳点",
        "order": 1, "list_in_region": True,
    }
    details["minimum_days"] = 2
    connection.execute(routes.update().where(target).values(details=details))


def downgrade():
    connection = op.get_bind()
    target = sa.and_(routes.c.id == "jiangxia-liangzi-chengyi-two-days", routes.c.region == "武汉江夏梁子湖")
    details = connection.scalar(sa.select(routes.c.details).where(target))
    if details and (details.get("endpoint_pair") or {}).get("start_id") == "liangzi-lijiadian":
        details.pop("endpoint_pair")
        details.pop("minimum_days", None)
        connection.execute(routes.update().where(target).values(details=details))
