from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.core.database import get_db
from app.core.security import require_authenticated_user_id
from app.models.models import SubtitleSentence, UserSpeakingRecord, User, UserNodeProgress
from app.schemas.schemas import (
    SpeechEvaluationRequest,
    SpeechEvaluationResponse,
    AISpeakingTurnRequest,
    AISpeakingTurnResponse,
    ChapterBossTurnRequest,
    ChapterBossTurnResponse,
)
from app.services.speech_service import SpeechService
from app.services.pronunciation import (
    PronunciationEngine,
    AdaptivePracticeManager,
    AudioPreprocessor,
    AudioQualityException,
    SpeechRecognizer,
)
from app.services.gamification_service import GamificationService
from app.core.config import settings
from typing import Optional
import asyncio
import io
import json
import os
import re
import tempfile
import uuid

try:
    from gtts import gTTS
except ImportError:
    gTTS = None

router = APIRouter(prefix="/speaking", tags=["speaking"])

# In-memory store for 2-stage fast+detail pronunciation jobs (TTL 5 minutes)
_EVAL_JOBS: dict[str, dict] = {}

def _cleanup_expired_jobs() -> None:
    import time
    now = time.time()
    expired = [jid for jid, item in _EVAL_JOBS.items() if now - item.get("created_at", 0) > 300]
    for jid in expired:
        _EVAL_JOBS.pop(jid, None)

async def _run_detail_evaluation_job(
    job_id: str,
    sentence_id: int,
    japanese_text: str,
    user_id: int,
    saved_audio_url: Optional[str],
    ctx: dict,
) -> None:
    import asyncio
    from app.services.pronunciation import PronunciationEngine
    from app.core.database import AsyncSessionLocal

    try:
        engine_res = await asyncio.to_thread(PronunciationEngine.assess_detail_from_context, ctx)
        overall_sc = float(engine_res.get("overallScore", 0))
        rec_text = engine_res.get("recognizedText", "")
        acc_sc = float(engine_res.get("accuracyScore", 0))
        flu_sc = float(engine_res.get("fluencyScore", 0))
        comp_sc = float(engine_res.get("completenessScore", 100))
        rhy_sc = float(engine_res.get("rhythmScore", 80))
        pit_sc = float(engine_res["pitchScore"]) if engine_res.get("pitchScore") is not None else None
        words_fb = engine_res.get("words", [])
        ai_advice = engine_res.get("ai_advice", "Hoàn thành bài luyện phát âm.")
        need_rerecord = engine_res.get("status") in ("error", "low_confidence")
        stars = 3 if overall_sc >= 85 else 2 if overall_sc >= 70 else 1 if overall_sc >= 50 else 0

        resp = SpeechEvaluationResponse(
            sentence_id=sentence_id,
            transcribed_text=rec_text,
            target_text=japanese_text,
            accuracy_score=acc_sc,
            fluency_score=flu_sc,
            pronunciation_score=acc_sc,
            overall_score=overall_sc,
            phoneme_score=acc_sc,
            pitch_score=pit_sc,
            mora_score=rhy_sc,
            pause_score=flu_sc,
            rhythm_score=rhy_sc,
            completeness_score=comp_sc,
            user_audio_url=saved_audio_url,
            strengths=engine_res.get("strengths", []),
            improvements=engine_res.get("improvements", []),
            smart_feedback=engine_res.get("smartFeedback"),
            component_scores=engine_res.get("componentScores"),
            words_feedback=words_fb,
            ai_advice=ai_advice,
            xp_earned=0,
            stars_awarded=stars,
            is_passed=overall_sc >= 40.0 and not need_rerecord,
            status=engine_res.get("status", "success"),
            need_rerecord=need_rerecord,
            error_code=engine_res.get("error_code"),
            confidence=engine_res.get("confidence"),
            job_id=job_id,
            stage="detail",
            is_detail_ready=True,
        )
        # Mark job ready BEFORE DB persistence so frontend gets detailed feedback with zero DB-commit wait
        _EVAL_JOBS[job_id]["result"] = resp.model_dump()
        _EVAL_JOBS[job_id]["ready"] = True

        if not need_rerecord:
            async with AsyncSessionLocal() as session:
                record = UserSpeakingRecord(
                    user_id=user_id,
                    sentence_id=sentence_id,
                    user_audio_url=saved_audio_url,
                    transcribed_text=rec_text,
                    accuracy_score=acc_sc,
                    fluency_score=flu_sc,
                    pronunciation_score=acc_sc,
                    overall_score=overall_sc,
                    word_feedback_json=json.dumps(words_fb, ensure_ascii=False),
                    ai_advice=ai_advice,
                )
                session.add(record)
                await session.commit()

            smart_fb = engine_res.get("smartFeedback")
            if smart_fb and isinstance(smart_fb, dict) and smart_fb.get("items"):
                AdaptivePracticeManager.record_errors(user_id, smart_fb["items"])
    except Exception as e:
        import traceback
        traceback.print_exc()
        _EVAL_JOBS[job_id]["ready"] = True
        _EVAL_JOBS[job_id]["error"] = str(e)


