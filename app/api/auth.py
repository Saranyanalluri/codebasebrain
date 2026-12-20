"""Password hashing and signed HMAC-SHA256 bearer token helpers."""

import base64
import hashlib
import hmac
import json
import secrets
import time
from uuid import UUID

from app.api.errors import ApiProblem


PBKDF2_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${base64.urlsafe_b64encode(salt).decode('ascii')}${base64.urlsafe_b64encode(digest).decode('ascii')}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash:
        return False
    try:
        scheme, iter_str, salt_b64, digest_b64 = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def create_access_token(user_id: UUID, username: str, secret: str, ttl_seconds: int) -> str:
    payload = {
        "sub": str(user_id),
        "username": username,
        "exp": int(time.time()) + ttl_seconds,
    }
    encoded_payload = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{_b64url_encode(signature)}"


def decode_access_token(token: str, secret: str) -> tuple[UUID, str]:
    try:
        encoded_payload, encoded_sig = token.split(".", 1)
        expected_sig = hmac.new(secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256).digest()
        actual_sig = _b64url_decode(encoded_sig)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise ValueError("Invalid token signature")
        payload = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
        if int(payload["exp"]) < int(time.time()):
            raise ApiProblem(401, "token_expired", "Authentication token has expired.")
        return UUID(payload["sub"]), str(payload["username"])
    except ApiProblem:
        raise
    except Exception as exc:
        raise ApiProblem(401, "invalid_token", "Invalid authentication token.") from exc
