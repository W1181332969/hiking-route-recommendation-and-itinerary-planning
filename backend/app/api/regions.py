from fastapi import APIRouter
from pydantic import BaseModel

from app.persistence.repositories import RouteRepository
from .dependencies import Database

router = APIRouter(prefix="/api", tags=["regions"])


class RegionSummary(BaseModel):
    name: str
    demo_only: bool
    has_endpoint_pairs: bool
    has_catalog_segments: bool


@router.get("/regions")
def list_regions(session: Database) -> list[RegionSummary]:
    return [
        RegionSummary(name=name, demo_only=demo, has_endpoint_pairs=has_pairs, has_catalog_segments=has_catalog)
        for name, demo, has_pairs, has_catalog in RouteRepository(session).region_summaries()
    ]