@router.post("/evaluate-fast", response_model=SpeechEvaluationResponse)
async def evaluate_speaking_fast(
    sentence_id: int = Form(...),
    audio_file: UploadFile = File(...),
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
):
    """
    Stage 1 (Fast Result):
    Single audio upload -> decode + Whisper ASR ONCE -> return preliminary result immediately
    while Stage 2 word-level Pronunciada + phonetic analysis runs in background.
    """
    import asyncio
    import time
    from app.services.pronunciation import PronunciationEngine

    _cleanup_expired_jobs()
    result = await db.execute(select(SubtitleSentence).where(SubtitleSentence.id == sentence_id))
    sentence = result.scalars().first()
    if not sentence:
        raise HTTPException(status_code=404, detail="Câu thoại không tồn tại")

    audio_dir = os.path.join(settings.UPLOAD_DIR, "audio")
    os.makedirs(audio_dir, exist_ok=True)
    ext = os.path.splitext(audio_file.filename or "")[1] or ".m4a"
    filename = f"user_{user_id}_{sentence_id}_{uuid.uuid4().hex[:8]}{ext}"
    file_path = os.path.join(audio_dir, filename)
    content = await audio_file.read()
    with open(file_path, "wb") as f:
        f.write(content)
    saved_audio_url = f"/static/audio/{filename}"

    fast_res, ctx = await asyncio.to_thread(
        PronunciationEngine.assess_fast, file_path, sentence.japanese_text
    )

    if ctx is None or fast_res.get("need_rerecord"):
        return SpeechEvaluationResponse(
            sentence_id=sentence.id,
            transcribed_text=fast_res.get("recognizedText", ""),
            target_text=sentence.japanese_text,
            accuracy_score=0.0,
            fluency_score=0.0,
            pronunciation_score=0.0,
            overall_score=0.0,
            user_audio_url=saved_audio_url,
            words_feedback=[],
            ai_advice=fast_res.get("ai_advice", "Âm thanh chưa đủ rõ."),
            xp_earned=0,
            stars_awarded=0,
            is_passed=False,
            status=fast_res.get("status", "low_confidence"),
            need_rerecord=True,
            error_code=fast_res.get("error_code"),
            confidence=fast_res.get("confidence", 0.0),
            stage="detail",
            is_detail_ready=True,
        )

    job_id = uuid.uuid4().hex[:12]
    _EVAL_JOBS[job_id] = {"created_at": time.time(), "ready": False, "result": None, "error": None}
    asyncio.create_task(
        _run_detail_evaluation_job(
            job_id=job_id,
            sentence_id=sentence.id,
            japanese_text=sentence.japanese_text,
            user_id=user_id,
            saved_audio_url=saved_audio_url,
            ctx=ctx,
        )
    )

    prelim_score = float(fast_res.get("overallScore", 0))
    return SpeechEvaluationResponse(
        sentence_id=sentence.id,
        transcribed_text=fast_res.get("recognizedText", ""),
        target_text=sentence.japanese_text,
        accuracy_score=prelim_score,
        fluency_score=prelim_score,
        pronunciation_score=prelim_score,
        overall_score=prelim_score,
        user_audio_url=saved_audio_url,
        words_feedback=fast_res.get("words", []),
        ai_advice=fast_res.get("ai_advice", "Đang phân tích chi tiết từng từ..."),
        xp_earned=0,
        stars_awarded=3 if prelim_score >= 85 else 2 if prelim_score >= 70 else 1 if prelim_score >= 50 else 0,
        is_passed=prelim_score >= 40.0,
        status="success",
        need_rerecord=False,
        confidence=fast_res.get("confidence"),
        job_id=job_id,
        stage="fast",
        is_detail_ready=False,
    )


@router.get("/evaluate-detail/{job_id}")
async def get_speaking_evaluation_detail(job_id: str):
    """Stage 2 polling endpoint returning word-level pronunciation assessment once ready."""
    job = _EVAL_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên phân tích phát âm")
    if not job.get("ready"):
        return {"job_id": job_id, "stage": "fast", "is_detail_ready": False}
    if job.get("error") and not job.get("result"):
        raise HTTPException(status_code=500, detail=job["error"])
    return job["result"]

@router.post("/evaluate", response_model=SpeechEvaluationResponse)
async def evaluate_speaking(
    req: SpeechEvaluationRequest,
    user_id: int = 1,
    db: AsyncSession = Depends(get_db)
):
    # Fetch sentence
    result = await db.execute(select(SubtitleSentence).where(SubtitleSentence.id == req.sentence_id))
    sentence = result.scalars().first()
    if not sentence:
        raise HTTPException(status_code=404, detail="Câu thoại không tồn tại")

    user_speech = req.transcribed_text or ""
    eval_result = SpeechService.evaluate_transcription(sentence.japanese_text, user_speech)

    overall_score = eval_result["overall_score"]
    # Theo quy tắc Master Prompt Phần VIII: KHÔNG cộng XP trong lúc luyện từng câu!
    # XP sẽ được tổng kết 1 lần khi hoàn thành toàn bộ bài học qua /gamification/complete-lesson-video.
    stars = 3 if overall_score >= 85 else 2 if overall_score >= 70 else 1 if overall_score >= 50 else 0
    sentence_potential_xp = round(overall_score / 100.0, 2)

    # Save speaking record
    record = UserSpeakingRecord(
        user_id=user_id,
        sentence_id=sentence.id,
        transcribed_text=user_speech,
        accuracy_score=eval_result["accuracy_score"],
        fluency_score=eval_result["fluency_score"],
        pronunciation_score=eval_result["pronunciation_score"],
        overall_score=overall_score,
        word_feedback_json=json.dumps(eval_result["words_feedback"], ensure_ascii=False),
        ai_advice=eval_result["ai_advice"]
    )
    db.add(record)
    await db.commit()

    # Ghi nhận lỗi vào AdaptivePracticeManager nếu có smart_feedback
    if eval_result.get("smart_feedback"):
        smart_items = eval_result["smart_feedback"].get("items", []) if isinstance(eval_result["smart_feedback"], dict) else []
        if smart_items:
            AdaptivePracticeManager.record_errors(user_id, smart_items)

    return SpeechEvaluationResponse(
        sentence_id=sentence.id,
        transcribed_text=user_speech,
        target_text=sentence.japanese_text,
        accuracy_score=eval_result["accuracy_score"],
        fluency_score=eval_result["fluency_score"],
        pronunciation_score=eval_result["pronunciation_score"],
        overall_score=overall_score,
        phoneme_score=eval_result.get("phoneme_score"),
        pitch_score=eval_result.get("pitch_score"),
        mora_score=eval_result.get("mora_score"),
        pause_score=eval_result.get("pause_score"),
        rhythm_score=eval_result.get("rhythm_score"),
        completeness_score=eval_result.get("completeness_score"),
        user_audio_url=saved_audio_url,
        strengths=eval_result.get("strengths"),
        improvements=eval_result.get("improvements"),
        smart_feedback=eval_result.get("smart_feedback"),
        component_scores=eval_result.get("component_scores"),
        mora_pacing=eval_result.get("mora_pacing"),
        pitch_pattern=eval_result.get("pitch_pattern"),
        words_feedback=eval_result["words_feedback"],
        morae_feedback=eval_result.get("morae_feedback"),
        ai_advice=eval_result["ai_advice"],
        xp_earned=0,
        stars_awarded=stars,
        is_passed=eval_result["is_passed"]
    )


