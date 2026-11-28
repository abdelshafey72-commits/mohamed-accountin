"""المستخدمون، تسجيل الدخول، الصلاحيات، وسجل التدقيق."""
import datetime as dt
import hashlib
import hmac
import re
import secrets
import threading
import time

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, User, UserSession

COOKIE = "hisab_session"
SESSION_HOURS = 12

ROLES = {
    "admin": "مدير النظام",
    "accountant": "محاسب",
    "cashier": "كاشير",
}

# الصلاحيات حسب الدور
PERMISSIONS = {
    "admin": {"view", "pos", "sales", "masters", "purchases", "journal", "reports", "settings", "users"},
    "accountant": {"view", "pos", "sales", "masters", "purchases", "journal", "reports"},
    "cashier": {"view", "pos"},
}


# ------------------------------------------------------------ كلمات المرور (scrypt)

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> list[str]:
    if not EMAIL_RE.match(email) or len(email) > 254:
        return ["البريد الإلكتروني غير صحيح"]
    return []


def validate_password(password: str) -> list[str]:
    if len(password) < 8:
        return ["كلمة المرور يجب ألا تقل عن 8 أحرف"]
    return []


# ------------------------------------------------------------ الحماية من التخمين

_failures: dict[str, list[float]] = {}
_fail_lock = threading.Lock()
MAX_FAILURES, LOCK_SECONDS = 5, 300


def check_lockout(username: str):
    with _fail_lock:
        now = time.time()
        recent = [t for t in _failures.get(username, []) if now - t < LOCK_SECONDS]
        _failures[username] = recent
        if len(recent) >= MAX_FAILURES:
            raise HTTPException(429, "محاولات دخول كثيرة. حاول بعد 5 دقائق")


def record_failure(username: str):
    with _fail_lock:
        _failures.setdefault(username, []).append(time.time())


def clear_failures(username: str):
    with _fail_lock:
        _failures.pop(username, None)


# ------------------------------------------------------------ الجلسات

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User, response: Response, secure: bool):
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=_hash_token(token), user_id=user.id,
                       expires_at=dt.datetime.now() + dt.timedelta(hours=SESSION_HOURS)))
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=secure,
                        max_age=SESSION_HOURS * 3600, path="/")


def destroy_session(db: Session, request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        s = db.scalar(select(UserSession).where(UserSession.token_hash == _hash_token(token)))
        if s:
            db.delete(s)
            db.commit()
    response.delete_cookie(COOKIE, path="/")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "يجب تسجيل الدخول")
    s = db.scalar(select(UserSession).where(UserSession.token_hash == _hash_token(token)))
    if not s or s.expires_at < dt.datetime.now() or not s.user.active:
        raise HTTPException(401, "انتهت الجلسة، سجّل الدخول مجددًا")
    return s.user


def has_perm(user: User, perm: str) -> bool:
    return perm in PERMISSIONS.get(user.role, set())


def require(perm: str):
    def dep(user: User = Depends(current_user)) -> User:
        if not has_perm(user, perm):
            raise HTTPException(403, "ليست لديك صلاحية لهذه العملية")
        return user
    return dep


def audit(db: Session, user: User | None, action: str, details: str = ""):
    db.add(AuditLog(user_id=user.id if user else None, username=user.email if user else "",
                    action=action, details=details[:1000]))
