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

    @router.get("/review")
    def review():
        return FileResponse(frontend / "review.html", media_type="text/html", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'",
        })

    for filename in ("styles.css", "app.mjs", "api.mjs", "equipment.mjs", "forecast.mjs", "scenery.mjs",
                     "route-map.mjs", "reroute-map.mjs", "candidates.mjs", "review.mjs"):
        router.add_api_route(f"/{filename}", _static_file(frontend / filename), methods=["GET"])
    for filename in ("leaflet.js", "leaflet.css"):
        path = frontend / "vendor" / "leaflet" / filename
        router.add_api_route(f"/vendor/leaflet/{filename}", _static_file(path), methods=["GET"])
    for name in ("east", "jiangxia", "liangzi", "wudang"):
        path = frontend / "maps" / f"{name}.webp"
        router.add_api_route(f"/maps/{name}.webp", _static_file(path), methods=["GET"])
    for path in (frontend / "scenery").glob("*.jpg"):
        router.add_api_route(f"/scenery/{path.name}", _static_file(path), methods=["GET"])
    return router


def _static_file(path: Path):
    def serve():
        return FileResponse(
            path,
            media_type={".jpg": "image/jpeg", ".css": "text/css", ".webp": "image/webp", ".js": "text/javascript", ".mjs": "text/javascript"}[path.suffix],
            headers=REVALIDATE,
        )

    return serve
