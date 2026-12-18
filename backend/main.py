import os
import sys

# Tự động nạp site-packages của .venv nếu chạy trực tiếp bằng python toàn cục
_venv_site = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "Lib", "site-packages")
if os.path.exists(_venv_site) and _venv_site not in sys.path:
    sys.path.insert(0, _venv_site)

from typing import Optional
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from app.core.config import settings
from app.api import auth, journey, lessons, speaking, roleplay, gamification, benchmark, ai_speaking, quests, vocabulary
from app.core.seed_data import seed_database
import sqlite3

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS Middleware (hỗ trợ localhost, LAN Wi-Fi dev và các nền tảng deploy Web/PWA phổ biến)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in settings.CORS_ORIGINS if o != "*"],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+|[\d\-\.]+\.sslip\.io|[a-zA-Z0-9\-]+\.(hf\.space|huggingface\.co|vercel\.app|pages\.dev|netlify\.app|onrender\.com|up\.railway\.app|railway\.app|trycloudflare\.com|ngrok-free\.app))(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Cache headers for heavy static media (3D VRM models, animations, optimized videos, thumbnails)
@app.middleware("http")
async def add_static_cache_headers(request, call_next):
    response = await call_next(request)
    p = request.url.path
    if p.startswith(("/models/", "/animations/", "/libs/")):
        response.headers.setdefault("Cache-Control", "public, max-age=604800, immutable")
    elif p.startswith(("/static/lessons/", "/static/thumbnails/")):
        response.headers.setdefault("Cache-Control", "public, max-age=86400")
        response.headers.setdefault("Accept-Ranges", "bytes")
    return response

# Mount static uploads directory for video & audio files
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=settings.UPLOAD_DIR), name="static")

# Mount static 3D models and animations directory (ưu tiên frontend/public khi dev, fallback frontend/dist khi deploy Docker/HF Spaces)
frontend_public_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "public"))
frontend_dist_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))
web_assets_root = frontend_public_dir if os.path.exists(os.path.join(frontend_public_dir, "chibi_3d_viewer.html")) else frontend_dist_dir

models_dir = os.path.join(web_assets_root, "models")
if os.path.exists(models_dir):
    app.mount("/models", StaticFiles(directory=models_dir), name="models")

animations_dir = os.path.join(web_assets_root, "animations")
if os.path.exists(animations_dir):
    app.mount("/animations", StaticFiles(directory=animations_dir), name="animations")

libs_dir = os.path.join(web_assets_root, "libs")
if os.path.exists(libs_dir):
    app.mount("/libs", StaticFiles(directory=libs_dir), name="libs")

if os.path.exists(web_assets_root):
    app.mount("/public", StaticFiles(directory=web_assets_root, html=True), name="public")

from fastapi.responses import FileResponse

@app.get("/chibi_3d_viewer.html")
def get_chibi_viewer():
    html_file = os.path.join(web_assets_root, "chibi_3d_viewer.html")
    if os.path.exists(html_file):
        return FileResponse(html_file, media_type="text/html")
    return HTMLResponse("<h1>3D Viewer not found</h1>", status_code=404)

# Include Routers
app.include_router(auth.router, prefix=settings.API_V1_STR)
app.include_router(journey.router, prefix=settings.API_V1_STR)
app.include_router(lessons.router, prefix=settings.API_V1_STR)
app.include_router(speaking.router, prefix=settings.API_V1_STR)
app.include_router(roleplay.router, prefix=settings.API_V1_STR)
app.include_router(gamification.router, prefix=settings.API_V1_STR)
app.include_router(benchmark.router, prefix=settings.API_V1_STR)
app.include_router(ai_speaking.router, prefix=settings.API_V1_STR)
app.include_router(quests.router, prefix=settings.API_V1_STR)
app.include_router(vocabulary.router, prefix=settings.API_V1_STR)

from fastapi import Body
from fastapi.responses import StreamingResponse
import json as _json
import uuid as _uuid

_ASSISTANT_CONVERSATIONS: dict[str, list[dict[str, str]]] = {}

