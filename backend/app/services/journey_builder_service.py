import logging
import math
import os
import random
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.models import (
    JourneyNode,
    LuckyRewardLog,
    ShopItem,
    Stage,
    SubtitleSentence,
    User,
    UserInventory,
    UserNodeProgress,
    VideoLesson,
    XPLedger,
)
from app.services.gamification_service import GamificationService
from app.services.sentence_normalizer import normalize_lesson_sentences

logger = logging.getLogger(__name__)

# Configurable Lucky Node weighted reward pool (no arbitrary ad-hoc distribution)
LUCKY_REWARD_CONFIG: List[Dict[str, Any]] = [
    {
        "reward_type": "XP",
        "weight": 45,
        "title": "Túi Kinh Nghiệm BORU",
        "description": "Nhận ngay +20 XP tiếp sức hành trình!",
        "xp_amount": 20,
        "stars_amount": 0,
    },
    {
        "reward_type": "CHEST",
        "weight": 25,
        "title": "Rương Quà Sakura",
        "description": "Mở rương nhận +35 XP và +1 Sao thưởng!",
        "xp_amount": 35,
        "stars_amount": 1,
    },
    {
        "reward_type": "AVATAR_ITEM",
        "weight": 15,
        "title": "Trang Phục / Phụ Kiện BORU",
        "description": "Mở khóa vật phẩm mới trong Tủ đồ BORU!",
        "xp_amount": 10,
        "stars_amount": 0,
    },
    {
        "reward_type": "AVATAR_FRAME",
        "weight": 10,
        "title": "Khung Avatar May Mắn",
        "description": "Mở khóa khung trang trí hoặc +30 XP!",
        "xp_amount": 15,
        "stars_amount": 0,
    },
    {
        "reward_type": "LIMITED_ITEM",
        "weight": 5,
        "title": "Vật Phẩm Giới Hạn Mùa Lễ Hội",
        "description": "Phần thưởng hiếm: +45 XP & +1 Sao!",
        "xp_amount": 45,
        "stars_amount": 1,
    },
]

_FOLDER_TITLE_ACCENTS: Dict[str, str] = {
    "chao hoi": "Chào hỏi",
    "gioi thieu ten": "Giới thiệu tên",
    "hoi que quan": "Hỏi quê quán",
    "ru ve chung": "Rủ rê cùng về",
    "gap va lam quen ban moi": "Làm quen bạn mới",
    "cam on": "Cảm ơn",
    "chao tam biet": "Tạm biệt",
    "xin loi": "Xin lỗi",
}


def natural_sort_key(text: str) -> List[Any]:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text or "")]


def derive_lesson_title_from_folder(folder_name: str) -> str:
    clean = re.sub(r"^(bai|lesson|video)[_\s-]*\d+[_\s-]*", "", folder_name, flags=re.IGNORECASE).strip()
    clean_norm = re.sub(r"[_\-]+", " ", clean).strip().lower()
    if clean_norm in _FOLDER_TITLE_ACCENTS:
        return _FOLDER_TITLE_ACCENTS[clean_norm]
    if clean_norm:
        return clean_norm.capitalize()
    return folder_name


_SUBCHAPTER_DIR_RE = re.compile(
    r"^(?:chap|chapter|chuong|chương|stage)[_\s-]*([2-9]|\d{2,})\b",
    flags=re.IGNORECASE,
)


