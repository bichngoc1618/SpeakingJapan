import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.gamification import complete_lesson_video
from app.core.database import Base
from app.models.models import (
    JourneyNode,
    Stage,
    SubtitleSentence,
    User,
    UserNodeProgress,
    VideoLesson,
)
from app.schemas.schemas import CompleteLessonRequest, SentencePracticeResult
from app.services.ai_speaking_service import AISpeakingService
from app.services.quest_service import QuestService


class TestQuestsAndStreak(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._ai_patcher = patch.object(AISpeakingService, "_call_ai_json", new=AsyncMock(return_value=None))
        self._ai_patcher.start()
        self.engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            echo=False,
            poolclass=StaticPool,
        )
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.SessionLocal = async_sessionmaker(
            bind=self.engine, class_=AsyncSession, expire_on_commit=False
        )

    async def asyncTearDown(self):
        self._ai_patcher.stop()
        await self.engine.dispose()

    async def test_01_quests_checkin_study_goal_and_antifarm(self):
        async with self.SessionLocal() as db:
            db.add(
                User(
                    id=1,
                    username="tester",
                    email="q@example.com",
                    hashed_password="h",
                    total_xp=0,
                    available_xp=0,
                    total_stars=0,
                    streak_days=5,
                    daily_minutes=15,
                    last_active_date="2026-11-26",
                    last_streak_video_date="2026-11-26",
                )
            )
            await db.commit()

            # 1. Checkin once -> +10 XP; checkin twice -> 0 XP, already_checked_in=True, streak unchanged
            c1 = await QuestService.daily_checkin(user_id=1, db=db)
            self.assertFalse(c1["already_checked_in"])
            self.assertEqual(c1["xp_awarded"], 10)
            c2 = await QuestService.daily_checkin(user_id=1, db=db)
            self.assertTrue(c2["already_checked_in"])
            self.assertEqual(c2["xp_awarded"], 0)
            user = (await db.execute(select(User).where(User.id == 1))).scalars().first()
            self.assertEqual(user.streak_days, 5)  # Checkin never inflates video Streak

            # 2. Study time goal links to onboarding daily_minutes (15) and updates dynamically when changed (20)
            q_init = await QuestService.get_daily_quests_payload(user_id=1, db=db)
            study_q = next(q for q in q_init["quests"] if q["quest_key"] == "study_time")
            self.assertEqual(study_q["target_value"], 15)

            # Simulate 15 active minutes via heartbeats (spaced >= 6s apart)
            base_time = datetime(2026, 11, 27, 7, 0, 0, tzinfo=timezone.utc)
            for i in range(15):
                await QuestService.record_study_heartbeat(
                    user_id=1, delta_seconds=60, db=db, now_utc=base_time + timedelta(minutes=i)
                )
            q_after = await QuestService.get_daily_quests_payload(user_id=1, db=db, now_utc=base_time + timedelta(minutes=15))
            study_q2 = next(q for q in q_after["quests"] if q["quest_key"] == "study_time")
            self.assertEqual(study_q2["progress_value"], 15)
            self.assertEqual(study_q2["status"], "COMPLETED_UNCLAIMED")

            # Change goal in settings to 20 -> quest updates immediately to 15/20 IN_PROGRESS
            user.daily_minutes = 20
            await db.commit()
            q_changed = await QuestService.get_daily_quests_payload(user_id=1, db=db, now_utc=base_time + timedelta(minutes=15))
            study_q3 = next(q for q in q_changed["quests"] if q["quest_key"] == "study_time")
            self.assertEqual(study_q3["target_value"], 20)
            self.assertEqual(study_q3["status"], "IN_PROGRESS")

    async def test_02_streak_flame_burst_and_video_replay_protection(self):
        async with self.SessionLocal() as db:
            # Set yesterday's date in Asia/Ho_Chi_Minh so completing today's first video increments 5 -> 6
            today_hcm = datetime.now(timezone(timedelta(hours=7))).date()
            yesterday_str = (today_hcm - timedelta(days=1)).strftime("%Y-%m-%d")

            db.add(
                User(
                    id=1,
                    username="streak_tester",
                    email="s@example.com",
                    hashed_password="h",
                    total_xp=0,
                    available_xp=0,
                    total_stars=0,
                    streak_days=5,
                    daily_minutes=10,
                    last_active_date=yesterday_str,
                    last_streak_video_date=yesterday_str,
                )
            )
            db.add(Stage(id=1, order_index=1, title="Chương 1"))
            db.add_all([
                JourneyNode(id=1, stage_id=1, order_index=1, title="Ải 1.1", node_type="VIDEO_SHADOWING"),
                JourneyNode(id=2, stage_id=1, order_index=2, title="Ải 1.2", node_type="VIDEO_SHADOWING"),
                JourneyNode(id=3, stage_id=1, order_index=3, title="Ải 1.3 (Đã học từ trước)", node_type="VIDEO_SHADOWING"),
            ])
            db.add_all([
                VideoLesson(id=1, node_id=1, stage_id=1, title="Video 1", video_url="v1.mp4"),
                VideoLesson(id=2, node_id=2, stage_id=1, title="Video 2", video_url="v2.mp4"),
                VideoLesson(id=3, node_id=3, stage_id=1, title="Video 3", video_url="v3.mp4"),
            ])
            for lid in (1, 2, 3):
                for idx in range(1, 6):
                    db.add(SubtitleSentence(id=lid * 10 + idx, lesson_id=lid, order_index=idx, start_time=0, end_time=2, japanese_text=f"文{lid}-{idx}", vietnamese_text=f"Câu {lid}-{idx}"))
            # Node 3 was already completed previously
            db.add(UserNodeProgress(user_id=1, node_id=3, is_unlocked=True, is_completed=True, stars_earned=2, high_score=4.0))
            await db.commit()

            # 1. Replaying old Video 3 does NOT trigger Streak or complete_video quest
            old_res = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=3,
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=30 + i, best_accuracy=80.0) for i in range(1, 6)],
                ),
                db=db,
            )
            self.assertFalse(old_res.streak_result.streak_increased)
            self.assertFalse(old_res.streak_result.should_play_animation)
            self.assertEqual(old_res.streak_result.current_streak, 5)

            # 2. Completing first NEW Video 1 today triggers Streak 5 -> 6 and should_play_animation=True
            res1 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=1,
                    user_id=1,
                    idempotency_key="vid1_once",
                    results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=90.0) for i in range(1, 6)],
                ),
                db=db,
            )
            self.assertTrue(res1.streak_result.streak_increased)
            self.assertEqual(res1.streak_result.previous_streak, 5)
            self.assertEqual(res1.streak_result.current_streak, 6)
            self.assertTrue(res1.streak_result.should_play_animation)

            # 3. Resending same request with same idempotency_key -> no double XP, no animation
            dup_res = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=1,
                    user_id=1,
                    idempotency_key="vid1_once",
                    results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=90.0) for i in range(1, 6)],
                ),
                db=db,
            )
            self.assertFalse(dup_res.streak_result.should_play_animation)
            self.assertEqual(dup_res.delta_xp_awarded, 0)

            # 4. Completing second NEW Video 2 on the same day -> Streak stays 6, no animation
            res2 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=2,
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=20 + i, best_accuracy=90.0) for i in range(1, 6)],
                ),
                db=db,
            )
            self.assertFalse(res2.streak_result.streak_increased)
            self.assertFalse(res2.streak_result.should_play_animation)
            self.assertEqual(res2.streak_result.current_streak, 6)

            # 5. Check Quests: complete_video (1/1) & pronunciation_5 (5/5) are COMPLETED_UNCLAIMED; claim once -> no double XP
            quests = await QuestService.get_daily_quests_payload(user_id=1, db=db)
            q_map = {q["quest_key"]: q for q in quests["quests"]}
            self.assertEqual(q_map["complete_video"]["status"], "COMPLETED_UNCLAIMED")
            self.assertEqual(q_map["pronunciation_5"]["status"], "COMPLETED_UNCLAIMED")

            claim1 = await QuestService.claim_quest_reward(user_id=1, quest_key="complete_video", db=db)
            self.assertEqual(claim1["xp_awarded"], 20)
            claim2 = await QuestService.claim_quest_reward(user_id=1, quest_key="complete_video", db=db)
            self.assertTrue(claim2["already_claimed"])
            self.assertEqual(claim2["xp_awarded"], 0)


if __name__ == "__main__":
    unittest.main()
