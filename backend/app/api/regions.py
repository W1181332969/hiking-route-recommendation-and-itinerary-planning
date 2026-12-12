from fastapi import APIRouter
from pydantic import BaseModel

from app.persistence.repositories import RouteRepository
from .dependencies import Database

router = APIRouter(prefix="/api", tags=["regions"])


class RegionSummary(BaseModel):
    name: str
    demo_only: bool
    has_endpoint_pairs: bool


@router.get("/regions")
def list_regions(session: Database) -> list[RegionSummary]:
    return [
        RegionSummary(name=name, demo_only=demo, has_endpoint_pairs=has_pairs)
        for name, demo, has_pairs in RouteRepository(session).region_summaries()
    ]
