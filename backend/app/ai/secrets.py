"""Encrypt the AI API key entered on the settings page before it is stored.

The encryption key comes from AI_SETTINGS_KEY if set, otherwise it is derived from
JWT_SECRET. If that secret changes, a stored API key can no longer be read; the app then
says so and the administrator enters the key again. The key is never returned to the
browser: only whether one is set and its last four characters.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class KeyUnreadable(Exception):
    """The stored key was encrypted with a different server secret."""


def _fernet() -> Fernet:
    s = get_settings()
    material = (s.ai_settings_key or s.jwt_secret).encode()
    digest = hashlib.sha256(b"ai-settings-key:" + material).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise KeyUnreadable(
            "The saved AI key can no longer be read (the server's secret changed). "
            "Enter the key again on the AI settings page."
        ) from exc


def hint(plain: str) -> str:
    """'…abcd': enough to recognise which key is saved, not enough to use it."""
    return f"…{plain[-4:]}" if len(plain) >= 8 else "…"