def scan_video_directory(root_dir: str) -> List[Dict[str, Any]]:
    """
    Recursively scan a chapter's video directory while preserving natural sorted order.
    Skips nested sub-chapter folders (e.g. 'chap 2', 'chapter 3') when scanning the Chapter 1 root
    so videos meant for later chapters never overwrite Chapter 1's Final Review node (Ải 1.12).
    """
    if not root_dir or not os.path.exists(root_dir):
        return []

    root_base = os.path.basename(os.path.normpath(root_dir))
    root_is_subchapter = bool(_SUBCHAPTER_DIR_RE.match(root_base))

    discovered: List[Dict[str, Any]] = []
    for current_root, dirs, files in os.walk(root_dir):
        if not root_is_subchapter:
            dirs[:] = [d for d in dirs if not _SUBCHAPTER_DIR_RE.match(d.strip())]
        dirs.sort(key=natural_sort_key)
        video_files = sorted([f for f in files if f.lower().endswith((".mp4", ".mov", ".mkv"))], key=natural_sort_key)
        if not video_files:
            continue

        audio_files = sorted(
            [f for f in files if f.lower().endswith((".mp3", ".wav", ".m4a"))],
            key=natural_sort_key,
        )
        subtitle_files = sorted(
            [f for f in files if f.lower().endswith((".srt", ".vtt"))],
            key=natural_sort_key,
        )
        folder_name = os.path.basename(current_root)
        discovered.append(
            {
                "folder_name": folder_name,
                "folder_path": current_root,
                "title": derive_lesson_title_from_folder(folder_name),
                "video_path": os.path.join(current_root, video_files[0]),
                "audio_files": [os.path.join(current_root, a) for a in audio_files],
                "subtitle_files": [os.path.join(current_root, s) for s in subtitle_files],
                "detected_clip_count": len(audio_files),
            }
        )

    discovered.sort(key=lambda item: natural_sort_key(item["folder_name"]))
    return discovered


