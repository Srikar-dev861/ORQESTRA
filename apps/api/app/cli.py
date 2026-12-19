"""Small admin commands: `python -m app.cli create-platform-admin EMAIL PASSWORD`, `python -m app.cli reencrypt-secrets`."""
import asyncio
import sys

from sqlalchemy import create_engine, text

from .core.config import get_settings
from .core.security import hash_password


def create_platform_admin(email: str, password: str) -> None:
    eng = create_engine(get_settings().database_url_migrator)
    with eng.begin() as c:
        c.execute(text("INSERT INTO app.platform_admins (email, password_hash) VALUES (lower(:e), :h) "
                       "ON CONFLICT (lower(email)) DO UPDATE SET password_hash = excluded.password_hash"),
                  {"e": email, "h": hash_password(password)})
    print(f"platform admin {email} ready")


def reencrypt_secrets() -> None:
    """After adding a new key at the front of SECRETS_KEYS, re-encrypt every stored secret under it."""
    from .core.crypto import rotate
    eng = create_engine(get_settings().database_url_migrator)
    n = 0
    with eng.begin() as c:
        c.execute(text("SET LOCAL row_security = off"))  # migrator owns the tables; FORCE RLS needs this off
        rows = c.execute(text("SELECT id, value_enc, previous_value_enc FROM app.tenant_secrets")).all()
        for r in rows:
            c.execute(text("UPDATE app.tenant_secrets SET value_enc = :v, previous_value_enc = :p WHERE id = :id"),
                      {"id": r.id, "v": rotate(r.value_enc) if r.value_enc else None,
                       "p": rotate(r.previous_value_enc) if r.previous_value_enc else None})
            n += 1
    print(f"re-encrypted {n} secrets")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "create-platform-admin":
        create_platform_admin(sys.argv[2], sys.argv[3])
    elif cmd == "reencrypt-secrets":
        reencrypt_secrets()
    else:
        print(__doc__)
