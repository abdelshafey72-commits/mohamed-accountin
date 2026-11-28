"""تشفير البيانات الحساسة (المفتاح الخاص وأسرار الشهادات) قبل حفظها في قاعدة البيانات."""
import os

from cryptography.fernet import Fernet

from .db import DATA_DIR

_KEY_FILE = DATA_DIR / ".secret_key"


def _fernet() -> Fernet:
    key = os.environ.get("APP_SECRET_KEY")
    if not key:
        if not _KEY_FILE.exists():
            _KEY_FILE.write_bytes(Fernet.generate_key())
            os.chmod(_KEY_FILE, 0o600)
        key = _KEY_FILE.read_bytes().decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(value: str | None) -> str | None:
    if not value:
        return value
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str | None) -> str | None:
    if not value:
        return value
    return _fernet().decrypt(value.encode()).decode()
