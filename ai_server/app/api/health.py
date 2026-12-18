from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.config import settings
from app.database.database import get_db
from app.services.ollama_service import OllamaService

router = APIRouter(tags=["Health & Status"])

@router.get("/health")
async def health_check(db: Session = Depends(get_db)):
    """
    Endpoint kiểm tra sức khỏe toàn diện của AI Server:
    - Server FastAPI status
    - Kết nối SQLite Database
    - Kết nối Ollama Runtime
    - Trạng thái sẵn sàng của Model Qwen3
    """
    # 1. Kiểm tra database
    db_ok = False
    db_error = None
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        db_error = str(e)

    # 2. Kiểm tra Ollama và Model
    ollama_info = await OllamaService.check_health()

    is_fully_healthy = db_ok and ollama_info["running"] and ollama_info["model_ready"]

    return {
        "status": "healthy" if is_fully_healthy else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "database": {
            "status": "connected" if db_ok else "error",
            "type": "SQLite",
            "error": db_error
        },
        "ollama": {
            "status": "connected" if ollama_info["running"] else "unreachable",
            "url": ollama_info["url"],
            "configured_model": ollama_info["configured_model"],
            "model_ready": ollama_info["model_ready"],
            "available_models": ollama_info["available_models"],
            "error": ollama_info["error"],
            "install_instructions": ollama_info.get("install_instructions")
        }
    }

@router.get("/api/assistant/models")
async def get_available_models():
    """
    Trả về danh sách tất cả các models đang có trong Ollama trên laptop.
    """
    return await OllamaService.list_models()
