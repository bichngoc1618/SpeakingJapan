import bcrypt
import jwt
from datetime import datetime, timedelta
from typing import Optional
from fastapi import Header, HTTPException, status
from app.core.config import settings

def get_password_hash(password: str) -> str:
    pwd_bytes = password.encode("utf-8")[:72]  # bcrypt max 72 bytes
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    pwd_bytes = plain_password.encode("utf-8")[:72]
    hashed_bytes = hashed_password.encode("utf-8")
    try:
        return bcrypt.checkpw(pwd_bytes, hashed_bytes)
    except Exception:
        return False

def create_access_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm="HS256")

def decode_access_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
    except Exception:
        return None

def get_optional_token_user_id(authorization: Optional[str] = Header(default=None)) -> Optional[int]:
    """Extract authenticated user_id from Bearer JWT when provided; returns None if absent/invalid."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    raw_token = authorization.split(" ", 1)[1].strip()
    payload = decode_access_token(raw_token)
    if not payload:
        return None
    uid = payload.get("sub") or payload.get("user_id") or payload.get("id")
    if isinstance(uid, int) or (isinstance(uid, str) and uid.isdigit()):
        return int(uid)
    return None

def require_authenticated_user_id(authorization: Optional[str] = Header(default=None)) -> int:
    """Strictly require a valid Bearer JWT and return the verified user_id (401 if missing/invalid)."""
    uid = get_optional_token_user_id(authorization)
    if uid is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Yêu cầu xác thực JWT hợp lệ (Authorization: Bearer <token>).",
        )
    return uid

def enforce_user_ownership(auth_user_id: int, requested_user_id: Optional[int] = None) -> int:
    """Verify caller cannot read or mutate another user's account via user_id spoofing (403)."""
    if requested_user_id is not None and int(requested_user_id) != int(auth_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền truy cập hoặc thay đổi dữ liệu của tài khoản khác.",
        )
    return int(auth_user_id)
