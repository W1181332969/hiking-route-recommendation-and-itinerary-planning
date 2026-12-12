from fastapi import APIRouter, HTTPException

from app.schemas import RouteFeedbackReceipt, RouteFeedbackRequest
from app.services.feedback import record
from .dependencies import Database

router = APIRouter(prefix="/api/route-feedback", tags=["feedback"])


@router.post("", status_code=201)
def report(request: RouteFeedbackRequest, session: Database) -> RouteFeedbackReceipt:
    try:
        return record(session, request)
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