@app.post("/api/assistant/chat")
async def assistant_chat_endpoint(payload: dict = Body(...)):
    """
    Unified AI Companion Chat endpoint (hỗ trợ cả SSE Streaming và JSON) chạy trực tiếp trên Backend chính.
    Tự động luân phiên GEMINI_API_KEY -> GEMINI_API_KEY_2 -> GROK_API_KEY, không bao giờ lỗi streaming exception.
    """
    from app.services.llm_router import generate_assistant_reply

    user_msg = str(payload.get("message") or "").strip()
    if not user_msg:
        raise HTTPException(status_code=400, detail="Tin nhắn không được để trống.")

    conv_id = str(payload.get("conversation_id") or "").strip() or f"conv_{_uuid.uuid4().hex[:10]}"
    want_stream = bool(payload.get("stream", True))
    raw_ctx = payload.get("context")
    if isinstance(raw_ctx, dict):
        companion_name = "Mika" if str(raw_ctx.get("companion_id") or "").lower() == "mika" else "Amai"
        custom_ctx_text = ""
    elif isinstance(raw_ctx, str):
        custom_ctx_text = raw_ctx.strip()
        companion_name = "Mika" if "MIKA" in custom_ctx_text.upper() and "AMAI" not in custom_ctx_text.upper() else "Amai"
    else:
        companion_name = "Amai"
        custom_ctx_text = ""

    history = _ASSISTANT_CONVERSATIONS.setdefault(conv_id, [])
    history.append({"role": "user", "content": user_msg})
    if len(history) > 12:
        history = history[-12:]
        _ASSISTANT_CONVERSATIONS[conv_id] = history

    format_rule = (
        "\nĐỊNH DẠNG BẮT BUỘC (trả lời THẬT NGẮN GỌN 1-2 câu tự nhiên, KHÔNG dùng [Tên] hay ký tự giữ chỗ):\n"
        "【日本語】\n<1-2 câu tiếng Nhật ngắn gọn, tự nhiên>\n"
        "【Tiếng Việt】\n<1-2 câu tiếng Việt tương ứng, xưng mình - bạn>"
    )
    if custom_ctx_text:
        system_prompt = f"{custom_ctx_text}\n{format_rule}"
    else:
        system_prompt = (
            f"Bạn là {companion_name}, trợ lý AI 3D thân thiện của ứng dụng học nói tiếng Nhật BORU. "
            "Không tự xưng thêm '-chan' sau tên mình."
            f"{format_rule}"
        )

    reply_text, provider_used = await generate_assistant_reply(history, system_prompt)
    history.append({"role": "assistant", "content": reply_text})

    if not want_stream:
        return {
            "response": reply_text,
            "conversation_id": conv_id,
            "provider": provider_used,
        }

    async def _sse_generator():
        # Gửi từng đoạn mượt mà theo đúng chuẩn SSE mà aiAssistantService.ts mong đợi
        step = 18
        for i in range(0, len(reply_text), step):
            chunk = reply_text[i:i + step]
            ev = {"chunk": chunk, "done": False, "conversation_id": conv_id}
            yield f"data: {_json.dumps(ev, ensure_ascii=False)}\n\n"
        done_ev = {
            "done": True,
            "full_response": reply_text,
            "conversation_id": conv_id,
            "provider": provider_used,
        }
        yield f"data: {_json.dumps(done_ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@app.post("/api/assistant/transcribe")
