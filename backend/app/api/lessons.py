from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.models.models import VideoLesson, SubtitleSentence, UserSpeakingRecord
from app.schemas.schemas import VideoLessonOut, SentenceOut, UpdateSentenceTimelineRequest
from app.core.config import settings
from app.services.lesson_loader import (
    scan_and_sync_lesson_folders,
    get_available_folders_info,
    get_lessons_base_dir
)
from app.services.timeline_aligner import align_lesson_folder
import os
import uuid
import zipfile
import shutil

router = APIRouter(prefix="/lessons", tags=["lessons"])

@router.get("/folders")
async def list_lesson_folders():
    """
    List all lesson folders found in backend/uploads/lessons/
    showing detected video, audio files, and info.json status.
    """
    return get_available_folders_info()

@router.post("/sync-folders")
async def sync_folders(db: AsyncSession = Depends(get_db)):
    """
    Scan backend/uploads/lessons/ (e.g. video_1, video_2...)
    and automatically update VideoLessons and SubtitleSentences in the database.
    """
    results = await scan_and_sync_lesson_folders(db)
    return {
        "status": "success",
        "message": f"Đã đồng bộ {len(results)} thư mục bài học video vào cơ sở dữ liệu!",
        "synced_lessons": results
    }

@router.post("/upload-zip")
async def upload_lesson_zip(
    folder_name: str = Form(..., description="Tên thư mục bài học (vd: video_1, video_2)"),
    zip_file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    """
    Upload a ZIP archive containing video.mp4 and audio files (audio 1.mp3, audio 2.mp3...).
    Automatically extracts to backend/uploads/lessons/{folder_name} and syncs into database.
    """
    import re
    clean_folder = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.basename((folder_name or "").strip()))
    if not clean_folder or clean_folder in (".", ".."):
        raise HTTPException(status_code=400, detail="Tên thư mục bài học không hợp lệ.")

    lessons_dir = os.path.realpath(get_lessons_base_dir())
    target_folder = os.path.realpath(os.path.join(lessons_dir, clean_folder))
    if not target_folder.startswith(lessons_dir + os.sep):
        raise HTTPException(status_code=400, detail="Đường dẫn thư mục không hợp lệ.")
    os.makedirs(target_folder, exist_ok=True)

    MAX_ZIP_BYTES = 150 * 1024 * 1024
    content = await zip_file.read(MAX_ZIP_BYTES + 1)
    if len(content) > MAX_ZIP_BYTES:
        raise HTTPException(status_code=413, detail="File ZIP vượt quá giới hạn 150MB.")

    temp_zip_path = os.path.join(lessons_dir, f"temp_{uuid.uuid4().hex[:6]}.zip")
    with open(temp_zip_path, "wb") as f:
        f.write(content)

    ALLOWED_ZIP_EXTS = {".mp4", ".mov", ".webm", ".mp3", ".wav", ".m4a", ".srt", ".vtt", ".txt", ".json", ".jpg", ".jpeg", ".png"}
    try:
        with zipfile.ZipFile(temp_zip_path, 'r') as zip_ref:
            for member in zip_ref.infolist():
                if member.is_dir():
                    continue
                dest_path = os.path.realpath(os.path.join(target_folder, member.filename))
                if not dest_path.startswith(target_folder + os.sep):
                    raise HTTPException(status_code=400, detail="Phát hiện đường dẫn giải nén không an toàn (Zip Slip).")
                ext = os.path.splitext(member.filename)[1].lower()
                if ext not in ALLOWED_ZIP_EXTS:
                    continue
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with zip_ref.open(member) as src, open(dest_path, "wb") as dst:
                    dst.write(src.read())
    finally:
        if os.path.exists(temp_zip_path):
            os.remove(temp_zip_path)

    # Sync folders into DB
    synced = await scan_and_sync_lesson_folders(db)

    return {
        "status": "success",
        "message": f"Đã giải nén và nạp bài học vào thư mục '{folder_name}' thành công!",
        "folder_path": target_folder,
        "synced": synced
    }

