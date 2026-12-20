"""Idempotency-Key deduplication rules for API triggers, kept free of I/O so they can be unit-tested.

The database does the race-safe part: a partial unique index on
workflow_runs (tenant_id, workflow_id, idempotency_key) WHERE idempotency_key IS NOT NULL
plus INSERT ... ON CONFLICT DO NOTHING means concurrent triggers with one key create one run.
These functions decide what to tell the caller once the insert reports a conflict.
"""
from ..core.errors import AppError
from ..core.security import sha256_hex

MAX_KEY_LENGTH = 128
FINISHED = ("succeeded", "failed", "cancelled", "paused")


def validate_key(key: str | None) -> str | None:
    """None means no deduplication. Otherwise the key must be 1 to 128 characters."""
    if key is not None and not (1 <= len(key) <= MAX_KEY_LENGTH):
        raise AppError(400, "invalid_idempotency_key", f"Idempotency-Key must be 1 to {MAX_KEY_LENGTH} characters")
    return key


def request_hash(body: bytes) -> str:
    return sha256_hex(body)


def resolve_duplicate(existing_hash: str, new_hash: str, existing_status: str) -> int:
    """A repeat of a key: same body replays the earlier run, a different body is refused with 409.

    Returns the HTTP status for the replay: 200 when the earlier run has settled, 202 while it is in flight.
    """
    if existing_hash != new_hash:
        raise AppError(409, "idempotency_conflict", "this Idempotency-Key was already used with a different body")
    return 200 if existing_status in FINISHED else 202
