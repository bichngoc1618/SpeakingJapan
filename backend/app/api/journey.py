from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.models.models import User, Stage, JourneyNode, UserNodeProgress, VideoLesson, LuckyRewardLog
from app.schemas.schemas import JourneyMapOut, StageOut, NodeOut
from app.services.journey_builder_service import JourneyBuilderService
from typing import List, Optional

router = APIRouter(prefix="/journey", tags=["journey"])


class SyncChapterRequest(BaseModel):
    stage_id: int = 1
    video_dir: Optional[str] = None
    sentence_threshold: Optional[int] = None

@router.get("/map", response_model=JourneyMapOut)
async def get_journey_map(user_id: int = 1, db: AsyncSession = Depends(get_db)):
    # Get user
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalars().first()
    if not user:
        user_streak = 0
        user_xp = 0
        user_available_xp = 0
        user_stars = 0
        user_streak_shields = 0
        user_longest_streak = 0
    else:
        user_streak = int(user.streak_days or 0)
        user_xp = int(user.total_xp or 0)
        user_available_xp = int(user.available_xp if user.available_xp is not None else user_xp)
        user_stars = int(user.total_stars or 0)
        user_streak_shields = int(user.streak_shields or 0)
        user_longest_streak = max(int(user.longest_streak or 0), user_streak)

    # Fetch stages and nodes
    stages_result = await db.execute(
        select(Stage).options(selectinload(Stage.nodes)).order_by(Stage.order_index)
    )
    stages = stages_result.scalars().all()

    # Fetch user node progress & claimed lucky rewards
    progress_result = await db.execute(
        select(UserNodeProgress).where(UserNodeProgress.user_id == user_id)
    )
    progress_map = {p.node_id: p for p in progress_result.scalars().all()}

    lucky_res = await db.execute(
        select(LuckyRewardLog).where(LuckyRewardLog.user_id == user_id)
    )
    lucky_map = {l.node_id: l for l in lucky_res.scalars().all()}

    stages_out: List[StageOut] = []
    current_node_id = None
    has_found_incomplete = False

    for stage in stages:
        nodes_out: List[NodeOut] = []
        for node in stage.nodes:
            prog = progress_map.get(node.id)
            lucky_log = lucky_map.get(node.id)
            is_lucky_node = (node.node_type or "").upper() in ("LUCKY", "CHEST")
            node_completed_raw = bool(prog.is_completed if prog else False) or (
                is_lucky_node and lucky_log is not None
            )

            if not has_found_incomplete and node_completed_raw:
                # Contiguously completed in sequence — NEVER convert 0 stars to 3 stars!
                is_completed = True
                is_unlocked = True
                if prog is not None and prog.stars_earned is not None:
                    stars = max(0, min(3, int(prog.stars_earned)))
                elif is_lucky_node and lucky_log is not None:
                    stars = max(0, min(3, int(lucky_log.stars_awarded or 0)))
                else:
                    stars = 0
                high_score = prog.high_score if prog else 0.0
            elif not has_found_incomplete:
                # First incomplete node in the entire journey -> Active node!
                has_found_incomplete = True
                is_completed = False
                is_unlocked = True
                stars = 0
                high_score = 0.0
                if current_node_id is None:
                    current_node_id = node.id
            else:
                # All subsequent nodes are locked
                is_completed = False
                is_unlocked = False
                stars = 0
                high_score = 0.0

            nodes_out.append(NodeOut(
                id=node.id,
                order_index=node.order_index,
                title=node.title,
                description=node.description,
                node_type=node.node_type,
                xp_reward=node.xp_reward,
                pos_x=node.pos_x,
                pos_y=node.pos_y,
                is_unlocked=is_unlocked,
                is_completed=is_completed,
                stars_earned=stars,
                high_score=high_score,
                node_key=node.node_key,
                sentence_count=node.sentence_count or 0,
                checkpoint_start_sentence=node.checkpoint_start_sentence,
                checkpoint_end_sentence=node.checkpoint_end_sentence,
                source_lesson_id=node.source_lesson_id,
                lucky_claimed=lucky_log is not None,
                lucky_reward_title=lucky_log.reward_title if lucky_log else None,
                lucky_claimed_at=lucky_log.created_at.isoformat() if (lucky_log and lucky_log.created_at) else None,
            ))

        stages_out.append(StageOut(
            id=stage.id,
            order_index=stage.order_index,
            title=stage.title,
            description=stage.description,
            banner_color=stage.banner_color,
            icon=stage.icon,
            nodes=nodes_out
        ))

    return JourneyMapOut(
        stages=stages_out,
        current_node_id=current_node_id or (stages[0].nodes[0].id if stages and stages[0].nodes else None),
        user_streak=user_streak,
        user_xp=user_xp,
        user_available_xp=user_available_xp,
        user_stars=user_stars,
        user_streak_shields=user_streak_shields,
        user_longest_streak=user_longest_streak,
    )


