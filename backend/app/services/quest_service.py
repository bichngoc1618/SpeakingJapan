from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import (
    DailyQuestEventLog,
    DailyQuestProgress,
    User,
    UserStudyTimeLog,
    XPLedger,
)
from app.services.gamification_service import GamificationService

DEFAULT_TZ = "Asia/Ho_Chi_Minh"

QUEST_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "quest_key": "daily_checkin",
        "title": "Điểm danh mỗi ngày",
        "description": "Ghé BORU và điểm danh hôm nay để giữ nhịp học tập.",
        "icon": "calendar-check",
        "target_value": 1,
        "reward_xp": 10,
        "unit": "lần",
    },
    {
        "quest_key": "complete_video",
        "title": "Hoàn thành 1 Video Lesson",
        "description": "Hoàn thành trọn vẹn một bài học Video mới trong ngày.",
        "icon": "video",
        "target_value": 1,
        "reward_xp": 20,
        "unit": "bài",
    },
    {
        "quest_key": "study_time",
        "title": "Học đủ thời gian mục tiêu",
        "description": "Thời gian học thực tế đạt mục tiêu hằng ngày bạn đã chọn.",
        "icon": "clock",
        "target_value": None,  # Dynamically bound to user.daily_minutes
        "reward_xp": 20,
        "unit": "phút",
    },
    {
        "quest_key": "pronunciation_5",
        "title": "Luyện phát âm 5 câu thoại",
        "description": "Phát âm đạt chuẩn ít nhất 5 câu thoại đã chuẩn hóa hôm nay.",
        "icon": "mic",
        "target_value": 5,
        "reward_xp": 15,
        "unit": "câu",
    },
    {
        "quest_key": "complete_ai_speaking",
        "title": "Hoàn thành AI Speaking",
        "description": "Hoàn thành một chặng hội thoại thực tế mới cùng BORU.",
        "icon": "message-circle",
        "target_value": 1,
        "reward_xp": 25,
        "unit": "phiên",
    },
]