@router.post("/assess-pronunciation")
async def assess_pronunciation(
    audio_file: UploadFile = File(...),
    reference_text: str = Form(...),
    language: str = Form("ja-JP"),
    user_id: int = 1,
    sentence_id: Optional[int] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """
    BORU Japanese Pronunciation Assessment Engine API.
    Accepts user audio recording and target reference Japanese text.
    Evaluates phoneme-by-phoneme, mora timing, speech accuracy, fluency and completeness.
    """
    if not audio_file:
        raise HTTPException(status_code=400, detail="Thiếu file âm thanh ghi âm")

    content = await audio_file.read()
    if len(content) < 100:
        raise HTTPException(status_code=400, detail="File âm thanh quá nhỏ hoặc rỗng")

    # Save audio copy to uploads for records
    audio_dir = os.path.join(settings.UPLOAD_DIR, "audio")
    os.makedirs(audio_dir, exist_ok=True)
    ext = os.path.splitext(audio_file.filename or "")[1] or ".webm"
    filename = f"assess_user_{user_id}_{uuid.uuid4().hex[:8]}{ext}"
    saved_path = os.path.join(audio_dir, filename)
    with open(saved_path, "wb") as f:
        f.write(content)

    # Run Local Open-Source Assessment Engine on worker thread so asyncio loop is never blocked
    result = await asyncio.to_thread(
        PronunciationEngine.assess,
        saved_path,
        reference_text,
        language,
    )

    # Ghi nhận các lỗi vào AdaptivePracticeManager để theo dõi tiến bộ thích ứng
    if result.get("status") == "success":
        smart_fb = result.get("smartFeedback")
        if smart_fb and isinstance(smart_fb, dict) and "items" in smart_fb:
            AdaptivePracticeManager.record_errors(user_id, smart_fb["items"])

    # If sentence_id provided, record into database
    if sentence_id and result.get("status") == "success":
        try:
            record = UserSpeakingRecord(
                user_id=user_id,
                sentence_id=sentence_id,
                user_audio_url=f"/static/audio/{filename}",
                transcribed_text=result.get("recognizedText", ""),
                accuracy_score=float(result.get("accuracyScore", 0)),
                fluency_score=float(result.get("fluencyScore", 0)),
                pronunciation_score=float(result.get("accuracyScore", 0)),
                overall_score=float(result.get("overallScore", 0)),
                word_feedback_json=json.dumps(result.get("words", []), ensure_ascii=False),
                ai_advice=result.get("ai_advice", "")
            )
            db.add(record)
            await db.commit()
        except Exception as e:
            print(f"[BORU Assess] Record save warning: {e}")

    result["user_audio_url"] = f"/static/audio/{filename}"
    return result


@router.post("/assess-word")
async def assess_single_word(
    audio_file: UploadFile = File(...),
    word_text: str = Form(...),
    user_id: int = 1,
    sentence_id: Optional[int] = Form(None),
    error_type: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db)
):
    """
    Đánh giá riêng từng từ bị lỗi mà không bắt người học phải nói lại cả câu.
    Cung cấp phản hồi tức thì và cập nhật tiến bộ học tập thích ứng (Adaptive Practice).
    """
    if not audio_file:
        raise HTTPException(status_code=400, detail="Thiếu file âm thanh ghi âm từ")

    content = await audio_file.read()
    if len(content) < 100:
        raise HTTPException(status_code=400, detail="File âm thanh quá nhỏ")

    audio_dir = os.path.join(settings.UPLOAD_DIR, "audio")
    os.makedirs(audio_dir, exist_ok=True)
    ext = os.path.splitext(audio_file.filename or "")[1] or ".webm"
    filename = f"word_{user_id}_{uuid.uuid4().hex[:8]}{ext}"
    saved_path = os.path.join(audio_dir, filename)
    with open(saved_path, "wb") as f:
        f.write(content)

    result = await asyncio.to_thread(
        PronunciationEngine.assess,
        saved_path,
        word_text,
        "ja-JP",
    )

    # Ghi nhận kết quả luyện tập từ vào AdaptivePracticeManager
    if result.get("status") == "success":
        score = result.get("overallScore", 0)
        status = "correct" if score >= 80 else "warning" if score >= 50 else "error"
        AdaptivePracticeManager.record_word_practice(
            user_id=user_id,
            word=word_text,
            score=score,
            status=status,
            error_type=error_type
        )

    result["user_audio_url"] = f"/static/audio/{filename}"
    return result


