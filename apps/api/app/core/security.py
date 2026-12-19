import datetime as dt
import hashlib
import hmac
import secrets
import uuid

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError

from .config import get_settings

_ph = PasswordHasher()
# Used to keep login timing the same when the user does not exist.
_DUMMY_HASH = _ph.hash("not-a-real-password")


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    try:
        return _ph.verify(hashed or _DUMMY_HASH, pw) and hashed is not None
    except (VerifyMismatchError, InvalidHashError):
        return False


def issue_token(*, sub: uuid.UUID, aud: str, tenant_id: uuid.UUID | None = None, role: str | None = None) -> str:
    s = get_settings()
    now = dt.datetime.now(dt.UTC)
    claims = {"sub": str(sub), "aud": aud, "iat": now, "exp": now + dt.timedelta(hours=s.jwt_ttl_hours)}
    if tenant_id:
        claims["tid"] = str(tenant_id)
    if role:
        claims["role"] = role
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def decode_token(token: str, aud: str) -> dict:
    return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"], audience=aud)


def new_token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)


def sign_payload(secret: str, ts: int, body: bytes) -> str:
    return hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()
