from hmac import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from app.schemas import FeedbackStatus, ReviewDecision, ReviewEntry, RouteFeedbackReceipt, RouteFeedbackRequest
from app.services.feedback import ReviewConflict, list_for_review, record, review
from .dependencies import Database

router = APIRouter(prefix="/api/route-feedback", tags=["feedback"])


def require_reviewer(
    request: Request, authorization: Annotated[str | None, Header()] = None
) -> None:
    token = request.app.state.review_token
    if not token:
        raise HTTPException(503, "请在本地服务设置 HIKING_REVIEW_TOKEN 后启用审核。")
    if authorization is None or not compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "审核口令无效。")


@router.get("/review", dependencies=[Depends(require_reviewer)])
def review_list(
    session: Database, response: Response, status: FeedbackStatus = "pending",
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ReviewEntry]:
    response.headers["Cache-Control"] = "no-store"
    return list_for_review(session, status, offset)


@router.post("/review/{report_id}", dependencies=[Depends(require_reviewer)])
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
def report(request: RouteFeedbackRequest, session: Database) -> RouteFeedbackReceipt:
    try:
        return record(session, request)
    except LookupError as error:
        raise HTTPException(404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(422, detail=str(error)) from error