async def assistant_transcribe_alias(
    audio_file: Optional[UploadFile] = File(None),
    file: Optional[UploadFile] = File(None),
    language: str = Form("auto"),
    mode: Optional[str] = Form(None),
    prompt: Optional[str] = Form(None),
):
    """
    Fast multilingual STT (Tiếng Việt + Tiếng Nhật) cho Trợ lý AI:
    - Dùng faster-whisper 'base' (greedy beam_size=1, ~0.7s) tự nhận diện cả Tiếng Việt lẫn Tiếng Nhật.
    """
    import asyncio
    import tempfile
    from app.services.pronunciation import AudioPreprocessor, AudioQualityException, SpeechRecognizer

    target_file = audio_file or file
    if not target_file:
        raise HTTPException(status_code=400, detail="Thiếu file âm thanh")

    content = await target_file.read()
    if len(content) < 100:
        return {"text": "", "status": "error", "error": "File âm thanh quá ngắn"}

    ext = os.path.splitext(target_file.filename or "")[1] or ".m4a"
    fd, temp_path = tempfile.mkstemp(suffix=ext, prefix="boru_assist_stt_")
    os.close(fd)
    wav_path: Optional[str] = None
    try:
        def _fast_multilingual_stt():
            with open(temp_path, "wb") as f:
                f.write(content)
            try:
                _, w_path, _ = AudioPreprocessor.process_audio(temp_path)
            except Exception as prep_err:
                # Cho phép câu hỏi ngắn / nhỏ tiếng / container iOS mp4-m4a vẫn qua Whisper (PyAV giải mã trực tiếp)
                print(f"[ASSIST STT] Preprocessor fallback to raw file ({prep_err})")
                w_path = temp_path
            # Dùng model 'small' (độ chính xác cao cho cả Tiếng Việt & Tiếng Nhật)
            rec = SpeechRecognizer.get_instance(model_size=os.getenv("BORU_ASR_MODEL", "small"))
            lang_arg = None if (not language or language == "auto" or mode == "conversation") else language
            default_prompt = prompt or "Xin chào Amai, Mika. こんにちは、ありがとう、日本語で何と言いますか？"
            res = rec.transcribe(
                w_path,
                initial_prompt=default_prompt,
                need_word_timestamps=False,
                fast_mode=True,
                language=lang_arg,
            )
            # Nếu chế độ auto trả về rỗng trên clip ngắn từ điện thoại -> thử lại ép tiếng Nhật rồi tiếng Việt không prompt
            if not (res.recognized_text or "").strip() and lang_arg is None:
                for fallback_lang in ("ja", "vi"):
                    res_try = rec.transcribe(
                        w_path,
                        initial_prompt=None,
                        need_word_timestamps=False,
                        fast_mode=True,
                        language=fallback_lang,
                    )
                    if (res_try.recognized_text or "").strip():
                        res = res_try
                        break
            return w_path, res

        wav_path, asr_res = await asyncio.to_thread(_fast_multilingual_stt)
        text_out = (asr_res.recognized_text or "").strip()
        return {
            "text": text_out,
            "language": asr_res.language,
            "confidence": asr_res.confidence,
            "status": "success" if text_out else "empty",
        }
    except Exception as exc:
        return {"text": "", "status": "error", "error": str(exc)}
    finally:
        for p in {temp_path, wav_path}:
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

