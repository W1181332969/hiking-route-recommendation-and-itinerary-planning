from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api import auth, feedback, itineraries, planning, regions, routes
from app.config import BACKEND_DIR, Settings
from app.importers.curated import load_curated
from app.frontend import frontend_router
from app.persistence.database import database_engine, migrate
from app.services.elevation_catalog import apply_elevation_catalog
from app.services.accounts import bootstrap_admin
from app.services.route_import import import_routes


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_environment()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = database_engine(settings.database)
        try:
            migrate(engine)
            bootstrap_admin(engine, settings.admin_password)
            seed_directory = BACKEND_DIR / "data" / "seeds"
            for path in sorted([*seed_directory.glob("*.json"), *seed_directory.glob("*.json.gz")]):
                routes = [route for route in load_curated(path) if route.source_kind != "demo"]
                import_routes(engine, routes, only_missing=True)
            apply_elevation_catalog(engine, BACKEND_DIR / "data" / "east_lake_elevations.json")
            application.state.engine = engine
            yield
        finally:
            engine.dispose()

    application = FastAPI(title="徒步路线推荐与行程规划", version="0.1.0", lifespan=lifespan)
    application.state.secure_cookies = settings.secure_cookies
    application.state.auth_attempts = auth.AuthAttempts()
    application.add_middleware(GZipMiddleware, minimum_size=1024)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        if request.url.path in {"/api/auth/register", "/api/auth/login"}:
            return JSONResponse({"detail": "请检查用户名和密码格式。"}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @application.middleware("http")
    async def disable_private_caching(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(("/api/auth", "/api/itineraries", "/api/route-feedback/review")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.get("/api/health", tags=["health"])
    def health(request: Request):
        try:
            with request.app.state.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except OperationalError as error:
            raise HTTPException(503, "数据库暂不可用。") from error
        return {"status": "ok", "database": "ready"}

    for router in (regions.router, routes.router, planning.router, itineraries.router, feedback.router, auth.router):
        application.include_router(router)
    if settings.frontend and (settings.frontend / "index.template.html").is_file():
        application.include_router(frontend_router(settings.frontend))

    return application


app = create_app()