@router.get("/by-node/{node_id}", response_model=VideoLessonOut)
async def get_lesson_by_node(node_id: int, user_id: int = 1, db: AsyncSession = Depends(get_db)):
    import json
    from app.models.models import JourneyNode

    node_res = await db.execute(select(JourneyNode).where(JourneyNode.id == node_id))
    node = node_res.scalars().first()

    lesson = None
    if node and node.source_lesson_id:
        res_src = await db.execute(
            select(VideoLesson)
            .options(selectinload(VideoLesson.sentences))
            .where(VideoLesson.id == node.source_lesson_id)
        )
        lesson = res_src.scalars().first()

    if not lesson:
        result = await db.execute(
            select(VideoLesson)
            .options(selectinload(VideoLesson.sentences))
            .where(VideoLesson.node_id == node_id)
        )
        lesson = result.scalars().first()

    if not lesson:
        # Fallback to lesson 1
        fallback = await db.execute(
            select(VideoLesson).options(selectinload(VideoLesson.sentences)).where(VideoLesson.id == 1)
        )
        lesson = fallback.scalars().first()
        if not lesson:
            raise HTTPException(status_code=404, detail="Bài học video không tồn tại cho trạm này")

    # Normalize unison sentences (.1, .2, .3...) before applying checkpoint slice
    from app.services.sentence_normalizer import normalize_lesson_sentences
    normalized_entries = normalize_lesson_sentences(lesson.sentences or [])
    if node and (node.checkpoint_start_sentence is not None or node.checkpoint_end_sentence is not None):
        start_idx = node.checkpoint_start_sentence or 0
        end_idx = node.checkpoint_end_sentence
        active_entries = normalized_entries[start_idx:end_idx]
    else:
        active_entries = normalized_entries

    active_sentences = [entry["sentence"] for entry in active_entries]
    display_order_by_id = {entry["sentence"].id: idx + 1 for idx, entry in enumerate(active_entries)}

    # Fetch the latest UserSpeakingRecord per sentence for this user
    sentence_ids = [s.id for s in active_sentences]
    latest_by_sentence: dict[int, UserSpeakingRecord] = {}
    if sentence_ids:
        rec_res = await db.execute(
            select(UserSpeakingRecord)
            .where(
                UserSpeakingRecord.user_id == user_id,
                UserSpeakingRecord.sentence_id.in_(sentence_ids),
            )
            .order_by(UserSpeakingRecord.id.desc())
        )
        for rec in rec_res.scalars().all():
            if rec.sentence_id not in latest_by_sentence:
                latest_by_sentence[rec.sentence_id] = rec

    lesson_out = VideoLessonOut.model_validate(lesson)
    active_id_set = {s.id for s in active_sentences}
    lesson_out.sentences = [s for s in lesson_out.sentences if s.id in active_id_set]
    orm_by_id = {s.id: s for s in active_sentences}
    for sent_out in lesson_out.sentences:
        sent_out.order_index = display_order_by_id.get(sent_out.id, sent_out.order_index)
        sent_orm = orm_by_id.get(sent_out.id)
        if not sent_orm:
            continue
        rec = latest_by_sentence.get(sent_orm.id)
        if rec:
            try:
                words_fb = json.loads(rec.word_feedback_json) if rec.word_feedback_json else []
            except Exception:
                words_fb = []
            overall = float(rec.overall_score or 0.0)
            sent_out.latest_result = {
                "sentence_id": sent_orm.id,
                "transcribed_text": rec.transcribed_text or "",
                "target_text": sent_orm.japanese_text,
                "accuracy_score": float(rec.accuracy_score or 0.0),
                "fluency_score": float(rec.fluency_score or 0.0),
                "pronunciation_score": float(rec.pronunciation_score or 0.0),
                "overall_score": overall,
                "user_audio_url": rec.user_audio_url,
                "words_feedback": words_fb,
                "ai_advice": rec.ai_advice or "",
                "xp_earned": 0,
                "stars_awarded": 3 if overall >= 85 else 2 if overall >= 70 else 1 if overall >= 50 else 0,
                "is_passed": overall >= 40.0,
                "status": "success",
                "is_detail_ready": True,
            }
    return lesson_out

@router.get("/{lesson_id}", response_model=VideoLessonOut)
async def get_lesson(lesson_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(VideoLesson)
        .options(selectinload(VideoLesson.sentences))
        .where(VideoLesson.id == lesson_id)
    )
    lesson = result.scalars().first()
    if not lesson:
        raise HTTPException(status_code=404, detail="Bài học không tồn tại")
    return lesson