@router.post("/sync-chapter")
async def sync_chapter_journey(
    req: SyncChapterRequest = SyncChapterRequest(),
    db: AsyncSession = Depends(get_db),
):
    return await JourneyBuilderService.sync_chapter_journey(
        db=db,
        stage_id=req.stage_id,
        video_dir=req.video_dir,
        sentence_threshold=req.sentence_threshold,
    )


@router.post("/lucky/{node_id}/claim")
async def claim_lucky_node(
    node_id: int,
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
):
    return await JourneyBuilderService.claim_lucky_node(
        node_id=node_id,
        user_id=user_id,
        db=db,
    )


@router.get("/boss/{stage_id}/summary")
async def get_chapter_boss_summary(
    stage_id: int,
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
):
    """
    Thu thập TOÀN BỘ câu thoại của toàn bộ video trong chương cho Node Boss cuối chương,
    đồng thời kiểm tra điều kiện hoàn thành tất cả Video + AI Speaking trước khi mở khóa.
    """
    nodes_res = await db.execute(
        select(JourneyNode).where(JourneyNode.stage_id == stage_id).order_by(JourneyNode.order_index.asc())
    )
    nodes = nodes_res.scalars().all()
    if not nodes:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy dữ liệu Chương {stage_id}")

    prog_res = await db.execute(
        select(UserNodeProgress).where(UserNodeProgress.user_id == user_id)
    )
    completed_ids = {p.node_id for p in prog_res.scalars().all() if p.is_completed}

    prereq_nodes = [n for n in nodes if n.node_type in ("VIDEO_SHADOWING", "AI_SPEAKING")]
    missing_prereqs = [n.title for n in prereq_nodes if n.id not in completed_ids]

    lessons_res = await db.execute(
        select(VideoLesson)
        .options(selectinload(VideoLesson.sentences))
        .where(VideoLesson.stage_id == stage_id)
        .order_by(VideoLesson.id.asc())
    )
    lessons = lessons_res.scalars().all()
    if not lessons and stage_id == 1:
        lessons_res = await db.execute(
            select(VideoLesson).options(selectinload(VideoLesson.sentences)).order_by(VideoLesson.id.asc())
        )
        lessons = [l for l in lessons_res.scalars().all() if l.node_id is None or l.node_id <= 11]

    from app.services.sentence_normalizer import normalize_lesson_sentences
    all_sentences = []
    seen = set()
    for lesson in lessons:
        for entry in normalize_lesson_sentences(lesson.sentences or []):
            s = entry["sentence"]
            if s.id in seen:
                continue
            seen.add(s.id)
            all_sentences.append({
                "sentence_id": s.id,
                "lesson_id": lesson.id,
                "japanese_text": s.japanese_text,
                "furigana_text": s.furigana_text,
                "vietnamese_text": s.vietnamese_text,
            })

    return {
        "stage_id": stage_id,
        "is_unlocked": len(missing_prereqs) == 0,
        "missing_prerequisites": missing_prereqs,
        "total_videos": len(lessons),
        "total_sentences": len(all_sentences),
        "sentences": all_sentences,
    }
