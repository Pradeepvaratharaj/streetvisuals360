"""Transactional quota accounting for authorized imagery retrievals.

The service deliberately does not retrieve imagery.  It reserves capacity before
an adapter is called and records the outcome afterwards.  ``uncertain`` requests
continue to hold reserved capacity until an explicit, evidence-based resolution.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from database import get_database_connection


ConnectionFactory = Callable[[], Any]
RETRIEVAL_STATUSES = frozenset({"reserved", "consumed", "released", "uncertain"})


class ImageryQuotaError(RuntimeError):
    """Base error for quota registration and retrieval accounting."""


class ImageryQuotaNotFoundError(ImageryQuotaError):
    pass


class ImageryQuotaConflictError(ImageryQuotaError):
    pass


class ImageryQuotaExpiredError(ImageryQuotaError):
    pass


class ImageryQuotaExhaustedError(ImageryQuotaError):
    pass


class ImageryRetrievalNotFoundError(ImageryQuotaError):
    pass


class ImageryRetrievalStateError(ImageryQuotaError):
    pass


class ImageryPhysicalDuplicateError(ImageryQuotaError):
    pass


class ImageryRetrievalReleaseError(ImageryQuotaError):
    pass


@dataclass(frozen=True)
class ImageryQuotaStatus:
    quota_id: int
    source_provider: str
    authorization_reference: str
    maximum_image_count: int
    reserved_requests: int
    consumed_requests: int
    remaining_capacity: int
    authorization_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ImageryRetrieval:
    retrieval_id: int
    idempotency_key: str
    quota_id: int
    analysis_job_id: int | None
    source_image_identifier: str
    view_identifier: str
    retrieval_status: str
    reserved_at: datetime
    completed_at: datetime | None
    failure_reason_code: str | None
    created_at: datetime
    updated_at: datetime


QUOTA_COLUMNS = """
    quota_id, source_provider, authorization_reference, maximum_image_count,
    reserved_requests, consumed_requests,
    maximum_image_count - reserved_requests - consumed_requests AS remaining_capacity,
    authorization_expires_at, created_at, updated_at
"""

RETRIEVAL_COLUMNS = """
    retrieval_id, idempotency_key, quota_id, analysis_job_id,
    source_image_identifier, view_identifier, retrieval_status, reserved_at,
    completed_at, failure_reason_code, created_at, updated_at