def _parse_srt_sentences(srt_path: str) -> List[Dict[str, Any]]:
    try:
        with open(srt_path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return []

    blocks = re.split(r"\n\s*\n", raw.strip())
    sentences: List[Dict[str, Any]] = []
    ts_re = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")

    def _to_sec(h: str, m: str, s: str, ms: str) -> float:
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    for idx, block in enumerate(blocks, start=1):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        ts_line = next((ln for ln in lines if "-->" in ln), None)
        if not ts_line:
            continue
        m = ts_re.search(ts_line)
        start_sec = _to_sec(*m.groups()[:4]) if m else float((idx - 1) * 3)
        end_sec = _to_sec(*m.groups()[4:]) if m else start_sec + 3.0
        text_lines = [ln for ln in lines if ln != ts_line and not ln.isdigit()]
        jp = text_lines[0] if text_lines else ""
        vi = text_lines[1] if len(text_lines) > 1 else ""
        if jp:
            sentences.append(
                {
                    "order_index": idx,
                    "start_time": start_sec,
                    "end_time": end_sec,
                    "japanese_text": jp,
                    "vietnamese_text": vi or "Câu thoại từ video bài học",
                }
            )
    return sentences


def _extract_sentences_via_stt(audio_files: List[str]) -> List[Dict[str, Any]]:
    """
    Fallback STT extraction using faster-whisper if a newly added video has audio clips
    but no database sentences or .srt subtitle yet.
    """
    if not audio_files:
        return []
    try:
        from faster_whisper import WhisperModel  # type: ignore

        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        out: List[Dict[str, Any]] = []
        cursor = 0.0
        for idx, audio_path in enumerate(audio_files, start=1):
            segments, _ = model.transcribe(audio_path, language="ja")
            text = "".join(seg.text for seg in segments).strip() or f"フレーズ {idx}"
            out.append(
                {
                    "order_index": idx,
                    "start_time": cursor,
                    "end_time": cursor + 3.0,
                    "japanese_text": text,
                    "vietnamese_text": f"Câu thoại {idx}",
                }
            )
            cursor += 3.0
        return out
    except Exception as exc:
        logger.debug(f"Whisper STT fallback unavailable: {exc}")
        return [
            {
                "order_index": idx,
                "start_time": float((idx - 1) * 3),
                "end_time": float(idx * 3),
                "japanese_text": f"セリフ {idx}",
                "vietnamese_text": f"Câu thoại {idx}",
            }
            for idx in range(1, len(audio_files) + 1)
        ]


def generate_journey_plan(
    lessons: List[Dict[str, Any]],
    stage_id: int = 1,
    sentence_threshold: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Pure, deterministic, non-hardcoded Journey Planner:
    - Walks videos in order, accumulating actual dialogue sentence counts.
    - Every `sentence_threshold` (default 35) sentences learned, inserts an AI_SPEAKING node.
    - Splits videos larger than `sentence_threshold` into contiguous sentence slices without skipping any sentence.
    - Carries remaining sentences (< threshold) forward into the next video.
    - Dynamically calculates Lucky Node count and spacing from total nodes, sentence count, and checkpoints.
    - Appends a Chapter Boss node unlocked only after all videos and AI Speaking checkpoints.
    """
    threshold = max(1, sentence_threshold or settings.AI_SPEAKING_SENTENCE_THRESHOLD)
    learning_nodes: List[Dict[str, Any]] = []
    accumulated = 0
    ai_idx = 0
    total_sentences = 0

    for lesson in lessons:
        lesson_id = int(lesson["lesson_id"])
        lesson_title = str(lesson["title"])
        count = int(lesson.get("sentence_count") or 0)
        if count <= 0:
            continue

        total_sentences += count
        offset = 0
        if count <= threshold:
            # Never split a video that is <= threshold (preserves full video including ending lines)
            learning_nodes.append(
                {
                    "node_key": f"ch{stage_id}_vid_{lesson_id}",
                    "node_type": "VIDEO_SHADOWING",
                    "title": lesson_title,
                    "description": f"Luyện nghe nói {count} câu thoại thực tế",
                    "sentence_count": count,
                    "source_lesson_id": lesson_id,
                    "checkpoint_start_sentence": None,
                    "checkpoint_end_sentence": None,
                    "xp_reward": max(5, count),
                }
            )
            accumulated += count
            if accumulated >= threshold:
                ai_idx += 1
                learning_nodes.append(
                    {
                        "node_key": f"ch{stage_id}_ai_{ai_idx}",
                        "node_type": "AI_SPEAKING",
                        "title": f"Luyện nói AI {ai_idx}",
                        "description": f"Hội thoại thực tế với BORU ({accumulated} câu tích lũy)",
                        "sentence_count": accumulated,
                        "source_lesson_id": None,
                        "checkpoint_start_sentence": None,
                        "checkpoint_end_sentence": None,
                        "xp_reward": 25,
                    }
                )
                accumulated = 0
            continue

        part = 1
        will_split = True

        while offset < count:
            remaining_in_lesson = count - offset
            needed = threshold - accumulated

            if remaining_in_lesson >= needed:
                take = needed
                is_sliced = offset > 0 or take < count
                title_suffix = f" (Phần {part})" if is_sliced else ""
                node_key = f"ch{stage_id}_vid_{lesson_id}_p{part}" if is_sliced else f"ch{stage_id}_vid_{lesson_id}"

                learning_nodes.append(
                    {
                        "node_key": node_key,
                        "node_type": "VIDEO_SHADOWING",
                        "title": f"{lesson_title}{title_suffix}",
                        "description": f"Luyện nghe nói {take} câu thoại thực tế",
                        "sentence_count": take,
                        "source_lesson_id": lesson_id,
                        "checkpoint_start_sentence": offset if is_sliced else None,
                        "checkpoint_end_sentence": (offset + take) if is_sliced else None,
                        "xp_reward": max(5, take),
                    }
                )
                offset += take
                part += 1
                accumulated = 0

                ai_idx += 1
                learning_nodes.append(
                    {
                        "node_key": f"ch{stage_id}_ai_{ai_idx}",
                        "node_type": "AI_SPEAKING",
                        "title": f"Luyện nói AI {ai_idx}",
                        "description": f"Hội thoại thực tế với BORU ({threshold} câu tích lũy)",
                        "sentence_count": threshold,
                        "source_lesson_id": None,
                        "checkpoint_start_sentence": None,
                        "checkpoint_end_sentence": None,
                        "xp_reward": 25,
                    }
                )
            else:
                take = remaining_in_lesson
                is_sliced = offset > 0 or will_split
                title_suffix = f" (Phần {part})" if is_sliced else ""
                node_key = f"ch{stage_id}_vid_{lesson_id}_p{part}" if is_sliced else f"ch{stage_id}_vid_{lesson_id}"

                learning_nodes.append(
                    {
                        "node_key": node_key,
                        "node_type": "VIDEO_SHADOWING",
                        "title": f"{lesson_title}{title_suffix}",
                        "description": f"Luyện nghe nói {take} câu thoại thực tế",
                        "sentence_count": take,
                        "source_lesson_id": lesson_id,
                        "checkpoint_start_sentence": offset if is_sliced else None,
                        "checkpoint_end_sentence": (offset + take) if is_sliced else None,
                        "xp_reward": max(5, take),
                    }
                )
                accumulated += take
                offset += take
                part += 1

    # Dynamically place Lucky Nodes based on chapter length, sentence density, and checkpoints
    final_nodes = _insert_lucky_nodes(
        learning_nodes=learning_nodes,
        stage_id=stage_id,
        total_sentences=total_sentences,
        ai_speaking_count=ai_idx,
    )

    # Append Chapter Boss at the very end (covers ALL sentences in the chapter)
    if final_nodes:
        final_nodes.append(
            {
                "node_key": f"ch{stage_id}_boss",
                "node_type": "CHAPTER_BOSS",
                "title": f"Tổng ôn Chương {stage_id}",
                "description": f"Tổng ôn giao tiếp toàn chương ({total_sentences} câu thoại)",
                "sentence_count": total_sentences,
                "source_lesson_id": None,
                "checkpoint_start_sentence": None,
                "checkpoint_end_sentence": None,
                "xp_reward": max(40, min(100, total_sentences)),
            }
        )

    # Assign sequential order_index and zigzag layout coordinates
    total_count = len(final_nodes)
    for idx, node in enumerate(final_nodes, start=1):
        node["order_index"] = idx
        # Smooth zigzag pattern
        wave = math.sin((idx - 1) * 1.15)
        node["pos_x"] = round(0.5 + 0.18 * wave, 3)
        node["pos_y"] = round(0.08 + (idx - 1) * 0.10, 3)

    return {
        "stage_id": stage_id,
        "sentence_threshold": threshold,
        "total_videos": len([l for l in lessons if int(l.get("sentence_count") or 0) > 0]),
        "total_sentences": total_sentences,
        "ai_speaking_count": ai_idx,
        "lucky_count": len([n for n in final_nodes if n["node_type"] == "LUCKY"]),
        "total_nodes": total_count,
        "nodes": final_nodes,
    }


def _insert_lucky_nodes(
    learning_nodes: List[Dict[str, Any]],
    stage_id: int,
    total_sentences: int,
    ai_speaking_count: int,
) -> List[Dict[str, Any]]:
    n = len(learning_nodes)
    if n < 4:
        return list(learning_nodes)

    # Density-aware dynamic formula (never hardcoded)
    target_lucky = max(1, min(4, round((n + ai_speaking_count) / 5.0)))
    min_gap = 3

    # Build candidate insertion slots (after index i, prefer transition points after AI_SPEAKING or mid-journey)
    result = list(learning_nodes)
    inserted_positions: List[int] = []

    # Ideal evenly spaced targets in [2 .. n-1]
    step = n / (target_lucky + 1)
    candidates = [max(2, min(n - 1, round(step * (k + 1)))) for k in range(target_lucky)]

    # Bias towards placing right after an AI_SPEAKING node if within 1 slot
    adjusted_slots: List[int] = []
    for c in candidates:
        best = c
        for offset in (0, 1, -1):
            idx = c + offset
            if 2 <= idx <= len(result) - 1 and result[idx - 1]["node_type"] == "AI_SPEAKING":
                best = idx
                break
        if all(abs(best - prev) >= min_gap for prev in adjusted_slots):
            adjusted_slots.append(best)

    # Insert from right to left so indices don't shift
    adjusted_slots.sort(reverse=True)
    lucky_total = len(adjusted_slots)
    for rev_k, pos in enumerate(adjusted_slots):
        lucky_num = lucky_total - rev_k
        lucky_node = {
            "node_key": f"ch{stage_id}_lucky_{lucky_num}",
            "node_type": "LUCKY",
            "title": "Rương Quà May Mắn",
            "description": "Mở rương bí ẩn nhận XP hoặc vật phẩm BORU!",
            "sentence_count": 0,
            "source_lesson_id": None,
            "checkpoint_start_sentence": None,
            "checkpoint_end_sentence": None,
            "xp_reward": 20,
        }
        result.insert(pos, lucky_node)
        inserted_positions.append(pos)

    return result


class JourneyBuilderService:
    @classmethod
    async def sync_chapter_journey(
        cls,
        db: AsyncSession,
        stage_id: int = 1,
        video_dir: Optional[str] = None,
        sentence_threshold: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Scan chapter videos (from video_dir if new videos exist + DB VideoLessons),
        compute dynamic 35-sentence checkpoints + Lucky Nodes + Chapter Boss,
        and idempotently sync JourneyNodes without losing existing UserNodeProgress.
        """
        stage_res = await db.execute(select(Stage).where(Stage.id == stage_id))
        stage = stage_res.scalars().first()
        if not stage:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy Chương {stage_id}")

        target_dir = video_dir or (settings.VIDEO_SOURCE_DIR if stage_id == 1 else None)
        scanned_folders = scan_video_directory(target_dir) if target_dir else []

        # Load existing VideoLessons for this stage (or legacy Chapter 1 lessons with stage_id IS NULL and node_id <= 11)
        lessons_res = await db.execute(
            select(VideoLesson)
            .options(selectinload(VideoLesson.sentences))
            .order_by(VideoLesson.id.asc())
        )
        all_lessons = lessons_res.scalars().all()
        stage_lessons: List[VideoLesson] = []
        for l in all_lessons:
            if l.stage_id == stage_id or (stage_id == 1 and l.stage_id is None and (l.node_id is None or l.node_id <= 11)):
                if l.stage_id is None and stage_id == 1:
                    l.stage_id = 1
                stage_lessons.append(l)

        # Register any newly discovered folder from disk that is not yet in DB
        existing_folders = {os.path.basename(l.source_folder).lower() for l in stage_lessons if l.source_folder}
        # Also match by order if legacy seeded lessons didn't have source_folder set
        for idx, folder_info in enumerate(scanned_folders):
            fname_lower = folder_info["folder_name"].lower()
            if idx < len(stage_lessons) and not stage_lessons[idx].source_folder:
                stage_lessons[idx].source_folder = folder_info["folder_path"]
                existing_folders.add(fname_lower)
            elif fname_lower not in existing_folders:
                # New video folder discovered on disk! Extract sentences from SRT or STT
                extracted = []
                if folder_info["subtitle_files"]:
                    extracted = _parse_srt_sentences(folder_info["subtitle_files"][0])
                if not extracted:
                    extracted = _extract_sentences_via_stt(folder_info["audio_files"])

                new_lesson = VideoLesson(
                    stage_id=stage_id,
                    source_folder=folder_info["folder_path"],
                    title=folder_info["title"],
                    scenario_context=f"Bài học video: {folder_info['title']}",
                    video_url=folder_info["video_path"],
                    duration_seconds=max(10, len(extracted) * 3),
                )
                db.add(new_lesson)
                await db.flush()
                for s in extracted:
                    db.add(
                        SubtitleSentence(
                            lesson_id=new_lesson.id,
                            order_index=s["order_index"],
                            start_time=s["start_time"],
                            end_time=s["end_time"],
                            japanese_text=s["japanese_text"],
                            vietnamese_text=s["vietnamese_text"],
                        )
                    )
                await db.flush()
                await db.refresh(new_lesson, attribute_names=["sentences"])
                stage_lessons.append(new_lesson)
                existing_folders.add(fname_lower)

        lesson_inputs = [
            {
                "lesson_id": l.id,
                "title": l.title.split(":", 1)[0].strip() if ":" in l.title else l.title,
                "sentence_count": len(normalize_lesson_sentences(l.sentences or [])),
            }
            for l in stage_lessons
        ]
        plan = generate_journey_plan(
            lessons=lesson_inputs,
            stage_id=stage_id,
            sentence_threshold=sentence_threshold,
        )

        # Idempotent sync with existing JourneyNodes in this stage
        existing_nodes_res = await db.execute(
            select(JourneyNode).where(JourneyNode.stage_id == stage_id).order_by(JourneyNode.order_index.asc())
        )
        existing_nodes = existing_nodes_res.scalars().all()
        by_key = {n.node_key: n for n in existing_nodes if n.node_key}

        # Also map legacy VideoLesson.node_id -> JourneyNode
        legacy_node_by_id = {n.id: n for n in existing_nodes}

        synced_nodes: List[JourneyNode] = []
        used_node_ids = set()

        for item in plan["nodes"]:
            key = item["node_key"]
            target_node = by_key.get(key)

            # Preserve legacy VideoLesson node_id if matching first/non-sliced video node
            if target_node is None and item["source_lesson_id"] is not None:
                lesson_obj = next((l for l in stage_lessons if l.id == item["source_lesson_id"]), None)
                if lesson_obj and lesson_obj.node_id in legacy_node_by_id and lesson_obj.node_id not in used_node_ids:
                    cand = legacy_node_by_id[lesson_obj.node_id]
                    if cand.node_type == "VIDEO_SHADOWING":
                        target_node = cand

            # Preserve legacy BOSS node if exists
            if target_node is None and item["node_type"] == "CHAPTER_BOSS":
                target_node = next(
                    (n for n in existing_nodes if n.node_type in ("CHAPTER_BOSS", "BOSS") and n.id not in used_node_ids),
                    None,
                )

            # Preserve legacy AI_SPEAKING node if exists and unused
            if target_node is None and item["node_type"] == "AI_SPEAKING":
                target_node = next(
                    (n for n in existing_nodes if n.node_type == "AI_SPEAKING" and n.id not in used_node_ids),
                    None,
                )

            if target_node is None:
                target_node = JourneyNode(stage_id=stage_id, node_key=key)
                db.add(target_node)

            target_node.node_key = key
            target_node.order_index = item["order_index"]
            target_node.node_type = item["node_type"]
            target_node.title = f"Ải {stage_id}.{item['order_index']} • {item['title']}"
            target_node.description = item["description"]
            target_node.xp_reward = item["xp_reward"]
            target_node.sentence_count = item["sentence_count"]
            target_node.source_lesson_id = item["source_lesson_id"]
            target_node.checkpoint_start_sentence = item["checkpoint_start_sentence"]
            target_node.checkpoint_end_sentence = item["checkpoint_end_sentence"]
            target_node.pos_x = item["pos_x"]
            target_node.pos_y = item["pos_y"]

            await db.flush()
            used_node_ids.add(target_node.id)
            synced_nodes.append(target_node)

            # Link primary VideoLesson.node_id for first slice or unsliced video
            if item["source_lesson_id"] is not None and (
                item["checkpoint_start_sentence"] is None or item["checkpoint_start_sentence"] == 0
            ):
                lesson_obj = next((l for l in stage_lessons if l.id == item["source_lesson_id"]), None)
                if lesson_obj:
                    lesson_obj.node_id = target_node.id

        # Remove obsolete nodes that have NO user progress (preserve any node with UserNodeProgress cleanly? No, obsolete extra AI_SPEAKING nodes without progress are removed so map matches real counts)
        for old_node in existing_nodes:
            if old_node.id not in used_node_ids:
                prog_res = await db.execute(
                    select(UserNodeProgress).where(UserNodeProgress.node_id == old_node.id)
                )
                if not prog_res.scalars().first():
                    await db.delete(old_node)

        await db.commit()

        # Pre-compile AI Speaking & Boss Node conversation scripts during node preparation
        from app.services.ai_speaking_service import AISpeakingService
        for n in synced_nodes:
            if n.node_type in ("AI_SPEAKING", "CHAPTER_BOSS", "BOSS"):
                try:
                    await AISpeakingService.compile_node_script(node_id=n.id, db=db, force_regenerate=False)
                except Exception as comp_err:
                    logger.warning(f"Node script pre-compile warning for node {n.id}: {comp_err}")
        await db.commit()

        return {
            "status": "success",
            "stage_id": stage_id,
            "sentence_threshold": plan["sentence_threshold"],
            "total_videos": plan["total_videos"],
            "total_sentences": plan["total_sentences"],
            "ai_speaking_count": plan["ai_speaking_count"],
            "lucky_count": plan["lucky_count"],
            "total_nodes": len(synced_nodes),
            "nodes": [
                {
                    "id": n.id,
                    "node_key": n.node_key,
                    "order_index": n.order_index,
                    "node_type": n.node_type,
                    "title": n.title,
                    "sentence_count": n.sentence_count,
                    "checkpoint_start_sentence": n.checkpoint_start_sentence,
                    "checkpoint_end_sentence": n.checkpoint_end_sentence,
                }
                for n in synced_nodes
            ],
        }

    @classmethod
    async def _mark_lucky_completed_and_unlock_next(
        cls,
        db: AsyncSession,
        user_id: int,
        node: JourneyNode,
        stars_awarded: int = 0,
    ) -> Optional[int]:
        """Đảm bảo Lucky Node được đánh dấu hoàn thành và mở khóa node kế tiếp."""
        prog_res = await db.execute(
            select(UserNodeProgress).where(
                UserNodeProgress.user_id == user_id,
                UserNodeProgress.node_id == node.id,
            )
        )
        prog = prog_res.scalars().first()
        if not prog:
            db.add(
                UserNodeProgress(
                    user_id=user_id,
                    node_id=node.id,
                    is_unlocked=True,
                    is_completed=True,
                    stars_earned=max(1, stars_awarded),
                    high_score=100.0,
                )
            )
        else:
            prog.is_unlocked = True
            prog.is_completed = True
            if not prog.stars_earned:
                prog.stars_earned = max(1, stars_awarded)

        # Mở khóa node kế tiếp trong cùng stage (hoặc đầu stage kế tiếp)
        next_node_res = await db.execute(
            select(JourneyNode)
            .where(
                JourneyNode.stage_id == node.stage_id,
                JourneyNode.order_index > node.order_index,
            )
            .order_by(JourneyNode.order_index.asc())
        )
        next_node = next_node_res.scalars().first()
        if not next_node:
            cur_stage_res = await db.execute(select(Stage).where(Stage.id == node.stage_id))
            cur_stage = cur_stage_res.scalars().first()
            if cur_stage:
                next_stage_res = await db.execute(
                    select(Stage)
                    .where(Stage.order_index > cur_stage.order_index)
                    .order_by(Stage.order_index.asc())
                )
                next_stage = next_stage_res.scalars().first()
                if next_stage:
                    first_next_res = await db.execute(
                        select(JourneyNode)
                        .where(JourneyNode.stage_id == next_stage.id)
                        .order_by(JourneyNode.order_index.asc())
                    )
                    next_node = first_next_res.scalars().first()

        if next_node:
            next_prog_res = await db.execute(
                select(UserNodeProgress).where(
                    UserNodeProgress.user_id == user_id,
                    UserNodeProgress.node_id == next_node.id,
                )
            )
            next_prog = next_prog_res.scalars().first()
            if not next_prog:
                db.add(
                    UserNodeProgress(
                        user_id=user_id,
                        node_id=next_node.id,
                        is_unlocked=True,
                    )
                )
            else:
                next_prog.is_unlocked = True
            return next_node.id
        return None

    @classmethod
    async def claim_lucky_node(
        cls,
        node_id: int,
        user_id: int,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        node_res = await db.execute(select(JourneyNode).where(JourneyNode.id == node_id))
        node = node_res.scalars().first()
        if not node or node.node_type not in ("LUCKY", "CHEST"):
            raise HTTPException(status_code=404, detail="Không tìm thấy Lucky Node.")

        # Idempotent check
        existing_res = await db.execute(
            select(LuckyRewardLog).where(
                LuckyRewardLog.user_id == user_id,
                LuckyRewardLog.node_id == node_id,
            )
        )
        existing = existing_res.scalars().first()
        if existing:
            next_node_id = await cls._mark_lucky_completed_and_unlock_next(
                db=db,
                user_id=user_id,
                node=node,
                stars_awarded=existing.stars_awarded or 0,
            )
            await db.commit()
            return {
                "already_claimed": True,
                "node_id": node_id,
                "next_node_id": next_node_id,
                "reward_type": existing.reward_type,
                "reward_title": existing.reward_title,
                "reward_description": existing.reward_description,
                "xp_awarded": existing.xp_awarded,
                "stars_awarded": existing.stars_awarded,
                "shop_item_id": existing.shop_item_id,
            }

        # Weighted random pick from LUCKY_REWARD_CONFIG
        weights = [item["weight"] for item in LUCKY_REWARD_CONFIG]
        picked = random.choices(LUCKY_REWARD_CONFIG, weights=weights, k=1)[0]

        xp_awarded = int(picked["xp_amount"])
        stars_awarded = int(picked["stars_amount"])
        reward_title = picked["title"]
        reward_desc = picked["description"]
        shop_item_id = None

        if picked["reward_type"] in ("AVATAR_ITEM", "AVATAR_FRAME", "LIMITED_ITEM"):
            inv_res = await db.execute(select(UserInventory.item_id).where(UserInventory.user_id == user_id))
            owned_ids = {row[0] for row in inv_res.all()}
            shop_res = await db.execute(select(ShopItem))
            # Never drop consumable items (e.g. boru_hint_pack, mystery_chest, streak_shield) into permanent inventory
            unowned = [
                item
                for item in shop_res.scalars().all()
                if item.id not in owned_ids
                and item.category != "consumable"
                and item.code not in ("boru_hint_pack", "mystery_chest", "streak_shield")
            ]
            if unowned:
                chosen_item = random.choice(unowned)
                shop_item_id = chosen_item.id
                reward_title = f"Mở khóa: {chosen_item.name}"
                reward_desc = f"Bạn nhận được vật phẩm {chosen_item.name} (+{xp_awarded} XP)!"
                db.add(UserInventory(user_id=user_id, item_id=chosen_item.id, is_equipped=False))
            else:
                # Fallback bonus XP if user already owns all shop items
                xp_awarded += 25
                reward_desc = f"Bạn đã sở hữu toàn bộ vật phẩm! Nhận thưởng quy đổi +{xp_awarded} XP!"

        tx_id = f"lucky_node_{user_id}_{node_id}"
        user_res = await db.execute(select(User).where(User.id == user_id))
        user = user_res.scalars().first()
        if user:
            awarded, _ = await GamificationService.award_xp_atomic(
                user=user,
                amount=xp_awarded,
                xp_type="lucky_node",
                activity_id=f"lucky_{node_id}",
                transaction_id=tx_id,
                db=db,
                node_id=node_id,
            )
            xp_awarded = awarded
            user.total_stars = (user.total_stars or 0) + stars_awarded

        db.add(
            LuckyRewardLog(
                user_id=user_id,
                node_id=node_id,
                reward_type=picked["reward_type"],
                reward_title=reward_title,
                reward_description=reward_desc,
                xp_awarded=xp_awarded,
                stars_awarded=stars_awarded,
                shop_item_id=shop_item_id,
            )
        )

        next_node_id = await cls._mark_lucky_completed_and_unlock_next(
            db=db,
            user_id=user_id,
            node=node,
            stars_awarded=stars_awarded,
        )

        await db.commit()

        return {
            "already_claimed": False,
            "node_id": node_id,
            "next_node_id": next_node_id,
            "reward_type": picked["reward_type"],
            "reward_title": reward_title,
            "reward_description": reward_desc,
            "xp_awarded": xp_awarded,
            "stars_awarded": stars_awarded,
            "shop_item_id": shop_item_id,
        }
