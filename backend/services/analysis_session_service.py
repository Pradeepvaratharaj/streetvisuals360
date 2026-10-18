"""Signed browser sessions for privileged urban-asset batch operations."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from fastapi import HTTPException, Request

from database import get_database_connection


LOGGER = logging.getLogger("streetvisuals.analysis_security")
COOKIE_NAME = "sv360_analysis_session"
CSRF_HEADER = "X-SV360-CSRF-Token"
TRUE_VALUES = {"1", "true", "yes", "on"}
_EPHEMERAL_SECRET = secrets.token_bytes(32)


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True)
class AnalysisSessionSettings:
    secret: bytes
    local_bootstrap_enabled: bool
    cookie_secure: bool
    lifetime_seconds: int
    allowed_origins: frozenset[str]
    rate_limit_requests: int
    rate_limit_window_seconds: int
    per_user_concurrency: int

    @classmethod
    def from_environment(cls) -> "AnalysisSessionSettings":
        configured = os.getenv("AI_ANALYSIS_SESSION_SECRET", "").encode("utf-8")
        lifetime = int(os.getenv("AI_ANALYSIS_SESSION_LIFETIME_SECONDS", "28800"))
        rate_requests = int(os.getenv("AI_ANALYSIS_RATE_LIMIT_REQUESTS", "10"))
        rate_window = int(os.getenv("AI_ANALYSIS_RATE_LIMIT_WINDOW_SECONDS", "60"))
        concurrency = int(os.getenv("AI_ANALYSIS_PER_USER_CONCURRENCY", "1"))
        if lifetime <= 0 or rate_requests <= 0 or rate_window <= 0 or concurrency <= 0:
            raise ValueError("Analysis session limits must be positive")
        origins = frozenset(
            item.strip()
            for item in os.getenv(
                "AI_ANALYSIS_ALLOWED_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173",
            ).split(",")
            if item.strip()
        )
        return cls(
            secret=configured or _EPHEMERAL_SECRET,
            local_bootstrap_enabled=os.getenv(
                "AI_ANALYSIS_LOCAL_SESSION_ENABLED", "false"
            ).strip().lower() in TRUE_VALUES,
            cookie_secure=os.getenv(
                "AI_ANALYSIS_SESSION_COOKIE_SECURE", "true"
            ).strip().lower() in TRUE_VALUES,
            lifetime_seconds=lifetime,
            allowed_origins=origins,
            rate_limit_requests=rate_requests,
            rate_limit_window_seconds=rate_window,
            per_user_concurrency=concurrency,
        )


@dataclass(frozen=True)
class AnalysisSession:
    session_id: str
    user_id: str
    csrf_token: str
    expires_at: int


def issue_analysis_session(user_id: str, settings: AnalysisSessionSettings) -> tuple[str, AnalysisSession]:
    now = int(time.time())
    session = AnalysisSession(
        session_id=secrets.token_urlsafe(18),
        user_id=user_id,
        csrf_token=secrets.token_urlsafe(24),
        expires_at=now + settings.lifetime_seconds,
    )
    payload = _b64encode(json.dumps({
        "aud": "streetvisuals-analysis",
        "sid": session.session_id,
        "sub": session.user_id,
        "csrf": session.csrf_token,
        "iat": now,
        "exp": session.expires_at,
    }, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = _b64encode(hmac.new(settings.secret, payload.encode("ascii"), hashlib.sha256).digest())
    return f"{payload}.{signature}", session


def verify_analysis_session(token: str, settings: AnalysisSessionSettings) -> AnalysisSession:
    try:
        payload, signature = token.split(".", 1)
        expected = _b64encode(hmac.new(settings.secret, payload.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        claims = json.loads(_b64decode(payload))
        if claims.get("aud") != "streetvisuals-analysis" or int(claims["exp"]) <= int(time.time()):
            raise ValueError("invalid claims")
        return AnalysisSession(
            session_id=str(claims["sid"]),
            user_id=str(claims["sub"]),
            csrf_token=str(claims["csrf"]),
            expires_at=int(claims["exp"]),
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        LOGGER.warning("event=session_rejected reason=invalid_or_expired")
        raise HTTPException(status_code=401, detail="Analysis session is invalid or expired") from error


def require_analysis_session(request: Request) -> AnalysisSession:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        LOGGER.warning("event=session_rejected reason=missing_cookie")
        raise HTTPException(status_code=401, detail="An authenticated analysis session is required")
    return verify_analysis_session(token, AnalysisSessionSettings.from_environment())


def require_csrf(request: Request, session: AnalysisSession) -> None:
    supplied = request.headers.get(CSRF_HEADER, "")
    if not supplied or not hmac.compare_digest(supplied, session.csrf_token):
        audit_analysis_event("csrf_rejected", session, reason="missing_or_mismatch")
        raise HTTPException(status_code=403, detail="CSRF validation failed")


class AnalysisMutationLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[str, deque[float]] = defaultdict(deque)
        self._active: dict[str, int] = defaultdict(int)

    @contextmanager
    def acquire(self, session: AnalysisSession, settings: AnalysisSessionSettings) -> Iterator[None]:
        now = time.monotonic()
        with self._lock:
            requests = self._requests[session.user_id]
            while requests and requests[0] <= now - settings.rate_limit_window_seconds:
                requests.popleft()
            if len(requests) >= settings.rate_limit_requests:
                audit_analysis_event("mutation_rejected", session, reason="rate_limit")
                raise HTTPException(status_code=429, detail="Analysis request rate limit exceeded")
            if self._active[session.user_id] >= settings.per_user_concurrency:
                audit_analysis_event("mutation_rejected", session, reason="concurrency_limit")
                raise HTTPException(status_code=429, detail="Another analysis operation is already in progress")
            requests.append(now)
            self._active[session.user_id] += 1
        try:
            yield
        finally:
            with self._lock:
                self._active[session.user_id] -= 1


MUTATION_LIMITER = AnalysisMutationLimiter()


def audit_analysis_event(event: str, session: AnalysisSession, **fields: object) -> None:
    safe_fields = " ".join(f"{key}={value}" for key, value in sorted(fields.items()))
    LOGGER.info("event=%s user_id=%s session_id=%s %s", event, session.user_id, session.session_id, safe_fields)


def claim_analysis_run_access(run_id: int, session: AnalysisSession) -> None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT processing_metadata->>'requested_by_user_id' FROM analysis_runs WHERE run_id=%s FOR UPDATE",
                (run_id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Street analysis batch was not found")
            owner = row[0]
            if owner and owner != session.user_id:
                raise HTTPException(status_code=403, detail="This analysis batch belongs to another user")
            cursor.execute(
                """
                UPDATE analysis_runs
                SET processing_metadata=processing_metadata || jsonb_build_object(
                        'requested_by_user_id', %s::text,
                        'authentication_method', 'signed_session'
                    ),
                    updated_at=NOW()
                WHERE run_id=%s
                """,
                (session.user_id, run_id),
            )


def require_analysis_run_access(run_id: int, session: AnalysisSession) -> None:
    with get_database_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT processing_metadata->>'requested_by_user_id' FROM analysis_runs WHERE run_id=%s",
                (run_id,),
            )
            row = cursor.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Street analysis batch was not found")
    if row[0] != session.user_id:
        raise HTTPException(status_code=403, detail="This analysis batch is not available to the current user")