"""


def _required(value: str, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} is required")
    return normalized


def _provider(value: str) -> str:
    return _required(value, "source_provider").lower()


def _quota_from_row(row: tuple[Any, ...]) -> ImageryQuotaStatus:
    return ImageryQuotaStatus(*row)


def _retrieval_from_row(row: tuple[Any, ...]) -> ImageryRetrieval:
    retrieval = ImageryRetrieval(*row)
    if retrieval.retrieval_status not in RETRIEVAL_STATUSES:
        raise ImageryRetrievalStateError(
            f"Unsupported retrieval state: {retrieval.retrieval_status}"
        )
    return retrieval


def build_retrieval_idempotency_key(
    source_provider: str,
    authorization_reference: str,
    panorama_id: str,
    view_identifier: str,
) -> str:
    """Return the stable key used by the ledger's per-quota uniqueness rule."""
    identity = {
        "authorization_reference": _required(
            authorization_reference, "authorization_reference"
        ),
        "panorama_id": _required(panorama_id, "panorama_id"),
        "source_provider": _provider(source_provider),
        "view_identifier": _required(view_identifier, "view_identifier"),
    }
    canonical = json.dumps(
        identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def register_authorization_quota(
    source_provider: str,
    authorization_reference: str,
    maximum_image_count: int,
    authorization_expires_at: datetime | None,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> tuple[ImageryQuotaStatus, bool]:
    """Register an immutable quota definition or return its exact existing match."""
    provider = _provider(source_provider)
    reference = _required(authorization_reference, "authorization_reference")
    if (
        isinstance(maximum_image_count, bool)
        or not isinstance(maximum_image_count, int)
        or maximum_image_count <= 0
    ):
        raise ValueError("maximum_image_count must be greater than zero")
    if authorization_expires_at is not None and authorization_expires_at.tzinfo is None:
        raise ValueError("authorization_expires_at must include a timezone")

    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO imagery_authorization_quotas (
                    source_provider, authorization_reference,
                    maximum_image_count, authorization_expires_at
                ) VALUES (%s, %s, %s, %s)
                ON CONFLICT (source_provider, authorization_reference) DO NOTHING
                RETURNING {QUOTA_COLUMNS}
                """,
                (provider, reference, maximum_image_count, authorization_expires_at),
            )
            row = cursor.fetchone()
            if row is not None:
                return _quota_from_row(row), True

            cursor.execute(
                f"""
                SELECT {QUOTA_COLUMNS}
                FROM imagery_authorization_quotas
                WHERE source_provider = %s AND authorization_reference = %s
                FOR UPDATE
                """,
                (provider, reference),
            )
            row = cursor.fetchone()
            if row is None:
                raise ImageryQuotaError("Quota registration could not be retrieved")
            quota = _quota_from_row(row)
            if (
                quota.maximum_image_count != maximum_image_count
                or quota.authorization_expires_at != authorization_expires_at
            ):
                raise ImageryQuotaConflictError(
                    "A conflicting quota definition already exists for this authorization"
                )
            return quota, False


def increase_authorization_quota(
    source_provider: str,
    authorization_reference: str,
    maximum_image_count: int,
    authorization_expires_at: datetime | None,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> ImageryQuotaStatus:
    """Increase a persisted cap to a newly documented authorization limit."""
    provider = _provider(source_provider)
    reference = _required(authorization_reference, "authorization_reference")
    if (
        isinstance(maximum_image_count, bool)
        or not isinstance(maximum_image_count, int)
        or maximum_image_count <= 0
    ):
        raise ValueError("maximum_image_count must be greater than zero")
    if authorization_expires_at is not None and authorization_expires_at.tzinfo is None:
        raise ValueError("authorization_expires_at must include a timezone")

    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {QUOTA_COLUMNS}
                FROM imagery_authorization_quotas
                WHERE source_provider=%s AND authorization_reference=%s
                FOR UPDATE
                """,
                (provider, reference),
            )
            row = cursor.fetchone()
            if row is None:
                raise ImageryQuotaNotFoundError("Imagery authorization quota was not found")
            quota = _quota_from_row(row)
            if quota.authorization_expires_at != authorization_expires_at:
                raise ImageryQuotaConflictError(
                    "The persisted quota expiry does not match the authorization"
                )
            if maximum_image_count < quota.maximum_image_count:
                raise ImageryQuotaConflictError(
                    "An authorization update cannot reduce the persisted quota"
                )
            if maximum_image_count == quota.maximum_image_count:
                return quota
            if maximum_image_count < quota.reserved_requests + quota.consumed_requests:
                raise ImageryQuotaExhaustedError(
                    "The updated authorization cap is below already-accounted requests"
                )
            cursor.execute(
                f"""
                UPDATE imagery_authorization_quotas
                SET maximum_image_count=%s,updated_at=NOW()
                WHERE quota_id=%s
                RETURNING {QUOTA_COLUMNS}
                """,
                (maximum_image_count, quota.quota_id),
            )
            row = cursor.fetchone()
            if row is None:
                raise ImageryQuotaError("The increased quota could not be retrieved")
            return _quota_from_row(row)


def get_quota_status(
    source_provider: str,
    authorization_reference: str,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> ImageryQuotaStatus:
    provider = _provider(source_provider)
    reference = _required(authorization_reference, "authorization_reference")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {QUOTA_COLUMNS}
                FROM imagery_authorization_quotas
                WHERE source_provider = %s AND authorization_reference = %s
                """,
                (provider, reference),
            )
            row = cursor.fetchone()
    if row is None:
        raise ImageryQuotaNotFoundError("Imagery authorization quota was not found")
    return _quota_from_row(row)


def reserve_image_request(
    source_provider: str,
    authorization_reference: str,
    panorama_id: str,
    view_identifier: str,
    *,
    analysis_job_id: int | None = None,
    require_fresh_physical_view: bool = False,
    require_fresh_panorama: bool = False,
    connection_factory: ConnectionFactory = get_database_connection,
) -> tuple[ImageryRetrieval, bool]:
    """Atomically reserve one slot, returning duplicates without consuming another."""
    provider = _provider(source_provider)
    reference = _required(authorization_reference, "authorization_reference")
    source_identifier = _required(panorama_id, "panorama_id")
    view = _required(view_identifier, "view_identifier")
    if analysis_job_id is not None and analysis_job_id <= 0:
        raise ValueError("analysis_job_id must be greater than zero")
    if (require_fresh_physical_view or require_fresh_panorama) and analysis_job_id is None:
        raise ValueError("A fresh physical view requires an analysis job")
    key = build_retrieval_idempotency_key(provider, reference, source_identifier, view)

    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"imagery-physical:{provider}:{source_identifier}",),
            )
            cursor.execute(
                """
                SELECT quota_id, authorization_expires_at,
                       authorization_expires_at IS NOT NULL
                           AND authorization_expires_at <= NOW() AS is_expired
                FROM imagery_authorization_quotas
                WHERE source_provider = %s AND authorization_reference = %s
                FOR UPDATE
                """,
                (provider, reference),
            )
            quota_row = cursor.fetchone()
            if quota_row is None:
                raise ImageryQuotaNotFoundError(
                    "Imagery authorization quota was not found"
                )
            quota_id, _expires_at, is_expired = quota_row

            cursor.execute(
                f"""
                SELECT {RETRIEVAL_COLUMNS}
                FROM imagery_retrieval_ledger
                WHERE quota_id = %s AND idempotency_key = %s
                """,
                (quota_id, key),
            )
            existing = cursor.fetchone()
            if existing is not None:
                return _retrieval_from_row(existing), False
            if is_expired:
                raise ImageryQuotaExpiredError("Imagery authorization has expired")

            if require_fresh_panorama:
                cursor.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM imagery_retrieval_ledger ledger
                        JOIN imagery_authorization_quotas quota USING (quota_id)
                        WHERE quota.source_provider=%s
                          AND ledger.source_image_identifier=%s
                    ) OR EXISTS (
                        SELECT 1 FROM urban_asset_analysis_jobs prior
                        WHERE prior.source_provider=%s
                          AND prior.source_image_identifier=%s
                          AND prior.job_id<>%s AND prior.status='completed'
                    )
                    """,
                    (provider, source_identifier, provider, source_identifier, analysis_job_id),
                )
                if cursor.fetchone()[0]:
                    raise ImageryPhysicalDuplicateError(
                        "Panorama was already requested or observed"
                    )

            if require_fresh_physical_view:
                cursor.execute(
                    """
                    SELECT heading, pitch, field_of_view,
                           source_metadata->'requested_size'->>'width',
                           source_metadata->'requested_size'->>'height'
                    FROM urban_asset_analysis_jobs
                    WHERE job_id = %s AND source_provider = %s
                      AND source_image_identifier = %s AND view_identifier = %s
                    """,
                    (analysis_job_id, provider, source_identifier, view),
                )
                physical_view = cursor.fetchone()
                if physical_view is None or any(value is None for value in physical_view):
                    raise ImageryQuotaError("Fresh physical view identity is unavailable")
                heading, pitch, field_of_view, width, height = physical_view
                cursor.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM imagery_retrieval_ledger ledger
                        JOIN imagery_authorization_quotas quota USING (quota_id)
                        LEFT JOIN urban_asset_analysis_jobs prior
                          ON prior.job_id = ledger.analysis_job_id
                        WHERE quota.source_provider = %s
                          AND ledger.source_image_identifier = %s
                          AND ledger.retrieval_status <> 'released'
                          AND (
                            prior.job_id IS NULL OR (
                              prior.heading = %s AND prior.pitch = %s
                              AND prior.field_of_view = %s
                              AND (
                                prior.source_metadata->'requested_size'->>'width' IS NULL
                                OR prior.source_metadata->'requested_size'->>'height' IS NULL
                                OR (
                                  prior.source_metadata->'requested_size'->>'width' = %s
                                  AND prior.source_metadata->'requested_size'->>'height' = %s
                                )
                              )
                            )
                          )
                    )
                    """,
                    (provider, source_identifier, heading, pitch, field_of_view, width, height),
                )
                if cursor.fetchone()[0]:
                    raise ImageryPhysicalDuplicateError(
                        "Physical view was already requested or has an unresolved reservation"
                    )

            cursor.execute(
                f"""
                INSERT INTO imagery_retrieval_ledger (
                    idempotency_key, quota_id, analysis_job_id,
                    source_image_identifier, view_identifier
                ) VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (quota_id, idempotency_key) DO NOTHING
                RETURNING {RETRIEVAL_COLUMNS}
                """,
                (key, quota_id, analysis_job_id, source_identifier, view),
            )
            reservation_row = cursor.fetchone()
            if reservation_row is None:
                cursor.execute(
                    f"""
                    SELECT {RETRIEVAL_COLUMNS}
                    FROM imagery_retrieval_ledger
                    WHERE quota_id = %s AND idempotency_key = %s
                    """,
                    (quota_id, key),
                )
                duplicate = cursor.fetchone()
                if duplicate is None:
                    raise ImageryQuotaError("Reservation could not be created or retrieved")
                return _retrieval_from_row(duplicate), False

            cursor.execute(
                """
                UPDATE imagery_authorization_quotas
                SET reserved_requests = reserved_requests + 1,
                    updated_at = NOW()
                WHERE quota_id = %s
                  AND (authorization_expires_at IS NULL
                       OR authorization_expires_at > NOW())
                  AND reserved_requests + consumed_requests < maximum_image_count
                RETURNING quota_id
                """,
                (quota_id,),
            )
            if cursor.fetchone() is None:
                # Raising inside the connection context rolls back the ledger insert.
                cursor.execute(
                    """
                    SELECT authorization_expires_at IS NOT NULL
                           AND authorization_expires_at <= NOW()
                    FROM imagery_authorization_quotas
                    WHERE quota_id = %s
                    """,
                    (quota_id,),
                )
                expiry_state = cursor.fetchone()
                if expiry_state is not None and expiry_state[0]:
                    raise ImageryQuotaExpiredError("Imagery authorization has expired")
                raise ImageryQuotaExhaustedError(
                    "Imagery authorization quota has no remaining capacity"
                )
            return _retrieval_from_row(reservation_row), True


def _lock_retrieval(cursor, retrieval_id: int) -> ImageryRetrieval:
    if retrieval_id <= 0:
        raise ValueError("retrieval_id must be greater than zero")
    cursor.execute(
        "SELECT quota_id FROM imagery_retrieval_ledger WHERE retrieval_id = %s",
        (retrieval_id,),
    )
    quota_row = cursor.fetchone()
    if quota_row is None:
        raise ImageryRetrievalNotFoundError("Imagery retrieval was not found")
    # All lifecycle operations lock in quota-then-ledger order to avoid deadlocks.
    cursor.execute(
        "SELECT quota_id FROM imagery_authorization_quotas WHERE quota_id = %s FOR UPDATE",
        (quota_row[0],),
    )
    if cursor.fetchone() is None:
        raise ImageryQuotaNotFoundError("Imagery authorization quota was not found")
    cursor.execute(
        f"""
        SELECT {RETRIEVAL_COLUMNS}
        FROM imagery_retrieval_ledger
        WHERE retrieval_id = %s
        FOR UPDATE
        """,
        (retrieval_id,),
    )
    row = cursor.fetchone()
    if row is None:
        raise ImageryRetrievalNotFoundError("Imagery retrieval was not found")
    return _retrieval_from_row(row)


def mark_retrieval_consumed(
    retrieval_id: int,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> ImageryRetrieval:
    """Finalize a successful request; repeated finalization is idempotent."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            retrieval = _lock_retrieval(cursor, retrieval_id)
            if retrieval.retrieval_status == "consumed":
                return retrieval
            if retrieval.retrieval_status not in {"reserved", "uncertain"}:
                raise ImageryRetrievalStateError(
                    f"Cannot consume a {retrieval.retrieval_status} retrieval"
                )
            cursor.execute(
                """
                UPDATE imagery_authorization_quotas
                SET reserved_requests = reserved_requests - 1,
                    consumed_requests = consumed_requests + 1,
                    updated_at = NOW()
                WHERE quota_id = %s AND reserved_requests > 0
                RETURNING quota_id
                """,
                (retrieval.quota_id,),
            )
            if cursor.fetchone() is None:
                raise ImageryQuotaError("Reserved quota accounting is inconsistent")
            cursor.execute(
                f"""
                UPDATE imagery_retrieval_ledger
                SET retrieval_status = 'consumed',
                    completed_at = COALESCE(completed_at, NOW()),
                    failure_reason_code = NULL,
                    updated_at = NOW()
                WHERE retrieval_id = %s
                RETURNING {RETRIEVAL_COLUMNS}
                """,
                (retrieval_id,),
            )
            return _retrieval_from_row(cursor.fetchone())