@router.get("/weak-points")
async def get_user_weak_points(user_id: int = 1):
    """
    Lấy danh sách các loại lỗi người dùng hay mắc phải nhất và bài tập củng cố được cá nhân hóa
    """
    return AdaptivePracticeManager.get_user_weak_points(user_id)


# ─────────────────────────────────────────────────────────────────────────────
# AI SPEAKING NODE (Hội thoại AI tương tác mở - Node 6 & Node 10)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/turn", response_model=AISpeakingTurnResponse)
async def ai_speaking_turn(
    req: AISpeakingTurnRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Xử lý một lượt đối đáp trong node AI Speaking.
    Phân tích câu thoại tiếng Nhật của người học, phản hồi tự nhiên, hướng dẫn gợi ý câu tiếp theo.
    """
    user_msg = (req.user_message or "").strip()
    turn_count = len(req.history) // 2 + 1
    is_last_turn = turn_count >= 3

    # Phản hồi thông minh theo ngữ cảnh node 6 (Chặng 1) hoặc node 10 (Chặng 2)
    if req.node_id == 6:
        # AI Speaking 1: Quán trà & Chào hỏi kết bạn mùa xuân
        responses = [
            {
                "ai_reply": "こんにちは！いいお天気ですね。お茶屋で何を飲みますか？",
                "ai_translation": "Xin chào! Thời tiết đẹp quá nhỉ. Bạn muốn uống gì ở quán trà?",
                "ai_furigana": "こんにちは！いいお天[てん]気[き]ですね。お茶[ちゃ]屋[や]で何[なに]を飲[の]みますか？",
                "grammar_tip": "Mẫu câu『〜を飲みますか』dùng để hỏi lịch sự đối phương muốn uống gì.",
                "suggestions": [
                    "抹茶ラテをお願いします。(Cho tôi một matcha latte.)",
                    "緑茶を一杯ください。(Cho tôi một tách trà xanh.)",
                    "おすすめは何ですか？(Quán có món gì đặc biệt không?)"
                ]
            },
            {
                "ai_reply": "抹茶ですね！とてもおいしいですよ。日本には旅行ですか、それとも留学ですか？",
                "ai_translation": "Matcha à! Ngon lắm đó nha. Bạn sang Nhật du lịch hay du học vậy?",
                "ai_furigana": "抹[まっ]茶[ちゃ]ですね！とてもおいしいですよ。日[に]本[ほん]には旅[りょ]行[こう]ですか、それとも留[りゅう]学[がく]ですか？",
                "grammar_tip": "『それとも』dùng để liên kết câu hỏi lựa chọn A hay là B.",
                "suggestions": [
                    "ベトナムからの留学生です。(Tôi là du học sinh đến từ Việt Nam.)",
                    "日本語を勉強しに来ました。(Tôi đến để học tiếng Nhật.)",
                    "旅行で来ました！(Tôi đi du lịch ạ!)"
                ]
            },
            {
                "ai_reply": "すごいですね！日本語がとてもお上手です。これからも一緒に頑張りましょうね！",
                "ai_translation": "Tuyệt vời quá! Tiếng Nhật của bạn rất cừ đấy. Cùng nhau cố gắng học nhé!",
                "ai_furigana": "すごいですね！日[に]本[ほん]語[ご]がとてもお上[じょう]手[ず]です。これからも一[いっ]緒[しょ]に頑[がん]張[ば]りましょうね！",
                "grammar_tip": "『お上手（おじょうず）』khen ngợi sự thành thạo của đối phương.",
                "suggestions": [
                    "ありがとうございます！(Cảm ơn bạn nhiều!)",
                    "まだまだですが、頑張ります！(Tôi vẫn còn phải học nhiều, sẽ cố gắng!)"
                ]
            }
        ]
    else:
        # AI Speaking 2 (Node 10): Nhà ga & Kỷ niệm lễ hội mùa xuân
        responses = [
            {
                "ai_reply": "駅前で桜まつりをやっていますよ！一緒に行ってみませんか？",
                "ai_translation": "Trước ga đang có lễ hội hoa anh đào đó! Bạn có muốn cùng đi xem không?",
                "ai_furigana": "駅[えき]前[まえ]で桜[さくら]まつりをやっていますよ！一[いっ]緒[しょ]に行[い]ってみませんか？",
                "grammar_tip": "『〜ませんか』là mẫu câu mời mọc, rủ rê đối phương cùng làm việc gì.",
                "suggestions": [
                    "ぜひ行きたいです！(Tôi rất muốn đi!)",
                    "何時から始まりますか？(Mấy giờ thì bắt đầu vậy?)"
                ]
            },
            {
                "ai_reply": "午後5時からです！屋台でたこ焼きやりんご飴も食べられますよ。",
                "ai_translation": "Từ 5 giờ chiều nha! Ở các quầy ẩm thực còn có takoyaki và kẹo táo nữa đó.",
                "ai_furigana": "午[ご]後[ご]5時[じ]からです！屋[や]台[たい]でたこ焼[や]きやりんご飴[あめ]も食[た]べられますよ。",
                "grammar_tip": "『〜られます』thể khả năng: có thể ăn, có thể thưởng thức.",
                "suggestions": [
                    "たこ焼きが大好きです！(Tôi rất thích món takoyaki!)",
                    "楽しそうですね！(Nghe có vẻ vui quá ta!)"
                ]
            },
            {
                "ai_reply": "春のいい思い出ができましたね！また明日も楽しくお話ししましょう！",
                "ai_translation": "Chúng mình đã có kỷ niệm mùa xuân thật đẹp! Ngày mai lại cùng trò chuyện vui vẻ nhé!",
                "ai_furigana": "春[はる]のいい思[おも]い出[で]ができましたね！また明[あ]日[した]も楽[たの]しくお話[はな]ししましょう！",
                "grammar_tip": "『〜ましょう』dùng để đề xuất cùng làm điều gì đó với tâm thế vui tươi.",
                "suggestions": [
                    "はい、また明日！(Vâng, hẹn gặp lại ngày mai!)",
                    "今日は本当に楽しかったです！(Hôm nay thật sự rất vui!)"
                ]
            }
        ]

    idx = min(turn_count - 1, len(responses) - 1)
    picked = responses[idx]
    xp_awarded = 35 if is_last_turn else 0

    if is_last_turn:
        # Guard legacy V1 endpoint with XPLedger idempotency (prevent infinite XP farming)
        from app.services.gamification_service import GamificationService
        user_res = await db.execute(select(User).where(User.id == req.user_id))
        user = user_res.scalars().first()
        if user:
            awarded, _ = await GamificationService.award_xp_atomic(
                user=user,
                amount=xp_awarded,
                xp_type="legacy_ai_speaking",
                activity_id=f"legacy_speaking_node_{req.node_id}",
                transaction_id=f"legacy_speaking_turn_{req.user_id}_{req.node_id}",
                db=db,
                node_id=req.node_id,
            )
            xp_awarded = awarded

        prog_res = await db.execute(
            select(UserNodeProgress).where(
                UserNodeProgress.user_id == req.user_id,
                UserNodeProgress.node_id == req.node_id
            )
        )
        prog = prog_res.scalars().first()
        if not prog:
            prog = UserNodeProgress(
                user_id=req.user_id,
                node_id=req.node_id,
                is_unlocked=True,
                is_completed=True,
                stars_earned=3,
                high_score=95
            )
            db.add(prog)
        else:
            prog.is_unlocked = True
            prog.is_completed = True
        await db.commit()

    return AISpeakingTurnResponse(
        ai_reply=picked["ai_reply"],
        ai_translation=picked["ai_translation"],
        ai_furigana=picked["ai_furigana"],
        grammar_tip=picked["grammar_tip"],
        turn_status="VALID_RESPONSE",
        is_completed=is_last_turn,
        xp_awarded=xp_awarded,
        next_suggestions=picked["suggestions"]
    )


# ─────────────────────────────────────────────────────────────────────────────
# CHAPTER BOSS (Node 11 • Thử thách 4 giai đoạn mùa xuân)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/boss-turn", response_model=ChapterBossTurnResponse)
async def chapter_boss_turn(
    req: ChapterBossTurnRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Xử lý 4 giai đoạn của Chapter Boss:
    Phase 1: First Meeting (挨拶 & 初対面 - Chào hỏi & ấn tượng đầu tiên)
    Phase 2: Get to Know (自己紹介 & 趣味 - Giới thiệu bản thân & sở thích)
    Phase 3: Let's Hang Out (お出かけの約束 - Rủ đi chơi, quán trà & ngắm hoa)
    Phase 4: Final Conversation (心を通わせる会話 - Đối đáp tự nhiên, kết thúc thử thách)
    Đánh giá xếp hạng: Bronze, Silver, Gold.
    QUY TẮC: TUYỆT ĐỐI KHÔNG thưởng trang phục/phụ kiện từ Boss (mua trong Shop bằng available_xp).
    """
    phase = req.phase
    user_msg = (req.user_message or "").strip()

    phase_data = {
        1: {
            "ai_reply": "初めまして！春の神社へようこそ。私は案内人のアイです。お名前を教えていただけますか？",
            "ai_translation": "Rất vui được gặp bạn! Chào mừng đến với đền thần mùa xuân. Tôi là Aoi, người dẫn đường. Bạn có thể cho tôi biết tên được không?",
            "ai_furigana": "初[はじ]めまして！春[はる]の神[じん]社[じゃ]へようこそ。私[わたし]は案[あん]内[ない]人[にん]のアオイです。お名[な]前[まえ]を教[おし]えていただけますか？",
            "next_phase": 2
        },
        2: {
            "ai_reply": "素敵な名前ですね！日本に来て一番楽しかったことは何ですか？日本の食べ物は好きですか？",
            "ai_translation": "Một cái tên thật đẹp! Điều bạn thấy vui nhất khi đến Nhật là gì? Bạn có thích món ăn Nhật không?",
            "ai_furigana": "素[す]敵[てき]な名[な]前[まえ]ですね！日[に]本[ほん]に来[き]て一番[いちばん]楽[たの]しかったことは何[なん]ですか？日[に]本[ほん]の食[た]べ物[もの]は好[す]きですか？",
            "next_phase": 3
        },
        3: {
            "ai_reply": "美味しそうですね！今度、満開の桜の下で一緒にお茶を飲みながらお話ししませんか？",
            "ai_translation": "Nghe ngon quá nhỉ! Lần tới, chúng mình cùng nhau uống trà trò chuyện dưới tán hoa anh đào nở rộ nhé?",
            "ai_furigana": "美[おい]味[し]しそうですね！今[こん]度[ど]、満[まん]開[かい]の桜[さくら]の下[した]で一[いっ]緒[しょ]にお茶[ちゃ]を飲[の]みながらお話[はな]ししませんか？",
            "next_phase": 4
        },
        4: {
            "ai_reply": "おめでとうございます！あなたと心を通わせる会話ができて本当に幸せです。春の章、見事に突破しましたね！",
            "ai_translation": "Chúc mừng bạn! Tôi thực sự rất hạnh phúc vì đã có cuộc trò chuyện gắn kết cùng bạn. Bạn đã vượt qua Chương Mùa Xuân thật xuất sắc!",
            "ai_furigana": "おめでとうございます！あなたと心[こころ]を通[かよ]わせる会[かい]話[わ]ができて本[ほん]当[とう]に幸[しあわ]せです。春[はる]の章[しょう]、見[み]事[ごと]に突[とっ]破[ぱ]しましたね！",
            "next_phase": None
        }
    }

    current_data = phase_data.get(phase, phase_data[1])
    is_completed = (phase == 4)

    boss_rank = None
    xp_awarded = 0
    badge_unlocked = None

    if is_completed:
        boss_rank = "Gold"
        xp_awarded = 100
        badge_unlocked = "spring_boss_master"

        from app.services.gamification_service import GamificationService
        user_res = await db.execute(select(User).where(User.id == req.user_id))
        user = user_res.scalars().first()
        if user:
            awarded, _ = await GamificationService.award_xp_atomic(
                user=user,
                amount=xp_awarded,
                xp_type="legacy_chapter_boss",
                activity_id=f"legacy_boss_ch_{req.chapter_id}",
                transaction_id=f"legacy_boss_turn_{req.user_id}_ch{req.chapter_id}",
                db=db,
                node_id=11,
            )
            xp_awarded = awarded

        # Mark Node 11 complete
        prog_res = await db.execute(
            select(UserNodeProgress).where(
                UserNodeProgress.user_id == req.user_id,
                UserNodeProgress.node_id == 11
            )
        )
        prog = prog_res.scalars().first()
        if not prog:
            prog = UserNodeProgress(
                user_id=req.user_id,
                node_id=11,
                is_unlocked=True,
                is_completed=True,
                stars_earned=3,
                high_score=100
            )
            db.add(prog)
        else:
            prog.is_unlocked = True
            prog.is_completed = True
        await db.commit()

    return ChapterBossTurnResponse(
        phase=phase,
        ai_reply=current_data["ai_reply"],
        ai_translation=current_data["ai_translation"],
        ai_furigana=current_data["ai_furigana"],
        turn_status="VALID_RESPONSE",
        next_phase=current_data["next_phase"],
        is_completed=is_completed,
        boss_rank=boss_rank,
        xp_awarded=xp_awarded,
        badge_unlocked=badge_unlocked
    )

@router.post("/evaluate-audio", response_model=SpeechEvaluationResponse)
async def evaluate_speaking_audio(
    sentence_id: int = Form(...),
    transcribed_text: Optional[str] = Form(None),
    audio_file: Optional[UploadFile] = File(None),
    user_id: int = 1,
    db: AsyncSession = Depends(get_db)
):
    """
    Accept an uploaded audio recording (.webm / .wav), store it on disk,
    and evaluate pronunciation & speaking accuracy.
    """
    result = await db.execute(select(SubtitleSentence).where(SubtitleSentence.id == sentence_id))
    sentence = result.scalars().first()
    if not sentence:
        raise HTTPException(status_code=404, detail="Câu thoại không tồn tại")

    saved_audio_url = None
    file_path = None
    if audio_file:
        audio_dir = os.path.join(settings.UPLOAD_DIR, "audio")
        os.makedirs(audio_dir, exist_ok=True)
        ext = os.path.splitext(audio_file.filename or "")[1] or ".webm"
        filename = f"user_{user_id}_{sentence_id}_{uuid.uuid4().hex[:8]}{ext}"
        file_path = os.path.join(audio_dir, filename)
        content = await audio_file.read()
        with open(file_path, "wb") as f:
            f.write(content)
        saved_audio_url = f"/static/audio/{filename}"

    if file_path:
        eval_result = await SpeechService.evaluate_audio(
            file_path,
            sentence.japanese_text,
            transcribed_text=transcribed_text,
            romaji_text=sentence.romaji_text,
            vietnamese_text=sentence.vietnamese_text
        )
    else:
        user_speech = transcribed_text or ""
        eval_result = SpeechService.evaluate_transcription(sentence.japanese_text, user_speech)

    user_speech = eval_result.get("transcribed_text", transcribed_text or "")
    overall_score = eval_result["overall_score"]
    need_rerecord = bool(eval_result.get("need_rerecord", False))
    eval_status = eval_result.get("status", "success")
    # Theo quy tắc Master Prompt: KHÔNG cộng XP trong lúc luyện câu.
    stars = 3 if overall_score >= 85 else 2 if overall_score >= 70 else 1 if overall_score >= 50 else 0

    if not need_rerecord:
        record = UserSpeakingRecord(
            user_id=user_id,
            sentence_id=sentence.id,
            user_audio_url=saved_audio_url,
            transcribed_text=user_speech,
            accuracy_score=eval_result["accuracy_score"],
            fluency_score=eval_result["fluency_score"],
            pronunciation_score=eval_result["pronunciation_score"],
            pitch_score=float(eval_result.get("pitch_score") or 0.0),
            rhythm_score=float(eval_result.get("rhythm_score") or 0.0),
            completeness_score=float(eval_result.get("completeness_score") or 0.0),
            overall_score=overall_score,
            word_feedback_json=json.dumps(eval_result["words_feedback"], ensure_ascii=False),
            ai_advice=eval_result["ai_advice"]
        )
        db.add(record)
        await db.commit()

        # Ghi nhận lỗi vào AdaptivePracticeManager nếu có smart_feedback
        if eval_result.get("smart_feedback"):
            smart_items = eval_result["smart_feedback"].get("items", []) if isinstance(eval_result["smart_feedback"], dict) else []
            if smart_items:
                AdaptivePracticeManager.record_errors(user_id, smart_items)

    return SpeechEvaluationResponse(
        sentence_id=sentence.id,
        transcribed_text=user_speech,
        target_text=sentence.japanese_text,
        accuracy_score=eval_result["accuracy_score"],
        fluency_score=eval_result["fluency_score"],
        pronunciation_score=eval_result["pronunciation_score"],
        overall_score=overall_score,
        phoneme_score=eval_result.get("phoneme_score"),
        pitch_score=eval_result.get("pitch_score"),
        mora_score=eval_result.get("mora_score"),
        pause_score=eval_result.get("pause_score"),
        rhythm_score=eval_result.get("rhythm_score"),
        completeness_score=eval_result.get("completeness_score"),
        user_audio_url=saved_audio_url,
        strengths=eval_result.get("strengths"),
        improvements=eval_result.get("improvements"),
        smart_feedback=eval_result.get("smart_feedback"),
        component_scores=eval_result.get("component_scores"),
        mora_pacing=eval_result.get("mora_pacing"),
        pitch_pattern=eval_result.get("pitch_pattern"),
        words_feedback=eval_result["words_feedback"],
        morae_feedback=eval_result.get("morae_feedback"),
        ai_advice=eval_result["ai_advice"],
        xp_earned=0,
        stars_awarded=stars,
        is_passed=eval_result["is_passed"],
        status=eval_status,
        need_rerecord=need_rerecord,
        error_code=eval_result.get("error_code"),
        confidence=eval_result.get("confidence"),
    )


def _resolve_intro_audio_key(text: str) -> Optional[str]:
    t = text.strip()
    if "アマイです" in t and ("初めまして" in t or "サポート" in t):
        return "step0_amai"
    if ("ミカだよ" in t or "ミカです" in t) and ("はじめまして" in t or "初めまして" in t or "応援" in t):
        return "step0_mika"
    if "いつでも私をタップ" in t:
        return "step1"
    if "第1章" in t or "あいさつと自己紹介" in t:
        return "step2"
    if "あなたのミッション" in t or "アオイが日本" in t:
        return "step3"
    if "ミカと一緒に" in t:
        return "step5_mika"
    if "大きな声で話してみよう" in t:
        return "step4_mika"
    if "動画を見て" in t or "声に出して練習" in t:
        return "step4"
    if "アマイと一緒に" in t or "アオイと一緒に頑張りましょう" in t:
        return "step5"
    if "今日も一緒に日本語を練習しましょう" in t:
        return "tap"
    if t in ("こんにちは！", "こんにちは"):
        return "konnichiwa"
    return None


@router.get("/tts")
async def generate_tts(text: str, lang: str = "ja", character_id: Optional[str] = None):
    """
    Generate or serve MP3 audio stream for Japanese text.
    Serves pre-rendered intro audio from frontend/assets/audio/intro/ when matched,
    otherwise synthesizes via Edge Neural TTS (distinct Amai vs Mika personality voices) with gTTS fallback.
    """
    clean_text = re.sub(r"[「」『』]", "", text or "").strip()
    if not clean_text:
        raise HTTPException(status_code=400, detail="Text không được để trống")

    intro_key = _resolve_intro_audio_key(clean_text)
    if intro_key:
        intro_path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__),
                "..", "..", "..", "frontend", "assets", "audio", "intro", f"{intro_key}.mp3"
            )
        )
        if os.path.exists(intro_path):
            return FileResponse(intro_path, media_type="audio/mpeg")

    char_key = (character_id or "").strip().lower()
    if lang.startswith("ja") and char_key in ("amai", "mika"):
        try:
            import hashlib
            import edge_tts
            tts_cache_dir = os.path.join(settings.UPLOAD_DIR, "tts_cache")
            os.makedirs(tts_cache_dir, exist_ok=True)
            cache_key = hashlib.md5(f"edge_{char_key}_{clean_text}".encode("utf-8")).hexdigest()
            mp3_path = os.path.join(tts_cache_dir, f"{cache_key}.mp3")
            if not os.path.exists(mp3_path):
                rate = "+12%" if char_key == "mika" else "-10%"
                pitch = "+36Hz" if char_key == "mika" else "+6Hz"
                comm = edge_tts.Communicate(clean_text, voice="ja-JP-NanamiNeural", rate=rate, pitch=pitch)
                await comm.save(mp3_path)
            if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 256:
                return FileResponse(mp3_path, media_type="audio/mpeg")
        except Exception as edge_err:
            print(f"[TTS] Edge-TTS fallback to gTTS: {edge_err}")

    if gTTS is None:
        raise HTTPException(status_code=404, detail="gTTS chưa được cài đặt")

    try:
        import hashlib
        tts_cache_dir = os.path.join(settings.UPLOAD_DIR, "tts_cache")
        os.makedirs(tts_cache_dir, exist_ok=True)
        cache_hash = hashlib.sha256(f"{lang}:{clean_text}".encode("utf-8")).hexdigest()[:24]
        cached_mp3 = os.path.join(tts_cache_dir, f"{cache_hash}.mp3")
        if os.path.exists(cached_mp3) and os.path.getsize(cached_mp3) > 64:
            return FileResponse(cached_mp3, media_type="audio/mpeg")

        def _synthesize_and_cache() -> str:
            tts = gTTS(text=clean_text, lang=lang)
            buf = io.BytesIO()
            tts.write_to_fp(buf)
            audio_bytes = buf.getvalue()
            with open(cached_mp3, "wb") as fp:
                fp.write(audio_bytes)
            return cached_mp3

        out_path = await asyncio.to_thread(_synthesize_and_cache)
        return FileResponse(out_path, media_type="audio/mpeg")
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Không thể tạo TTS audio: {str(e)}")


