import calendar
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import (
    MissionEvent,
    MissionPeriod,
    MissionRewardClaim,
    MissionTemplate,
    User,
    UserInventory,
    UserMission,
    UserStudyTimeLog,
    XPLedger,
)
from app.services.gamification_service import GamificationService

DEFAULT_TZ = "Asia/Ho_Chi_Minh"

PERIOD_BONUS_CONFIG: Dict[str, Dict[str, Any]] = {
    "daily": {
        "title": "Daily Complete",
        "description": "Hoàn thành toàn bộ 4 nhiệm vụ ngày hôm nay!",
        "reward_xp": 20,
        "reward_stars": 0,
    },
    "weekly": {
        "title": "Weekly Champion",
        "description": "Hoàn thành toàn bộ 4 nhiệm vụ tuần này!",
        "reward_xp": 60,
        "reward_stars": 0,
    },
    "monthly": {
        "title": "Monthly Champion",
        "description": "Chinh phục toàn bộ 4 cột mốc tháng này!",
        "reward_xp": 0,
        "reward_stars": 0,
    },
}

MISSION_TEMPLATE_SEED: List[Dict[str, Any]] = [
    # ─── DAILY MISSIONS (4 × 15 XP = 60 XP + 20 XP bonus = 80 XP/ngày, 0★) ──
    {
        "template_key": "daily_first_lesson",
        "title": "Bài học hôm nay",
        "description": "Hoàn thành ít nhất 1 bài Video Shadowing hôm nay.",
        "mission_type": "video_lesson",
        "period_type": "daily",
        "target_value": 1,
        "reward_xp": 15,
        "reward_stars": 0,
        "icon": "video",
        "unit": "bài",
        "sort_order": 1,
    },
    {
        "template_key": "daily_speaking_practice",
        "title": "Hội thoại cùng AI",
        "description": "Hoàn thành 1 lượt luyện nói thực tế cùng AI.",
        "mission_type": "ai_speaking",
        "period_type": "daily",
        "target_value": 1,
        "reward_xp": 15,
        "reward_stars": 0,
        "icon": "message-circle",
        "unit": "lượt",
        "sort_order": 2,
    },
    {
        "template_key": "daily_perfect_pronunciation",
        "title": "Phát âm chuẩn xác",
        "description": "Đạt điểm phát âm từ 80% trở lên trong 1 bài luyện nói.",
        "mission_type": "pronunciation",
        "period_type": "daily",
        "target_value": 1,
        "reward_xp": 15,
        "reward_stars": 0,
        "icon": "mic",
        "unit": "lượt",
        "sort_order": 3,
    },
    {
        "template_key": "daily_keep_learning",
        "title": "Giữ nhịp mỗi ngày",
        "description": "Hoàn thành 2 hoạt động luyện nói hoặc ôn tập trong ngày.",
        "mission_type": "activity_combo",
        "period_type": "daily",
        "target_value": 2,
        "reward_xp": 15,
        "reward_stars": 0,
        "icon": "zap",
        "unit": "hoạt động",
        "sort_order": 4,
    },
    # ─── WEEKLY MISSIONS (4 × 60 XP = 240 XP + 60 XP bonus = 300 XP/tuần, 0★) ──
    {
        "template_key": "weekly_learner",
        "title": "Chăm chỉ trong tuần",
        "description": "Hoàn thành 3 bài Video Shadowing trong tuần.",
        "mission_type": "video_lesson",
        "period_type": "weekly",
        "target_value": 3,
        "reward_xp": 60,
        "reward_stars": 0,
        "icon": "video",
        "unit": "bài",
        "sort_order": 1,
    },
    {
        "template_key": "weekly_speaking_master",
        "title": "Giao tiếp tự tin",
        "description": "Hoàn thành 3 lượt luyện nói với AI trong tuần.",
        "mission_type": "ai_speaking",
        "period_type": "weekly",
        "target_value": 3,
        "reward_xp": 60,
        "reward_stars": 0,
        "icon": "message-circle",
        "unit": "lượt",
        "sort_order": 2,
    },
    {
        "template_key": "weekly_consistent_learner",
        "title": "Bền bỉ 4 ngày",
        "description": "Học tập trong 4 ngày khác nhau trong tuần.",
        "mission_type": "active_days",
        "period_type": "weekly",
        "target_value": 4,
        "reward_xp": 60,
        "reward_stars": 0,
        "icon": "calendar-check",
        "unit": "ngày",
        "sort_order": 3,
    },
    {
        "template_key": "weekly_pronunciation_expert",
        "title": "Giọng chuẩn Tokyo",
        "description": "Đạt điểm phát âm từ 80% trong 5 lượt luyện nói.",
        "mission_type": "pronunciation",
        "period_type": "weekly",
        "target_value": 5,
        "reward_xp": 60,
        "reward_stars": 0,
        "icon": "mic",
        "unit": "lượt",
        "sort_order": 4,
    },
    # ─── MONTHLY MILESTONES (4 × 150 XP = 600 XP/tháng, 0★) ───────────────
    {
        "template_key": "monthly_dedicated_student",
        "title": "Học viên bền bỉ",
        "description": "Học tập ít nhất 12 ngày khác nhau trong tháng.",
        "mission_type": "active_days",
        "period_type": "monthly",
        "target_value": 12,
        "reward_xp": 150,
        "reward_stars": 0,
        "icon": "calendar-check",
        "unit": "ngày",
        "sort_order": 1,
    },
    {
        "template_key": "monthly_lesson_explorer",
        "title": "Nhà thám hiểm ngôn ngữ",
        "description": "Hoàn thành 15 bài học hoặc lượt ôn tập trong tháng.",
        "mission_type": "activity_combo",
        "period_type": "monthly",
        "target_value": 15,
        "reward_xp": 150,
        "reward_stars": 0,
        "icon": "zap",
        "unit": "hoạt động",
        "sort_order": 2,
    },
    {
        "template_key": "monthly_pronunciation_champion",
        "title": "Bậc thầy phát âm",
        "description": "Đạt điểm phát âm từ 80% trong 15 lượt luyện nói.",
        "mission_type": "pronunciation",
        "period_type": "monthly",
        "target_value": 15,
        "reward_xp": 150,
        "reward_stars": 0,
        "icon": "mic",
        "unit": "lượt",
        "sort_order": 3,
    },
    {
        "template_key": "monthly_streak_master",
        "title": "Chuỗi lửa 7 ngày",
        "description": "Đạt chuỗi học tập 7 ngày liên tiếp trong tháng.",
        "mission_type": "streak",
        "period_type": "monthly",
        "target_value": 7,
        "reward_xp": 150,
        "reward_stars": 0,
        "icon": "flame",
        "unit": "ngày",
        "sort_order": 4,
    },
]


