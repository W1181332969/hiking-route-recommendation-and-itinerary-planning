from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.domain.route import Route
from app.persistence.repositories import RouteRepository


def validate_import_batch(routes: list[Route]) -> None:
    if len({route.id for route in routes}) != len(routes):
        raise ValueError("同一批导入中有重复的路线编号。")


def import_routes(engine: Engine, routes: list[Route], *, only_missing: bool = False) -> int:
    validate_import_batch(routes)
    # All changes roll back together if any route fails to write.
    with Session(engine) as session, session.begin():
        repository = RouteRepository(session)
        if only_missing:
            # Make the existence check and batch insert atomic for simultaneous service startups.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            return repository.add_missing(routes)
        return sum(repository.put(route) for route in routes)
