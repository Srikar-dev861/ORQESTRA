"""Encryption for retrievable tenant secrets. Keys live only in the SECRETS_KEYS env var."""
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet

from .config import get_settings


@lru_cache
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in get_settings().secrets_keys.split(",") if k.strip()]
    if not keys:
        raise RuntimeError("SECRETS_KEYS is empty")
    return MultiFernet([Fernet(k) for k in keys])


def encrypt(value: str) -> bytes:
    return _fernet().encrypt(value.encode())


def decrypt(token: bytes) -> str:
    return _fernet().decrypt(bytes(token)).decode()


def rotate(token: bytes) -> bytes:
    """Re-encrypt under the newest key (used by the re-encrypt command)."""
    return _fernet().rotate(bytes(token))
