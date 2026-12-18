import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base  # noqa: E402
from app.models.models import User  # noqa: E402
from app.services.mission_service import MissionService  # noqa: E402
from app.services.quest_service import QuestService  # noqa: E402


async def run_tests():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with SessionLocal() as db:
        # Create test user with 15-min onboarding goal
        user = User(
            id=1,
            username="test_boru",
            email="test@boru.jp",
            hashed_password="hash",
            daily_minutes=15,
            streak_days=0,
            total_xp=0,
            available_xp=0,
            total_stars=0,
            level=1,
            timezone="Asia/Ho_Chi_Minh",
        )
        db.add(user)
        await db.commit()

        day1 = datetime(2026, 11, 28, 3, 0, 0, tzinfo=timezone.utc)  # 10:00 ICT Saturday

        # 1. Overview creates Daily (7), Weekly (8), Monthly (10)
        overview = await MissionService.get_overview_payload(1, db, now_utc=day1)
        assert overview["summary"]["daily"]["total"] == 7, f"Expected 7 daily, got {overview['summary']['daily']['total']}"
        assert overview["summary"]["weekly"]["total"] == 8, f"Expected 8 weekly, got {overview['summary']['weekly']['total']}"
        assert overview["summary"]["monthly"]["total"] == 10, f"Expected 10 monthly, got {overview['summary']['monthly']['total']}"

        # Verify Daily Study Goal uses user's onboarding goal (15 min)
        study_goal_m = next(m for m in overview["daily"]["missions"] if m["template_key"] == "daily_study_goal")
        assert study_goal_m["target_value"] == 15

        # 2. Daily Check-in: +5 XP, Streak MUST NOT increase!
        checkin_res = await QuestService.daily_checkin(1, db, now_utc=day1)
        assert checkin_res["xp_awarded"] == 5
        await db.refresh(user)
        assert user.streak_days == 0, "Check-in must NOT increase Streak!"
        assert user.total_xp == 5

        # Duplicate check-in gives 0 XP
        checkin_dup = await QuestService.daily_checkin(1, db, now_utc=day1)
        assert checkin_dup["already_checked_in"] is True
        assert checkin_dup["xp_awarded"] == 0

        # 3. Video Lesson completion + Streak + Pronunciation >= 80% + Anti-duplicate
        streak_res = QuestService.evaluate_video_streak(user, is_first_completion=True, now_utc=day1)
        assert streak_res["streak_increased"] is True
        assert user.streak_days == 1

        await MissionService.emit_event(user, "VIDEO_LESSON_COMPLETED", "node_1", db, now_utc=day1)
        await MissionService.emit_event(user, "PRONUNCIATION_SCORED", "node_1", db, payload={"score": 88.0}, now_utc=day1)
        # Duplicate emit for same node_1 must NOT double count!
        await MissionService.emit_event(user, "VIDEO_LESSON_COMPLETED", "node_1", db, now_utc=day1)
        await db.commit()

        ov2 = await MissionService.get_overview_payload(1, db, now_utc=day1)
        d_first = next(m for m in ov2["daily"]["missions"] if m["template_key"] == "daily_first_lesson")
        w_learn = next(m for m in ov2["weekly"]["missions"] if m["template_key"] == "weekly_learner")
        m_learn = next(m for m in ov2["monthly"]["missions"] if m["template_key"] == "monthly_learner")
        assert d_first["progress_value"] == 1 and d_first["status"] == "COMPLETED_UNCLAIMED"
        assert w_learn["progress_value"] == 1
        assert m_learn["progress_value"] == 1

        # Claim daily_first_lesson (+15 XP) -> total_xp = 20
        claim1 = await MissionService.claim_mission_reward(1, "daily_first_lesson", db, now_utc=day1)
        assert claim1["xp_awarded"] == 15
        assert claim1["total_xp"] == 20
        # Claiming twice is idempotent
        claim1_dup = await MissionService.claim_mission_reward(1, "daily_first_lesson", db, now_utc=day1)
        assert claim1_dup["already_claimed"] is True
        assert claim1_dup["xp_awarded"] == 0

        # 4. Study Heartbeat (900 seconds = 15 minutes)
        await QuestService.record_study_heartbeat(1, 60, db, now_utc=day1)
        # Simulate 15 mins accumulated in UserStudyTimeLog
        from sqlalchemy import select
        from app.models.models import UserStudyTimeLog
        log = (await db.execute(select(UserStudyTimeLog).where(UserStudyTimeLog.user_id == 1))).scalars().first()
        log.active_seconds = 15 * 60
        await db.commit()

        ov3 = await MissionService.get_overview_payload(1, db, now_utc=day1)
        study_goal_after = next(m for m in ov3["daily"]["missions"] if m["template_key"] == "daily_study_goal")
        assert study_goal_after["progress_value"] == 15
        assert study_goal_after["status"] == "COMPLETED_UNCLAIMED"

        # 5. Period Reset (Next Day -> Daily resets & old unfinished expire; Weekly remains same week; Next Monday -> Weekly resets)
        day2 = day1 + timedelta(days=1)  # Sunday
        ov_day2 = await MissionService.get_overview_payload(1, db, now_utc=day2)
        assert ov_day2["summary"]["daily"]["period_key"] == "2026-11-29"
        assert ov_day2["summary"]["daily"]["completed"] == 0  # Fresh daily missions
        assert ov_day2["summary"]["weekly"]["period_key"] == ov3["summary"]["weekly"]["period_key"]  # Still same week

        next_monday = day1 + timedelta(days=2)  # Monday next week
        ov_mon = await MissionService.get_overview_payload(1, db, now_utc=next_monday)
        assert ov_mon["summary"]["weekly"]["period_key"] != ov3["summary"]["weekly"]["period_key"]

        # 6. History preserves claimed rewards
        hist = await MissionService.get_mission_history(1, "all", 50, db)
        assert len(hist["history"]) == 2  # daily_checkin + daily_first_lesson

    await engine.dispose()
    print("ALL_MISSION_TESTS_PASSED")


if __name__ == "__main__":
    asyncio.run(run_tests())
