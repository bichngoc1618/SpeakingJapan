from fastapi import APIRouter, Depends, HTTPException, Request, status, UploadFile, File
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import Any, Dict, Literal, Optional, Tuple
import html as _html
import json
import os
import random
import re
import time
import urllib.parse
import uuid
import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from app.core.database import get_db
from app.models.models import User, ShopItem, UserInventory
from app.schemas.schemas import (
    UserCreate, UserLogin, UserOut, TokenResponse,
    OnboardingRequest, TestAIKeyRequest, TestAIKeyResponse
)
from app.core.security import get_password_hash, verify_password, create_access_token
from app.core.config import settings

router = APIRouter(prefix="/auth", tags=["auth"])

# In-memory OTP store for Forgot Password: email -> (code, expires_epoch_sec)
_PASSWORD_RESET_CODES: Dict[str, Tuple[str, float]] = {}


async def _ensure_unique_username(db: AsyncSession, desired_name: str) -> str:
    clean = (desired_name or "HocVienBORU").strip()[:40] or "HocVienBORU"
    candidate = clean
    suffix = 1
    while True:
        res = await db.execute(select(User).where(User.username == candidate))
        if not res.scalars().first():
            return candidate
        suffix += 1
        candidate = f"{clean[:34]}_{suffix}"


@router.post("/register", response_model=TokenResponse)
async def register(user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    clean_email = user_in.email.strip().lower()
    existing_email = await db.execute(select(User).where(User.email == clean_email))
    if existing_email.scalars().first():
        raise HTTPException(status_code=400, detail="Email này đã được đăng ký tài khoản.")

    if len(user_in.password or "") < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu cần có ít nhất 6 ký tự.")

    unique_username = await _ensure_unique_username(db, user_in.username)
    starter_companion = user_in.companion_id if user_in.companion_id in ("amai", "mika") else "amai"

    hashed_pw = get_password_hash(user_in.password)
    new_user = User(
        username=unique_username,
        email=clean_email,
        hashed_password=hashed_pw,
        companion_id=starter_companion,
        daily_minutes=user_in.daily_minutes or 10,
        target_goal="daily_conversation",
        speaking_level="zero_beginner",
        onboarding_completed=False,
        total_xp=50,
        available_xp=50,
        total_stars=0,
        streak_days=0,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    token = create_access_token({"sub": str(new_user.id), "username": new_user.username})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserOut.from_orm(new_user)
    )

@router.post("/login", response_model=TokenResponse)
async def login(user_in: UserLogin, db: AsyncSession = Depends(get_db)):
    clean_email = user_in.email.strip().lower()
    result = await db.execute(select(User).where(User.email == clean_email))
    user = result.scalars().first()
    if not user or not verify_password(user_in.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Email hoặc mật khẩu không chính xác")

    token = create_access_token({"sub": str(user.id), "username": user.username})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserOut.from_orm(user)
    )


# In-memory OAuth 2.0 state session store: state -> session payload (10-min TTL)
_OAUTH_SESSIONS: Dict[str, Dict[str, Any]] = {}
_OAUTH_SESSION_TTL_SEC = 600


def _clean_env_secret(val: Optional[str]) -> str:
    return (val or "").strip().strip('"').strip("'").strip()


def _cleanup_oauth_sessions() -> None:
    now = time.time()
    expired = [
        k for k, v in _OAUTH_SESSIONS.items()
        if now - float(v.get("created_at", 0)) > _OAUTH_SESSION_TTL_SEC
    ]
    for k in expired:
        _OAUTH_SESSIONS.pop(k, None)


def _sanitize_app_return_url(raw_url: Optional[str]) -> Optional[str]:
    if not raw_url:
        return None
    u = raw_url.strip()
    if u.startswith(("exp://", "exps://", "boru://", "learnspeak://")):
        return u
    # Cho phép localhost / mạng LAN nội bộ (dev) và mọi trang HTTPS đã deploy (production web/PWA)
    if re.match(
        r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+|[\d\-\.]+\.sslip\.io)(:\d+)?(/.*)?$",
        u,
        flags=re.IGNORECASE,
    ):
        return u
    if re.match(r"^https://[a-zA-Z0-9\.\-]+(:\d+)?(/[^\s\"'<>]*)?$", u):
        return u
    return None


