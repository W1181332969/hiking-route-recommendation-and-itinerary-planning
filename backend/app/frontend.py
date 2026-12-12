"""Serve the browser client alongside the API."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

REVALIDATE = {"Cache-Control": "no-cache"}


def frontend_router(frontend: Path) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/")
    def index():
        return FileResponse(frontend / "index.template.html", media_type="text/html", headers=REVALIDATE)

    for filename in ("styles.css", "app.mjs", "api.mjs", "equipment.mjs", "forecast.mjs",
                     "route-map.mjs", "reroute-map.mjs", "candidates.mjs"):
        router.add_api_route(f"/{filename}", _static_file(frontend / filename), methods=["GET"])
    for filename in ("leaflet.js", "leaflet.css"):
        path = frontend / "vendor" / "leaflet" / filename
        router.add_api_route(f"/vendor/leaflet/{filename}", _static_file(path), methods=["GET"])
    return router


def _static_file(path: Path):
    def serve():
        return FileResponse(
            path,
            media_type="text/css" if path.suffix == ".css" else "text/javascript",
            headers=REVALIDATE,
        )

    return serve