@app.on_event("startup")
async def on_startup():
    # Ensure data and upload directories exist
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(backend_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    
    # Check if database already seeded
    db_file = os.path.join(data_dir, "learn_speak.db")
    if not os.path.exists(db_file):
        try:
            await seed_database()
        except Exception as e:
            print(f"Seed database warning: {e}")
    else:
        print("Database ready: KOTOHA 4-Season Master Curriculum active.")

    # Ensure new tables & columns exist safely without dropping existing data
    try:
        from app.core.database import engine, Base
        import app.models.models  # noqa: F401
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Safe additive migration for ai_speaking_sessions if created with legacy schema
        conn_sync = sqlite3.connect(db_file)
        cur = conn_sync.cursor()
        cur.execute("PRAGMA table_info(ai_speaking_sessions)")
        existing_cols = {row[1] for row in cur.fetchall()}
        migrations = [
            ("status", "VARCHAR(30) DEFAULT 'IN_PROGRESS' NOT NULL"),
            ("scenario_title", "VARCHAR(200)"),
            ("scenario_context", "TEXT"),
            ("script_id", "INTEGER"),
            ("script_version", "INTEGER DEFAULT 1"),
            ("current_turn_index", "INTEGER DEFAULT 0"),
            ("topics_json", "TEXT"),
            ("source_video_ids_json", "TEXT"),
            ("total_targets", "INTEGER DEFAULT 0"),
            ("mastered_count", "INTEGER DEFAULT 0"),
            ("stars_earned", "INTEGER DEFAULT 0"),
            ("conversation_history_json", "TEXT"),
            ("completed_at", "DATETIME"),
        ]
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE ai_speaking_sessions ADD COLUMN {col_name} {col_def}")

        # Safe additive migration for journey_nodes and video_lessons
        cur.execute("PRAGMA table_info(journey_nodes)")
        jn_cols = {row[1] for row in cur.fetchall()}
        jn_migrations = [
            ("node_key", "VARCHAR(120)"),
            ("sentence_count", "INTEGER DEFAULT 0"),
            ("checkpoint_start_sentence", "INTEGER"),
            ("checkpoint_end_sentence", "INTEGER"),
            ("source_lesson_id", "INTEGER"),
        ]
        for col_name, col_def in jn_migrations:
            if col_name not in jn_cols:
                cur.execute(f"ALTER TABLE journey_nodes ADD COLUMN {col_name} {col_def}")

        cur.execute("PRAGMA table_info(video_lessons)")
        vl_cols = {row[1] for row in cur.fetchall()}
        vl_migrations = [
            ("stage_id", "INTEGER"),
            ("source_folder", "VARCHAR(255)"),
        ]
        for col_name, col_def in vl_migrations:
            if col_name not in vl_cols:
                cur.execute(f"ALTER TABLE video_lessons ADD COLUMN {col_name} {col_def}")

        cur.execute("PRAGMA table_info(users)")
        u_cols = {row[1] for row in cur.fetchall()}
        u_migrations = [
            ("last_streak_video_date", "VARCHAR(20)"),
            ("timezone", "VARCHAR(64) DEFAULT 'Asia/Ho_Chi_Minh'"),
            ("longest_streak", "INTEGER DEFAULT 0"),
            ("streak_shields", "INTEGER DEFAULT 0"),
            ("last_shield_used_date", "VARCHAR(20)"),
            ("bond_points", "INTEGER DEFAULT 0"),
            ("equipped_fx_code", "VARCHAR(64) DEFAULT ''"),
        ]
        for col_name, col_def in u_migrations:
            if col_name not in u_cols:
                cur.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

        cur.execute("PRAGMA table_info(user_speaking_records)")
        sr_cols = {row[1] for row in cur.fetchall()}
        if sr_cols:
            for col_name in ("pitch_score", "rhythm_score", "completeness_score"):
                if col_name not in sr_cols:
                    cur.execute(f"ALTER TABLE user_speaking_records ADD COLUMN {col_name} FLOAT DEFAULT 0.0")

        cur.execute("PRAGMA table_info(shop_items)")
        si_cols = {row[1] for row in cur.fetchall()}
        if "character_type" not in si_cols:
            cur.execute("ALTER TABLE shop_items ADD COLUMN character_type VARCHAR(30)")

        cur.execute("PRAGMA table_info(user_hint_wallets)")
        hw_cols = {row[1] for row in cur.fetchall()}
        if "per_node_free_json" not in hw_cols:
            cur.execute("ALTER TABLE user_hint_wallets ADD COLUMN per_node_free_json TEXT DEFAULT '{}'")

        cur.execute("PRAGMA table_info(user_noted_words)")
        nw_cols = {row[1] for row in cur.fetchall()}
        if nw_cols:
            for col_name, col_def in [
                ("source_sentence_vi", "TEXT"),
                ("review_level", "INTEGER DEFAULT 0 NOT NULL"),
                ("review_count", "INTEGER DEFAULT 0 NOT NULL"),
                ("next_review_at", "DATETIME"),
            ]:
                if col_name not in nw_cols:
                    cur.execute(f"ALTER TABLE user_noted_words ADD COLUMN {col_name} {col_def}")

        conn_sync.commit()
        conn_sync.close()

        # Sync Chapter 1 dynamic journey (35-sentence checkpoints + Lucky Nodes + Chapter Boss)
        from app.core.database import AsyncSessionLocal
        from app.services.journey_builder_service import JourneyBuilderService
        async with AsyncSessionLocal() as db:
            sync_summary = await JourneyBuilderService.sync_chapter_journey(db=db, stage_id=1)
            print(
                f"Dynamic Journey synced (Chapter 1): {sync_summary['total_videos']} videos, "
                f"{sync_summary['total_sentences']} sentences, "
                f"{sync_summary['ai_speaking_count']} AI Speaking, "
                f"{sync_summary['lucky_count']} Lucky Nodes."
            )
    except Exception as mig_err:
        print(f"DB migration warning: {mig_err}")

    # Auto-cleanup old user audio recordings (>30 days) to prevent unbounded disk bloat
    try:
        import time
        audio_dir = os.path.join(settings.UPLOAD_DIR, "audio")
        if os.path.isdir(audio_dir):
            cutoff = time.time() - 30 * 86400
            removed = 0
            for fn in os.listdir(audio_dir):
                fpath = os.path.join(audio_dir, fn)
                if os.path.isfile(fpath) and os.path.getmtime(fpath) < cutoff:
                    try:
                        os.remove(fpath)
                        removed += 1
                    except Exception:
                        pass
            if removed > 0:
                print(f"[Audio Cleanup] Removed {removed} expired recordings (>30 days).")
    except Exception as clean_err:
        print(f"[Audio Cleanup] Warning: {clean_err}")

    # Warm up Whisper + Pronunciada ZIPA ONNX + SudachiPy in background so first recording has 0ms cold-start
    import asyncio
    def _warmup_pronunciation_models():
        try:
            import tempfile, wave, numpy as np
            from app.services.pronunciation.speech_recognizer import SpeechRecognizer
            from app.services.pronunciation.pronunciation_scorer import PronunciationScorer
            from app.services.pronunciation.text_audio_aligner import TextAudioAligner

            TextAudioAligner.get_tokenizer()
            SpeechRecognizer.get_instance(model_size="base")
            asr_model = os.getenv("BORU_ASR_MODEL", "small")
            if asr_model != "base":
                SpeechRecognizer.get_instance(model_size=asr_model)

            fd, tmp_wav = tempfile.mkstemp(suffix=".wav", prefix="boru_warmup_")
            os.close(fd)
            try:
                sr = 16000
                t = np.linspace(0, 0.5, int(sr * 0.5), endpoint=False)
                pcm = (np.sin(2 * np.pi * 220 * t) * 4000).astype(np.int16)
                with wave.open(tmp_wav, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sr)
                    wf.writeframes(pcm.tobytes())
                PronunciationScorer.score(tmp_wav, "こんにちは")
            finally:
                if os.path.exists(tmp_wav):
                    try:
                        os.remove(tmp_wav)
                    except Exception:
                        pass
            print("[BORU WARMUP] Whisper base + Pronunciada ZIPA ONNX + SudachiPy ready in RAM.")
        except Exception as warm_err:
            print(f"[BORU WARMUP] Non-fatal warmup warning: {warm_err}")

    async def _delayed_warmup():
        # Nhường CPU lúc vừa khởi động để health-check HTTP của Hugging Face/Docker trả về 200 ngay lập tức
        await asyncio.sleep(5)
        await asyncio.to_thread(_warmup_pronunciation_models)

    asyncio.create_task(_delayed_warmup())

@app.api_route("/api/health", methods=["GET", "HEAD"])
@app.api_route("/health", methods=["GET", "HEAD"])
def api_health():
    return {
        "app": settings.PROJECT_NAME,
        "version": "1.0.0",
        "docs": "/docs",
        "db_viewer": "/db-viewer",
        "upload_video_ui": "/upload-video",
        "status": "healthy"
    }

@app.api_route("/config", methods=["GET", "HEAD"])
def hf_gradio_compat_config():
    return {"version": "5.29.0", "mode": "blocks", "status": "ok"}

@app.api_route("/", methods=["GET", "HEAD"])
def root():
    dist_index = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist", "index.html"))
    if os.path.exists(dist_index):
        return FileResponse(dist_index, media_type="text/html")
    return api_health()

@app.get("/db-viewer", response_class=HTMLResponse)
def database_viewer(table: str = "users"):
    if not getattr(settings, "ENABLE_DB_VIEWER", True):
        raise HTTPException(status_code=403, detail="Database viewer is disabled.")
    db_path = settings._default_db if os.path.exists(settings._default_db) else "./data/learn_speak.db"
    if not os.path.exists(db_path):
        return """
        <!DOCTYPE html><html><body style="font-family:sans-serif;padding:30px;background:#0F172A;color:white;">
        <h2>Chưa tìm thấy file SQLite data/learn_speak.db</h2>
        <p>Vui lòng chạy backend hoặc chạy file <b>backend/reseed_db.bat</b> để khởi tạo cơ sở dữ liệu nhé!</p>
        </body></html>
        """

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
    tables = [row["name"] for row in cursor.fetchall()]

    if table not in tables and tables:
        table = tables[0]

    columns = []
    rows = []
    total_count = 0
    if table:
        cursor.execute(f"PRAGMA table_info({table});")
        columns = [col["name"] for col in cursor.fetchall()]
        cursor.execute(f"SELECT COUNT(*) FROM {table};")
        total_count = cursor.fetchone()[0]
        cursor.execute(f"SELECT * FROM {table} ORDER BY 1 DESC LIMIT 100;")
        rows = [dict(r) for r in cursor.fetchall()]

    conn.close()

    table_buttons_html = "".join([
        f'<a href="/db-viewer?table={t}" style="text-decoration:none;padding:8px 14px;border-radius:8px;font-size:13px;font-weight:700;display:inline-block;background:{"#10B981;color:#FFFFFF" if t == table else "#1E293B;color:#94A3B8"};border:1px solid {"#059669" if t == table else "#334155"}">{t}</a>'
        for t in tables
    ])

    import html as _html
    _sensitive_cols = {"hashed_password", "custom_api_key", "password", "secret"}
    thead_html = "".join([f'<th style="padding:10px 14px;text-align:left;border-bottom:2px solid #334155;color:#A7F3D0;font-size:12px;text-transform:uppercase;letter-spacing:0.5px;">{_html.escape(str(c))}</th>' for c in columns])

    tbody_rows = []
    for r in rows:
        cells = "".join([
            f'<td style="padding:10px 14px;border-bottom:1px solid #1E293B;font-size:13px;color:#E2E8F0;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">'
            f'{"••••••••" if (str(c).lower() in _sensitive_cols and r.get(c)) else _html.escape(str(r.get(c, "") if r.get(c) is not None else ""))}'
            f'</td>'
            for c in columns
        ])
        tbody_rows.append(f'<tr style="transition:background 0.15s;" onmouseover="this.style.background=\'#1E293B\'" onmouseout="this.style.background=\'transparent\'">{cells}</tr>')
    tbody_html = "".join(tbody_rows) if tbody_rows else f'<tr><td colspan="{len(columns) or 1}" style="padding:24px;text-align:center;color:#64748B;">Bảng này chưa có dữ liệu nào.</td></tr>'

    return f"""
    <!DOCTYPE html>
    <html lang="vi">
    <head>
        <meta charset="UTF-8">
        <title>KOTOHA - Trình Xem Cơ Sở Dữ Liệu SQLite</title>
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0B0F19; color: #F8FAFC; margin: 0; padding: 24px; }}
            .container {{ max-width: 1300px; margin: 0 auto; }}
            .header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; border-bottom: 1px solid #1E293B; padding-bottom: 16px; }}
            h1 {{ font-size: 20px; color: #10B981; margin: 0; }}
            .tables-nav {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 20px; }}
            .card {{ background: #0F172A; border-radius: 12px; border: 1px solid #1E293B; overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.3); }}
            .table-info {{ padding: 12px 18px; background: #131D31; border-bottom: 1px solid #1E293B; font-size: 13px; color: #94A3B8; display: flex; justify-content: space-between; align-items: center; }}
            .table-wrap {{ overflow-x: auto; }}
            table {{ width: 100%; border-collapse: collapse; }}
            .refresh-btn {{ background: #059669; color: white; border: none; padding: 6px 14px; border-radius: 6px; font-weight: 700; cursor: pointer; text-decoration: none; font-size: 12px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div>
                    <h1>📊 Trình Xem Dữ Liệu SQLite (data/learn_speak.db)</h1>
                    <p style="color:#64748B;font-size:13px;margin:4px 0 0 0;">Hiển thị trực quan toàn bộ các bảng dữ liệu trong hệ thống KOTOHA</p>
                </div>
                <div style="display:flex;gap:10px;align-items:center;">
                    <a href="/upload-video" class="refresh-btn" style="background:#2563EB;">🎬 Quản lý Video</a>
                    <a href="/docs" class="refresh-btn" style="background:#7C3AED;">📖 Swagger API</a>
                    <a href="/db-viewer?table={table}" class="refresh-btn">🔄 Làm mới dữ liệu</a>
                </div>
            </div>

            <div class="tables-nav">
                {table_buttons_html}
            </div>

            <div class="card">
                <div class="table-info">
                    <span>Đang xem bảng: <b style="color:#10B981;font-size:14px;">{table}</b> ({total_count} bản ghi)</span>
                    <span>Đường dẫn tệp: <code style="color:#A7F3D0;background:#1E293B;padding:3px 8px;border-radius:4px;">learnSpeak/backend/data/learn_speak.db</code></span>
                </div>
                <div class="table-wrap">
                    <table>
                        <thead><tr>{thead_html}</tr></thead>
                        <tbody>{tbody_html}</tbody>
                    </table>
                </div>
            </div>
        </div>
    </body>
    </html>
    """

@app.get("/upload-video", response_class=HTMLResponse)
def upload_video_page():
    return """
    <!DOCTYPE html>
    <html lang="vi">
    <head>
        <meta charset="UTF-8">
        <title>LearnSpeak AI - Quản Trị & Tải Lên Video</title>
        <style>
            body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0F172A; color: #F8FAFC; display: flex; justify-content: center; align-items: center; min-height: 100vh; margin: 0; padding: 20px; }
            .card { background: #1E293B; border-radius: 16px; padding: 32px; width: 100%; max-width: 520px; box-shadow: 0 10px 25px rgba(0,0,0,0.3); border: 1px solid #334155; }
            h1 { font-size: 20px; color: #10B981; margin-top: 0; }
            label { display: block; font-size: 13px; font-weight: 600; margin-top: 14px; margin-bottom: 6px; color: #94A3B8; }
            input, select, textarea { width: 100%; padding: 10px; border-radius: 8px; border: 1px solid #475569; background: #0F172A; color: #FFFFFF; font-size: 14px; box-sizing: border-box; }
            button { width: 100%; margin-top: 24px; padding: 12px; background: #059669; color: white; border: none; border-radius: 10px; font-weight: 700; font-size: 15px; cursor: pointer; transition: 0.2s; }
            button:hover { background: #10B981; }
            .hint { font-size: 12px; color: #64748B; margin-top: 14px; line-height: 1.5; }
        </style>
    </head>
    <body>
        <div class="card">
            <h1>🎬 Tải Lên Video Bài Học (LearnSpeak AI)</h1>
            <form action="/api/v1/lessons/upload-video" method="post" enctype="multipart/form-data">
                <label>Tiêu đề bài học</label>
                <input type="text" name="title" placeholder="VD: Luyện nói: Aoi chào hỏi buổi sáng" required />
                <label>Chọn trạm bài học (Node ID)</label>
                <select name="node_id">
                    <option value="1">Trạm 1: Chào hỏi sáng (Shadowing)</option>
                    <option value="2">Trạm 2: Đóng vai đối đáp (Roleplay)</option>
                    <option value="6">Trạm 6: Quán mì Ramen (Shadowing)</option>
                    <option value="7">Trạm 7: Đóng vai Quán mì (Roleplay)</option>
                </select>
                <label>Thời lượng (giây)</label>
                <input type="number" name="duration_seconds" value="10" required />
                <label>Chọn tệp Video (.mp4)</label>
                <input type="file" name="video_file" accept="video/mp4,video/*" required />
                <button type="submit">🚀 Tải Video Lên Server</button>
            </form>
            <p class="hint">📁 Video sau khi tải lên sẽ được lưu an toàn tại thư mục <b>backend/uploads/videos/</b> và tự động kết nối vào cơ sở dữ liệu SQLite.</p>
        </div>
    </body>
    </html>
    """

# Optional: Serve built Expo Web PWA (`frontend/dist`) directly from FastAPI for 1-server deployment
if os.path.exists(os.path.join(frontend_dist_dir, "index.html")):
    for _sub in ("_expo", "assets", "audio", "images"):
        _sub_path = os.path.join(frontend_dist_dir, _sub)
        if os.path.exists(_sub_path):
            app.mount(f"/{_sub}", StaticFiles(directory=_sub_path), name=f"dist_{_sub}")

    @app.get("/manifest.json")
    def get_pwa_manifest():
        return FileResponse(os.path.join(frontend_dist_dir, "manifest.json"), media_type="application/manifest+json")

    @app.get("/apple-touch-icon.png")
    def get_apple_touch_icon():
        return FileResponse(os.path.join(frontend_dist_dir, "apple-touch-icon.png"), media_type="image/png")

    @app.get("/icon-512.png")
    def get_pwa_icon_512():
        return FileResponse(os.path.join(frontend_dist_dir, "icon-512.png"), media_type="image/png")

    @app.get("/favicon.ico")
    def get_pwa_favicon():
        fav = os.path.join(frontend_dist_dir, "favicon.ico")
        if os.path.exists(fav):
            return FileResponse(fav)
        return FileResponse(os.path.join(frontend_dist_dir, "apple-touch-icon.png"), media_type="image/png")

    @app.get("/app", response_class=HTMLResponse)
    @app.get("/app/{full_path:path}", response_class=HTMLResponse)
    def serve_web_app_subpath(full_path: str = ""):
        return FileResponse(os.path.join(frontend_dist_dir, "index.html"), media_type="text/html")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
