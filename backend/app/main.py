from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import itineraries, planning, routes
from app.config import BACKEND_DIR, Settings
from app.importers.curated import load_curated
from app.frontend import frontend_router
from app.persistence.database import database_engine, migrate
from app.services.route_import import import_routes


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_environment()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = database_engine(settings.database)
        try:
            migrate(engine)
            for path in sorted((BACKEND_DIR / "data" / "seeds").glob("*.json")):
                import_routes(engine, load_curated(path), only_missing=True)
            application.state.engine = engine
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="徒步路线推荐与行程规划", version="0.1.0", lifespan=lifespan)
    for router in (routes.router, planning.router, itineraries.router):
        application.include_router(router)
    if settings.frontend and (settings.frontend / "index.template.html").is_file():
        application.include_router(frontend_router(settings.frontend))

    return application


app = create_app()