def _build_google_callback_url(request: Request) -> str:
    explicit = _clean_env_secret(getattr(settings, "GOOGLE_REDIRECT_URI", ""))
    if explicit:
        return explicit

    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    forwarded_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip().lower()
    scheme = forwarded_proto if forwarded_proto in ("http", "https") else (request.url.scheme or "http")
    if forwarded_host:
        return f"{scheme}://{forwarded_host}{settings.API_V1_STR}/auth/oauth/google/callback"

    host = (request.url.hostname or "localhost").strip().lower()
    port = request.url.port

    if host in ("127.0.0.1", "localhost", "::1"):
        host = "localhost"
    elif re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host):
        # Google OAuth 2.0 rejects raw private LAN IPv4 addresses; sslip.io resolves back to the exact LAN IP
        host = f"{host}.sslip.io"

    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    else:
        netloc = host

    return f"{scheme}://{netloc}{settings.API_V1_STR}/auth/oauth/google/callback"


def _render_oauth_bridge_html(payload: dict, app_return_url: Optional[str] = None) -> HTMLResponse:
    safe_json = json.dumps(payload, ensure_ascii=False)
    safe_return_json = json.dumps(app_return_url or "", ensure_ascii=False)
    is_ok = payload.get("type") == "BORU_OAUTH_SUCCESS"
    heading = "Đăng nhập Google thành công!" if is_ok else "Không thể hoàn tất đăng nhập Google"
    subtext = (
        "Đang chuyển bạn quay lại ứng dụng BORU..."
        if is_ok
        else _html.escape(str(payload.get("error") or "Vui lòng đóng cửa sổ này và thử lại."))
    )
    return_btn_html = (
        f'<a class="btn" href="{_html.escape(app_return_url)}">Quay lại ứng dụng BORU</a>'
        if app_return_url
        else ""
    )
    html = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>BORU • Đăng nhập Google</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      display: flex; align-items: center; justify-content: center;
      min-height: 100vh; margin: 0; background: #F0F9FF; color: #0F172A; padding: 16px;
    }}
    .card {{
      background: #FFFFFF; border-radius: 22px; padding: 28px 24px;
      box-shadow: 0 14px 36px rgba(15, 23, 42, 0.09); text-align: center;
      max-width: 360px; width: 100%; border: 1px solid #E2E8F0;
    }}
    .badge {{
      width: 52px; height: 52px; border-radius: 26px; margin: 0 auto 14px;
      display: flex; align-items: center; justify-content: center; font-size: 24px;
      background: {"#DCFCE7" if is_ok else "#FFE4E6"}; color: {"#16A34A" if is_ok else "#E11D48"};
      font-weight: 800;
    }}
    h2 {{ margin: 0 0 8px; font-size: 18px; font-weight: 800; }}
    p {{ margin: 0; font-size: 14px; color: #475569; line-height: 1.5; }}
    .btn {{
      display: inline-block; margin-top: 18px; padding: 12px 22px; border-radius: 14px;
      background: #E11D48; color: #FFFFFF; text-decoration: none; font-weight: 800; font-size: 14px;
    }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">{"✓" if is_ok else "!"}</div>
    <h2>{heading}</h2>
    <p>{subtext}</p>
    {return_btn_html}
  </div>
  <script>
    (function() {{
      var data = {safe_json};
      var appReturnUrl = {safe_return_json};
      var closedOrPosted = false;
      try {{
        if (window.opener && window.opener !== window) {{
          window.opener.postMessage(data, '*');
          closedOrPosted = true;
        }}
      }} catch (e) {{}}
      setTimeout(function() {{
        try {{ window.close(); }} catch (e) {{}}
        if (!closedOrPosted && appReturnUrl) {{
          window.location.href = appReturnUrl;
        }}
      }}, 400);
    }})();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


@router.get("/oauth/google/url")
async def get_google_oauth_url(request: Request, app_return_url: Optional[str] = None):
    _cleanup_oauth_sessions()
    redirect_uri = _build_google_callback_url(request)
    client_id = _clean_env_secret(settings.GOOGLE_CLIENT_ID)
    client_secret = _clean_env_secret(settings.GOOGLE_CLIENT_SECRET)

    if not client_id or not client_secret:
        return {
            "configured": False,
            "provider": "google",
            "state": None,
            "redirect_uri": redirect_uri,
            "missing_keys": [
                k for k, v in [
                    ("GOOGLE_CLIENT_ID", client_id),
                    ("GOOGLE_CLIENT_SECRET", client_secret),
                ] if not v
            ],
            "auth_url": None,
        }

    state = uuid.uuid4().hex
    safe_return_url = _sanitize_app_return_url(app_return_url)
    _OAUTH_SESSIONS[state] = {
        "status": "pending",
        "created_at": time.time(),
        "redirect_uri": redirect_uri,
        "app_return_url": safe_return_url,
    }

    params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "prompt": "select_account",
        "state": state,
    })
    return {
        "configured": True,
        "provider": "google",
        "state": state,
        "redirect_uri": redirect_uri,
        "auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}",
    }


@router.get("/oauth/google/callback")
async def google_oauth_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    _cleanup_oauth_sessions()
    sess = _OAUTH_SESSIONS.get(state or "") if state else None
    app_return_url = sess.get("app_return_url") if sess else None
    redirect_uri = (sess.get("redirect_uri") if sess else None) or _build_google_callback_url(request)

    if error or not code:
        err_msg = error or "Người dùng đã hủy quá trình đăng nhập Google."
        if state:
            _OAUTH_SESSIONS[state] = {
                "status": "error",
                "error": err_msg,
                "created_at": time.time(),
                "app_return_url": app_return_url,
            }
        return _render_oauth_bridge_html(
            {
                "type": "BORU_OAUTH_ERROR",
                "provider": "google",
                "error": err_msg,
            },
            app_return_url=app_return_url,
        )

    try:
        client_id = _clean_env_secret(settings.GOOGLE_CLIENT_ID)
        client_secret = _clean_env_secret(settings.GOOGLE_CLIENT_SECRET)

        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            token_data = token_resp.json()
            google_access_token = token_data.get("access_token")
            if not google_access_token:
                detail_msg = (
                    token_data.get("error_description")
                    or token_data.get("error")
                    or "Không lấy được access token từ Google."
                )
                raise HTTPException(status_code=400, detail=detail_msg)

            info_resp = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {google_access_token}"},
            )
            profile = info_resp.json()
            email = (profile.get("email") or "").strip().lower()
            name = (profile.get("name") or "").strip()
            avatar = profile.get("picture")

        if not email:
            raise HTTPException(status_code=400, detail="Tài khoản Google không cung cấp địa chỉ email.")

        result = await db.execute(select(User).where(User.email == email))
        user = result.scalars().first()
        if not user:
            unique_name = await _ensure_unique_username(db, name or email.split("@")[0])
            user = User(
                username=unique_name,
                email=email,
                hashed_password=get_password_hash(f"oauth_google_{email}_{uuid.uuid4().hex[:8]}"),
                avatar_url=avatar or "default_avatar.png",
                companion_id="amai",
                daily_minutes=10,
                target_goal="daily_conversation",
                speaking_level="zero_beginner",
                onboarding_completed=False,
                total_xp=50,
                available_xp=50,
                total_stars=0,
                streak_days=0,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        elif avatar and (not user.avatar_url or user.avatar_url == "default_avatar.png"):
            user.avatar_url = avatar
            await db.commit()
            await db.refresh(user)

        jwt_token = create_access_token({"sub": str(user.id), "username": user.username})
        user_out = UserOut.from_orm(user)
        user_dict = jsonable_encoder(user_out)

        if state:
            _OAUTH_SESSIONS[state] = {
                "status": "success",
                "access_token": jwt_token,
                "user": user_dict,
                "created_at": time.time(),
                "app_return_url": app_return_url,
            }

        return _render_oauth_bridge_html(
            {
                "type": "BORU_OAUTH_SUCCESS",
                "provider": "google",
                "access_token": jwt_token,
                "user": user_dict,
            },
            app_return_url=app_return_url,
        )
    except Exception as exc:
        err_str = getattr(exc, "detail", None) or str(exc)
        err_str = str(err_str)[:200]
        if state:
            _OAUTH_SESSIONS[state] = {
                "status": "error",
                "error": err_str,
                "created_at": time.time(),
                "app_return_url": app_return_url,
            }
        return _render_oauth_bridge_html(
            {
                "type": "BORU_OAUTH_ERROR",
                "provider": "google",
                "error": err_str,
            },
            app_return_url=app_return_url,
        )


@router.get("/oauth/session/{state}")
async def poll_google_oauth_session(state: str):
    _cleanup_oauth_sessions()
    sess = _OAUTH_SESSIONS.get(state)
    if not sess:
        return {"status": "expired"}

    st = sess.get("status", "pending")
    if st == "pending":
        return {"status": "pending"}

    # Consume completed/errored OAuth session once read
    _OAUTH_SESSIONS.pop(state, None)
    if st == "success":
        return {
            "status": "success",
            "access_token": sess.get("access_token"),
            "user": sess.get("user"),
        }
    return {
        "status": "error",
        "error": sess.get("error") or "Đăng nhập Google không thành công.",
    }


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    email: str
    reset_code: str
    new_password: str


@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    clean_email = (req.email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Vui lòng nhập địa chỉ email hợp lệ.")

    result = await db.execute(select(User).where(User.email == clean_email))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản nào đăng ký với email này.")

    code = f"{random.randint(100000, 999999)}"
    _PASSWORD_RESET_CODES[clean_email] = (code, time.time() + 15 * 60)

    return {
        "success": True,
        "email": clean_email,
        "reset_code": code,
        "expires_in_seconds": 900,
        "message": f"Đã tạo mã xác nhận khôi phục mật khẩu cho {clean_email}.",
    }


@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    clean_email = (req.email or "").strip().lower()
    code_input = (req.reset_code or "").strip()
    new_pw = req.new_password or ""

    if len(new_pw) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới cần có ít nhất 6 ký tự.")

    stored = _PASSWORD_RESET_CODES.get(clean_email)
    if not stored:
        raise HTTPException(status_code=400, detail="Mã xác nhận không tồn tại hoặc đã hết hạn. Vui lòng lấy mã mới.")

    expected_code, expires_at = stored
    if time.time() > expires_at:
        _PASSWORD_RESET_CODES.pop(clean_email, None)
        raise HTTPException(status_code=400, detail="Mã xác nhận đã hết hạn (quá 15 phút). Vui lòng yêu cầu mã mới.")

    if code_input != expected_code:
        raise HTTPException(status_code=400, detail="Mã xác nhận 6 chữ số chưa chính xác.")

    result = await db.execute(select(User).where(User.email == clean_email))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản người dùng.")

    user.hashed_password = get_password_hash(new_pw)
    await db.commit()
    _PASSWORD_RESET_CODES.pop(clean_email, None)

    return {
        "success": True,
        "message": "Đặt lại mật khẩu thành công! Bạn có thể đăng nhập bằng mật khẩu mới.",
    }


@router.post("/demo-session", response_model=TokenResponse)
async def issue_demo_session_token(db: AsyncSession = Depends(get_db)):
    """
    Bootstrap a signed JWT for the default local demo account (user_id=1) ONLY.
    Never accepts an arbitrary user_id so callers cannot impersonate other accounts.
    """
    user = (await db.execute(select(User).where(User.id == 1))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Tài khoản mặc định chưa được khởi tạo")
    token = create_access_token({"sub": str(user.id), "username": user.username})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserOut.from_orm(user),
    )


@router.get("/ai-models")
async def list_supported_ai_models():
    """
    Returns the real list of supported AI models and providers in KOTOHA.
    Does not list unsupported or fictitious providers.
    """
    has_system_key = bool(settings.GEMINI_API_KEY)
    return {
        "providers": [
            {
                "id": "google_gemini",
                "name": "Google Gemini (Khuyên dùng)",
                "description": "Mô hình AI đa phương thức thế hệ mới của Google, phản xạ hội thoại tiếng Nhật mượt mà và tự nhiên nhất.",
                "requires_api_key": False if has_system_key else True,
                "system_key_available": has_system_key,
                "models": [
                    {
                        "id": "gemini-2.5-flash",
                        "name": "Gemini 2.5 Flash",
                        "tier": "Mặc định hệ thống",
                        "is_free": True,
                        "status": "ready",
                        "latency": "Cực nhanh (< 0.8s)",
                        "description": "Tối ưu hóa đặc biệt cho giao tiếp đối đáp thời gian thực, độ trễ siêu thấp và bắt nhịp hội thoại tiếng Nhật tự nhiên."
                    },
                    {
                        "id": "gemini-1.5-flash",
                        "name": "Gemini 1.5 Flash",
                        "tier": "Nhẹ & Ổn định",
                        "is_free": True,
                        "status": "ready",
                        "latency": "Nhanh (~ 1.0s)",
                        "description": "Phiên bản ổn định cao, phản hồi ngắn gọn, chuẩn xác ngữ cảnh đời thường."
                    },
                    {
                        "id": "gemini-1.5-pro",
                        "name": "Gemini 1.5 Pro",
                        "tier": "Chuyên sâu (Cần Key riêng)",
                        "is_free": False,
                        "status": "requires_custom_key",
                        "latency": "Tiêu chuẩn (~ 1.8s)",
                        "description": "Khả năng suy luận ngữ cảnh sâu sắc, hiểu sắc thái văn hóa và sửa lỗi ngữ pháp chi tiết."
                    }
                ]
            },
            {
                "id": "builtin_offline",
                "name": "KOTOHA Rule-based Engine (Offline)",
                "description": "Bộ thuật toán đối đáp hội thoại nội bộ không cần kết nối mạng hoặc API Key.",
                "requires_api_key": False,
                "system_key_available": True,
                "models": [
                    {
                        "id": "kotoha-rule-engine",
                        "name": "KOTOHA Native Scenario Engine",
                        "tier": "Hoàn toàn miễn phí",
                        "is_free": True,
                        "status": "ready",
                        "latency": "Tức thì (< 0.1s)",
                        "description": "Được xây dựng sẵn kịch bản 15 bài học, chạy độc lập không phụ thuộc internet."
                    }
                ]
            }
        ]
    }

@router.post("/test-ai-key", response_model=TestAIKeyResponse)
async def test_ai_key(data: TestAIKeyRequest):
    """
    Validates a user-provided Gemini API Key with Google Gemini backend before saving.
    """
    if not data.api_key or len(data.api_key.strip()) < 10:
        raise HTTPException(status_code=400, detail="API Key không hợp lệ hoặc quá ngắn.")

    try:
        from google import genai
        client = genai.Client(api_key=data.api_key.strip())
        test_model = data.model_id or "gemini-2.5-flash"
        
        # Test call with minimalist prompt
        response = client.models.generate_content(
            model=test_model,
            contents="Say 'OK' in Japanese."
        )
        if response and response.text:
            return TestAIKeyResponse(
                success=True,
                message=f"Kết nối thành công với {test_model}! Mô hình đã sẵn sàng hoạt động.",
                model_id=test_model
            )
        else:
            return TestAIKeyResponse(
                success=False,
                message="Mô hình không phản hồi dữ liệu. Vui lòng kiểm tra lại quyền hạn của Key.",
                model_id=test_model
            )
    except Exception as e:
        err_msg = str(e)
        if "API_KEY_INVALID" in err_msg or "400" in err_msg:
            return TestAIKeyResponse(
                success=False,
                message="Google thông báo: API Key không chính xác hoặc đã hết hạn.",
                model_id=data.model_id
            )
        elif "QUOTA_EXCEEDED" in err_msg or "429" in err_msg:
            return TestAIKeyResponse(
                success=False,
                message="Google thông báo: API Key này đã vượt hạn mức quota khả dụng.",
                model_id=data.model_id
            )
        return TestAIKeyResponse(
            success=False,
            message=f"Lỗi kiểm tra kết nối: {err_msg[:120]}",
            model_id=data.model_id
        )

@router.post("/onboarding", response_model=UserOut)
async def complete_onboarding(data: OnboardingRequest, db: AsyncSession = Depends(get_db)):
    """
    KOTOHA Mandated Onboarding:
    Save companion assistant selection, AI model choice, and daily study minutes.
    Grant ONLY the single default outfit worn by the model selected at initial onboarding!
    """
    from app.api.gamification import ensure_p0_shop_catalog

    result = await db.execute(select(User).where(User.id == data.user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    chosen_companion = "mika" if str(data.companion_id or "").lower().strip() == "mika" else "amai"
    was_onboarded = bool(user.onboarding_completed)

    user.companion_id = chosen_companion
    user.daily_minutes = data.daily_minutes
    user.ai_provider = data.ai_provider
    user.ai_model_id = data.ai_model_id
    if data.custom_api_key and data.custom_api_key.strip():
        user.custom_api_key = data.custom_api_key.strip()
    user.onboarding_completed = True

    # Ensure ONLY the chosen starter outfit is unlocked by default in UserInventory for new accounts
    await ensure_p0_shop_catalog(db)
    starter_item = (
        await db.execute(select(ShopItem).where(ShopItem.code == chosen_companion))
    ).scalars().first()
    other_base = "amai" if chosen_companion == "mika" else "mika"
    other_item = (
        await db.execute(select(ShopItem).where(ShopItem.code == other_base))
    ).scalars().first()

    if not was_onboarded and other_item:
        await db.execute(
            delete(UserInventory).where(
                UserInventory.user_id == user.id,
                UserInventory.item_id == other_item.id,
            )
        )

    if starter_item:
        existing_starter = (
            await db.execute(
                select(UserInventory).where(
                    UserInventory.user_id == user.id,
                    UserInventory.item_id == starter_item.id,
                )
            )
        ).scalars().first()
        if not existing_starter:
            db.add(UserInventory(user_id=user.id, item_id=starter_item.id, is_equipped=True))
        else:
            existing_starter.is_equipped = True

    await db.commit()
    await db.refresh(user)

    user_out = UserOut.from_orm(user)
    user_out.has_custom_api_key = bool(user.custom_api_key)
    return user_out

@router.get("/profile/{user_id}", response_model=UserOut)
async def get_profile(user_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")
    user_out = UserOut.from_orm(user)
    user_out.has_custom_api_key = bool(user.custom_api_key)
    return user_out


class ProfileUpdateRequest(BaseModel):
    username: Optional[str] = None
    avatar_url: Optional[str] = None
    clear_avatar: bool = False


@router.patch("/profile/{user_id}", response_model=UserOut)
async def update_profile_info(
    user_id: int,
    req: ProfileUpdateRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    if req.username is not None:
        clean_name = req.username.strip()
        if clean_name:
            user.username = clean_name[:30]

    if req.clear_avatar:
        user.avatar_url = None
    elif req.avatar_url is not None:
        user.avatar_url = req.avatar_url.strip() or None

    await db.commit()
    await db.refresh(user)
    user_out = UserOut.from_orm(user)
    user_out.has_custom_api_key = bool(user.custom_api_key)
    return user_out


@router.post("/profile/{user_id}/avatar")
async def upload_profile_avatar(
    user_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="File ảnh trống")
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Ảnh quá lớn (tối đa 8MB)")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"

    avatars_dir = os.path.join(settings.UPLOAD_DIR, "avatars")
    os.makedirs(avatars_dir, exist_ok=True)
    filename = f"user_{user_id}_{uuid.uuid4().hex[:10]}{ext}"
    file_path = os.path.join(avatars_dir, filename)
    with open(file_path, "wb") as f:
        f.write(content)

    avatar_url = f"/static/avatars/{filename}"
    user.avatar_url = avatar_url
    await db.commit()
    await db.refresh(user)

    return {"avatar_url": avatar_url, "user_id": user.id}
