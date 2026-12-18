import os
import logging
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from app.config import settings
from .models import Base

logger = logging.getLogger("ai_server.database")

# Sử dụng database URL đồng bộ chuyên dụng cho ai_assistant.db
db_url = getattr(settings, "AI_DATABASE_URL", None) or settings.DATABASE_URL
if "aiosqlite" in db_url:
    db_url = db_url.replace("+aiosqlite", "")

if "sqlite" in db_url:
    path_part = db_url.split(":///")[-1]
    db_dir = os.path.dirname(path_part)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)

engine = create_engine(
    db_url,
    echo=False,
    connect_args={"check_same_thread": False} if "sqlite" in db_url else {}
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False
)

def init_db():
    """Khởi tạo bảng cơ sở dữ liệu SQLite đồng bộ."""
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("[Database] SQLite database initialized successfully.")
    except Exception as e:
        logger.error(f"[Database] Error initializing database: {e}")
        raise

def get_db():
    """Dependency cung cấp session cơ sở dữ liệu cho FastAPI endpoints."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