@router.post("/upload-video")
async def upload_video_lesson(
    title: str = Form(...),
    node_id: int = Form(1),
    difficulty: str = Form("N5"),
    duration_seconds: int = Form(30),
    scenario_context: str = Form(""),
    video_file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    video_dir = os.path.join(settings.UPLOAD_DIR, "videos")
    os.makedirs(video_dir, exist_ok=True)

    base_filename = os.path.basename(video_file.filename or "video.mp4")
    ext = os.path.splitext(base_filename)[1].lower()
    if ext not in {".mp4", ".mov", ".webm", ".m4v"}:
        raise HTTPException(status_code=400, detail="Chỉ chấp nhận định dạng video (.mp4, .mov, .webm, .m4v).")
    safe_name = f"video_{uuid.uuid4().hex[:6]}{ext}"
    file_path = os.path.join(video_dir, safe_name)

    MAX_VIDEO_BYTES = 120 * 1024 * 1024
    content = await video_file.read(MAX_VIDEO_BYTES + 1)
    if len(content) > MAX_VIDEO_BYTES:
        raise HTTPException(status_code=413, detail="File video vượt quá giới hạn 120MB.")
    with open(file_path, "wb") as f:
        f.write(content)

    video_url = f"/static/videos/{safe_name}"

    lesson = VideoLesson(
        node_id=node_id,
        title=title,
        scenario_context=scenario_context,
        video_url=video_url,
        duration_seconds=duration_seconds,
        difficulty=difficulty
    )
    db.add(lesson)
    await db.commit()
    await db.refresh(lesson)

    return {
        "status": "success",
        "message": f"Tải lên video '{title}' thành công!",
        "lesson_id": lesson.id,
        "video_url": video_url,
        "duration_seconds": duration_seconds,
        "local_path": file_path
    }

@router.get("/admin/scripts")
async def list_admin_scripts(db: AsyncSession = Depends(get_db)):
    """
    Giao diện quản lý & kiểm duyệt script (Master Prompt Phần III, Mục 8):
    Xem danh sách video, audio, transcript tiếng Nhật, Furigana, Romaji, tiếng Việt, confidence, timeline.
    """
    lessons_res = await db.execute(
        select(VideoLesson).options(selectinload(VideoLesson.sentences)).order_by(VideoLesson.node_id)
    )
    lessons = lessons_res.scalars().all()
    out = []
    for l in lessons:
        out.append({
            "lesson_id": l.id,
            "node_id": l.node_id,
            "title": l.title,
            "video_url": l.video_url,
            "duration_seconds": l.duration_seconds,
            "sentences_count": len(l.sentences),
            "sentences": [
                {
                    "id": s.id,
                    "order_index": s.order_index,
                    "speaker": s.speaker,
                    "japanese_text": s.japanese_text,
                    "furigana_text": s.furigana_text,
                    "romaji_text": s.romaji_text,
                    "vietnamese_text": s.vietnamese_text,
                    "grammar_tip": s.grammar_tip,
                    "sample_audio_url": s.sample_audio_url,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "original_audio_name": s.original_audio_name,
                    "alignment_confidence": s.alignment_confidence,
                    "alignment_status": s.alignment_status or "ALIGNED",
                    "review_notes": s.review_notes,
                    "review_status": "APPROVED"
                }
                for s in l.sentences
            ]
        })
    return out

@router.put("/admin/scripts/{sentence_id}")
async def update_admin_script(
    sentence_id: int,
    data: dict,
    db: AsyncSession = Depends(get_db)
):
    """Cập nhật kịch bản câu thoại, furigana, romaji, nghĩa tiếng Việt"""
    sub_res = await db.execute(select(SubtitleSentence).where(SubtitleSentence.id == sentence_id))
    sub = sub_res.scalars().first()
    if not sub:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu thoại")

    for k in ["speaker", "japanese_text", "furigana_text", "romaji_text", "vietnamese_text", "grammar_tip"]:
        if k in data:
            setattr(sub, k, data[k])

    await db.commit()
    return {"status": "success", "message": f"Đã cập nhật câu thoại {sentence_id}!", "sentence_id": sentence_id}

@router.put("/sentences/{sentence_id}/timeline")
async def update_sentence_timeline(
    sentence_id: int,
    req: UpdateSentenceTimelineRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Cập nhật mốc thời gian bắt đầu (start_time) và kết thúc (end_time) chính xác cho câu thoại,
    cùng trạng thái kiểm duyệt (ALIGNED / NEEDS_REVIEW).
    """
    sub_res = await db.execute(select(SubtitleSentence).where(SubtitleSentence.id == sentence_id))
    sub = sub_res.scalars().first()
    if not sub:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu thoại")

    if req.end_time <= req.start_time:
        raise HTTPException(status_code=400, detail="Thời gian kết thúc phải lớn hơn thời gian bắt đầu")

    sub.start_time = round(req.start_time, 2)
    sub.end_time = round(req.end_time, 2)
    if req.alignment_status:
        sub.alignment_status = req.alignment_status
    if req.review_notes is not None:
        sub.review_notes = req.review_notes

    await db.commit()
    await db.refresh(sub)
    return {
        "status": "success",
        "message": f"Đã cập nhật timeline câu thoại {sentence_id} ({sub.start_time}s - {sub.end_time}s)!",
        "sentence": {
            "id": sub.id,
            "order_index": sub.order_index,
            "start_time": sub.start_time,
            "end_time": sub.end_time,
            "alignment_status": sub.alignment_status,
            "review_notes": sub.review_notes
        }
    }

@router.post("/{lesson_id}/auto-align")
async def auto_align_lesson(
    lesson_id: int,
    db: AsyncSession = Depends(get_db)
):
    """
    Chạy căn chỉnh âm thanh đối chiếu FFT thực tế giữa video.mp4 và các file audio clips
    để tính toán millisecond start_time, end_time và confidence cho toàn bộ câu thoại của bài học.
    """
    lessons_dir = get_lessons_base_dir()
    folder_name = f"video_{lesson_id}"
    folder_path = os.path.join(lessons_dir, folder_name)
    if not os.path.exists(folder_path):
        raise HTTPException(status_code=404, detail=f"Không tìm thấy thư mục {folder_name}")

    meta = align_lesson_folder(folder_path)

    lesson_res = await db.execute(
        select(VideoLesson).options(selectinload(VideoLesson.sentences)).where(VideoLesson.id == lesson_id)
    )
    lesson = lesson_res.scalars().first()
    if not lesson:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy bài học ID {lesson_id}")

    if "duration_seconds" in meta:
        lesson.duration_seconds = meta["duration_seconds"]

    sentences_meta = meta.get("sentences", [])
    for s_meta in sentences_meta:
        order_idx = s_meta.get("order_index")
        for s in lesson.sentences:
            if s.order_index == order_idx:
                s.start_time = s_meta.get("start_time", s.start_time)
                s.end_time = s_meta.get("end_time", s.end_time)
                s.alignment_confidence = s_meta.get("alignment_confidence", 1.0)
                s.alignment_status = s_meta.get("alignment_status", "ALIGNED")
                s.original_audio_name = s_meta.get("original_filename", s.original_audio_name)
                s.review_notes = s_meta.get("review_notes", "")
                break

    await db.commit()
    await db.refresh(lesson)
    return {
        "status": "success",
        "message": f"Đã tự động căn chỉnh âm thanh và timeline cho bài học {lesson_id}!",
        "sentences_count": len(lesson.sentences),
        "lesson_id": lesson.id
    }


@router.get("/thumbnail")
async def get_video_thumbnail(video_url: str = Query(..., description="Relative /static/... video path")):
    """
    Extract and cache the first frame of a lesson video as a fast-loading JPEG poster
    so iOS/Android/Web players immediately show the opening scene instead of a blank box.
    """
    import hashlib
    import av

    raw = (video_url or "").strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        idx = raw.find("/static/")
        if idx >= 0:
            raw = raw[idx:]
    if not raw.startswith("/static/"):
        raise HTTPException(status_code=400, detail="Đường dẫn video không hợp lệ")

    rel_path = raw[len("/static/"):].lstrip("/\\")
    upload_root = os.path.realpath(settings.UPLOAD_DIR)
    video_path = os.path.realpath(os.path.join(upload_root, rel_path))
    if not video_path.startswith(upload_root + os.sep) or not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Không tìm thấy file video")

    thumbs_dir = os.path.join(upload_root, "thumbnails")
    os.makedirs(thumbs_dir, exist_ok=True)
    cache_key = hashlib.sha1(f"{video_path}:{os.path.getmtime(video_path)}".encode("utf-8")).hexdigest()[:16]
    thumb_path = os.path.join(thumbs_dir, f"{cache_key}.jpg")

    if not os.path.exists(thumb_path):
        try:
            container = av.open(video_path)
            frame = None
            for i, f in enumerate(container.decode(video=0)):
                frame = f
                # Grab frame ~3 (about 0.1s) to avoid pure-black fade-in frames if any
                if i >= 2:
                    break
            container.close()
            if frame is None:
                raise HTTPException(status_code=500, detail="Không thể trích xuất khung hình đầu tiên")

            target_w = min(frame.width, 960)
            target_h = int(round(frame.height * (target_w / float(frame.width))))
            # Ensure even dimensions for yuvj420p
            target_w = target_w - (target_w % 2)
            target_h = target_h - (target_h % 2)
            resized = frame.reformat(width=target_w, height=target_h, format="yuvj420p")

            out = av.open(thumb_path, "w", format="image2")
            stream = out.add_stream("mjpeg")
            stream.width = target_w
            stream.height = target_h
            stream.pix_fmt = "yuvj420p"
            for packet in stream.encode(resized):
                out.mux(packet)
            for packet in stream.encode():
                out.mux(packet)
            out.close()
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Lỗi tạo ảnh bìa video: {str(e)}")

    return FileResponse(
        thumb_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )

