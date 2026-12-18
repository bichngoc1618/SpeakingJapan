import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database.database import init_db, engine
from app.api import api_router
from app.services.ollama_service import OllamaService

# Cấu hình logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
)
logger = logging.getLogger("ai_server")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup ---
    logger.info("==================================================")
    logger.info("   BORU LOCAL AI SERVER - KHỞI ĐỘNG HỆ THỐNG     ")
    logger.info("==================================================")
    logger.info(f"Host: {settings.AI_SERVER_HOST}:{settings.AI_SERVER_PORT}")
    logger.info(f"Ollama Target URL: {settings.OLLAMA_URL}")
    logger.info(f"Ollama Default Model: {settings.OLLAMA_MODEL}")
    logger.info(f"Database: {settings.DATABASE_URL}")

    # 1. Khởi tạo database SQLite (đồng bộ)
    init_db()

    # 2. Kiểm tra kết nối Ollama không đồng bộ
    try:
        health = await OllamaService.check_health()
        if health.get("running") or health.get("status") == "ok":
            models_list = health.get("available_models") or health.get("models") or []
            logger.info(f"[Ollama] Kết nối thành công tới Ollama. Có {len(models_list)} models sẵn sàng.")
            if health.get("model_ready") or health.get("target_model_ready"):
                logger.info(f"[Ollama] Model '{settings.OLLAMA_MODEL}' ĐÃ SẴN SÀNG.")
            else:
                logger.warning(
                    f"[Ollama] Model '{settings.OLLAMA_MODEL}' CHƯA ĐƯỢC TẢI VỀ! "
                    f"Hãy mở Terminal chạy: ollama pull {settings.OLLAMA_MODEL}"
                )
        else:
            logger.warning(f"[Ollama] Không thể kết nối tới Ollama ({health.get('error')}).")
            logger.warning("[Ollama] Hệ thống vẫn chạy bình thường. Hãy khởi động Ollama khi cần inference.")
    except Exception as e:
        logger.warning(f"[Ollama] Lỗi khi kiểm tra Ollama: {e}")

    yield

    # --- Shutdown ---
    logger.info("[Shutdown] Đang đóng kết nối cơ sở dữ liệu SQLite...")
    engine.dispose()
    logger.info("[Shutdown] BORU Local AI Server đã dừng an toàn.")

app = FastAPI(
    title="BORU Local AI Server",
    description="Hạ tầng AI cục bộ phục vụ ứng dụng luyện nói tiếng Nhật BORU: LLM Ollama (qwen3:4b), FastAPI, SQLite Memory.",
    version="1.0.0",
    lifespan=lifespan
)

# Cấu hình CORS an toàn cho localhost và mạng Wi-Fi LAN nội bộ (iPhone Expo Go)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8081", "http://localhost:19006", "http://localhost:3000", "http://127.0.0.1:8081"],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Gắn toàn bộ router API
app.include_router(api_router)

@app.get("/")
async def root():
    return {
        "service": "BORU Local AI Server",
        "version": "1.0.0",
        "status": "online",
        "model": settings.OLLAMA_MODEL,
        "docs": "/docs",
        "health": "/health"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.AI_SERVER_HOST,
        port=settings.AI_SERVER_PORT,
        reload=getattr(settings, "DEBUG", False)
    )
