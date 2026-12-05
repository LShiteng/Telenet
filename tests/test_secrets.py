"""Tests for Windows DPAPI credential encryption."""

from src.storage.secrets import DPAPI_PREFIX, decrypt_secret, encrypt_secret, generate_token


def test_dpapi_roundtrip():
    secret = "MyT3ncent#Meeting_密码!2026"
    enc = encrypt_secret(secret)
    assert enc.startswith(DPAPI_PREFIX)
    assert enc != secret
    assert decrypt_secret(enc) == secret


def test_dpapi_empty_and_idempotent():
    assert encrypt_secret("") == ""
    assert decrypt_secret("") == ""
    enc = encrypt_secret("abc123")
    assert encrypt_secret(enc) == enc
    assert decrypt_secret(enc) == "abc123"


def test_generate_token_length():
    tok = generate_token(24)
    assert len(tok) == 24
    assert tok != generate_token(24)
