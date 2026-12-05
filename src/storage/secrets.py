"""Windows DPAPI-based local secret encryption for credentials and tokens."""

from __future__ import annotations

import base64
import secrets

import win32crypt

DPAPI_PREFIX = "dpapi:v1:"


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a UTF-8 string using Windows DPAPI bound to the current user."""
    if not plaintext:
        return ""
    if plaintext.startswith(DPAPI_PREFIX):
        return plaintext
    raw_bytes = plaintext.encode("utf-8")
    encrypted_bytes = win32crypt.CryptProtectData(
        raw_bytes,
        "WeMeetAutoRecorderSecret",
        None,
        None,
        None,
        0,
    )
    encoded = base64.b64encode(encrypted_bytes).decode("ascii")
    return f"{DPAPI_PREFIX}{encoded}"


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a DPAPI-encrypted string created by encrypt_secret."""
    if not ciphertext:
        return ""
    if not ciphertext.startswith(DPAPI_PREFIX):
        return ciphertext
    encoded = ciphertext[len(DPAPI_PREFIX) :]
    encrypted_bytes = base64.b64decode(encoded.encode("ascii"))
    _, decrypted_bytes = win32crypt.CryptUnprotectData(
        encrypted_bytes,
        None,
        None,
        None,
        0,
    )
    return decrypted_bytes.decode("utf-8")


def generate_token(length: int = 24) -> str:
    """Generate a URL-safe random token for local OBS WebSocket auth."""
    return secrets.token_urlsafe(length)[:length]
