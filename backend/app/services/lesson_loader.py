import os
import re
import json
import zipfile
import shutil
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload
from app.models.models import VideoLesson, SubtitleSentence, JourneyNode
from app.core.config import settings

def get_lessons_base_dir() -> str:
    """Return path to backend/uploads/lessons"""
    path = os.path.join(settings.UPLOAD_DIR, "lessons")
    os.makedirs(path, exist_ok=True)
    return path

def extract_audio_index(filename: str) -> Optional[int]:
    """Extract number from audio filename (e.g. 'audio 1.mp3' -> 1, 'audio_2.mp3' -> 2)"""
    match = re.search(r'audio[_\s-]*(\d+)', filename, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None

async def scan_and_sync_lesson_folders(db: AsyncSession) -> List[Dict[str, Any]]:
    """
    Scans uploads/lessons/ directory for subfolders containing video.mp4 and audio files.
    Automatically creates or updates VideoLesson and SubtitleSentence records in database.
    """
    lessons_dir = get_lessons_base_dir()
    synced_results = []

    if not os.path.exists(lessons_dir):
        return synced_results

    # Loop through subdirectories (e.g. video_1, video_2...)
    for folder_name in sorted(os.listdir(lessons_dir)):
        folder_path = os.path.join(lessons_dir, folder_name)
        if not os.path.isdir(folder_path):
            continue

        files = os.listdir(folder_path)
        
        # 1. Find video file (*.mp4)
        video_filename = None
        for f in files:
            if f.lower().endswith(".mp4"):
                video_filename = f
                break

        if not video_filename:
            continue

        video_url = f"/static/lessons/{folder_name}/{video_filename}"

        # 2. Find and sort audio files (audio 1.mp3, audio 2.mp3, audio_1.mp3...)
        audio_map: Dict[int, str] = {}
        for f in files:
            if f.lower().endswith((".mp3", ".wav", ".m4a")):
                idx = extract_audio_index(f)
                if idx is not None:
                    # Prefer audio_1.mp3 over 'audio 1.mp3' if both exist
                    if idx not in audio_map or "_" in f:
                        audio_map[idx] = f

        # Ensure audio files also have safe copy without spaces (e.g. audio_1.mp3)
        for idx, fname in list(audio_map.items()):
            if " " in fname:
                safe_name = fname.replace(" ", "_")
                safe_path = os.path.join(folder_path, safe_name)
                src_path = os.path.join(folder_path, fname)
                if not os.path.exists(safe_path):
                    shutil.copy2(src_path, safe_path)
                audio_map[idx] = safe_name

        # 3. Read metadata from info.json or metadata.json if available
        meta_file = None
        for candidate in ["info.json", "metadata.json"]:
            if candidate in files:
                meta_file = candidate
                break

        metadata: Dict[str, Any] = {}
        if meta_file:
            try:
                with open(os.path.join(folder_path, meta_file), "r", encoding="utf-8") as jf:
                    metadata = json.load(jf)
            except Exception as e:
                print(f"Error reading {meta_file} in {folder_name}: {e}")

        # Extract node_id from folder name if not in metadata (e.g. video_1 -> node_id 1)
        node_id = metadata.get("node_id")
        if node_id is None:
            folder_idx_match = re.search(r'\d+', folder_name)
            node_id = int(folder_idx_match.group(0)) if folder_idx_match else 1

        title = metadata.get("title", f"Luyện nói video: {folder_name.capitalize()}")
        scenario_context = metadata.get("scenario_context", "Luyện nghe câu thoại từ video và phát âm theo mẫu.")
        difficulty = metadata.get("difficulty", "N5")
        duration_seconds = metadata.get("duration_seconds", 10)

        # 4. Check if lesson already exists in database
        lesson_result = await db.execute(
            select(VideoLesson)
            .options(selectinload(VideoLesson.sentences))
            .where(VideoLesson.node_id == node_id)
        )
        lesson = lesson_result.scalars().first()

        if not lesson:
            # Create new VideoLesson
            lesson = VideoLesson(
                node_id=node_id,
                title=title,
                scenario_context=scenario_context,
                video_url=video_url,
                duration_seconds=duration_seconds,
                difficulty=difficulty
            )
            db.add(lesson)
            await db.flush()
        else:
            # Update existing VideoLesson
            lesson.title = title
            lesson.scenario_context = scenario_context
            lesson.video_url = video_url
            lesson.duration_seconds = duration_seconds
            lesson.difficulty = difficulty

            # Delete old sentences to re-populate cleanly
            await db.execute(
                delete(SubtitleSentence).where(SubtitleSentence.lesson_id == lesson.id)
            )

        # 5. Populate SubtitleSentences with sample_audio_url
        raw_sentences = metadata.get("sentences", [])
        
        # If no sentences in metadata, auto-generate from detected audio files
        if not raw_sentences:
            sorted_indices = sorted(audio_map.keys()) if audio_map else [1]
            time_per_sentence = max(2.5, duration_seconds / len(sorted_indices))
            for i, order_idx in enumerate(sorted_indices):
                raw_sentences.append({
                    "order_index": order_idx,
                    "speaker": "Aoi" if order_idx % 2 == 1 else "Bà hàng xóm",
                    "japanese_text": "こんにちは。",
                    "furigana_text": "こんにちは。",
                    "romaji_text": "Konnichiwa.",
                    "vietnamese_text": "Xin chào.",
                    "grammar_tip": "Lắng nghe phát âm mẫu và lặp lại thật rõ ràng.",
                    "start_time": round(i * time_per_sentence, 1),
                    "end_time": round((i + 1) * time_per_sentence, 1),
                    "audio_file": audio_map.get(order_idx)
                })

        for s_data in raw_sentences:
            order_idx = s_data.get("order_index", 1)
            audio_file = s_data.get("audio_file") or audio_map.get(order_idx)
            
            sample_audio_url = None
            if audio_file:
                # Use clean filename without spaces for the URL
                safe_audio_name = audio_file.replace(" ", "_")
                sample_audio_url = f"/static/lessons/{folder_name}/{safe_audio_name}"

            sub = SubtitleSentence(
                lesson_id=lesson.id,
                order_index=order_idx,
                start_time=s_data.get("start_time", 0.0),
                end_time=s_data.get("end_time", 4.0),
                speaker=s_data.get("speaker", "Nhân vật"),
                japanese_text=s_data.get("japanese_text", "こんにちは。"),
                furigana_text=s_data.get("furigana_text"),
                romaji_text=s_data.get("romaji_text"),
                vietnamese_text=s_data.get("vietnamese_text", "Xin chào."),
                grammar_tip=s_data.get("grammar_tip"),
                sample_audio_url=sample_audio_url
            )
            db.add(sub)

        await db.commit()

        synced_results.append({
            "folder": folder_name,
            "lesson_id": lesson.id,
            "node_id": node_id,
            "title": title,
            "video_url": video_url,
            "sentences_count": len(raw_sentences),
            "audios_detected": list(audio_map.values())
        })

    return synced_results

def get_available_folders_info() -> List[Dict[str, Any]]:
    """Returns overview of all lesson folders on disk"""
    lessons_dir = get_lessons_base_dir()
    folders = []
    if not os.path.exists(lessons_dir):
        return folders

    for folder_name in sorted(os.listdir(lessons_dir)):
        folder_path = os.path.join(lessons_dir, folder_name)
        if not os.path.isdir(folder_path):
            continue

        files = os.listdir(folder_path)
        video_files = [f for f in files if f.lower().endswith(".mp4")]
        audio_files = [f for f in files if f.lower().endswith((".mp3", ".wav", ".m4a"))]
        has_info_json = "info.json" in files or "metadata.json" in files

        folders.append({
            "folder_name": folder_name,
            "has_video": len(video_files) > 0,
            "video_file": video_files[0] if video_files else None,
            "audio_count": len(audio_files),
            "audio_files": audio_files,
            "has_info_json": has_info_json
        })

    return folders
