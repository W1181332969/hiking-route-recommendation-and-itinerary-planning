from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.persistence.repositories import RouteRepository
from .dependencies import Database, require_account

router = APIRouter(prefix="/api", tags=["regions"], dependencies=[Depends(require_account)])


class RegionSummary(BaseModel):
    name: str
    demo_only: bool
    has_endpoint_pairs: bool
    has_catalog_segments: bool
    route_count: int = 0
    catalog_count: int = 0
    max_days: dict[str, int]


@router.get("/regions")
def list_regions(session: Database) -> list[RegionSummary]:
    repository = RouteRepository(session)
    coverage = repository.region_coverage()
    return [
        RegionSummary(name=name, demo_only=demo, has_endpoint_pairs=has_pairs, has_catalog_segments=has_catalog,
                      **coverage[name])
        for name, demo, has_pairs, has_catalog in repository.region_summaries()
    ]
