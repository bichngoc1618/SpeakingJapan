from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from app.core.database import get_db
from app.core.security import require_authenticated_user_id, enforce_user_ownership
from app.models.models import (
    User, Badge, UserBadge, UserNodeProgress, JourneyNode, Stage,
    XPLedger, ShopItem, UserInventory, ShopTransaction, VideoLesson, SubtitleSentence,
    UserSpeakingRecord
)
from app.schemas.schemas import (
    BadgeOut, CompleteLessonRequest, CompleteLessonResponse,
    ShopItemOut, ShopBuyRequest, ShopBuyResponse, EquipItemRequest,
    InventoryMigrationRequest
)
from app.services.gamification_service import GamificationService
from typing import List, Dict, Any, Optional
import random
import uuid

router = APIRouter(prefix="/gamification", tags=["gamification"])

@router.get("/stats/{user_id}")
async def get_stats(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    user_id = enforce_user_ownership(auth_user_id, user_id)
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    # Get unlocked badges
    badges_result = await db.execute(select(Badge))
    all_badges = badges_result.scalars().all()

    user_badges_result = await db.execute(
        select(UserBadge).where(UserBadge.user_id == user_id)
    )
    user_badge_map = {ub.badge_id: ub.unlocked_at for ub in user_badges_result.scalars().all()}

    badges_out = []
    for b in all_badges:
        is_unlocked = b.id in user_badge_map
        badges_out.append({
            "id": b.id,
            "code": b.code,
            "title": b.title,
            "description": b.description,
            "icon": b.icon,
            "is_unlocked": is_unlocked,
            "unlocked_at": user_badge_map.get(b.id)
        })

    level, curr_xp, next_xp, prog_pct = GamificationService.calculate_level(user.total_xp)

    return {
        "user_id": user.id,
        "username": user.username,
        "streak_days": user.streak_days,
        "total_xp": user.total_xp,
        "available_xp": user.available_xp if user.available_xp is not None else user.total_xp,
        "total_stars": user.total_stars,
        "level": level,
        "level_info": {
            "level": level,
            "current_level_xp": curr_xp,
            "next_level_xp": next_xp,
            "progress_percent": prog_pct
        },
        "badges": badges_out
    }

@router.get("/level/{user_id}")
async def get_level_info(user_id: int, db: AsyncSession = Depends(get_db)):
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    level, curr_xp, next_xp, prog_pct = GamificationService.calculate_level(user.total_xp)
    return {
        "user_id": user.id,
        "total_xp": user.total_xp,
        "available_xp": user.available_xp if user.available_xp is not None else user.total_xp,
        "level": level,
        "current_level_xp": curr_xp,
        "next_level_xp": next_xp,
        "progress_percent": prog_pct
    }

@router.post("/complete-lesson-video", response_model=CompleteLessonResponse)
async def complete_lesson_video(
    req: CompleteLessonRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    req.user_id = enforce_user_ownership(auth_user_id, req.user_id)
    """
    Quy tắc chính thức tính XP và Sao theo Phần VIII của Master Prompt:
    1. Người học luyện từng câu không giới hạn, không nhận XP trong khi luyện.
    2. XP được tính một lần ở cuối lượt học dựa trên Accuracy tốt nhất của từng câu:
       - sentenceXp = bestAccuracy / 100
       - totalSentenceXp = sum(bestAccuracy / 100)
       - earnedSentenceXp = Math.round(totalSentenceXp)
       - averageAccuracy = sum(bestAccuracy) / totalSentences
       - 3 sao khi >= 85%: thưởng thêm 5 XP (threeStarBonus = 5)
       - totalEarnedXp = earnedSentenceXp + threeStarBonus
    3. Luyện lại: Chỉ nhận delta XP chênh lệch chưa từng nhận. Thưởng 3 sao chỉ nhận 1 lần!
    4. Ghi nhận XPLedger chống cộng trùng và cập nhật Level / Available XP / Streak.
    """
    user_result = await db.execute(select(User).where(User.id == req.user_id))
    user = user_result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    # Fetch node & sentences count
    node_result = await db.execute(select(JourneyNode).where(JourneyNode.id == req.node_id))
    node = node_result.scalars().first()
    if not node:
        raise HTTPException(status_code=404, detail="Trạm bài học không tồn tại")

    # Fetch lesson sentences (via source_lesson_id or node_id) and normalize unison lines
    from app.services.sentence_normalizer import normalize_lesson_sentences

    lesson = None
    if node.source_lesson_id:
        lesson_res = await db.execute(
            select(VideoLesson).options(selectinload(VideoLesson.sentences)).where(VideoLesson.id == node.source_lesson_id)
        )
        lesson = lesson_res.scalars().first()
    if not lesson:
        lesson_result = await db.execute(
            select(VideoLesson).options(selectinload(VideoLesson.sentences)).where(VideoLesson.node_id == req.node_id)
        )
        lesson = lesson_result.scalars().first()

    if lesson and lesson.sentences:
        norm_entries = normalize_lesson_sentences(lesson.sentences)
        if node.checkpoint_start_sentence is not None or node.checkpoint_end_sentence is not None:
            norm_entries = norm_entries[node.checkpoint_start_sentence or 0 : node.checkpoint_end_sentence]
        total_sentences = max(1, len(norm_entries))
    else:
        total_sentences = max(1, len(req.results))

    # Validate accuracy bounds strictly: must be finite and in [0.0, 100.0]
    import math
    accuracies = []
    for r in req.results:
        try:
            acc_val = float(r.best_accuracy)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Giá trị độ chính xác không hợp lệ.")
        if not math.isfinite(acc_val) or acc_val < 0.0 or acc_val > 100.0:
            raise HTTPException(
                status_code=400,
                detail="Độ chính xác từng câu phải nằm trong khoảng 0 đến 100%."
            )
        accuracies.append(acc_val)

    if len(accuracies) < total_sentences:
        raise HTTPException(
            status_code=400,
            detail=f"Bạn chưa hoàn thành tất cả {total_sentences} câu thoại của bài học!"
        )

    # Quy tắc bắt buộc: TẤT CẢ câu thoại phải đạt tối thiểu 40% điểm phát âm
    if any(acc < 40.0 for acc in accuracies):
        raise HTTPException(
            status_code=400,
            detail="Tất cả câu thoại trong bài học phải đạt tối thiểu 40% điểm phát âm để hoàn thành bài học! Vui lòng luyện tập lại các câu chưa đạt."
        )

    # Calculate exact formula
    earned_sentence_xp, three_star_bonus, avg_accuracy, stars, total_earned_xp = (
        GamificationService.calculate_watch_and_speak_xp(accuracies, total_sentences)
    )

    # Check existing user progress on this node
    prog_result = await db.execute(
        select(UserNodeProgress).where(
            UserNodeProgress.user_id == req.user_id,
            UserNodeProgress.node_id == req.node_id
        )
    )
    prog = prog_result.scalars().first()

    is_first_completion = False
    old_best_xp = 0
    old_best_stars = 0

    if not prog:
        is_first_completion = True
        try:
            async with db.begin_nested():
                prog = UserNodeProgress(
                    user_id=req.user_id,
                    node_id=req.node_id,
                    is_unlocked=True,
                    is_completed=True,
                    stars_earned=stars,
                    high_score=float(total_earned_xp)
                )
                db.add(prog)
                await db.flush()
        except IntegrityError:
            prog = (
                await db.execute(
                    select(UserNodeProgress).where(
                        UserNodeProgress.user_id == req.user_id,
                        UserNodeProgress.node_id == req.node_id,
                    )
                )
            ).scalars().first()
            is_first_completion = not (prog and prog.is_completed)
            old_best_xp = int(prog.high_score or 0) if (prog and prog.is_completed) else 0
            old_best_stars = int(prog.stars_earned or 0) if (prog and prog.is_completed) else 0
            if prog:
                prog.is_completed = True
                prog.stars_earned = max(old_best_stars, stars)
                prog.high_score = float(max(old_best_xp, total_earned_xp))
    else:
        is_first_completion = not prog.is_completed
        old_best_xp = int(prog.high_score or 0) if prog.is_completed else 0
        old_best_stars = int(prog.stars_earned or 0) if prog.is_completed else 0
        prog.is_completed = True
        prog.stars_earned = max(old_best_stars, stars)
        prog.high_score = float(max(old_best_xp, total_earned_xp))

    # Best-Result Delta Rule: only award positive improvements over old best result
    delta_xp = max(0, total_earned_xp - old_best_xp)
    additional_stars = max(0, stars - old_best_stars)

    # Deterministic idempotency key (never random uuid4) + centralized atomic XP ledger
    tx_key = req.idempotency_key or f"lesson_complete_{req.user_id}_{req.node_id}_xp{total_earned_xp}_s{stars}"
    tx_already_processed = False
    if req.idempotency_key:
        existing_ledger = (
            await db.execute(select(XPLedger).where(XPLedger.transaction_id == req.idempotency_key))
        ).scalars().first()
        if existing_ledger is not None:
            tx_already_processed = True
            delta_xp = 0

    if not tx_already_processed and delta_xp > 0:
        # Streak XP Bonus: +10% (3-6d), +20% (7-13d), +30% (14+d)
        curr_streak = int(user.streak_days or 0)
        streak_bonus_pct = 30 if curr_streak >= 14 else (20 if curr_streak >= 7 else (10 if curr_streak >= 3 else 0))
        if streak_bonus_pct > 0:
            delta_xp = max(delta_xp + 1, int(round(delta_xp * (1 + streak_bonus_pct / 100.0))))
        awarded_xp, tx_already_processed = await GamificationService.award_xp_atomic(
            user=user,
            amount=delta_xp,
            xp_type="watch_and_speak",
            activity_id=f"video_node_{req.node_id}",
            transaction_id=tx_key,
            db=db,
            node_id=req.node_id,
        )
        delta_xp = awarded_xp
    elif not tx_already_processed and not is_first_completion and avg_accuracy >= 70.0 and req.idempotency_key:
        # P1 Review Bonus: +8 XP for reviewing a completed video (>= 70%), capped at 2/day
        from datetime import datetime as _dt
        today_start = _dt.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        today_reviews = (
            await db.execute(
                select(XPLedger).where(
                    XPLedger.user_id == req.user_id,
                    XPLedger.xp_type == "video_review",
                    XPLedger.created_at >= today_start,
                )
            )
        ).scalars().all()
        if len(today_reviews) < 2:
            awarded_rev, rev_dup = await GamificationService.award_xp_atomic(
                user=user,
                amount=8,
                xp_type="video_review",
                activity_id=f"video_review_{req.node_id}",
                transaction_id=req.idempotency_key,
                db=db,
                node_id=req.node_id,
            )
            delta_xp = awarded_rev
            tx_already_processed = rev_dup

    if not tx_already_processed and additional_stars > 0:
        user.total_stars = (user.total_stars or 0) + additional_stars

    # Unlock next node in sequence
    next_node_result = await db.execute(
        select(JourneyNode).where(
            JourneyNode.stage_id == node.stage_id,
            JourneyNode.order_index == node.order_index + 1
        )
    )
    next_node = next_node_result.scalars().first()
    if not next_node:
        # Check if there is a next stage and unlock its first node
        current_stage_res = await db.execute(select(Stage).where(Stage.id == node.stage_id))
        current_stage = current_stage_res.scalars().first()
        if current_stage:
            next_stage_res = await db.execute(
                select(Stage).where(Stage.order_index == current_stage.order_index + 1)
            )
            next_stage = next_stage_res.scalars().first()
            if next_stage:
                first_node_res = await db.execute(
                    select(JourneyNode).where(JourneyNode.stage_id == next_stage.id).order_by(JourneyNode.order_index.asc())
                )
                next_node = first_node_res.scalars().first()

    if next_node:
        next_prog_result = await db.execute(
            select(UserNodeProgress).where(
                UserNodeProgress.user_id == req.user_id,
                UserNodeProgress.node_id == next_node.id
            )
        )
        next_prog = next_prog_result.scalars().first()
        if not next_prog:
            try:
                async with db.begin_nested():
                    next_prog = UserNodeProgress(user_id=req.user_id, node_id=next_node.id, is_unlocked=True)
                    db.add(next_prog)
                    await db.flush()
            except IntegrityError:
                pass
        else:
            next_prog.is_unlocked = True

    # Update Streak (authoritative & atomic shield protection)
    from app.services.quest_service import QuestService
    from app.services.mission_service import MissionService

    if tx_already_processed:
        streak_res = {
            "streak_increased": False,
            "previous_streak": user.streak_days or 0,
            "current_streak": user.streak_days or 0,
            "streak_date": user.last_streak_video_date or "",
            "should_play_animation": False,
        }
    else:
        # P1 Streak Unification: both first completion and valid review (>= 60%) maintain streak
        valid_streak_activity = is_first_completion or (avg_accuracy >= 60.0)
        streak_res = await QuestService.evaluate_video_streak_atomic(
            user=user,
            is_first_completion=valid_streak_activity,
            db=db,
        )
        # Update Daily / Weekly / Monthly Missions (anti-farm protected)
        if is_first_completion:
            await QuestService.record_quest_event(
                user=user,
                quest_key="complete_video",
                ref_id=f"node_{req.node_id}",
                increment=1,
                db=db,
            )
        elif avg_accuracy >= 50.0:
            # Valid review of a previously completed lesson (deduplicated per node)
            await MissionService.emit_event(
                user=user,
                event_type="REVIEW_COMPLETED",
                ref_id=f"review_node_{req.node_id}",
                db=db,
                payload={"node_id": req.node_id, "avg_accuracy": avg_accuracy},
            )
        if avg_accuracy >= 80.0:
            await MissionService.emit_event(
                user=user,
                event_type="PRONUNCIATION_SCORED",
                ref_id=f"lesson_pron_{req.node_id}",
                db=db,
                payload={"score": avg_accuracy, "node_id": req.node_id},
            )
        for r in req.results:
            if r.best_accuracy >= 80.0:
                await QuestService.record_quest_event(
                    user=user,
                    quest_key="pronunciation_5",
                    ref_id=f"sent_{r.sentence_id}",
                    increment=1,
                    db=db,
                    payload={"score": r.best_accuracy},
                )

    await GamificationService.check_and_award_badges(user, db)
    await db.commit()

    return CompleteLessonResponse(
        node_id=req.node_id,
        total_sentences=total_sentences,
        completed_sentences=len(accuracies),
        average_accuracy=avg_accuracy,
        stars_earned=stars,
        additional_stars=additional_stars if not tx_already_processed else 0,
        sentence_xp=earned_sentence_xp,
        three_star_bonus=three_star_bonus,
        total_earned_xp=total_earned_xp,
        delta_xp_awarded=delta_xp if not tx_already_processed else 0,
        total_user_xp=user.total_xp,
        available_xp=user.available_xp if user.available_xp is not None else user.total_xp,
        total_user_stars=user.total_stars or 0,
        is_first_completion=is_first_completion,
        streak_result=streak_res,
        message=f"Hoàn thành bài học với độ chính xác {avg_accuracy}% ({stars} ⭐)! +{delta_xp} XP"
    )

# --- Shop & Inventory Endpoints ---

MYSTERY_CHEST_REWARD_POOL = [80, 100, 110, 130, 170, 240]  # Exact existing uniform 1/6 pool (100% total)

STAR_MILESTONE_BADGES = {
    "badge_sakura_first": 15,
    "badge_kaiwa_voice": 35,
    "badge_fuji_scholar": 60,
    "badge_boru_legend": 100,
}

COMPANION_GIFT_CODES = {
    "gift_dango",
    "gift_icecream",
    "gift_momiji_tea",
    "gift_nabe",
}

P0_SHOP_CATALOG = [
    # Base companion outfits (ONLY the single starter outfit chosen at onboarding is unlocked free; the other costs 1200 XP)
    ("amai", "Amai • Mặc Định", "outfit", "rare", 1200, "shirt", "Trang phục mặc định gốc của trợ lý Amai.", "amai"),
    ("mika", "Mika • Thường Ngày", "outfit", "rare", 1200, "shirt", "Trang phục thường ngày gốc của trợ lý Mika.", "mika"),
    # Paid VRM outfits (revised legendary pricing: 1500 - 1900 XP)
    ("amai_2", "Amai • Nanami", "outfit", "legendary", 1500, "shirt", "Model 3D hoàn chỉnh của Amai với trang phục Nanami thanh lịch.", "amai"),
    ("amai_spring", "Amai • Mùa Xuân", "outfit", "legendary", 1600, "shirt", "Model 3D hoàn chỉnh của Amai với trang phục Mùa Xuân sắc hoa anh đào.", "amai"),
    ("mika_2", "Mika • Mùa Hè", "outfit", "legendary", 1800, "shirt", "Model 3D hoàn chỉnh của Mika với trang phục Mùa Hè rạng rỡ.", "mika"),
    ("mika_cat", "Mika • Cosplay Mèo", "outfit", "legendary", 1900, "shirt", "Model 3D hoàn chỉnh của Mika trong bộ trang phục Cosplay Mèo đáng yêu.", "mika"),
    # Learning Support Consumables
    ("boru_hint_pack", "Gợi ý BORU (×1)", "consumable", "common", 25, "lightbulb", "Thêm 1 lượt gợi ý câu trả lời tự nhiên khi luyện nói.", None),
    ("boru_hint_bundle_5", "Combo 5 Gợi ý BORU", "consumable", "rare", 100, "lightbulb", "Tiết kiệm 20% • Nhận ngay 5 lượt gợi ý AI Speaking & Boss 3D.", None),
    ("streak_shield", "Khiên Bảo Vệ Chuỗi", "consumable", "rare", 200, "shield", "Tự động bảo vệ chuỗi ngày học khi bạn lỡ bận 1 ngày (tối đa 5 khiên).", None),
    # Legacy mystery_chest kept in DB for historical transactions (hidden from active shop UI)
    ("mystery_chest", "Rương Bí Ẩn BORU", "consumable", "rare", 150, "gift", "Mở rương nhận ngẫu nhiên từ 80 đến 240 XP khả dụng.", None),
    # Companion Gifts (4 Seasons)
    ("gift_dango", "Trà Matcha & Bánh Dango", "consumable", "common", 60, "gift", "Tặng Amai/Mika thưởng thức mùa Hanami • Xem phản ứng 3D & tăng Thân Thiết.", None),
    ("gift_icecream", "Kem Ốc Quế Mùa Hè", "consumable", "common", 80, "gift", "Món kem mát lạnh mùa biển xanh cho Amai/Mika • Tăng điểm Thân Thiết.", None),
    ("gift_momiji_tea", "Bánh Momiji & Trà Nóng", "consumable", "rare", 80, "gift", "Bánh lá phong đặc sản mùa thu Nhật Bản cho bạn đồng hành 3D.", None),
    ("gift_nabe", "Nồi Lẩu Nhật Ấm Áp", "consumable", "rare", 120, "gift", "Bữa lẩu mùa đông ấm cúng cùng Amai/Mika • Tăng mạnh điểm Thân Thiết.", None),
    # 4 Seasonal Celebration Effects (one-time equippable)
    ("fx_sakura_shower", "Hiệu Ứng Mưa Hoa Anh Đào", "celebration_fx", "rare", 350, "sparkles", "Mưa cánh hoa anh đào Hanami bay rực rỡ mỗi khi hoàn thành bài học.", None),
    ("fx_summer_hanabi", "Hiệu Ứng Pháo Hoa Mùa Hè", "celebration_fx", "epic", 400, "sparkles", "Pháo hoa lễ hội Natsu Matsuri bừng sáng khi vượt ải thành công.", None),
    ("fx_autumn_momiji", "Hiệu Ứng Lá Phong Bay", "celebration_fx", "epic", 400, "sparkles", "Cơn mưa lá phong đỏ & ngân hạnh vàng khi hoàn thành bài học.", None),
    ("fx_winter_snowfall", "Hiệu Ứng Bông Tuyết Phú Sĩ", "celebration_fx", "legendary", 450, "sparkles", "Tuyết pha lê lấp lánh chúc mừng mỗi khi hoàn thành bài học.", None),
    # Avatar Frames (4-Season Core Collection + legacy rows preserved)
    ("avatar_frame_sky_wave", "Khung Sóng Biển Seigaiha", "avatar_frame", "common", 180, "frame", "Họa tiết sóng biển truyền thống Nhật Bản.", None),
    ("avatar_frame_blue", "Khung Sakura Phú Sĩ", "avatar_frame", "rare", 250, "frame", "Khung mùa xuân hoa anh đào & núi Phú Sĩ.", None),
    ("avatar_frame_lantern_night", "Khung Đèn Matsuri", "avatar_frame", "rare", 300, "frame", "Khung mùa hè đèn lồng lễ hội rực rỡ.", None),
    ("avatar_frame_torii_crimson", "Khung Cổng Torii Hoàng Hôn", "avatar_frame", "epic", 320, "frame", "Khung mùa thu cổng đền Torii & lá phong.", None),
    ("avatar_frame_cyber_tokyo", "Khung Neon Akihabara", "avatar_frame", "epic", 450, "frame", "Khung ánh sáng neon Akihabara.", None),
    ("avatar_frame_kintsugi_gold", "Khung Hoàng Kim Kintsugi", "avatar_frame", "legendary", 550, "frame", "Khung nghệ thuật dát vàng Kintsugi cao cấp.", None),
    # Star-Milestone Badges (Unlocked FREE via total_stars milestones; legacy rows preserved)
    ("badge_sakura_first", "Huy Hiệu Mầm Hoa Anh Đào", "badge", "common", 0, "award", "Mở khóa miễn phí khi đạt 15 Sao (⭐) trên hành trình.", None),
    ("badge_kaiwa_voice", "Huy Hiệu Giọng Nói Tokyo", "badge", "rare", 0, "award", "Mở khóa miễn phí khi đạt 35 Sao (⭐) khi luyện nói.", None),
    ("badge_samurai_streak", "Huy Hiệu Chiến Binh Bền Bỉ", "badge", "rare", 350, "award", "Biểu tượng của sự kiên trì mỗi ngày.", None),
    ("title_master", "Huy Hiệu Chinh Phục", "badge", "epic", 400, "award", "Dấu ấn vượt qua thử thách giao tiếp.", None),
    ("badge_fuji_scholar", "Huy Hiệu Học Giả Phú Sĩ", "badge", "epic", 0, "award", "Mở khóa miễn phí khi đạt 60 Sao (⭐).", None),
    ("badge_boru_legend", "Huy Hiệu Huyền Thoại BORU", "badge", "legendary", 0, "crown", "Danh hiệu tối thượng — Mở khóa miễn phí khi đạt 100 Sao (⭐).", None),
]


async def ensure_p0_shop_catalog(db: AsyncSession) -> None:
    """Idempotently ensure all active frontend/backend ShopItems exist with exact prices & character_type."""
    existing_res = await db.execute(select(ShopItem))
    by_code = {it.code: it for it in existing_res.scalars().all()}
    changed = False
    for code, name, cat, rarity, price, icon, desc, char_type in P0_SHOP_CATALOG:
        it = by_code.get(code)
        if not it:
            db.add(
                ShopItem(
                    code=code,
                    name=name,
                    category=cat,
                    rarity=rarity,
                    price_xp=price,
                    icon=icon,
                    description=desc,
                    character_type=char_type,
                )
            )
            changed = True
        else:
            if it.character_type != char_type:
                it.character_type = char_type
                changed = True
            if it.price_xp != price:
                it.price_xp = price
                changed = True
            if it.name != name:
                it.name = name
                changed = True
            if it.description != desc:
                it.description = desc
                changed = True
    if changed:
        await db.commit()


async def ensure_boru_hint_shop_item(db: AsyncSession) -> ShopItem:
    await ensure_p0_shop_catalog(db)
    res = await db.execute(select(ShopItem).where(ShopItem.code == "boru_hint_pack"))
    return res.scalars().first()


async def _enforce_strict_starter_outfit_inventory(user_id: int, db: AsyncSession) -> str:
    """
    Đảm bảo quy tắc sở hữu trang phục nghiêm ngặt:
    - Chỉ DUY NHẤT 1 trang phục gốc của model người dùng chọn lúc đầu vào app ('amai' HOẶC 'mika') được mở khóa miễn phí.
    - Tất cả trang phục còn lại (bao gồm amai_2, mika_2 và trang phục gốc của nhân vật kia) BẮT BUỘC phải có giao dịch mua thật trong ShopTransaction mới được tồn tại trong UserInventory.
    """
    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    active_comp = "mika" if (user and str(user.companion_id or "").lower().strip() == "mika") else "amai"

    outfit_items = (
        await db.execute(select(ShopItem).where(ShopItem.category == "outfit"))
    ).scalars().all()
    outfit_by_id = {it.id: it for it in outfit_items}
    outfit_by_code = {it.code: it for it in outfit_items}
    if not outfit_by_code:
        return active_comp

    tx_item_ids = set(
        (
            await db.execute(
                select(ShopTransaction.item_id).where(
                    ShopTransaction.user_id == user_id,
                    ShopTransaction.item_id.in_(list(outfit_by_id.keys())),
                )
            )
        ).scalars().all()
    )

    inv_rows = (
        await db.execute(
            select(UserInventory).where(
                UserInventory.user_id == user_id,
                UserInventory.item_id.in_(list(outfit_by_id.keys())),
            )
        )
    ).scalars().all()

    # Determine single free starter outfit:
    # If exactly one unpurchased base outfit ('amai' or 'mika') is already in inventory, preserve it as starter;
    # otherwise use user's onboarding companion_id ('amai' or 'mika').
    unpurchased_base_codes = [
        outfit_by_id[r.item_id].code
        for r in inv_rows
        if r.item_id in outfit_by_id
        and outfit_by_id[r.item_id].code in ("amai", "mika")
        and r.item_id not in tx_item_ids
    ]
    if len(unpurchased_base_codes) == 1:
        starter_code = unpurchased_base_codes[0]
    else:
        starter_code = active_comp

    changed = False
    kept_inv_by_code = {}
    for row in inv_rows:
        it = outfit_by_id.get(row.item_id)
        if not it:
            continue
        is_legit_owned = (it.code == starter_code) or (row.item_id in tx_item_ids)
        if not is_legit_owned:
            await db.delete(row)
            changed = True
        else:
            kept_inv_by_code[it.code] = row

    starter_item = outfit_by_code.get(starter_code)
    if starter_item and starter_code not in kept_inv_by_code:
        has_equipped_same_char = any(
            outfit_by_id[r.item_id].character_type == starter_code and r.is_equipped
            for r in kept_inv_by_code.values()
        )
        new_starter_inv = UserInventory(
            user_id=user_id,
            item_id=starter_item.id,
            is_equipped=not has_equipped_same_char,
        )
        db.add(new_starter_inv)
        kept_inv_by_code[starter_code] = new_starter_inv
        changed = True

    # Ensure if active_comp has no valid owned outfit anymore, revert user.companion_id to starter_code
    if user:
        owns_active_char_outfit = any(
            outfit_by_id[r.item_id].character_type == active_comp
            for r in kept_inv_by_code.values()
            if r.item_id in outfit_by_id
        )
        if not owns_active_char_outfit and user.companion_id != starter_code:
            user.companion_id = starter_code
            changed = True

    if changed:
        await db.commit()

    return starter_code


@router.get("/shop/items", response_model=List[ShopItemOut])
async def list_shop_items(
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """Lấy danh sách vật phẩm trong Shop kèm trạng thái đã sở hữu và đã trang bị"""
    user_id = enforce_user_ownership(auth_user_id, user_id)
    await ensure_p0_shop_catalog(db)
    starter_code = await _enforce_strict_starter_outfit_inventory(user_id, db)

    items_res = await db.execute(select(ShopItem).order_by(ShopItem.price_xp))
    items = items_res.scalars().all()

    # Get user inventory
    inv_res = await db.execute(select(UserInventory).where(UserInventory.user_id == user_id))
    inv_map = {inv.item_id: inv for inv in inv_res.scalars().all()}

    out = []
    for it in items:
        inv = inv_map.get(it.id)
        is_starter_outfit = it.code == starter_code
        out.append(ShopItemOut(
            id=it.id,
            code=it.code,
            name=it.name,
            category=it.category,
            rarity=it.rarity,
            price_xp=0 if is_starter_outfit else it.price_xp,
            icon=it.icon,
            description=it.description,
            preview_url=it.preview_url,
            character_type=it.character_type,
            is_owned=(inv is not None) or is_starter_outfit,
            is_equipped=inv.is_equipped if inv else is_starter_outfit,
        ))
    return out

@router.post("/shop/buy", response_model=ShopBuyResponse)
async def buy_shop_item(
    req: ShopBuyRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """
    Mua vật phẩm bằng Available XP (Single Source of Truth trên Backend).
    Trừ Available XP atomic, ghi nhận ShopTransaction, thêm vào UserInventory / Wallet / Shield / Mystery Chest.
    TUYỆT ĐỐI KHÔNG trừ total_xp hay giảm Level của người dùng!
    """
    req.user_id = enforce_user_ownership(auth_user_id, req.user_id)
    await ensure_p0_shop_catalog(db)

    user_res = await db.execute(select(User).where(User.id == req.user_id))
    user = user_res.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    item = None
    if req.item_id is not None:
        item = (await db.execute(select(ShopItem).where(ShopItem.id == req.item_id))).scalars().first()
    elif req.item_code:
        item = (await db.execute(select(ShopItem).where(ShopItem.code == req.item_code))).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Vật phẩm không tồn tại")

    # Idempotency guard against duplicate clicks / race conditions
    if req.idempotency_key:
        existing_tx = (
            await db.execute(select(ShopTransaction).where(ShopTransaction.transaction_id == req.idempotency_key))
        ).scalars().first()
        if existing_tx:
            # If this was a mystery chest, look up the already-granted reward from XPLedger
            reward_ledger = (
                await db.execute(
                    select(XPLedger).where(XPLedger.transaction_id == f"mystery_chest_reward_{req.idempotency_key}")
                )
            ).scalars().first()
            return ShopBuyResponse(
                success=True,
                message=f"Giao dịch '{item.name}' đã được xử lý trước đó!",
                item_id=item.id,
                item_code=item.code,
                price_paid=existing_tx.price_xp,
                available_xp=int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
                total_xp=int(user.total_xp or 0),
                reward_xp=int(reward_ledger.amount) if reward_ledger else None,
                streak_shields=int(user.streak_shields or 0),
                already_processed=True,
            )

    is_consumable = item.category == "consumable" or item.code in (
        "boru_hint_pack",
        "boru_hint_bundle_5",
        "mystery_chest",
        "streak_shield",
        *COMPANION_GIFT_CODES,
    )
    starter_code = await _enforce_strict_starter_outfit_inventory(req.user_id, db)
    if item.code == starter_code:
        raise HTTPException(status_code=400, detail="Trang phục mặc định ban đầu đã có sẵn trong tủ đồ của bạn!")

    # Star-Milestone Badges: unlocked FREE when total_stars >= required_stars (0 XP deducted)
    if item.code in STAR_MILESTONE_BADGES:
        req_stars = STAR_MILESTONE_BADGES[item.code]
        user_stars = int(user.total_stars or 0)
        if user_stars < req_stars:
            raise HTTPException(
                status_code=400,
                detail=f"Cần đạt {req_stars} Sao (⭐) để mở khóa huy hiệu này! Bạn hiện có {user_stars} ⭐.",
            )

    if item.code == "streak_shield" and int(user.streak_shields or 0) >= 5:
        raise HTTPException(
            status_code=400,
            detail="Bạn đã giữ tối đa 5 Khiên Bảo Vệ Chuỗi rồi!",
        )

    if not is_consumable:
        inv_check = await db.execute(
            select(UserInventory).where(
                UserInventory.user_id == req.user_id,
                UserInventory.item_id == item.id
            )
        )
        if inv_check.scalars().first():
            raise HTTPException(status_code=400, detail="Bạn đã sở hữu vật phẩm này rồi!")

    # Atomic conditional deduction to prevent race condition & negative XP
    from sqlalchemy import update
    if user.available_xp is None:
        user.available_xp = user.total_xp or 0
        await db.flush()

    effective_price = int(item.price_xp or 0)
    if item.code in ("amai_2", "amai_spring", "mika_2", "mika_cat") and effective_price > 0:
        # Server-authoritative bond_points (never blindly trust client input!)
        bp = int(user.bond_points or 0)
        bond_discount_pct = 20 if bp >= 200 else (15 if bp >= 150 else (10 if bp >= 100 else 0))
        if bond_discount_pct > 0:
            effective_price = int(round(effective_price * (100 - bond_discount_pct) / 100.0))

    if effective_price > 0:
        deduct_res = await db.execute(
            update(User)
            .where(User.id == req.user_id, User.available_xp >= effective_price)
            .values(available_xp=User.available_xp - effective_price)
        )
        if deduct_res.rowcount == 0:
            await db.refresh(user)
            curr_xp = user.available_xp or 0
            raise HTTPException(
                status_code=400,
                detail=f"Không đủ XP khả dụng! Cần {effective_price} XP, bạn hiện có {curr_xp} XP."
            )
        await db.refresh(user)

    tx_key = req.idempotency_key or f"shop_buy_{user.id}_{item.id}_{uuid.uuid4().hex[:8]}"
    reward_xp: Optional[int] = None

    if is_consumable and item.code in ("boru_hint_pack", "boru_hint_bundle_5"):
        from datetime import datetime
        from app.models.models import UserHintWallet
        add_hints = 5 if item.code == "boru_hint_bundle_5" else 1
        today_str = datetime.now().strftime("%Y-%m-%d")
        wallet = (
            await db.execute(select(UserHintWallet).where(UserHintWallet.user_id == user.id))
        ).scalars().first()
        if not wallet:
            wallet = UserHintWallet(
                user_id=user.id,
                daily_free_remaining=3,
                last_reset_date=today_str,
                purchased_hints=add_hints,
            )
            db.add(wallet)
        else:
            wallet.purchased_hints = (wallet.purchased_hints or 0) + add_hints
    elif is_consumable and item.code == "streak_shield":
        user.streak_shields = int(user.streak_shields or 0) + 1
    elif is_consumable and item.code in COMPANION_GIFT_CODES:
        gift_bond_map = {
            "gift_dango": 15,
            "gift_icecream": 20,
            "gift_momiji_tea": 20,
            "gift_nabe": 35,
        }
        user.bond_points = int(user.bond_points or 0) + gift_bond_map.get(item.code, 15)
    elif is_consumable and item.code == "mystery_chest":
        # Atomic Mystery Chest execution: deduct 150 available_xp, roll uniform pool, credit reward to available_xp
        reward_xp = int(random.choice(MYSTERY_CHEST_REWARD_POOL))
        user.available_xp = int(user.available_xp or 0) + reward_xp
        db.add(
            XPLedger(
                user_id=user.id,
                activity_id=f"mystery_chest_{item.id}",
                node_id=None,
                xp_type="mystery_chest_reward",
                amount=reward_xp,
                transaction_id=f"mystery_chest_reward_{tx_key}",
            )
        )
    else:
        # Always attempt INSERT and enforce UNIQUE(user_id, item_id); rollback XP deduction on concurrent duplicate!
        try:
            db.add(UserInventory(user_id=user.id, item_id=item.id, is_equipped=False))
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=400, detail="Bạn đã sở hữu vật phẩm này rồi!")

    item_id_val = int(item.id)
    item_code_val = str(item.code)
    item_name_val = str(item.name)

    shop_tx = ShopTransaction(
        user_id=user.id,
        item_id=item_id_val,
        price_xp=effective_price,
        transaction_id=tx_key,
    )
    try:
        db.add(shop_tx)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_tx = (
            await db.execute(select(ShopTransaction).where(ShopTransaction.transaction_id == tx_key))
        ).scalars().first()
        user_reloaded = (await db.execute(select(User).where(User.id == req.user_id))).scalars().first()
        reward_ledger = (
            await db.execute(
                select(XPLedger).where(XPLedger.transaction_id == f"mystery_chest_reward_{tx_key}")
            )
        ).scalars().first()
        if existing_tx and user_reloaded:
            return ShopBuyResponse(
                success=True,
                message=f"Giao dịch '{item_name_val}' đã được xử lý trước đó!",
                item_id=item_id_val,
                item_code=item_code_val,
                price_paid=existing_tx.price_xp,
                available_xp=int(user_reloaded.available_xp if user_reloaded.available_xp is not None else user_reloaded.total_xp or 0),
                total_xp=int(user_reloaded.total_xp or 0),
                reward_xp=int(reward_ledger.amount) if reward_ledger else None,
                streak_shields=int(user_reloaded.streak_shields or 0),
                already_processed=True,
            )
        raise HTTPException(status_code=409, detail="Giao dịch trùng lặp đang được xử lý, vui lòng thử lại.")

    await db.refresh(user)

    msg = f"Đã mua thành công '{item.name}'!"
    if item.code == "mystery_chest" and reward_xp is not None:
        msg = f"Mở Rương Bí Ẩn thành công! Bạn nhận được +{reward_xp} XP khả dụng."
    elif item.code == "streak_shield":
        msg = f"Đã mua Khiên Bảo Vệ Chuỗi! Bạn hiện có {user.streak_shields} khiên."
    elif item.code == "boru_hint_bundle_5":
        msg = "Đã cộng ngay +5 lượt Gợi ý BORU vào túi của bạn!"
    elif item.code in COMPANION_GIFT_CODES:
        msg = f"Đã tặng '{item.name}' cho bạn đồng hành 3D! Điểm thân thiết đã tăng lên!"
    elif item.code in STAR_MILESTONE_BADGES:
        msg = f"Chúc mừng! Bạn đã mở khóa miễn phí '{item.name}' nhờ thành tích Sao!"

    return ShopBuyResponse(
        success=True,
        message=msg,
        item_id=item.id,
        item_code=item.code,
        price_paid=effective_price,
        available_xp=int(user.available_xp or 0),
        total_xp=int(user.total_xp or 0),
        reward_xp=reward_xp,
        streak_shields=int(user.streak_shields or 0),
        already_processed=False,
    )

@router.post("/shop/equip")
async def equip_shop_item(
    req: EquipItemRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """Trang bị hoặc tháo trang bị vật phẩm đã sở hữu trong tủ đồ (ràng buộc nhân vật Amai/Mika)."""
    req.user_id = enforce_user_ownership(auth_user_id, req.user_id)
    await ensure_p0_shop_catalog(db)

    item = None
    if req.item_id is not None:
        item = (await db.execute(select(ShopItem).where(ShopItem.id == req.item_id))).scalars().first()
    elif req.item_code:
        item = (await db.execute(select(ShopItem).where(ShopItem.code == req.item_code))).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Vật phẩm không tồn tại!")

    if item.category == "consumable" or item.code in ("boru_hint_pack", "mystery_chest", "streak_shield"):
        raise HTTPException(status_code=400, detail="Vật phẩm tiêu hao không thể trang bị lên nhân vật.")

    starter_code = await _enforce_strict_starter_outfit_inventory(req.user_id, db)

    # Enforce strict Amai vs Mika character outfit separation when character_type is specified
    if item.character_type and req.character_type and item.character_type != req.character_type:
        raise HTTPException(
            status_code=400,
            detail=f"Không thể trang bị trang phục của {item.character_type.capitalize()} cho {req.character_type.capitalize()}!"
        )

    is_starter_outfit = item.code == starter_code
    inv_res = await db.execute(
        select(UserInventory)
        .options(selectinload(UserInventory.item))
        .where(UserInventory.user_id == req.user_id, UserInventory.item_id == item.id)
    )
    inv = inv_res.scalars().first()
    if not inv:
        if is_starter_outfit:
            inv = UserInventory(user_id=req.user_id, item_id=item.id, is_equipped=False)
            db.add(inv)
            await db.flush()
        else:
            raise HTTPException(
                status_code=404,
                detail="Bạn chưa sở hữu trang phục/vật phẩm này! Vui lòng mua tại Cửa hàng trước khi trang bị.",
            )

    if req.is_equipped:
        # Unequip other items of the same category (and same character_type for outfits)
        same_cat_query = (
            select(UserInventory)
            .join(ShopItem)
            .where(
                UserInventory.user_id == req.user_id,
                ShopItem.category == item.category,
                UserInventory.is_equipped == True,
            )
        )
        if item.character_type:
            same_cat_query = same_cat_query.where(ShopItem.character_type == item.character_type)
        same_cat_res = await db.execute(same_cat_query)
        for old_inv in same_cat_res.scalars().all():
            old_inv.is_equipped = False

    inv.is_equipped = req.is_equipped
    if item.category == "outfit" and req.is_equipped and item.character_type in ("amai", "mika"):
        user_obj = (await db.execute(select(User).where(User.id == req.user_id))).scalars().first()
        if user_obj:
            user_obj.companion_id = item.character_type
    if item.category == "celebration_fx" or item.code.startswith("fx_"):
        user_obj = (await db.execute(select(User).where(User.id == req.user_id))).scalars().first()
        if user_obj:
            user_obj.equipped_fx_code = item.code if req.is_equipped else ""
    await db.commit()

    return {
        "success": True,
        "item_id": item.id,
        "item_code": item.code,
        "character_type": item.character_type,
        "is_equipped": inv.is_equipped,
        "message": f"Đã {'trang bị' if inv.is_equipped else 'tháo'} '{item.name}' thành công!"
    }

@router.post("/inventory/migrate")
async def migrate_client_inventory(
    req: InventoryMigrationRequest,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """
    Safe, idempotent migration of legacy AsyncStorage wardrobe ownership into Backend UserInventory.
    - Never modifies total_xp or available_xp (zero double-XP risk).
    - Validates every item code against shop_items.
    - Preserves existing backend ownership and equipped state.
    """
    req.user_id = enforce_user_ownership(auth_user_id, req.user_id)
    await ensure_p0_shop_catalog(db)
    user = (await db.execute(select(User).where(User.id == req.user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    starter_code = await _enforce_strict_starter_outfit_inventory(req.user_id, db)

    shop_items = (await db.execute(select(ShopItem))).scalars().all()
    by_code = {it.code: it for it in shop_items}

    inv_res = await db.execute(
        select(UserInventory).options(selectinload(UserInventory.item)).where(UserInventory.user_id == req.user_id)
    )
    inv_by_code = {inv.item.code: inv for inv in inv_res.scalars().all() if inv.item}

    migrated_codes: List[str] = []
    # Never auto-migrate unpurchased outfits ('amai', 'mika', 'amai_2', 'mika_2') from client AsyncStorage!
    # Outfit ownership is strictly authoritative from starter_code + ShopTransaction.
    candidate_codes = {starter_code} | {
        c for c in (req.owned_item_codes or [])
        if c not in ("amai", "mika", "amai_2", "amai_spring", "mika_2", "mika_cat", "outfit_sakura", "outfit_casual", "outfit_vip", "outfit_legend")
    }
    for code in candidate_codes:
        it = by_code.get(code)
        if not it:
            continue
        if it.category in ("consumable", "outfit") and code != starter_code:
            continue
        if it.code in ("boru_hint_pack", "mystery_chest", "streak_shield"):
            continue
        if code not in inv_by_code:
            new_inv = UserInventory(user_id=req.user_id, item_id=it.id, is_equipped=(code == starter_code))
            db.add(new_inv)
            inv_by_code[code] = new_inv
            migrated_codes.append(code)

    # Merge streak shields safely (idempotent upper-bound preserve)
    if req.streak_shields > 0 and (user.streak_shields or 0) == 0:
        user.streak_shields = min(5, int(req.streak_shields))

    # Apply equipped hints ONLY if backend has nothing equipped yet for that category/character
    def _has_equipped(cat: str, char_type: Optional[str] = None) -> bool:
        for c, inv_row in inv_by_code.items():
            it_obj = by_code.get(c)
            if it_obj and it_obj.category == cat and inv_row.is_equipped:
                if char_type is None or it_obj.character_type == char_type:
                    return True
        return False

    if req.equipped_frame_code and req.equipped_frame_code in inv_by_code and not _has_equipped("avatar_frame"):
        inv_by_code[req.equipped_frame_code].is_equipped = True
    if req.equipped_badge_code and req.equipped_badge_code in inv_by_code and not _has_equipped("badge"):
        inv_by_code[req.equipped_badge_code].is_equipped = True
    if req.equipped_outfit_amai and req.equipped_outfit_amai in inv_by_code and not _has_equipped("outfit", "amai"):
        if by_code[req.equipped_outfit_amai].character_type == "amai":
            inv_by_code[req.equipped_outfit_amai].is_equipped = True
    if req.equipped_outfit_mika and req.equipped_outfit_mika in inv_by_code and not _has_equipped("outfit", "mika"):
        if by_code[req.equipped_outfit_mika].character_type == "mika":
            inv_by_code[req.equipped_outfit_mika].is_equipped = True

    await db.commit()
    return {
        "success": True,
        "migrated_codes": sorted(migrated_codes),
        "owned_codes": sorted(inv_by_code.keys()),
        "streak_shields": int(user.streak_shields or 0),
        "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
        "total_xp": int(user.total_xp or 0),
    }

@router.get("/inventory")
async def get_user_inventory(
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """Lấy danh sách tất cả vật phẩm đã sở hữu của người dùng"""
    user_id = enforce_user_ownership(auth_user_id, user_id)
    await ensure_p0_shop_catalog(db)
    await _enforce_strict_starter_outfit_inventory(user_id, db)
    inv_res = await db.execute(
        select(UserInventory)
        .options(selectinload(UserInventory.item))
        .where(UserInventory.user_id == user_id)
    )
    items = []
    for inv in inv_res.scalars().all():
        if inv.item:
            items.append({
                "id": inv.item.id,
                "code": inv.item.code,
                "name": inv.item.name,
                "category": inv.item.category,
                "rarity": inv.item.rarity,
                "icon": inv.item.icon,
                "character_type": inv.item.character_type,
                "is_equipped": inv.is_equipped,
                "acquired_at": inv.acquired_at
            })
    return items


@router.post("/claim-chest/{node_id}")
async def claim_chest(
    node_id: int,
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    user_id = enforce_user_ownership(auth_user_id, user_id)
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    # Verify node actually exists and is a CHEST or LUCKY node (blocks arbitrary node_id farming!)
    node = (await db.execute(select(JourneyNode).where(JourneyNode.id == node_id))).scalars().first()
    if not node:
        raise HTTPException(status_code=404, detail="Trạm rương báu không tồn tại")
    if (node.node_type or "").upper() not in ("CHEST", "LUCKY"):
        raise HTTPException(status_code=400, detail="Trạm này không phải rương báu")

    # Idempotent atomic chest claim
    tx_key = f"chest_claim_u{user_id}_n{node_id}"
    xp_bonus = random.choice([50, 75, 100])
    awarded, already_claimed = await GamificationService.award_xp_atomic(
        user=user,
        amount=xp_bonus,
        xp_type="chest_reward",
        activity_id=f"chest_node_{node_id}",
        transaction_id=tx_key,
        db=db,
        node_id=node_id,
    )
    if already_claimed:
        return {
            "message": "Rương báu này đã được nhận trước đó!",
            "reward_type": "XP",
            "reward_amount": 0,
            "already_claimed": True,
            "current_total_xp": user.total_xp,
        }

    # Mark node progress as completed (preserve real stars — never fabricate 3 stars!)
    prog_result = await db.execute(
        select(UserNodeProgress).where(
            UserNodeProgress.user_id == user_id,
            UserNodeProgress.node_id == node_id
        )
    )
    prog = prog_result.scalars().first()
    if not prog:
        prog = UserNodeProgress(user_id=user_id, node_id=node_id, is_unlocked=True, is_completed=True, stars_earned=0)
        db.add(prog)
    else:
        prog.is_completed = True

    await db.commit()

    return {
        "message": "Chúc mừng! Bạn đã mở rương báu bí ẩn!",
        "reward_type": "XP",
        "reward_amount": awarded,
        "current_total_xp": user.total_xp
    }

@router.post("/complete-node")
async def complete_node(
    node_id: int,
    stars_earned: int,
    high_score: float,
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    user_id = enforce_user_ownership(auth_user_id, user_id)
    stars_earned = max(0, min(3, int(stars_earned)))
    high_score = max(0.0, min(100.0, float(high_score)))
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    prog_result = await db.execute(
        select(UserNodeProgress).where(
            UserNodeProgress.user_id == user_id,
            UserNodeProgress.node_id == node_id
        )
    )
    prog = prog_result.scalars().first()
    if not prog:
        prog = UserNodeProgress(
            user_id=user_id,
            node_id=node_id,
            is_unlocked=True,
            is_completed=True,
            stars_earned=stars_earned,
            high_score=high_score
        )
        db.add(prog)
    else:
        prog.is_completed = True
        prog.stars_earned = max(prog.stars_earned, stars_earned)
        prog.high_score = max(prog.high_score, high_score)

    # Unlock next node in KOTOHA Master Curriculum
    curr_node_result = await db.execute(select(JourneyNode).where(JourneyNode.id == node_id))
    curr_node = curr_node_result.scalars().first()
    if curr_node:
        next_node_result = await db.execute(
            select(JourneyNode).where(
                JourneyNode.stage_id == curr_node.stage_id,
                JourneyNode.order_index == curr_node.order_index + 1
            )
        )
        next_node = next_node_result.scalars().first()
        # If at the end of current season stage, unlock first node of next season
        if not next_node:
            curr_stage_result = await db.execute(select(Stage).where(Stage.id == curr_node.stage_id))
            curr_stage = curr_stage_result.scalars().first()
            if curr_stage:
                next_stage_result = await db.execute(
                    select(Stage).where(Stage.order_index == curr_stage.order_index + 1)
                )
                next_stage = next_stage_result.scalars().first()
                if next_stage:
                    first_node_res = await db.execute(
                        select(JourneyNode).where(
                            JourneyNode.stage_id == next_stage.id,
                            JourneyNode.order_index == 1
                        )
                    )
                    next_node = first_node_res.scalars().first()

        if next_node:
            next_prog_result = await db.execute(
                select(UserNodeProgress).where(
                    UserNodeProgress.user_id == user_id,
                    UserNodeProgress.node_id == next_node.id
                )
            )
            next_prog = next_prog_result.scalars().first()
            if not next_prog:
                next_prog = UserNodeProgress(user_id=user_id, node_id=next_node.id, is_unlocked=True)
                db.add(next_prog)
            else:
                next_prog.is_unlocked = True

    await GamificationService.update_user_streak(user, db)
    new_badges = await GamificationService.check_and_award_badges(user, db)
    await db.commit()

    return {
        "status": "success",
        "stars_earned": stars_earned,
        "new_badges": [b.title for b in new_badges]
    }


@router.post("/reset")
async def reset_user_progress(
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """
    Reset user's learning progress in SQLite:
    - UserNodeProgress: is_completed=False, stars_earned=0, high_score=0, is_unlocked=(node_id == 1)
    - User: total_xp=0, available_xp=0, streak_days=0, total_stars=0, level=1
    - UserSpeakingRecord: delete all records for user_id
    """
    user_id = enforce_user_ownership(auth_user_id, user_id)
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

    user.total_xp = 0
    user.available_xp = 0
    user.streak_days = 0
    user.total_stars = 0
    user.level = 1
    user.last_active_date = None
    user.last_streak_video_date = None

    prog_result = await db.execute(
        select(UserNodeProgress).where(UserNodeProgress.user_id == user_id)
    )
    for prog in prog_result.scalars().all():
        prog.is_completed = False
        prog.stars_earned = 0
        prog.high_score = 0.0
        prog.is_unlocked = (prog.node_id == 1)

    from app.models.models import (
        AISpeakingAttempt,
        AISpeakingReviewSentence,
        AISpeakingSession,
        ChapterBossSession,
        DailyQuestEventLog,
        DailyQuestProgress,
        LuckyRewardLog,
        MissionEvent,
        MissionPeriod,
        MissionRewardClaim,
        ShopTransaction,
        UserBadge,
        UserHintWallet,
        UserInventory,
        UserMission,
        UserStudyTimeLog,
    )

    user_session_ids_subq = select(AISpeakingSession.id).where(AISpeakingSession.user_id == user_id)
    await db.execute(delete(AISpeakingAttempt).where(AISpeakingAttempt.session_id.in_(user_session_ids_subq)))
    await db.execute(delete(AISpeakingReviewSentence).where(AISpeakingReviewSentence.user_id == user_id))
    await db.execute(delete(AISpeakingSession).where(AISpeakingSession.user_id == user_id))
    await db.execute(delete(ChapterBossSession).where(ChapterBossSession.user_id == user_id))
    await db.execute(delete(LuckyRewardLog).where(LuckyRewardLog.user_id == user_id))
    await db.execute(delete(DailyQuestEventLog).where(DailyQuestEventLog.user_id == user_id))
    await db.execute(delete(DailyQuestProgress).where(DailyQuestProgress.user_id == user_id))
    await db.execute(delete(MissionRewardClaim).where(MissionRewardClaim.user_id == user_id))
    await db.execute(delete(MissionEvent).where(MissionEvent.user_id == user_id))
    await db.execute(delete(UserMission).where(UserMission.user_id == user_id))
    await db.execute(delete(MissionPeriod).where(MissionPeriod.user_id == user_id))
    await db.execute(delete(ShopTransaction).where(ShopTransaction.user_id == user_id))
    await db.execute(delete(XPLedger).where(XPLedger.user_id == user_id))
    await db.execute(delete(UserSpeakingRecord).where(UserSpeakingRecord.user_id == user_id))
    await db.execute(delete(UserBadge).where(UserBadge.user_id == user_id))
    await db.execute(delete(UserInventory).where(UserInventory.user_id == user_id))
    await db.execute(delete(UserStudyTimeLog).where(UserStudyTimeLog.user_id == user_id))
    await db.execute(delete(UserHintWallet).where(UserHintWallet.user_id == user_id))
    await db.commit()

    return {
        "status": "success",
        "message": "Đã đặt lại tiến trình học tập",
        "user_id": user_id,
    }


# ==========================================
# P1: CHAPTER STAR MILESTONE CHESTS (Bronze / Silver / Gold)
# ==========================================
def _build_chapter_star_milestones(stars_max: int):
    s_max = max(9, int(stars_max))
    bronze_req = max(3, round(s_max * 0.33))
    silver_req = max(bronze_req + 2, round(s_max * 0.67))
    gold_req = max(silver_req + 2, min(s_max, round(s_max * 0.90)))
    return [
        {
            "tier_key": "bronze",
            "title": "Rương Đồng",
            "required_stars": bronze_req,
            "reward_xp": 80,
            "bonus_hints": 1,
            "bonus_shields": 0,
            "reward_label": "+80 XP & +1 Gợi ý",
        },
        {
            "tier_key": "silver",
            "title": "Rương Bạc",
            "required_stars": silver_req,
            "reward_xp": 150,
            "bonus_hints": 0,
            "bonus_shields": 1,
            "reward_label": "+150 XP & +1 Khiên Streak",
        },
        {
            "tier_key": "gold",
            "title": "Rương Vàng",
            "required_stars": gold_req,
            "reward_xp": 250,
            "bonus_hints": 2,
            "bonus_shields": 0,
            "reward_label": "+250 XP & +2 Gợi ý",
        },
    ]


async def _compute_stage_stars(stage_id: int, user_id: int, db: AsyncSession):
    nodes = (
        await db.execute(select(JourneyNode).where(JourneyNode.stage_id == stage_id))
    ).scalars().all()
    if not nodes:
        raise HTTPException(status_code=404, detail="Không tìm thấy chương học này.")
    learning_nodes = [
        n for n in nodes if str(n.node_type or "").upper() not in ("CHEST", "LUCKY")
    ]
    node_ids = [n.id for n in learning_nodes]
    stars_max = max(9, len(learning_nodes) * 3)
    stars_earned = 0
    if node_ids:
        progs = (
            await db.execute(
                select(UserNodeProgress).where(
                    UserNodeProgress.user_id == user_id,
                    UserNodeProgress.node_id.in_(node_ids),
                )
            )
        ).scalars().all()
        stars_earned = sum(int(p.stars_earned or 0) for p in progs)
    return stars_earned, stars_max


@router.get("/chapters/{stage_id}/star-milestones")
async def get_chapter_star_milestones(
    stage_id: int,
    user_id: int = 1,
    auth_user_id: int = Depends(require_authenticated_user_id),
    db: AsyncSession = Depends(get_db),
):
    from app.models.models import ChapterStarMilestoneClaim

    user_id = enforce_user_ownership(auth_user_id, user_id)
    stars_earned, stars_max = await _compute_stage_stars(stage_id, user_id, db)
    claims = (
        await db.execute(
            select(ChapterStarMilestoneClaim).where(
                ChapterStarMilestoneClaim.user_id == user_id,
                ChapterStarMilestoneClaim.stage_id == stage_id,
            )
        )
    ).scalars().all()
    claimed_tiers = {c.tier_key for c in claims}

    milestones = []
    for cfg in _build_chapter_star_milestones(stars_max):
        unlocked = stars_earned >= cfg["required_stars"]
        claimed = cfg["tier_key"] in claimed_tiers
        milestones.append(
            {
                **cfg,
                "unlocked": unlocked,
                "claimed": claimed,
                "claimable": unlocked and not claimed,
            }
        )

    return {
        "stage_id": stage_id,
        "stars_earned": stars_earned,
        "stars_max": stars_max,
        "milestones": milestones,
    }


@router.post("/chapters/{stage_id}/star-milestones/{tier_key}/claim")
async def claim_chapter_star_milestone(
    stage_id: int,
    tier_key: str,
    user_id: int = 1,
    auth_user_id: int = Depends(require_authenticated_user_id),
    db: AsyncSession = Depends(get_db),
):
    from datetime import datetime as _dt
    from app.models.models import ChapterStarMilestoneClaim, UserHintWallet

    user_id = enforce_user_ownership(auth_user_id, user_id)
    tier_norm = (tier_key or "").strip().lower()
    stars_earned, stars_max = await _compute_stage_stars(stage_id, user_id, db)
    tier_cfg = next(
        (m for m in _build_chapter_star_milestones(stars_max) if m["tier_key"] == tier_norm),
        None,
    )
    if not tier_cfg:
        raise HTTPException(status_code=404, detail="Mốc rương sao không hợp lệ.")
    if stars_earned < tier_cfg["required_stars"]:
        raise HTTPException(
            status_code=400,
            detail=f"Cần {tier_cfg['required_stars']} sao trong chương này (bạn hiện có {stars_earned} sao).",
        )

    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    try:
        async with db.begin_nested():
            db.add(
                ChapterStarMilestoneClaim(
                    user_id=user_id,
                    stage_id=stage_id,
                    tier_key=tier_norm,
                    required_stars=tier_cfg["required_stars"],
                    reward_xp=tier_cfg["reward_xp"],
                    bonus_hints=tier_cfg["bonus_hints"],
                    bonus_shields=tier_cfg["bonus_shields"],
                )
            )
            await db.flush()
    except IntegrityError:
        return {
            "success": True,
            "already_claimed": True,
            "tier_key": tier_norm,
            "reward_xp": 0,
            "bonus_hints": 0,
            "bonus_shields": 0,
            "total_xp": int(user.total_xp or 0),
            "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
            "streak_shields": int(user.streak_shields or 0),
            "message": f"Bạn đã nhận {tier_cfg['title']} trước đó rồi!",
        }

    tx_id = f"chapter_star_chest_{user_id}_{stage_id}_{tier_norm}"
    xp_awarded, _ = await GamificationService.award_xp_atomic(
        user=user,
        amount=tier_cfg["reward_xp"],
        xp_type="chapter_star_milestone",
        activity_id=f"stage_{stage_id}_{tier_norm}",
        transaction_id=tx_id,
        db=db,
    )

    if tier_cfg["bonus_shields"] > 0:
        user.streak_shields = min(5, int(user.streak_shields or 0) + tier_cfg["bonus_shields"])

    if tier_cfg["bonus_hints"] > 0:
        wallet = (
            await db.execute(select(UserHintWallet).where(UserHintWallet.user_id == user_id))
        ).scalars().first()
        today_str = _dt.utcnow().strftime("%Y-%m-%d")
        if not wallet:
            db.add(
                UserHintWallet(
                    user_id=user_id,
                    daily_free_remaining=3,
                    last_reset_date=today_str,
                    purchased_hints=tier_cfg["bonus_hints"],
                )
            )
        else:
            wallet.purchased_hints = int(wallet.purchased_hints or 0) + tier_cfg["bonus_hints"]

    await db.commit()
    await db.refresh(user)

    return {
        "success": True,
        "already_claimed": False,
        "tier_key": tier_norm,
        "title": tier_cfg["title"],
        "reward_xp": xp_awarded,
        "bonus_hints": tier_cfg["bonus_hints"],
        "bonus_shields": tier_cfg["bonus_shields"],
        "total_xp": int(user.total_xp or 0),
        "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
        "streak_shields": int(user.streak_shields or 0),
        "message": f"Mở {tier_cfg['title']} thành công! Nhận {tier_cfg['reward_label']}.",
    }


# ==============================================================================
# RESOURCE MILESTONES: STREAK (🔥) • STARS (⭐) • COMPANION BOND (💖)
# ==============================================================================
RESOURCE_MILESTONES: Dict[str, Dict[str, Any]] = {
    # Streak milestones
    "streak_3":  {"type": "streak", "req": 3,   "xp": 60,  "hints": 1, "shields": 0, "title": "Chuỗi 3 ngày"},
    "streak_7":  {"type": "streak", "req": 7,   "xp": 150, "hints": 2, "shields": 1, "title": "Chuỗi 7 ngày"},
    "streak_14": {"type": "streak", "req": 14,  "xp": 300, "hints": 3, "shields": 1, "title": "Chuỗi 14 ngày"},
    "streak_30": {"type": "streak", "req": 30,  "xp": 600, "hints": 5, "shields": 2, "title": "Chuỗi 30 ngày"},
    # Global Star milestones (never deducts Stars!)
    "stars_15":  {"type": "stars",  "req": 15,  "xp": 100, "hints": 1, "shields": 0, "title": "Rương 15 Sao"},
    "stars_30":  {"type": "stars",  "req": 30,  "xp": 180, "hints": 2, "shields": 0, "title": "Rương 30 Sao"},
    "stars_50":  {"type": "stars",  "req": 50,  "xp": 260, "hints": 3, "shields": 1, "title": "Rương 50 Sao"},
    "stars_75":  {"type": "stars",  "req": 75,  "xp": 350, "hints": 4, "shields": 1, "title": "Rương 75 Sao"},
    "stars_100": {"type": "stars",  "req": 100, "xp": 500, "hints": 5, "shields": 1, "title": "Rương 100 Sao"},
    # Companion Bond level-up gifts
    "bond_lv2":  {"type": "bond",   "req": 50,  "xp": 40,  "hints": 2, "shields": 0, "title": "Thân thiết Cấp 2"},
    "bond_lv3":  {"type": "bond",   "req": 100, "xp": 80,  "hints": 2, "shields": 0, "title": "Thân thiết Cấp 3"},
    "bond_lv4":  {"type": "bond",   "req": 150, "xp": 120, "hints": 2, "shields": 1, "title": "Thân thiết Cấp 4"},
    "bond_lv5":  {"type": "bond",   "req": 200, "xp": 200, "hints": 3, "shields": 1, "title": "Thân thiết Cấp 5"},
    # Profile / Quests Achievements (server-authoritative, replaces AsyncStorage-only claims)
    "ach_first_lesson": {"type": "ach_lessons", "req": 1,   "xp": 50,  "hints": 0, "shields": 0, "title": "Bước chân đầu tiên"},
    "ach_streak_3":     {"type": "streak",      "req": 3,   "xp": 100, "hints": 0, "shields": 0, "title": "Ngọn lửa kiên trì"},
    "ach_stars_10":     {"type": "stars",       "req": 10,  "xp": 120, "hints": 0, "shields": 0, "title": "Thợ săn sao"},
    "ach_xp_300":       {"type": "xp",          "req": 300, "xp": 150, "hints": 0, "shields": 0, "title": "Chiến binh Tokyo"},
}


@router.get("/milestones")
async def get_resource_milestones(
    user_id: int = 1,
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    user_id = enforce_user_ownership(auth_user_id, user_id)
    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    rows = (
        await db.execute(
            select(XPLedger.activity_id).where(
                XPLedger.user_id == user_id,
                XPLedger.xp_type == "resource_milestone",
            )
        )
    ).scalars().all()
    claimed_keys = sorted(set(str(r) for r in rows if r))

    curr_streak = int(user.streak_days or 0)
    streak_bonus_pct = 30 if curr_streak >= 14 else (20 if curr_streak >= 7 else (10 if curr_streak >= 3 else 0))

    return {
        "claimed_keys": claimed_keys,
        "streak": curr_streak,
        "streak_bonus_pct": streak_bonus_pct,
        "streak_shields": int(user.streak_shields or 0),
        "stars": int(user.total_stars or 0),
        "bond_points": int(user.bond_points or 0),
        "equipped_fx_code": str(user.equipped_fx_code or ""),
        "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
        "total_xp": int(user.total_xp or 0),
    }


@router.post("/milestones/claim")
async def claim_resource_milestone(
    payload: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    from datetime import datetime as _dt
    from app.models.models import UserHintWallet

    user_id = enforce_user_ownership(auth_user_id, int(payload.get("user_id") or auth_user_id))
    milestone_key = str(payload.get("milestone_key") or "").strip()
    bond_points = max(0, int(payload.get("bond_points") or 0))

    cfg = RESOURCE_MILESTONES.get(milestone_key)
    if not cfg:
        raise HTTPException(status_code=400, detail="Mốc thưởng không hợp lệ")

    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    mtype = cfg["type"]
    req_val = int(cfg["req"])
    if mtype == "streak" and int(user.streak_days or 0) < req_val:
        raise HTTPException(status_code=400, detail=f"Cần chuỗi {req_val} ngày liên tiếp để nhận mốc này!")
    if mtype == "stars" and int(user.total_stars or 0) < req_val:
        raise HTTPException(status_code=400, detail=f"Cần đạt {req_val} Sao (⭐) để mở rương này!")
    if mtype == "bond" and int(user.bond_points or 0) < req_val:
        raise HTTPException(status_code=400, detail=f"Cần đạt {req_val} điểm Thân thiết (💖) để nhận quà cấp này!")
    if mtype == "xp" and int(user.total_xp or 0) < req_val:
        raise HTTPException(status_code=400, detail=f"Cần tích lũy {req_val} XP để nhận thành tích này!")
    if mtype == "ach_lessons":
        comp_cnt = (
            await db.execute(
                select(UserNodeProgress).where(
                    UserNodeProgress.user_id == user_id,
                    UserNodeProgress.is_completed == True,
                )
            )
        ).scalars().all()
        if len(comp_cnt) < req_val:
            raise HTTPException(status_code=400, detail="Cần hoàn thành ít nhất 1 bài học để nhận thành tích này!")

    tx_id = f"resource_milestone_{user_id}_{milestone_key}"
    existing = (
        await db.execute(select(XPLedger).where(XPLedger.transaction_id == tx_id))
    ).scalars().first()
    if existing:
        return {
            "success": True,
            "already_claimed": True,
            "milestone_key": milestone_key,
            "reward_xp": 0,
            "bonus_hints": 0,
            "bonus_shields": 0,
            "total_xp": int(user.total_xp or 0),
            "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
            "streak_shields": int(user.streak_shields or 0),
            "message": f"Bạn đã nhận thưởng {cfg['title']} trước đó rồi!",
        }

    xp_awarded, _ = await GamificationService.award_xp_atomic(
        user=user,
        amount=int(cfg["xp"]),
        xp_type="resource_milestone",
        activity_id=milestone_key,
        transaction_id=tx_id,
        db=db,
    )

    if int(cfg["shields"]) > 0:
        user.streak_shields = min(5, int(user.streak_shields or 0) + int(cfg["shields"]))

    if int(cfg["hints"]) > 0:
        wallet = (
            await db.execute(select(UserHintWallet).where(UserHintWallet.user_id == user_id))
        ).scalars().first()
        today_str = _dt.utcnow().strftime("%Y-%m-%d")
        if not wallet:
            db.add(
                UserHintWallet(
                    user_id=user_id,
                    daily_free_remaining=3,
                    last_reset_date=today_str,
                    purchased_hints=int(cfg["hints"]),
                )
            )
        else:
            wallet.purchased_hints = int(wallet.purchased_hints or 0) + int(cfg["hints"])

    await db.commit()
    await db.refresh(user)

    parts = []
    if xp_awarded > 0:
        parts.append(f"+{xp_awarded} XP")
    if int(cfg["hints"]) > 0:
        parts.append(f"+{cfg['hints']} Gợi ý BORU")
    if int(cfg["shields"]) > 0:
        parts.append(f"+{cfg['shields']} Khiên Streak")

    return {
        "success": True,
        "already_claimed": False,
        "milestone_key": milestone_key,
        "reward_xp": xp_awarded,
        "bonus_hints": int(cfg["hints"]),
        "bonus_shields": int(cfg["shields"]),
        "total_xp": int(user.total_xp or 0),
        "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
        "streak_shields": int(user.streak_shields or 0),
        "message": f"Nhận thưởng {cfg['title']} thành công: {' • '.join(parts)}!",
    }


@router.post("/daily-warmup/complete")
async def complete_daily_warmup(
    payload: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """Hoàn thành phiên Khởi động 60 giây đầu ngày (+25 XP, 1 lần/ngày + duy trì Streak)."""
    from datetime import datetime as _dt

    user_id = enforce_user_ownership(auth_user_id, int(payload.get("user_id") or auth_user_id))
    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    today_str = _dt.utcnow().strftime("%Y-%m-%d")
    tx_id = f"daily_warmup_{user_id}_{today_str}"
    xp_awarded, already_done = await GamificationService.award_xp_atomic(
        user=user,
        amount=25,
        xp_type="daily_warmup",
        activity_id=f"warmup_{today_str}",
        transaction_id=tx_id,
        db=db,
    )
    new_streak = await GamificationService.update_user_streak(user, db)
    await db.commit()
    await db.refresh(user)
    return {
        "success": True,
        "already_claimed": already_done,
        "reward_xp": xp_awarded,
        "streak_days": int(new_streak or 0),
        "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
        "total_xp": int(user.total_xp or 0),
    }


@router.post("/placement/unlock-chapter2")
async def unlock_chapter2_placement(
    payload: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """Mở khóa thẳng Chương 2 cho người học đã có nền tảng cơ bản vượt qua bài test nhanh."""
    user_id = enforce_user_ownership(auth_user_id, int(payload.get("user_id") or auth_user_id))
    ch2_first = (
        await db.execute(
            select(JourneyNode)
            .where(JourneyNode.stage_id == 2)
            .order_by(JourneyNode.order_index)
        )
    ).scalars().first()
    if not ch2_first:
        raise HTTPException(status_code=404, detail="Chưa có dữ liệu Chương 2")

    prog = (
        await db.execute(
            select(UserNodeProgress).where(
                UserNodeProgress.user_id == user_id,
                UserNodeProgress.node_id == ch2_first.id,
            )
        )
    ).scalars().first()
    if not prog:
        db.add(
            UserNodeProgress(
                user_id=user_id,
                node_id=ch2_first.id,
                is_unlocked=True,
                is_completed=False,
                stars_earned=0,
            )
        )
    else:
        prog.is_unlocked = True

    await db.commit()
    return {"success": True, "unlocked_node_id": ch2_first.id, "stage_id": 2}


@router.post("/companion/unlock-switch")
async def unlock_and_switch_companion(
    payload: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    auth_user_id: int = Depends(require_authenticated_user_id),
):
    """
    Đổi sang bạn đồng hành khác tại Profile:
    - Nếu đã sở hữu trang phục của nhân vật đích thì chuyển thẳng miễn phí.
    - Nếu chưa sở hữu, yêu cầu đồng thời: Cấp >= 10, >= 100 Sao và trừ 1.000 XP khả dụng để mở khóa model mặc định mới.
    """
    from sqlalchemy import update

    user_id = enforce_user_ownership(auth_user_id, int(payload.get("user_id") or auth_user_id))
    target = "mika" if str(payload.get("target_companion") or "").lower().strip() == "mika" else "amai"

    await ensure_p0_shop_catalog(db)
    await _enforce_strict_starter_outfit_inventory(user_id, db)

    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Người dùng không tồn tại")

    # Tính Level thực tế từ total_xp
    rem = max(0, int(user.total_xp or 0))
    lvl = 1
    needed = 100
    while rem >= needed:
        rem -= needed
        lvl += 1
        needed = 100 * lvl

    target_outfits = (
        await db.execute(
            select(ShopItem).where(
                ShopItem.category == "outfit",
                ShopItem.character_type == target,
            )
        )
    ).scalars().all()
    target_ids = [it.id for it in target_outfits]

    owned_target = (
        await db.execute(
            select(UserInventory).where(
                UserInventory.user_id == user_id,
                UserInventory.item_id.in_(target_ids),
            )
        )
    ).scalars().first()

    if owned_target:
        user.companion_id = target
        await db.commit()
        await db.refresh(user)
        return {
            "success": True,
            "already_unlocked": True,
            "companion_id": target,
            "unlocked_code": target,
            "available_xp": int(user.available_xp if user.available_xp is not None else user.total_xp or 0),
            "total_xp": int(user.total_xp or 0),
            "message": f"Đã chuyển sang bạn đồng hành {target.capitalize()}!",
        }

    # Kiểm tra đủ 3 điều kiện: Cấp 10, 100 Sao và 1000 XP
    stars_now = int(user.total_stars or 0)
    avail_xp = int(user.available_xp if user.available_xp is not None else user.total_xp or 0)
    missing = []
    if lvl < 10:
        missing.append(f"Cấp 10 (hiện tại Lv.{lvl})")
    if stars_now < 100:
        missing.append(f"100 Sao (hiện tại {stars_now} ⭐)")
    if avail_xp < 1000:
        missing.append(f"1.000 XP (hiện tại {avail_xp} XP)")
    if missing:
        raise HTTPException(
            status_code=400,
            detail="Chưa đủ điều kiện đổi model: cần " + ", ".join(missing) + ".",
        )

    deduct_res = await db.execute(
        update(User)
        .where(User.id == user_id, User.available_xp >= 1000)
        .values(available_xp=User.available_xp - 1000)
    )
    if deduct_res.rowcount == 0:
        raise HTTPException(status_code=400, detail="Không đủ 1.000 XP khả dụng để đổi model.")

    base_item = (
        await db.execute(select(ShopItem).where(ShopItem.code == target))
    ).scalars().first()
    if base_item:
        db.add(UserInventory(user_id=user_id, item_id=base_item.id, is_equipped=True))
        db.add(
            ShopTransaction(
                user_id=user_id,
                item_id=base_item.id,
                price_xp=1000,
                transaction_id=f"companion_unlock_{user_id}_{target}_{uuid.uuid4().hex[:8]}",
            )
        )

    user.companion_id = target
    await db.commit()
    await db.refresh(user)

    return {
        "success": True,
        "already_unlocked": False,
        "companion_id": target,
        "unlocked_code": target,
        "available_xp": int(user.available_xp or 0),
        "total_xp": int(user.total_xp or 0),
        "message": f"Đã mở khóa và chuyển sang {target.capitalize()} thành công! (-1.000 XP)",
    }
