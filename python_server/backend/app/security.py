import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException, Request
from pwdlib import PasswordHash
from redis import Redis, RedisError
from sqlalchemy import select

from .config import settings
from .models import AuthSession, User, now

passwords = PasswordHash.recommended()
DUMMY_HASH = passwords.hash(secrets.token_urlsafe(32))
COOKIE = "ets_session"


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def check_origin(request: Request):
    if request.headers.get("origin", "").rstrip("/") != settings().public_origin.rstrip("/"):
        raise HTTPException(403, "Недопустимый источник запроса")


def login_limit(username: str, address: str):
    client = Redis.from_url(settings().redis_url, socket_timeout=2)
    try:
        for value, limit in [("account:" + username, 10), ("address:" + address, 100)]:
            key = "ets:login:" + token_hash(value)
            # Atomic expiration: a worker crash cannot leave a permanent lockout.
            attempts = client.eval(
                "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n",
                1,
                key,
            )
            if attempts > limit:
                raise HTTPException(429, "Слишком много попыток. Повторите через минуту.")
    except RedisError:
        raise HTTPException(503, "Сервис входа временно недоступен") from None
    finally:
        client.close()


def create_session(db, user):
    token = secrets.token_urlsafe(48)
    session = AuthSession(
        token_hash=token_hash(token),
        user_id=user.id,
        csrf=secrets.token_urlsafe(32),
        expires_at=now() + timedelta(hours=settings().session_hours),
    )
    db.add(session)
    return token, session


def authenticate(db, token):
    if not token:
        raise HTTPException(401, "Требуется вход")
    session = db.scalar(
        select(AuthSession).where(AuthSession.token_hash == token_hash(token), AuthSession.expires_at > now())
    )
    user = db.get(User, session.user_id) if session else None
    if not user or not user.active:
        raise HTTPException(401, "Сессия завершена. Войдите снова.")
    return user, session


def current_user(request, db):
    user, session = authenticate(db, request.cookies.get(COOKIE))
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request)
        if not secrets.compare_digest(
            request.headers.get("x-csrf-token", "").encode(), session.csrf.encode()
        ):
            raise HTTPException(403, "Обновите страницу и повторите действие")
    return user, session
