"""Apply reproducible DEM estimates without modifying edited tracks or saved trips."""
import hashlib
import json
from pathlib import Path

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.persistence.models import RouteRow, SegmentRow


def geometry_digest(points: list[dict]) -> str:
    encoded = json.dumps(points, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def apply_elevation_catalog(engine: Engine, path: Path) -> None:
    catalog = json.loads(path.read_text(encoding="utf-8"))
    routes = catalog["routes"]
    # SQLite JSON_EXTRACT returns SQL NULL for a missing or null ascent.
    query = select(SegmentRow).where(
        SegmentRow.route_id.in_(routes), SegmentRow.details["ascent_meters"].as_integer().is_(None)
    )
    with Session(engine) as session, session.begin():
        enriched = set()
        for segment in session.scalars(query):
            entry = routes[segment.route_id].get(str(segment.position))
            geometry = segment.details.get("geometry") or []
            if not entry or not geometry or geometry_digest(geometry) != entry["geometry_sha256"]:
                continue
            segment.details = {**segment.details, "ascent_meters": entry["ascent_meters"]}
            enriched.add(segment.route_id)
        for row in session.scalars(select(RouteRow).where(RouteRow.id.in_(enriched))):
            sources = row.details.get("source_references") or []
            if catalog["source"] not in sources:
                row.details = {**row.details, "source_references": [*sources, catalog["source"]]}
