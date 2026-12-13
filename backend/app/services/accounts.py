from hashlib import scrypt, sha256
from hmac import compare_digest
from secrets import token_bytes, token_urlsafe
from threading import BoundedSemaphore
from time import time
from uuid import uuid4

from sqlalchemy import Engine, delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.persistence.models import AccountRow, ItineraryRow, LoginSessionRow

ADMIN_USERNAME = "admin"
DEMO_ADMIN_PASSWORD = "123456"
SESSION_COOKIE = "hiking_session"
SESSION_SECONDS = 12 * 60 * 60
_hash_slots = BoundedSemaphore(2)


def _derive(password: str, salt: bytes) -> bytes:
    with _hash_slots:
        return scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2, dklen=32)


def hash_password(password: str) -> str:
    salt = token_bytes(16)
    return salt.hex() + ":" + _derive(password, salt).hex()


def _password_matches(password: str, password_hash: str | None) -> bool:
    salt, expected = password_hash.split(":") if password_hash else ("0" * 32, "0" * 64)
    return compare_digest(_derive(password, bytes.fromhex(salt)).hex(), expected)


def authenticate(session: Session, username: str, password: str) -> AccountRow | None:
    account = session.scalar(select(AccountRow).where(AccountRow.username == username))
    return account if _password_matches(password, account.password_hash if account else None) else None


def register(session: Session, username: str, password: str) -> AccountRow | None:
    if username == ADMIN_USERNAME:
        return None
    result = session.execute(insert(AccountRow).values(
        id=uuid4().hex, username=username, password_hash=hash_password(password), role="user",
    ).on_conflict_do_nothing(index_elements=["username"]).returning(AccountRow))
    return result.scalar_one_or_none()


def bootstrap_admin(engine: Engine, password: str | None) -> None:
    password = password or DEMO_ADMIN_PASSWORD
    if password != DEMO_ADMIN_PASSWORD and not 12 <= len(password) <= 128:
        raise ValueError("自定义 HIKING_ADMIN_PASSWORD 须为 12 至 128 字符。")
    with Session(engine) as session, session.begin():
        account = session.scalar(select(AccountRow).where(AccountRow.username == ADMIN_USERNAME))
        if account is None:
            session.execute(insert(AccountRow).values(
                id=uuid4().hex, username=ADMIN_USERNAME, password_hash=hash_password(password), role="admin",
            ).on_conflict_do_nothing(index_elements=["username"]))
            account = session.scalar(select(AccountRow).where(AccountRow.username == ADMIN_USERNAME))
        elif not _password_matches(password, account.password_hash):
            account.password_hash = hash_password(password)
            session.execute(delete(LoginSessionRow).where(LoginSessionRow.account_id == account.id))
        session.execute(update(ItineraryRow).where(ItineraryRow.owner_id.is_(None)).values(owner_id=account.id))


def _digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def current_account(session: Session, token: str | None) -> AccountRow | None:
    if not token:
        return None
    return session.scalar(select(AccountRow).join(LoginSessionRow, LoginSessionRow.account_id == AccountRow.id).where(
        LoginSessionRow.token_hash == _digest(token), LoginSessionRow.expires_at > int(time()),
    ))


def revoke_session(session: Session, token: str | None) -> None:
    if token:
        session.execute(delete(LoginSessionRow).where(LoginSessionRow.token_hash == _digest(token)))


def start_session(session: Session, account: AccountRow, previous: str | None) -> str:
    revoke_session(session, previous)
    now = int(time())
    session.execute(delete(LoginSessionRow).where(LoginSessionRow.expires_at <= now))
    token = token_urlsafe(32)
    session.add(LoginSessionRow(token_hash=_digest(token), account_id=account.id, expires_at=now + SESSION_SECONDS))
    return token
