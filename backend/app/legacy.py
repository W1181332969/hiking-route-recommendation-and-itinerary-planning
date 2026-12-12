"""Serve the existing frontend and translate canonical data at its old module URL."""

import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from app.api.dependencies import Database
from app.domain.route import Route
from app.persistence.repositories import RouteRepository


def legacy_route(route: Route) -> dict:
    nodes = []
    for node in route.nodes:
        entry = {"name": node.name, "lodging": None, "camp": None}
        for option in node.overnight:
            if option.verified or route.source_kind == "demo":
                entry[option.kind] = entry[option.kind] or option.name
        nodes.append(entry)

    result = {
        "id": route.id, "region": route.region, "name": route.name,
        "surface": route.surface, "snow": route.snow, "nodes": nodes,
        "segments": [
            {"km": span.distance_meters / 1000, "ascent": span.ascent_meters, "rough": span.rough}
            for span in route.segments
        ],
    }
    if route.source_url:
        result["source"] = str(route.source_url)
    if route.landmarks:
        result["landmarks"] = route.landmarks
    if route.weather_point:
        result["weatherPoint"] = route.weather_point.model_dump()
    if route.demo_forecast:
        result["demoForecast"] = [day.model_dump(exclude_none=True) for day in route.demo_forecast]
    return result


def legacy_router(frontend: Path) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/")
    def index():
        return FileResponse(frontend / "index.template.html", media_type="text/html")

    @router.get("/routes.mjs")
    def routes_module(session: Database):
        routes = [legacy_route(route) for route in RouteRepository(session).list()]
        return Response(
            "export const routes = " + json.dumps(routes, ensure_ascii=True) + ";\n",
            media_type="text/javascript",
            headers={"Cache-Control": "no-store"},
        )

    # Register only known frontend assets.
    for filename in ("styles.css", "app.mjs", "planner.mjs", "forecast.mjs"):
        router.add_api_route(f"/{filename}", _static_file(frontend / filename), methods=["GET"])

    return router


def _static_file(path: Path):
    def serve():
        return FileResponse(path, media_type="text/css" if path.suffix == ".css" else "text/javascript")

    return serve