def get_user_local_date(user: Optional[User] = None, now_utc: Optional[datetime] = None) -> date:
    tz_name = (getattr(user, "timezone", None) or DEFAULT_TZ).strip()
    base_utc = now_utc or datetime.now(timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    try:
        return base_utc.astimezone(ZoneInfo(tz_name)).date()
    except Exception:
        # Fallback UTC+7 (Asia/Ho_Chi_Minh) if OS tzdata is unavailable
        return base_utc.astimezone(timezone(timedelta(hours=7))).date()


class QuestService:
    @classmethod
    async def ensure_daily_quests(
        cls,
        user: User,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> List[DailyQuestProgress]:
        today_str = get_user_local_date(user, now_utc=now_utc).strftime("%Y-%m-%d")
        res = await db.execute(
            select(DailyQuestProgress).where(
                DailyQuestProgress.user_id == user.id,
                DailyQuestProgress.quest_date == today_str,
            )
        )
        existing = {q.quest_key: q for q in res.scalars().all()}
        daily_goal = max(1, int(user.daily_minutes or 10))

        # Sync active study minutes from UserStudyTimeLog
        study_res = await db.execute(
            select(UserStudyTimeLog).where(
                UserStudyTimeLog.user_id == user.id,
                UserStudyTimeLog.study_date == today_str,
            )
        )
        study_log = study_res.scalars().first()
        active_minutes = int((study_log.active_seconds if study_log else 0) // 60)

        ordered: List[DailyQuestProgress] = []
        for qdef in QUEST_DEFINITIONS:
            key = qdef["quest_key"]
            target = daily_goal if key == "study_time" else int(qdef["target_value"])
            q = existing.get(key)
            if not q:
                q = DailyQuestProgress(
                    user_id=user.id,
                    quest_date=today_str,
                    quest_key=key,
                    progress_value=active_minutes if key == "study_time" else 0,
                    target_value=target,
                    reward_xp=int(qdef["reward_xp"]),
                    status="NOT_STARTED",
                )
                db.add(q)
            else:
                q.target_value = target
                if key == "study_time":
                    q.progress_value = max(q.progress_value or 0, active_minutes)

            cls._recompute_status(q)
            ordered.append(q)

        await db.flush()
        return ordered

    @staticmethod
    def _recompute_status(q: DailyQuestProgress) -> None:
        if q.status == "CLAIMED":
            return
        if (q.progress_value or 0) >= max(1, q.target_value or 1):
            q.status = "COMPLETED_UNCLAIMED"
        elif (q.progress_value or 0) > 0:
            q.status = "IN_PROGRESS"
        else:
            q.status = "NOT_STARTED"

    @classmethod
    async def get_daily_quests_payload(
        cls,
        user_id: int,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        quests = await cls.ensure_daily_quests(user, db, now_utc=now_utc)
        await db.commit()

        today_str = get_user_local_date(user, now_utc=now_utc).strftime("%Y-%m-%d")
        def_map = {d["quest_key"]: d for d in QUEST_DEFINITIONS}

        items = []
        for q in quests:
            d = def_map.get(q.quest_key, {})
            target = max(1, q.target_value or 1)
            prog = min(target, q.progress_value or 0)
            items.append(
                {
                    "quest_key": q.quest_key,
                    "title": d.get("title", q.quest_key),
                    "description": d.get("description", ""),
                    "icon": d.get("icon", "star"),
                    "unit": d.get("unit", ""),
                    "progress_value": prog,
                    "target_value": target,
                    "progress_percent": round((prog / target) * 100),
                    "reward_xp": q.reward_xp,
                    "status": q.status,
                    "claimed_at": q.claimed_at.isoformat() if q.claimed_at else None,
                }
            )

        return {
            "user_id": user.id,
            "quest_date": today_str,
            "timezone": user.timezone or DEFAULT_TZ,
            "daily_minutes_goal": user.daily_minutes or 10,
            "streak_days": user.streak_days or 0,
            "quests": items,
        }

    @classmethod
    async def record_quest_event(
        cls,
        user: User,
        quest_key: str,
        ref_id: str,
        increment: int,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> bool:
        from app.services.mission_service import MissionService

        today_str = get_user_local_date(user, now_utc=now_utc).strftime("%Y-%m-%d")
        event_key = f"{user.id}:{today_str}:{quest_key}:{ref_id}"

        existing_evt = (
            await db.execute(
                select(DailyQuestEventLog).where(DailyQuestEventLog.event_key == event_key)
            )
        ).scalars().first()
        if existing_evt:
            return False

        db.add(
            DailyQuestEventLog(
                user_id=user.id,
                quest_date=today_str,
                quest_key=quest_key,
                event_key=event_key,
            )
        )
        quests = await cls.ensure_daily_quests(user, db, now_utc=now_utc)
        target_q = next((q for q in quests if q.quest_key == quest_key), None)
        if target_q and target_q.status != "CLAIMED":
            target_q.progress_value = (target_q.progress_value or 0) + max(1, increment)
            cls._recompute_status(target_q)

        # Forward to unified MissionService (Daily, Weekly, Monthly)
        event_map = {
            "complete_video": "VIDEO_LESSON_COMPLETED",
            "complete_ai_speaking": "AI_SPEAKING_COMPLETED",
            "pronunciation_5": "PRONUNCIATION_SCORED",
            "daily_checkin": "CHECK_IN_COMPLETED",
            "review_practice": "REVIEW_COMPLETED",
            "mini_game": "MINI_GAME_COMPLETED",
        }
        mapped_event = event_map.get(quest_key)
        if mapped_event:
            await MissionService.emit_event(
                user=user,
                event_type=mapped_event,
                ref_id=ref_id,
                db=db,
                payload=payload or {},
                increment=increment,
                now_utc=now_utc,
            )
        return True

    @classmethod
    async def daily_checkin(
        cls,
        user_id: int,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        from app.services.mission_service import MissionService

        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        today_str = get_user_local_date(user, now_utc=now_utc).strftime("%Y-%m-%d")
        await MissionService.emit_event(
            user=user,
            event_type="CHECK_IN_COMPLETED",
            ref_id=today_str,
            db=db,
            now_utc=now_utc,
        )
        await db.commit()
        res = await MissionService.claim_mission_reward(
            user_id=user_id,
            template_key="daily_checkin",
            db=db,
            now_utc=now_utc,
        )
        res["already_checked_in"] = res.get("already_claimed", False)
        return res

    @classmethod
    async def record_study_heartbeat(
        cls,
        user_id: int,
        delta_seconds: int,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        now_dt = now_utc or datetime.now(timezone.utc)
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=timezone.utc)
        today_str = get_user_local_date(user, now_utc=now_dt).strftime("%Y-%m-%d")

        log = (
            await db.execute(
                select(UserStudyTimeLog).where(
                    UserStudyTimeLog.user_id == user_id,
                    UserStudyTimeLog.study_date == today_str,
                )
            )
        ).scalars().first()

        clamped_delta = max(0, min(int(delta_seconds), 60))
        if not log:
            log = UserStudyTimeLog(
                user_id=user_id,
                study_date=today_str,
                active_seconds=clamped_delta,
                last_heartbeat_at=now_dt.replace(tzinfo=None),
            )
            db.add(log)
        else:
            # Guard against overlapping heartbeats from multiple screens/tabs
            if log.last_heartbeat_at is not None:
                elapsed = int((now_dt.replace(tzinfo=None) - log.last_heartbeat_at).total_seconds())
                if elapsed < 5:
                    clamped_delta = 0
                else:
                    clamped_delta = min(clamped_delta, max(0, elapsed))
            log.active_seconds = (log.active_seconds or 0) + clamped_delta
            log.last_heartbeat_at = now_dt.replace(tzinfo=None)

        await cls.ensure_daily_quests(user, db, now_utc=now_dt)
        from app.services.mission_service import MissionService
        for p_type in ("daily", "weekly", "monthly"):
            await MissionService.ensure_period_missions(user, p_type, db, now_utc=now_dt)
        await db.commit()
        return {
            "study_date": today_str,
            "active_seconds": log.active_seconds,
            "active_minutes": log.active_seconds // 60,
            "goal_minutes": user.daily_minutes or 10,
        }

    @classmethod
    async def claim_quest_reward(
        cls,
        user_id: int,
        quest_key: str,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        today_str = get_user_local_date(user, now_utc=now_utc).strftime("%Y-%m-%d")
        quests = await cls.ensure_daily_quests(user, db, now_utc=now_utc)
        quest = next((q for q in quests if q.quest_key == quest_key), None)
        if not quest:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhiệm vụ")

        if quest.status == "CLAIMED":
            return {
                "already_claimed": True,
                "quest_key": quest_key,
                "quest_date": today_str,
                "xp_awarded": 0,
                "total_xp": user.total_xp,
                "available_xp": user.available_xp,
                "message": "Phần thưởng nhiệm vụ này đã được nhận hôm nay!",
            }

        if quest.status != "COMPLETED_UNCLAIMED":
            raise HTTPException(status_code=400, detail="Nhiệm vụ chưa hoàn thành để nhận thưởng.")

        tx_id = f"daily_quest_{user_id}_{today_str}_{quest_key}"
        xp_awarded, _ = await GamificationService.award_xp_atomic(
            user=user,
            amount=int(quest.reward_xp or 0),
            xp_type="daily_quest",
            activity_id=f"quest_{quest_key}_{today_str}",
            transaction_id=tx_id,
            db=db,
        )

        quest.status = "CLAIMED"
        quest.claimed_at = datetime.utcnow()
        await db.commit()

        return {
            "already_claimed": False,
            "quest_key": quest_key,
            "quest_date": today_str,
            "xp_awarded": xp_awarded,
            "total_xp": user.total_xp,
            "available_xp": user.available_xp,
            "message": f"Nhận thành công +{xp_awarded} XP!",
        }

    @classmethod
    def evaluate_video_streak(
        cls,
        user: User,
        is_first_completion: bool,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Authoritative Streak engine (Phần 13):
        - Only increments on the first valid NEW Video Lesson completion of a new learning day.
        - Never triggers on replaying old completed videos, second video on same day, or duplicate requests.
        """
        today = get_user_local_date(user, now_utc=now_utc)
        today_str = today.strftime("%Y-%m-%d")
        yesterday_str = (today - timedelta(days=1)).strftime("%Y-%m-%d")

        prev_streak = int(user.streak_days or 0)
        last_streak_date = user.last_streak_video_date

        if not is_first_completion or last_streak_date == today_str:
            return {
                "streak_increased": False,
                "previous_streak": prev_streak,
                "current_streak": prev_streak,
                "streak_date": today_str,
                "should_play_animation": False,
                "shield_used": False,
                "streak_shields_remaining": int(user.streak_shields or 0),
            }

        shield_used = False
        two_days_ago_str = (today - timedelta(days=2)).strftime("%Y-%m-%d")

        if last_streak_date == yesterday_str or (last_streak_date is None and user.last_active_date == yesterday_str):
            new_streak = prev_streak + 1
        elif last_streak_date == two_days_ago_str and (user.streak_shields or 0) > 0:
            # Missed exactly 1 day -> consume at most 1 Streak Shield for yesterday_str
            if user.last_shield_used_date != yesterday_str:
                user.streak_shields = max(0, int(user.streak_shields or 0) - 1)
                user.last_shield_used_date = yesterday_str
                shield_used = True
            new_streak = max(1, prev_streak) + 1
        elif last_streak_date is None:
            # First-ever valid video completion: start at 1 (never jump 1 -> 2!)
            new_streak = 1
        else:
            new_streak = 1

        user.streak_days = new_streak
        user.longest_streak = max(int(user.longest_streak or 0), new_streak)
        user.last_streak_video_date = today_str
        user.last_active_date = today_str

        return {
            "streak_increased": True,
            "previous_streak": prev_streak,
            "current_streak": new_streak,
            "streak_date": today_str,
            "should_play_animation": True,
            "shield_used": shield_used,
            "streak_shields_remaining": int(user.streak_shields or 0),
        }

    @classmethod
    async def evaluate_video_streak_atomic(
        cls,
        user: User,
        is_first_completion: bool,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Concurrency-safe Streak & Streak Shield evaluation using atomic SQL conditional UPDATE.
        Guarantees two concurrent requests on a missed day NEVER both claim shield_used=True
        and NEVER decrement streak_shields twice for the same missed day.
        """
        from sqlalchemy import update, or_, func

        today = get_user_local_date(user, now_utc=now_utc)
        today_str = today.strftime("%Y-%m-%d")
        yesterday_str = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        two_days_ago_str = (today - timedelta(days=2)).strftime("%Y-%m-%d")

        prev_streak = int(user.streak_days or 0)
        last_streak_date = user.last_streak_video_date

        if not is_first_completion or last_streak_date == today_str:
            return {
                "streak_increased": False,
                "previous_streak": prev_streak,
                "current_streak": prev_streak,
                "streak_date": today_str,
                "should_play_animation": False,
                "shield_used": False,
                "streak_shields_remaining": int(user.streak_shields or 0),
            }

        # Atomic conditional shield consumption when missed exactly 1 day
        if last_streak_date == two_days_ago_str and (user.streak_shields or 0) > 0:
            next_streak = max(1, prev_streak) + 1
            res = await db.execute(
                update(User)
                .where(
                    User.id == user.id,
                    User.streak_shields > 0,
                    or_(User.last_shield_used_date.is_(None), User.last_shield_used_date != yesterday_str),
                    or_(User.last_streak_video_date.is_(None), User.last_streak_video_date != today_str),
                )
                .values(
                    streak_shields=User.streak_shields - 1,
                    last_shield_used_date=yesterday_str,
                    streak_days=next_streak,
                    longest_streak=func.max(func.coalesce(User.longest_streak, 0), next_streak),
                    last_streak_video_date=today_str,
                    last_active_date=today_str,
                )
            )
            await db.refresh(user)
            if res.rowcount == 1:
                return {
                    "streak_increased": True,
                    "previous_streak": prev_streak,
                    "current_streak": int(user.streak_days or next_streak),
                    "streak_date": today_str,
                    "should_play_animation": True,
                    "shield_used": True,
                    "streak_shields_remaining": int(user.streak_shields or 0),
                }
            # Another concurrent request already consumed the shield & advanced today's streak
            return {
                "streak_increased": False,
                "previous_streak": int(user.streak_days or prev_streak),
                "current_streak": int(user.streak_days or prev_streak),
                "streak_date": today_str,
                "should_play_animation": False,
                "shield_used": False,
                "streak_shields_remaining": int(user.streak_shields or 0),
            }

        # Standard atomic daily streak update (no shield needed)
        if last_streak_date == yesterday_str or (last_streak_date is None and user.last_active_date == yesterday_str):
            new_streak = prev_streak + 1
        elif last_streak_date is None:
            new_streak = 1
        else:
            new_streak = 1

        res = await db.execute(
            update(User)
            .where(
                User.id == user.id,
                or_(User.last_streak_video_date.is_(None), User.last_streak_video_date != today_str),
            )
            .values(
                streak_days=new_streak,
                longest_streak=func.max(func.coalesce(User.longest_streak, 0), new_streak),
                last_streak_video_date=today_str,
                last_active_date=today_str,
            )
        )
        await db.refresh(user)
        return {
            "streak_increased": res.rowcount == 1,
            "previous_streak": prev_streak,
            "current_streak": int(user.streak_days or new_streak),
            "streak_date": today_str,
            "should_play_animation": res.rowcount == 1,
            "shield_used": False,
            "streak_shields_remaining": int(user.streak_shields or 0),
        }