def release_retrieval(
    retrieval_id: int,
    reason_code: str,
    *,
    request_not_sent_confirmed: bool = False,
    connection_factory: ConnectionFactory = get_database_connection,
) -> ImageryRetrieval:
    """Refund a slot only after the caller explicitly proves no request was sent."""
    reason = _required(reason_code, "reason_code")
    if not request_not_sent_confirmed:
        raise ImageryRetrievalReleaseError(
            "Release requires proof that no provider request was sent"
        )
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            retrieval = _lock_retrieval(cursor, retrieval_id)
            if retrieval.retrieval_status == "released":
                return retrieval
            if retrieval.retrieval_status not in {"reserved", "uncertain"}:
                raise ImageryRetrievalStateError(
                    f"Cannot release a {retrieval.retrieval_status} retrieval"
                )
            cursor.execute(
                """
                UPDATE imagery_authorization_quotas
                SET reserved_requests = reserved_requests - 1,
                    updated_at = NOW()
                WHERE quota_id = %s AND reserved_requests > 0
                RETURNING quota_id
                """,
                (retrieval.quota_id,),
            )
            if cursor.fetchone() is None:
                raise ImageryQuotaError("Reserved quota accounting is inconsistent")
            cursor.execute(
                f"""
                UPDATE imagery_retrieval_ledger
                SET retrieval_status = 'released', completed_at = NOW(),
                    failure_reason_code = %s, updated_at = NOW()
                WHERE retrieval_id = %s
                RETURNING {RETRIEVAL_COLUMNS}
                """,
                (reason, retrieval_id),
            )
            return _retrieval_from_row(cursor.fetchone())