@router.post("/transcribe")
async def transcribe_audio(
    audio_file: Optional[UploadFile] = File(None),
    file: Optional[UploadFile] = File(None),
    language: str = Form("ja"),
    prompt: Optional[str] = Form(None),
):
    """
    Transcribe uploaded mobile/web audio (.m4a / .wav / .webm) using AudioPreprocessor + faster-whisper.
    Supports either 'audio_file' or 'file' multipart field for universal client compatibility.
    """
    target_file = audio_file or file
    if not target_file:
        raise HTTPException(status_code=400, detail="Thiếu file âm thanh")

    content = await target_file.read()
    if len(content) < 100:
        return {"text": "", "language": language}

    ext = os.path.splitext(target_file.filename or "")[1] or ".m4a"
    fd, temp_path = tempfile.mkstemp(suffix=ext, prefix="boru_transcribe_")
    os.close(fd)
    wav_path: Optional[str] = None

    try:
        def _run_transcribe():
            with open(temp_path, "wb") as f:
                f.write(content)
            _, w_path, _ = AudioPreprocessor.process_audio(temp_path)
            asr_model = os.getenv("BORU_ASR_MODEL", "small")
            rec = SpeechRecognizer.get_instance(model_size=asr_model)
            res = rec.transcribe(w_path, initial_prompt=prompt, need_word_timestamps=False)
            return w_path, res

        wav_path, asr_result = await asyncio.to_thread(_run_transcribe)
        return {
            "text": asr_result.recognized_text,
            "language": language or asr_result.language,
            "confidence": asr_result.confidence,
        }
    except AudioQualityException as aqe:
        return {"text": "", "language": language, "warning": aqe.message}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi nhận diện giọng nói: {str(e)}")
    finally:
        for path in (temp_path, wav_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass


@router.get("/review-summary")
async def get_speaking_review_summary(
    user_id: int = 1,
    auth_user_id: int = Depends(require_authenticated_user_id),
    db: AsyncSession = Depends(get_db),
):
    """
    P2 Retention Loop: Trả về danh sách câu đã luyện, câu yếu (<80%) để ôn nhanh 2 phút,
    và sổ tay câu đã nói chuẩn (>=80%) từ UserSpeakingRecord.
    """
    from app.core.security import enforce_user_ownership
    from app.models.models import VideoLesson

    user_id = enforce_user_ownership(auth_user_id, user_id)

    records = (
        await db.execute(
            select(UserSpeakingRecord)
            .where(UserSpeakingRecord.user_id == user_id)
            .order_by(UserSpeakingRecord.created_at.desc())
        )
    ).scalars().all()

    best_by_sentence = {}
    for rec in records:
        sid = rec.sentence_id
        if sid is None:
            continue
        score = float(rec.overall_score or rec.accuracy_score or 0.0)
        prev = best_by_sentence.get(sid)
        if prev is None or score > prev["best_score"]:
            best_by_sentence[sid] = {
                "sentence_id": sid,
                "best_score": round(score, 1),
                "attempts": (prev["attempts"] + 1) if prev else 1,
                "last_practiced_at": rec.created_at.isoformat() if rec.created_at else None,
            }
        else:
            prev["attempts"] += 1

    if not best_by_sentence:
        return {
            "user_id": user_id,
            "practiced_count": 0,
            "mastered_count": 0,
            "weak_sentences": [],
            "recent_mastered": [],
        }

    sids = list(best_by_sentence.keys())
    sentences = (
        await db.execute(select(SubtitleSentence).where(SubtitleSentence.id.in_(sids)))
    ).scalars().all()
    lesson_ids = list({s.lesson_id for s in sentences if s.lesson_id})
    lesson_map = {}
    if lesson_ids:
        lessons = (
            await db.execute(select(VideoLesson).where(VideoLesson.id.in_(lesson_ids)))
        ).scalars().all()
        lesson_map = {l.id: l for l in lessons}

    enriched = []
    for s in sentences:
        stat = best_by_sentence.get(s.id)
        if not stat:
            continue
        lesson = lesson_map.get(s.lesson_id)
        enriched.append(
            {
                "sentence_id": s.id,
                "lesson_id": s.lesson_id,
                "lesson_title": lesson.title if lesson else None,
                "node_id": lesson.node_id if lesson else None,
                "japanese_text": s.japanese_text,
                "romaji_text": s.romaji_text,
                "vietnamese_text": s.vietnamese_text,
                "sample_audio_url": s.sample_audio_url,
                "best_score": stat["best_score"],
                "attempts": stat["attempts"],
                "last_practiced_at": stat["last_practiced_at"],
            }
        )

    # Deduplicate identical Japanese phrases across lessons (keep highest best_score & total attempts)
    dedup_map = {}
    for item in enriched:
        norm_jp = re.sub(r"[\s。、！？!?「」『』]", "", item["japanese_text"] or "").strip()
        key = norm_jp or str(item["sentence_id"])
        existing = dedup_map.get(key)
        if existing is None:
            dedup_map[key] = dict(item)
        else:
            existing["attempts"] = existing["attempts"] + item["attempts"]
            if item["best_score"] > existing["best_score"]:
                merged_attempts = existing["attempts"]
                dedup_map[key] = dict(item)
                dedup_map[key]["attempts"] = merged_attempts

    unique_items = list(dedup_map.values())
    weak = sorted([x for x in unique_items if x["best_score"] < 80.0], key=lambda x: x["best_score"])
    mastered = sorted([x for x in unique_items if x["best_score"] >= 80.0], key=lambda x: x["best_score"], reverse=True)

    return {
        "user_id": user_id,
        "practiced_count": len(unique_items),
        "mastered_count": len(mastered),
        "weak_sentences": weak[:10],
        "recent_mastered": mastered[:20],
        "all_sentences": sorted(unique_items, key=lambda x: x["best_score"]),
    }
