from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.schemas import FeedbackStatus, ReviewDecision, ReviewEntry, RouteFeedbackReceipt, RouteFeedbackRequest
from app.services.feedback import ReviewConflict, list_for_review, record, review
from .dependencies import Account, Database, require_admin, same_origin

router = APIRouter(prefix="/api/route-feedback", tags=["feedback"], dependencies=[Depends(same_origin)])


@router.get("/review", dependencies=[Depends(require_admin)])
def review_list(
    session: Database, response: Response, status: FeedbackStatus = "pending",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ReviewEntry]:
    response.headers["Cache-Control"] = "no-store"
    return list_for_review(session, status, offset)


@router.post("/review/{report_id}", dependencies=[Depends(require_admin)])
def submit_review(report_id: str, decision: ReviewDecision, session: Database, response: Response) -> ReviewEntry:
    response.headers["Cache-Control"] = "no-store"
    try:
        return review(session, report_id, decision)
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except ReviewConflict as error:
        raise HTTPException(409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error


@router.post("", status_code=201)
def report(request: RouteFeedbackRequest, session: Database, account: Account) -> RouteFeedbackReceipt:
    try:
        return record(session, account.id, request)
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