def mark_retrieval_uncertain(
    retrieval_id: int,
    reason_code: str,
    *,
    connection_factory: ConnectionFactory = get_database_connection,
) -> ImageryRetrieval:
    """Record an ambiguous outcome without releasing its reserved capacity."""
    reason = _required(reason_code, "reason_code")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            retrieval = _lock_retrieval(cursor, retrieval_id)
            if retrieval.retrieval_status == "uncertain":
                return retrieval
            if retrieval.retrieval_status != "reserved":
                raise ImageryRetrievalStateError(
                    f"Cannot mark a {retrieval.retrieval_status} retrieval uncertain"
                )
            cursor.execute(
                f"""
                UPDATE imagery_retrieval_ledger
                SET retrieval_status = 'uncertain', completed_at = NOW(),
                    failure_reason_code = %s, updated_at = NOW()
                WHERE retrieval_id = %s
                RETURNING {RETRIEVAL_COLUMNS}
                """,
                (reason, retrieval_id),
            )
            return _retrieval_from_row(cursor.fetchone())


def list_unresolved_retrievals(
    *,
    quota_id: int | None = None,
    older_than: datetime | None = None,
    limit: int = 100,
    connection_factory: ConnectionFactory = get_database_connection,
) -> list[ImageryRetrieval]:
    """List crash-recovery candidates without changing state or counters."""
    if quota_id is not None and quota_id <= 0:
        raise ValueError("quota_id must be greater than zero")
    if older_than is not None and older_than.tzinfo is None:
        raise ValueError("older_than must include a timezone")
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT {RETRIEVAL_COLUMNS}
                FROM imagery_retrieval_ledger
                WHERE retrieval_status IN ('reserved', 'uncertain')
                  AND (%s::bigint IS NULL OR quota_id = %s)
                  AND (%s::timestamptz IS NULL OR reserved_at <= %s)
                ORDER BY reserved_at, retrieval_id
                LIMIT %s
                """,
                (quota_id, quota_id, older_than, older_than, limit),
            )
            rows = cursor.fetchall()
    return [_retrieval_from_row(row) for row in rows]
