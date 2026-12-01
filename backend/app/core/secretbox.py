"""Encrypts secrets kept in the database (such as an AI provider's API key).

The encryption key is derived from JWT_SECRET, which lives only in the server's .env file,
so a copy of the database alone does not reveal the secret. Changing JWT_SECRET makes
stored secrets unreadable: the administrator then enters them again.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet() -> Fernet:
    seed = hashlib.sha256(b"smart-inventory/secretbox/v1:" + get_settings().jwt_secret.encode())
    return Fernet(base64.urlsafe_b64encode(seed.digest()))


def seal(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def unseal(token: str) -> str | None:
    """None when the secret cannot be read (for example after JWT_SECRET changed)."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None
