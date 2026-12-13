from collections import OrderedDict
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.persistence.models import AccountRow
from app.services import accounts
from .dependencies import Database, OptionalAccount, same_origin

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(same_origin)])


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=1, max_length=128)


class AccountView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    username: str
    role: Literal["user", "admin"]


class AuthAttempts:
    def __init__(self):
        self._lock = Lock()
        self._windows = OrderedDict()

    def consume(self, address: str) -> None:
        now = monotonic()
        with self._lock:
            start, count = self._windows.get(address, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            if count >= 12:
                raise HTTPException(429, "登录或注册尝试过多，请稍后再试。", headers={"Retry-After": "60"})
            self._windows[address] = (start, count + 1)
            self._windows.move_to_end(address)
            if len(self._windows) > 2048:
                self._windows.popitem(last=False)


def rate_limit(request: Request) -> None:
    address = request.client.host if request.client else "unknown"
    request.app.state.auth_attempts.consume(address)


def set_session(session: Database, request: Request, response: Response, account: AccountRow) -> AccountView:
    token = accounts.start_session(session, account, request.cookies.get(accounts.SESSION_COOKIE))
    view = AccountView.model_validate(account)
    session.commit()
    response.set_cookie(
        accounts.SESSION_COOKIE, token, max_age=accounts.SESSION_SECONDS, httponly=True, samesite="lax",
        secure=request.app.state.secure_cookies or request.url.scheme == "https",
    )
    return view


@router.post("/register", status_code=201, dependencies=[Depends(rate_limit)])
def register(body: Credentials, request: Request, response: Response, session: Database) -> AccountView:
    password = body.password.get_secret_value()
    if len(password) < 12:
        raise HTTPException(422, "密码至少需要 12 个字符。")
    account = accounts.register(session, body.username.lower(), password)
    if account is None:
        raise HTTPException(409, "该用户名不可用。")
    return set_session(session, request, response, account)


@router.post("/login", dependencies=[Depends(rate_limit)])
def login(body: Credentials, request: Request, response: Response, session: Database) -> AccountView:
    account = accounts.authenticate(session, body.username.lower(), body.password.get_secret_value())
    if account is None:
        raise HTTPException(401, "用户名或密码错误。")
    return set_session(session, request, response, account)


@router.get("/me")
def me(account: OptionalAccount) -> AccountView | None:
    return AccountView.model_validate(account) if account else None


@router.post("/logout", status_code=204)
def logout(request: Request, session: Database) -> Response:
    accounts.revoke_session(session, request.cookies.get(accounts.SESSION_COOKIE))
    session.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        accounts.SESSION_COOKIE, httponly=True, samesite="lax",
        secure=request.app.state.secure_cookies or request.url.scheme == "https",
    )
    return response