def get_user_zone(user: Optional[User] = None):
    tz_name = (getattr(user, "timezone", None) or DEFAULT_TZ).strip()
    try:
        return ZoneInfo(tz_name), tz_name
    except Exception:
        return timezone(timedelta(hours=7)), DEFAULT_TZ


def get_user_local_now(user: Optional[User] = None, now_utc: Optional[datetime] = None) -> Tuple[datetime, str]:
    tz, tz_name = get_user_zone(user)
    base_utc = now_utc or datetime.now(timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    return base_utc.astimezone(tz), tz_name


def compute_period_bounds(
    period_type: str, local_now: datetime
) -> Tuple[str, datetime, datetime, str]:
    """
    Returns (period_key, period_start_naive_utc, period_end_naive_utc, human_end_label)
    using user's local timezone.
    """
    local_date = local_now.date()
    tz = local_now.tzinfo or timezone(timedelta(hours=7))

    if period_type == "daily":
        period_key = local_date.strftime("%Y-%m-%d")
        start_local = datetime(local_date.year, local_date.month, local_date.day, 0, 0, 0, tzinfo=tz)
        end_local = datetime(local_date.year, local_date.month, local_date.day, 23, 59, 59, tzinfo=tz)
        end_label = f"Hôm nay {local_date.strftime('%d/%m')} • 23:59"
    elif period_type == "weekly":
        iso_year, iso_week, _ = local_date.isocalendar()
        period_key = f"{iso_year}-W{iso_week:02d}"
        monday = local_date - timedelta(days=local_date.weekday())
        sunday = monday + timedelta(days=6)
        start_local = datetime(monday.year, monday.month, monday.day, 0, 0, 0, tzinfo=tz)
        end_local = datetime(sunday.year, sunday.month, sunday.day, 23, 59, 59, tzinfo=tz)
        end_label = f"Chủ nhật, {sunday.strftime('%d/%m/%Y')}"
    elif period_type == "monthly":
        period_key = local_date.strftime("%Y-%m")
        last_day = calendar.monthrange(local_date.year, local_date.month)[1]
        start_local = datetime(local_date.year, local_date.month, 1, 0, 0, 0, tzinfo=tz)
        end_local = datetime(local_date.year, local_date.month, last_day, 23, 59, 59, tzinfo=tz)
        end_label = f"{last_day:02d}/{local_date.month:02d}/{local_date.year}"
    else:
        raise ValueError(f"Unsupported period_type: {period_type}")

    start_utc = start_local.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = end_local.astimezone(timezone.utc).replace(tzinfo=None)
    return period_key, start_utc, end_utc, end_label


class MissionService:
    @classmethod
    async def ensure_templates_seeded(cls, db: AsyncSession) -> Dict[str, MissionTemplate]:
        res = await db.execute(select(MissionTemplate))
        existing = {t.template_key: t for t in res.scalars().all()}
        changed = False
        active_keys = {tdef["template_key"] for tdef in MISSION_TEMPLATE_SEED}
        for tdef in MISSION_TEMPLATE_SEED:
            key = tdef["template_key"]
            if key not in existing:
                tmpl = MissionTemplate(
                    template_key=key,
                    title=tdef["title"],
                    description=tdef["description"],
                    mission_type=tdef["mission_type"],
                    period_type=tdef["period_type"],
                    target_value=tdef["target_value"],
                    reward_xp=tdef["reward_xp"],
                    reward_stars=tdef["reward_stars"],
                    icon=tdef["icon"],
                    unit=tdef["unit"],
                    sort_order=tdef["sort_order"],
                    is_active=True,
                )
                db.add(tmpl)
                existing[key] = tmpl
                changed = True
            else:
                t = existing[key]
                if (
                    t.title != tdef["title"]
                    or t.description != tdef["description"]
                    or t.target_value != tdef["target_value"]
                    or t.reward_xp != tdef["reward_xp"]
                    or t.reward_stars != tdef["reward_stars"]
                    or t.sort_order != tdef["sort_order"]
                    or not t.is_active
                ):
                    t.title = tdef["title"]
                    t.description = tdef["description"]
                    t.target_value = tdef["target_value"]
                    t.reward_xp = tdef["reward_xp"]
                    t.reward_stars = tdef["reward_stars"]
                    t.sort_order = tdef["sort_order"]
                    t.is_active = True
                    changed = True

        # Safely deactivate legacy bloated templates without deleting user claim history
        for k, t in existing.items():
            if k not in active_keys and t.is_active:
                t.is_active = False
                changed = True
        if changed:
            await db.flush()
        return existing

    @classmethod
    async def ensure_period_missions(
        cls,
        user: User,
        period_type: str,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[MissionPeriod, List[UserMission], str, int]:
        """
        Ensures the active MissionPeriod and its UserMission rows exist for `period_type`.
        Expires older uncompleted missions from previous periods without deleting history.
        Returns (period, user_missions, end_label, seconds_remaining).
        """
        templates = await cls.ensure_templates_seeded(db)
        local_now, tz_name = get_user_local_now(user, now_utc=now_utc)
        period_key, start_utc, end_utc, end_label = compute_period_bounds(period_type, local_now)

        now_naive_utc = (now_utc or datetime.now(timezone.utc))
        if now_naive_utc.tzinfo is not None:
            now_naive_utc = now_naive_utc.astimezone(timezone.utc).replace(tzinfo=None)
        seconds_remaining = max(0, int((end_utc - now_naive_utc).total_seconds()))

        # Expire any previous period's unfinished missions for this user & period_type
        old_res = await db.execute(
            select(UserMission).where(
                UserMission.user_id == user.id,
                UserMission.period_type == period_type,
                UserMission.period_key != period_key,
                UserMission.status.in_(["LOCKED", "IN_PROGRESS"]),
            )
        )
        for old_m in old_res.scalars().all():
            old_m.status = "EXPIRED"

        # Find or create current MissionPeriod
        period_res = await db.execute(
            select(MissionPeriod).where(
                MissionPeriod.user_id == user.id,
                MissionPeriod.period_type == period_type,
                MissionPeriod.period_key == period_key,
            )
        )
        period = period_res.scalars().first()
        bonus_cfg = PERIOD_BONUS_CONFIG[period_type]
        if not period:
            period = MissionPeriod(
                user_id=user.id,
                period_type=period_type,
                period_key=period_key,
                period_start=start_utc,
                period_end=end_utc,
                timezone=tz_name,
                completion_bonus_claimed=False,
                completion_bonus_xp=bonus_cfg["reward_xp"],
                completion_bonus_stars=bonus_cfg["reward_stars"],
            )
            db.add(period)
            await db.flush()

        # Fetch existing UserMissions for this period
        um_res = await db.execute(
            select(UserMission).where(
                UserMission.user_id == user.id,
                UserMission.period_type == period_type,
                UserMission.period_key == period_key,
            )
        )
        um_map = {m.template_key: m for m in um_res.scalars().all()}

        # Ordered templates for this period_type
        period_templates = sorted(
            [t for t in templates.values() if t.period_type == period_type and t.is_active],
            key=lambda t: t.sort_order,
        )

        daily_goal_minutes = max(1, int(user.daily_minutes or 10))
        missions: List[UserMission] = []

        for tmpl in period_templates:
            target = daily_goal_minutes if tmpl.template_key == "daily_study_goal" else int(tmpl.target_value)
            um = um_map.get(tmpl.template_key)
            if not um:
                um = UserMission(
                    user_id=user.id,
                    mission_template_id=tmpl.id,
                    template_key=tmpl.template_key,
                    period_id=period.id,
                    period_type=period_type,
                    period_key=period_key,
                    period_start=start_utc,
                    period_end=end_utc,
                    current_progress=0,
                    target_progress=target,
                    reward_xp=int(tmpl.reward_xp),
                    reward_stars=int(tmpl.reward_stars),
                    reward_item_id=tmpl.reward_item_id,
                    status="IN_PROGRESS",
                )
                db.add(um)
                um_map[tmpl.template_key] = um
            else:
                if um.status != "CLAIMED":
                    if um.target_progress != target:
                        um.target_progress = target
                    if um.reward_xp != int(tmpl.reward_xp):
                        um.reward_xp = int(tmpl.reward_xp)
                    if um.reward_stars != int(tmpl.reward_stars):
                        um.reward_stars = int(tmpl.reward_stars)

            missions.append(um)

        await db.flush()

        # Sync live metrics (study time, streak, meta-missions)
        await cls._sync_derived_progress(user, period_type, local_now, missions, db)
        await db.flush()
        return period, missions, end_label, seconds_remaining

    @classmethod
    async def _sync_derived_progress(
        cls,
        user: User,
        period_type: str,
        local_now: datetime,
        missions: List[UserMission],
        db: AsyncSession,
    ) -> None:
        local_date = local_now.date()

        # 1. Study Time sync from UserStudyTimeLog
        if period_type == "daily":
            date_strs = [local_date.strftime("%Y-%m-%d")]
        elif period_type == "weekly":
            monday = local_date - timedelta(days=local_date.weekday())
            date_strs = [(monday + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
        else:
            last_day = calendar.monthrange(local_date.year, local_date.month)[1]
            date_strs = [
                date(local_date.year, local_date.month, d).strftime("%Y-%m-%d")
                for d in range(1, last_day + 1)
            ]

        study_res = await db.execute(
            select(func.coalesce(func.sum(UserStudyTimeLog.active_seconds), 0)).where(
                UserStudyTimeLog.user_id == user.id,
                UserStudyTimeLog.study_date.in_(date_strs),
            )
        )
        total_seconds = int(study_res.scalar() or 0)
        total_minutes = total_seconds // 60

        for m in missions:
            if m.status == "CLAIMED":
                continue
            if m.template_key in ("daily_study_goal", "weekly_study_time", "monthly_study_time_master"):
                m.current_progress = max(m.current_progress or 0, total_minutes)
            elif m.template_key in ("weekly_streak_challenge", "monthly_streak_master"):
                m.current_progress = max(m.current_progress or 0, int(user.streak_days or 0))

            cls._recompute_status(m)

        # 2. Meta-missions sync
        if period_type == "weekly":
            non_meta_done = sum(
                1
                for m in missions
                if m.template_key != "weekly_champion"
                and m.status in ("COMPLETED_UNCLAIMED", "CLAIMED")
            )
            for m in missions:
                if m.template_key == "weekly_champion" and m.status != "CLAIMED":
                    m.current_progress = max(m.current_progress or 0, non_meta_done)
                    cls._recompute_status(m)

        elif period_type == "monthly":
            # Count completed daily + weekly missions in current month
            month_start_utc, month_end_utc = compute_period_bounds("monthly", local_now)[1:3]
            dw_res = await db.execute(
                select(func.count(UserMission.id)).where(
                    UserMission.user_id == user.id,
                    UserMission.period_type.in_(["daily", "weekly"]),
                    UserMission.period_start >= month_start_utc - timedelta(days=6),
                    UserMission.period_start <= month_end_utc,
                    UserMission.status.in_(["COMPLETED_UNCLAIMED", "CLAIMED"]),
                )
            )
            dw_done = int(dw_res.scalar() or 0)
            for m in missions:
                if m.template_key == "monthly_collection_master" and m.status != "CLAIMED":
                    m.current_progress = max(m.current_progress or 0, dw_done)
                    cls._recompute_status(m)

            other_monthly_done = sum(
                1
                for m in missions
                if m.template_key not in ("monthly_champion", "monthly_boru_legend")
                and m.status in ("COMPLETED_UNCLAIMED", "CLAIMED")
            )
            for m in missions:
                if m.template_key == "monthly_champion" and m.status != "CLAIMED":
                    m.current_progress = max(m.current_progress or 0, other_monthly_done)
                    cls._recompute_status(m)

            all_other_done = sum(
                1
                for m in missions
                if m.template_key != "monthly_boru_legend"
                and m.status in ("COMPLETED_UNCLAIMED", "CLAIMED")
            )
            for m in missions:
                if m.template_key == "monthly_boru_legend" and m.status != "CLAIMED":
                    m.current_progress = max(m.current_progress or 0, all_other_done)
                    cls._recompute_status(m)

    @staticmethod
    def _recompute_status(m: UserMission) -> None:
        if m.status in ("CLAIMED", "EXPIRED", "LOCKED"):
            return
        if (m.current_progress or 0) >= max(1, m.target_progress or 1):
            m.status = "COMPLETED_UNCLAIMED"
        else:
            m.status = "IN_PROGRESS"

    @classmethod
    async def emit_event(
        cls,
        user: User,
        event_type: str,
        ref_id: str,
        db: AsyncSession,
        payload: Optional[Dict[str, Any]] = None,
        increment: int = 1,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Event-driven progress updater across Daily, Weekly, and Monthly missions.
        Idempotent per (user, period_key, mission_template_key, event_type, ref_id).
        """
        payload = payload or {}
        local_now, _ = get_user_local_now(user, now_utc=now_utc)
        today_key = local_now.date().strftime("%Y-%m-%d")

        # Map event_type to eligible mission_types
        # Note: activity_combo & active_days apply to concrete learning actions (NOT checkin!)
        learning_activity_events = {
            "VIDEO_LESSON_COMPLETED",
            "AI_SPEAKING_COMPLETED",
            "REVIEW_COMPLETED",
            "MINI_GAME_COMPLETED",
        }

        updated_missions: List[str] = []

        for p_type in ("daily", "weekly", "monthly"):
            _, missions, _, _ = await cls.ensure_period_missions(user, p_type, db, now_utc=now_utc)
            for m in missions:
                if m.status in ("CLAIMED", "EXPIRED", "LOCKED"):
                    continue

                matched = False
                eff_ref = ref_id

                if event_type == "CHECK_IN_COMPLETED" and m.template_key == "daily_checkin":
                    matched = True
                elif event_type == "VIDEO_LESSON_COMPLETED" and m.template_key in (
                    "daily_first_lesson",
                    "weekly_learner",
                    "monthly_learner",
                ):
                    matched = True
                elif event_type == "AI_SPEAKING_COMPLETED" and m.template_key in (
                    "daily_speaking_practice",
                    "weekly_speaking_master",
                    "monthly_speaking_journey",
                ):
                    matched = True
                elif event_type == "PRONUNCIATION_SCORED" and m.template_key in (
                    "daily_perfect_pronunciation",
                    "weekly_pronunciation_expert",
                    "monthly_pronunciation_champion",
                ):
                    score = float(payload.get("score", 0) or 0)
                    if score >= 80.0:
                        matched = True
                elif event_type == "REVIEW_COMPLETED" and m.template_key == "daily_review_practice":
                    matched = True
                elif event_type in learning_activity_events and m.template_key in (
                    "daily_keep_learning",
                    "weekly_lesson_collector",
                    "monthly_lesson_explorer",
                ):
                    matched = True
                elif event_type in learning_activity_events and m.template_key in (
                    "weekly_consistent_learner",
                    "monthly_dedicated_student",
                ):
                    # Distinct learning days: deduplicate by today's local date!
                    matched = True
                    eff_ref = f"active_day_{today_key}"

                if not matched:
                    continue

                idem_key = f"{user.id}:{m.period_key}:{m.template_key}:{event_type}:{eff_ref}"
                existing_evt = (
                    await db.execute(
                        select(MissionEvent).where(MissionEvent.idempotency_key == idem_key)
                    )
                ).scalars().first()
                if existing_evt:
                    continue

                db.add(
                    MissionEvent(
                        user_id=user.id,
                        event_type=event_type,
                        event_reference_id=str(eff_ref),
                        idempotency_key=idem_key,
                        event_payload=json.dumps(payload, ensure_ascii=False),
                    )
                )
                m.current_progress = (m.current_progress or 0) + max(1, increment)
                cls._recompute_status(m)
                updated_missions.append(m.template_key)

            # Recompute meta-missions after updating primary missions
            await cls._sync_derived_progress(user, p_type, local_now, missions, db)

        await db.flush()
        return {"updated_missions": updated_missions}

    @classmethod
    async def get_missions_by_period(
        cls,
        user_id: int,
        period_type: str,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        templates = await cls.ensure_templates_seeded(db)
        period, missions, end_label, seconds_remaining = await cls.ensure_period_missions(
            user, period_type, db, now_utc=now_utc
        )
        await db.commit()

        items = []
        completed_count = 0
        for m in missions:
            t = templates.get(m.template_key)
            target = max(1, m.target_progress or 1)
            prog = min(target, m.current_progress or 0)
            if m.status in ("COMPLETED_UNCLAIMED", "CLAIMED"):
                completed_count += 1
            items.append(
                {
                    "id": m.id,
                    "quest_key": m.template_key,
                    "template_key": m.template_key,
                    "period_type": m.period_type,
                    "period_key": m.period_key,
                    "mission_type": t.mission_type if t else "general",
                    "title": t.title if t else m.template_key,
                    "description": t.description if t else "",
                    "icon": t.icon if t else "sparkles",
                    "unit": t.unit if t else "",
                    "progress_value": prog,
                    "current_progress": prog,
                    "target_value": target,
                    "target_progress": target,
                    "progress_percent": round((prog / target) * 100),
                    "reward_xp": m.reward_xp,
                    "reward_stars": m.reward_stars,
                    "status": m.status,
                    "claimed_at": m.claimed_at.isoformat() if m.claimed_at else None,
                }
            )

        all_completed = len(missions) > 0 and completed_count == len(missions)
        bonus_cfg = PERIOD_BONUS_CONFIG[period_type]
        claimable_missions = sum(1 for it in items if it["status"] == "COMPLETED_UNCLAIMED")
        bonus_claimable = 1 if (all_completed and not period.completion_bonus_claimed and (period.completion_bonus_xp or 0) > 0) else 0
        claimable_count = claimable_missions + bonus_claimable

        return {
            "user_id": user.id,
            "period_type": period_type,
            "period_key": period.period_key,
            "period_end_label": end_label,
            "seconds_remaining": seconds_remaining,
            "timezone": period.timezone,
            "daily_minutes_goal": user.daily_minutes or 10,
            "streak_days": user.streak_days or 0,
            "total_xp": user.total_xp or 0,
            "available_xp": user.available_xp if user.available_xp is not None else (user.total_xp or 0),
            "total_stars": user.total_stars or 0,
            "level": user.level or 1,
            "completed_count": completed_count,
            "total_count": len(missions),
            "claimable_count": claimable_count,
            "period_bonus": {
                "title": bonus_cfg["title"],
                "description": bonus_cfg["description"],
                "reward_xp": period.completion_bonus_xp,
                "reward_stars": period.completion_bonus_stars,
                "eligible": all_completed,
                "claimed": period.completion_bonus_claimed,
            },
            "missions": items,
            "quests": items,  # Backward compatibility alias
        }

    @classmethod
    async def get_overview_payload(
        cls,
        user_id: int,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        daily = await cls.get_missions_by_period(user_id, "daily", db, now_utc=now_utc)
        weekly = await cls.get_missions_by_period(user_id, "weekly", db, now_utc=now_utc)
        monthly = await cls.get_missions_by_period(user_id, "monthly", db, now_utc=now_utc)
        total_claimable = (
            int(daily.get("claimable_count", 0))
            + int(weekly.get("claimable_count", 0))
            + int(monthly.get("claimable_count", 0))
        )

        return {
            "user_id": daily["user_id"],
            "timezone": daily["timezone"],
            "daily_minutes_goal": daily["daily_minutes_goal"],
            "streak_days": daily["streak_days"],
            "total_xp": daily["total_xp"],
            "available_xp": daily["available_xp"],
            "total_stars": daily["total_stars"],
            "level": daily["level"],
            "claimable_count": total_claimable,
            "summary": {
                "daily": {
                    "completed": daily["completed_count"],
                    "total": daily["total_count"],
                    "period_key": daily["period_key"],
                    "seconds_remaining": daily["seconds_remaining"],
                    "period_end_label": daily["period_end_label"],
                },
                "weekly": {
                    "completed": weekly["completed_count"],
                    "total": weekly["total_count"],
                    "period_key": weekly["period_key"],
                    "seconds_remaining": weekly["seconds_remaining"],
                    "period_end_label": weekly["period_end_label"],
                },
                "monthly": {
                    "completed": monthly["completed_count"],
                    "total": monthly["total_count"],
                    "period_key": monthly["period_key"],
                    "seconds_remaining": monthly["seconds_remaining"],
                    "period_end_label": monthly["period_end_label"],
                },
            },
            "daily": daily,
            "weekly": weekly,
            "monthly": monthly,
        }

    @classmethod
    async def claim_mission_reward(
        cls,
        user_id: int,
        template_key: str,
        db: AsyncSession,
        period_key: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        templates = await cls.ensure_templates_seeded(db)
        tmpl = templates.get(template_key)
        if not tmpl:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhiệm vụ")

        period, missions, _, _ = await cls.ensure_period_missions(
            user, tmpl.period_type, db, now_utc=now_utc
        )
        target_period_key = period_key or period.period_key
        mission = next(
            (m for m in missions if m.template_key == template_key and m.period_key == target_period_key),
            None,
        )
        if not mission:
            raise HTTPException(status_code=404, detail="Nhiệm vụ không tồn tại hoặc đã hết hạn")

        if mission.status == "CLAIMED":
            return {
                "already_claimed": True,
                "quest_key": template_key,
                "period_key": mission.period_key,
                "xp_awarded": 0,
                "stars_awarded": 0,
                "total_xp": user.total_xp,
                "available_xp": user.available_xp,
                "total_stars": user.total_stars,
                "level": user.level,
                "message": "Phần thưởng nhiệm vụ này đã được nhận rồi!",
            }

        if mission.status == "EXPIRED":
            raise HTTPException(status_code=400, detail="Nhiệm vụ đã hết hạn.")

        if mission.status != "COMPLETED_UNCLAIMED":
            raise HTTPException(status_code=400, detail="Nhiệm vụ chưa hoàn thành để nhận thưởng.")

        idem_key = f"mission_claim_{user_id}_{mission.period_key}_{template_key}"
        existing_claim = (
            await db.execute(
                select(MissionRewardClaim).where(MissionRewardClaim.idempotency_key == idem_key)
            )
        ).scalars().first()

        xp_awarded = 0
        stars_awarded = 0
        if not existing_claim:
            raw_xp = int(mission.reward_xp or 0)
            stars_awarded = int(mission.reward_stars or 0)
            tx_id = f"mission_{user_id}_{mission.period_key}_{template_key}"
            xp_awarded, already_credited = await GamificationService.award_xp_atomic(
                user=user,
                amount=raw_xp,
                xp_type=f"{mission.period_type}_mission",
                activity_id=f"mission_{template_key}_{mission.period_key}",
                transaction_id=tx_id,
                db=db,
            )
            if not already_credited and stars_awarded > 0:
                user.total_stars = (user.total_stars or 0) + stars_awarded

            if mission.reward_item_id:
                inv_exists = (
                    await db.execute(
                        select(UserInventory).where(
                            UserInventory.user_id == user.id,
                            UserInventory.item_id == mission.reward_item_id,
                        )
                    )
                ).scalars().first()
                if not inv_exists:
                    db.add(
                        UserInventory(
                            user_id=user.id,
                            item_id=mission.reward_item_id,
                            is_equipped=False,
                        )
                    )

            db.add(
                MissionRewardClaim(
                    user_id=user.id,
                    mission_id=mission.id,
                    period_id=mission.period_id,
                    claim_type="mission",
                    template_key=template_key,
                    period_type=mission.period_type,
                    reward_xp=xp_awarded,
                    reward_stars=stars_awarded,
                    reward_item_id=mission.reward_item_id,
                    transaction_id=tx_id,
                    idempotency_key=idem_key,
                )
            )

        mission.status = "CLAIMED"
        mission.claimed_at = datetime.utcnow()

        # Recompute meta-missions in case claiming/completing affects meta status
        local_now, _ = get_user_local_now(user, now_utc=now_utc)
        await cls._sync_derived_progress(user, mission.period_type, local_now, missions, db)
        await db.commit()

        parts = []
        if xp_awarded > 0:
            parts.append(f"+{xp_awarded} XP")
        if stars_awarded > 0:
            parts.append(f"+{stars_awarded} Stars")

        return {
            "already_claimed": False,
            "quest_key": template_key,
            "period_type": mission.period_type,
            "period_key": mission.period_key,
            "xp_awarded": xp_awarded,
            "stars_awarded": stars_awarded,
            "total_xp": user.total_xp,
            "available_xp": user.available_xp,
            "total_stars": user.total_stars,
            "level": user.level,
            "message": f"Nhận thành công {' & '.join(parts) if parts else 'phần thưởng'}!",
        }

    @classmethod
    async def claim_period_bonus(
        cls,
        user_id: int,
        period_type: str,
        db: AsyncSession,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        if period_type not in ("daily", "weekly", "monthly"):
            raise HTTPException(status_code=400, detail="Loại chu kỳ không hợp lệ")

        user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
        if not user:
            raise HTTPException(status_code=404, detail="Không tìm thấy người dùng")

        period, missions, _, _ = await cls.ensure_period_missions(
            user, period_type, db, now_utc=now_utc
        )

        if period.completion_bonus_claimed:
            return {
                "already_claimed": True,
                "period_type": period_type,
                "period_key": period.period_key,
                "xp_awarded": 0,
                "stars_awarded": 0,
                "total_xp": user.total_xp,
                "available_xp": user.available_xp,
                "total_stars": user.total_stars,
                "level": user.level,
                "message": "Phần thưởng hoàn thành chu kỳ đã được nhận!",
            }

        all_done = len(missions) > 0 and all(
            m.status in ("COMPLETED_UNCLAIMED", "CLAIMED") for m in missions
        )
        if not all_done:
            raise HTTPException(
                status_code=400,
                detail="Bạn cần hoàn thành tất cả nhiệm vụ trong chu kỳ trước khi nhận thưởng lớn!",
            )

        idem_key = f"period_bonus_{user_id}_{period_type}_{period.period_key}"
        existing_claim = (
            await db.execute(
                select(MissionRewardClaim).where(MissionRewardClaim.idempotency_key == idem_key)
            )
        ).scalars().first()

        xp_awarded = 0
        stars_awarded = 0
        if not existing_claim:
            raw_xp = int(period.completion_bonus_xp or 0)
            stars_awarded = int(period.completion_bonus_stars or 0)
            tx_id = f"period_bonus_{user_id}_{period_type}_{period.period_key}"
            xp_awarded, already_credited = await GamificationService.award_xp_atomic(
                user=user,
                amount=raw_xp,
                xp_type=f"{period_type}_completion_bonus",
                activity_id=f"period_bonus_{period_type}_{period.period_key}",
                transaction_id=tx_id,
                db=db,
            )
            if not already_credited and stars_awarded > 0:
                user.total_stars = (user.total_stars or 0) + stars_awarded

            db.add(
                MissionRewardClaim(
                    user_id=user.id,
                    mission_id=None,
                    period_id=period.id,
                    claim_type="period_bonus",
                    template_key=f"{period_type}_complete_bonus",
                    period_type=period_type,
                    reward_xp=xp_awarded,
                    reward_stars=stars_awarded,
                    transaction_id=tx_id,
                    idempotency_key=idem_key,
                )
            )

        period.completion_bonus_claimed = True
        period.completed_at = datetime.utcnow()
        await db.commit()

        bonus_cfg = PERIOD_BONUS_CONFIG[period_type]
        return {
            "already_claimed": False,
            "title": bonus_cfg["title"],
            "period_type": period_type,
            "period_key": period.period_key,
            "xp_awarded": xp_awarded,
            "stars_awarded": stars_awarded,
            "total_xp": user.total_xp,
            "available_xp": user.available_xp,
            "total_stars": user.total_stars,
            "level": user.level,
            "message": f"{bonus_cfg['title']}! +{xp_awarded} XP"
            + (f" & +{stars_awarded} Stars" if stars_awarded > 0 else ""),
        }

    @classmethod
    async def get_mission_history(
        cls,
        user_id: int,
        period_type: str = "all",
        limit: int = 50,
        db: AsyncSession = None,
    ) -> Dict[str, Any]:
        templates = await cls.ensure_templates_seeded(db)
        query = select(MissionRewardClaim).where(MissionRewardClaim.user_id == user_id)
        if period_type in ("daily", "weekly", "monthly"):
            query = query.where(MissionRewardClaim.period_type == period_type)
        query = query.order_by(MissionRewardClaim.claimed_at.desc()).limit(max(1, min(limit, 200)))

        claims = (await db.execute(query)).scalars().all()
        items = []
        for c in claims:
            if c.claim_type == "period_bonus":
                cfg = PERIOD_BONUS_CONFIG.get(c.period_type, {})
                title = cfg.get("title", c.template_key)
            else:
                tmpl = templates.get(c.template_key)
                title = tmpl.title if tmpl else c.template_key
            items.append(
                {
                    "id": c.id,
                    "claim_type": c.claim_type,
                    "template_key": c.template_key,
                    "title": title,
                    "period_type": c.period_type,
                    "reward_xp": c.reward_xp,
                    "reward_stars": c.reward_stars,
                    "claimed_at": c.claimed_at.isoformat() if c.claimed_at else None,
                }
            )
        return {"user_id": user_id, "period_type": period_type, "history": items}
