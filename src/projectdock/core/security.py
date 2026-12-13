"""Security primitives: password hashing, HMAC bearer tokens, Fernet vault, and secret redaction."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from projectdock.core.config import get_settings

_PBKDF2_ITERATIONS = 310_000
_SECRET_PATTERNS = [
    re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key|private[_-]?key|access[_-]?key)\s*[:=]\s*([^\s'\"`]+)"),
    re.compile(r"\b(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|pd_[A-Za-z0-9_-]{20,})\b"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{16,}"),
]


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(digest).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        scheme, iter_str, salt_b64, digest_b64 = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.urlsafe_b64decode(salt_b64.encode())
        expected = base64.urlsafe_b64decode(digest_b64.encode())
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def create_access_token(
    subject: str,
    role: str,
    expires_minutes: int | None = None,
    secret_key: str | None = None,
) -> str:
    """Create an HMAC-SHA256 signed bearer token."""
    settings = get_settings()
    key = (secret_key or settings.secret_key).encode("utf-8")
    ttl = (expires_minutes if expires_minutes is not None else settings.access_token_expire_minutes) * 60
    now = int(time.time())
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": subject,
                "role": role,
                "iat": now,
                "exp": now + ttl,
                "jti": secrets.token_hex(8),
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(key, signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def decode_access_token(token: str, secret_key: str | None = None) -> dict[str, Any]:
    """Verify signature and expiration of an HMAC-SHA256 bearer token."""
    settings = get_settings()
    key = (secret_key or settings.secret_key).encode("utf-8")
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed token")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(key, signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise ValueError("Invalid token signature")
    payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Token expired")
    return payload


def generate_api_token() -> tuple[str, str, str]:
    """Generate a scoped API token returning (plaintext_token, prefix, sha256_hash)."""
    raw = f"pd_{secrets.token_urlsafe(32)}"
    prefix = raw[:12]
    token_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw, prefix, token_hash


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _derive_fernet_key(secret_key: str) -> bytes:
    digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def get_fernet() -> Fernet:
    """Return a Fernet instance from PROJECTDOCK_ENCRYPTION_KEY or derived from secret_key."""
    settings = get_settings()
    key_bytes = settings.encryption_key.encode("utf-8") if settings.encryption_key else _derive_fernet_key(settings.secret_key)
    return Fernet(key_bytes)


def encrypt_secrets(data: dict[str, str]) -> str:
    """Encrypt a dictionary of environment secrets into a Fernet token string."""
    if not data:
        return ""
    payload = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return get_fernet().encrypt(payload).decode("ascii")


def decrypt_secrets(ciphertext: str) -> dict[str, str]:
    """Decrypt a Fernet-encrypted secrets payload."""
    if not ciphertext:
        return {}
    try:
        plaintext = get_fernet().decrypt(ciphertext.encode("ascii"))
        loaded = json.loads(plaintext.decode("utf-8"))
        return {str(k): str(v) for k, v in loaded.items()}
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Failed to decrypt stored secrets") from exc


def redact_secrets(text: str) -> str:
    """Redact common credential patterns from logs or diagnostic text."""
    redacted = text
    redacted = _SECRET_PATTERNS[0].sub(r"\1=[REDACTED]", redacted)
    redacted = _SECRET_PATTERNS[1].sub("[REDACTED_TOKEN]", redacted)
    redacted = _SECRET_PATTERNS[2].sub("Bearer [REDACTED]", redacted)
    return redacted
