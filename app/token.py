"""Stateless HMAC-SHA256 round token signing and verification.

Designed for serverless platforms (like Vercel) where in-memory session state
cannot be shared across cold starts or concurrent instances.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from app.config import TOKEN_TTL_SECONDS, get_secret_key


class InvalidRoundTokenError(ValueError):
    """Raised when a round token is malformed, expired, or fails HMAC verification."""


@dataclass(frozen=True)
class RoundPayload:
    song_id: str
    correct_option_id: str
    difficulty: str
    time_limit_sec: int
    issued_at: int
    expires_at: int


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_round_token(
    *,
    song_id: str,
    correct_option_id: str,
    difficulty: str,
    time_limit_sec: int,
    now: int | None = None,
) -> str:
    """Create a compact HMAC-SHA256 signed round token."""
    issued_at = int(time.time()) if now is None else int(now)
    payload = {
        "sid": song_id,
        "cid": correct_option_id,
        "diff": difficulty,
        "lim": time_limit_sec,
        "iat": issued_at,
        "exp": issued_at + TOKEN_TTL_SECONDS,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    signature = hmac.new(get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = _b64url_encode(signature)
    return f"{payload_b64}.{sig_b64}"


def verify_round_token(token: str, *, now: int | None = None) -> RoundPayload:
    """Verify HMAC signature and expiration, returning the decoded RoundPayload."""
    parts = token.split(".")
    if len(parts) != 2:
        raise InvalidRoundTokenError("Token format is invalid.")

    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        get_secret_key(),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()

    try:
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise InvalidRoundTokenError("Token signature encoding is invalid.") from exc

    if not hmac.compare_digest(expected_sig, provided_sig):
        raise InvalidRoundTokenError("Token signature verification failed.")

    try:
        data = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        payload = RoundPayload(
            song_id=str(data["sid"]),
            correct_option_id=str(data["cid"]),
            difficulty=str(data["diff"]),
            time_limit_sec=int(data["lim"]),
            issued_at=int(data["iat"]),
            expires_at=int(data["exp"]),
        )
    except Exception as exc:
        raise InvalidRoundTokenError("Token payload is malformed.") from exc

    current_time = int(time.time()) if now is None else int(now)
    if current_time > payload.expires_at:
        raise InvalidRoundTokenError("Round token has expired.")

    return payload
