"""Hash of the passwords of the web administration: scrypt$N$r$p$salt$key (salt and key in base64)."""
import base64
import binascii
import hashlib
import hmac
import os
import threading

_N, _R, _P = 2 ** 14, 8, 1

# scrypt needs 16 MB: one at a time, whatever the count of logins received together
_LOCK = threading.Lock()


def _scrypt(password: str, salt: bytes) -> bytes:
    with _LOCK:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)


def _parse(password_hash: str) -> tuple[bytes, bytes] | None:
    parts = password_hash.split("$")
    if len(parts) != 6 or parts[:4] != ["scrypt", str(_N), str(_R), str(_P)]:
        return None
    try:
        salt, key = (base64.b64decode(part, validate=True) for part in parts[4:])
    except (binascii.Error, ValueError):
        return None
    return (salt, key) if len(salt) >= 16 and len(key) == 32 else None


def is_password_hash(value: str) -> bool:
    return _parse(value) is not None


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return "$".join(["scrypt", str(_N), str(_R), str(_P), base64.b64encode(salt).decode(), base64.b64encode(_scrypt(password, salt)).decode()])


def verify_password(password: str, password_hash: str) -> bool:
    parsed = _parse(password_hash)
    if parsed is None:
        return False
    salt, key = parsed
    return hmac.compare_digest(_scrypt(password, salt), key)
