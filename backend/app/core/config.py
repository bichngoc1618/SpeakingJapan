import os
from pydantic_settings import BaseSettings
from typing import List

class Settings(BaseSettings):
    PROJECT_NAME: str = "KOTOHA - Japanese Speaking Practice"
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "super-secret-key-change-in-production-learnspeak-2026")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    
    # Database
    _backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _default_db = os.path.join(_backend_dir, "data", "learn_speak.db").replace("\\", "/")
    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite+aiosqlite:///{_default_db}")
    
    # Gemini AI & Multi-Key Rotation / Grok-Groq Fallback
    GEMINI_API_KEY: str = ""
    GEMINI_API_KEY_2: str = ""
    GEMINI_API_KEY2: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GROK_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    # Admin / Dev Tools (disabled by default for security; enable via ENABLE_DB_VIEWER=true in .env)
    ENABLE_DB_VIEWER: bool = os.getenv("ENABLE_DB_VIEWER", "false").lower() == "true"

    # CORS
    CORS_ORIGINS: List[str] = [
        "http://localhost:8081",
        "http://localhost:19006",
        "http://localhost:3000",
        "http://127.0.0.1:8081",
    ]

    # Media Storage
    UPLOAD_DIR: str = "./uploads"
    VIDEO_SOURCE_DIR: str = r"D:\ĐỒ ÁN TỐT NGHIỆP\video"

    # Dynamic Journey Config (every ~2-3 videos -> 1 AI Speaking checkpoint)
    AI_SPEAKING_SENTENCE_THRESHOLD: int = 18

    # Cloudinary CDN Storage (loaded from .env, never hardcoded in source)
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""
    CLOUDINARY_URL: str = ""

    # Social OAuth 2.0 (Google - loaded from .env)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""

    class Config:
        env_file = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), ".env")
        extra = "allow"

settings = Settings()
