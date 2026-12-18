import os
from typing import List
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "BORU AI Companion Server"
    VERSION: str = "1.0.0"
    
    # Server network bindings
    AI_SERVER_HOST: str = "0.0.0.0"
    AI_SERVER_PORT: int = 8001
    
    # External AI Provider (Google Gemini) - reads from environment or backend/.env
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    
    # Ollama Local Runtime (Fallback)
    OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen3-fast:latest")
    OLLAMA_TIMEOUT_SECONDS: float = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "30.0"))
    
    # Speech-to-Text (faster-whisper)
    WHISPER_MODEL_SIZE: str = os.getenv("WHISPER_MODEL_SIZE", "base")
    WHISPER_DEVICE: str = os.getenv("WHISPER_DEVICE", "cpu")
    WHISPER_COMPUTE_TYPE: str = os.getenv("WHISPER_COMPUTE_TYPE", "int8")

    # Context & Memory Limits
    MAX_CONTEXT_MESSAGES: int = int(os.getenv("MAX_CONTEXT_MESSAGES", "10"))
    
    # Database (AI Assistant SQLite)
    _app_dir = os.path.dirname(os.path.abspath(__file__))
    _data_dir = os.path.join(os.path.dirname(_app_dir), "data")
    _default_db = os.path.join(_data_dir, "ai_assistant.db").replace("\\", "/")
    AI_DATABASE_URL: str = f"sqlite:///{_default_db}"
    DATABASE_URL: str = f"sqlite:///{_default_db}"
    
    # CORS Origins (Allow Expo Go, Metro, Web, and LAN devices)
    CORS_ORIGINS: List[str] = [
        "http://localhost:8081",
        "http://localhost:19006",
        "http://localhost:3000",
        "http://127.0.0.1:8081",
        "*"
    ]

    class Config:
        env_file = [
            ".env",
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "backend", ".env")
        ]
        extra = "allow"

settings = Settings()
