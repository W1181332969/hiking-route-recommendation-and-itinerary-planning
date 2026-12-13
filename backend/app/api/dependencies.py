from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.persistence.models import AccountRow
from app.services.accounts import SESSION_COOKIE, current_account


def request_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


Database = Annotated[Session, Depends(request_session)]


def optional_account(request: Request, session: Database) -> AccountRow | None:
    return current_account(session, request.cookies.get(SESSION_COOKIE))


OptionalAccount = Annotated[AccountRow | None, Depends(optional_account)]


def require_account(account: OptionalAccount) -> AccountRow:
    if account is None:
        raise HTTPException(401, "请先登录。")
    return account


Account = Annotated[AccountRow, Depends(require_account)]


def require_admin(account: Account) -> AccountRow:
    if account.role != "admin":
        raise HTTPException(403, "只有管理员可以审核路况。")
    return account


def same_origin(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if (origin is not None and origin != expected) or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "请从项目自身页面提交请求。")
