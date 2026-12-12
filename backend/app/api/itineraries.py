from fastapi import APIRouter, HTTPException

from app.schemas import ItineraryUpdate, Plan, PlanRequest, SavedItinerary, SavedPreviewRequest, SavedRerouteRequest
from app.services import itinerary
from app.schemas_map import RouteMap
from .dependencies import Database

router = APIRouter(prefix="/api/itineraries", tags=["itineraries"])


@router.post("", status_code=201)
def save(request: PlanRequest, session: Database) -> SavedItinerary:
    try:
        return itinerary.save(session, request)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("")
def list_saved(session: Database) -> list[SavedItinerary]:
    return itinerary.list_saved(session)


@router.get("/{itinerary_id}")
def get(itinerary_id: str, session: Database) -> SavedItinerary:
    try:
        return itinerary.get(session, itinerary_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/{itinerary_id}/map")
def get_saved_map(itinerary_id: str, session: Database) -> RouteMap:
    try:
        return RouteMap.from_route(itinerary.get_route_snapshot(session, itinerary_id))
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/{itinerary_id}/preview")
def preview(itinerary_id: str, request: SavedPreviewRequest, session: Database) -> Plan:
    try:
        return itinerary.preview_saved(session, itinerary_id, request.revision, request.camp_changes)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except itinerary.ItineraryConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.patch("/{itinerary_id}")
def update(itinerary_id: str, request: ItineraryUpdate, session: Database) -> SavedItinerary:
    try:
        return itinerary.update(session, itinerary_id, request)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except itinerary.ItineraryConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/{itinerary_id}/reroute")
def preview_reroute(itinerary_id: str, request: SavedRerouteRequest, session: Database) -> list[Plan]:
    try:
        return itinerary.preview_reroute(session, itinerary_id, request.revision, request.section)
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except itinerary.ItineraryConflict as error:
        raise HTTPException(409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
