import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.gamification import complete_lesson_video
from app.api.journey import get_chapter_boss_summary, get_journey_map
from app.api.lessons import get_lesson_by_node
from app.core.database import Base
from app.models.models import (
    JourneyNode,
    LuckyRewardLog,
    Stage,
    SubtitleSentence,
    User,
    UserNodeProgress,
    VideoLesson,
    XPLedger,
)
from app.schemas.schemas import CompleteLessonRequest, SentencePracticeResult
from app.services.ai_speaking_service import AISpeakingService
from app.services.journey_builder_service import JourneyBuilderService
from app.services.sentence_normalizer import normalize_lesson_sentences


class TestJourneyFixes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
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
        await self.engine.dispose()

    def test_01_unison_merging_and_conflict_safety(self):
        # Unison sample: 4.1, 4.2, 4.3 same meaning + 5.1 + 6.1, 6.2 same meaning -> 3 groups
        sample = [
            SimpleNamespace(id=1, order_index=1, japanese_text="こんにちは！", sample_audio_url="/static/v/audio_4.1.mp3"),
            SimpleNamespace(id=2, order_index=2, japanese_text="こんにちは！", sample_audio_url="/static/v/audio_4.2.mp3"),
            SimpleNamespace(id=3, order_index=3, japanese_text="こんにちは！", sample_audio_url="/static/v/audio_4.3.mp3"),
            SimpleNamespace(id=4, order_index=4, japanese_text="はじめまして。", sample_audio_url="/static/v/audio_5.1.mp3"),
            SimpleNamespace(id=5, order_index=5, japanese_text="よろしくお願いします。", sample_audio_url="/static/v/audio_6.1.mp3"),
            SimpleNamespace(id=6, order_index=6, japanese_text="宜しくお願いします。", sample_audio_url="/static/v/audio_6.2.mp3"),
        ]
        norm = normalize_lesson_sentences(sample)
        self.assertEqual(len(norm), 3)
        self.assertTrue(norm[0]["is_unison_group"])
        self.assertEqual(norm[0]["variant_sentence_ids"], [1, 2, 3])
        self.assertFalse(norm[1]["is_unison_group"])
        self.assertTrue(norm[2]["is_unison_group"])
        self.assertEqual(norm[2]["variant_sentence_ids"], [5, 6])

        # Conflict check: same main index 4.1 vs 4.2 but different content -> MUST NOT merge
        conflict = [
            SimpleNamespace(id=10, order_index=1, japanese_text="こんにちは！", sample_audio_url="/static/v/audio_4.1.mp3"),
            SimpleNamespace(id=11, order_index=2, japanese_text="さようなら！", sample_audio_url="/static/v/audio_4.2.mp3"),
        ]
        norm_conflict = normalize_lesson_sentences(conflict)
        self.assertEqual(len(norm_conflict), 2)
        self.assertTrue(all(item["unison_conflict"] for item in norm_conflict))

    async def test_02_lesson_1_7_full_sentences_and_best_result_xp_stars(self):
        async with self.SessionLocal() as db:
            db.add(User(id=1, username="tester", email="t@example.com", hashed_password="h", total_xp=0, available_xp=0, total_stars=0))
            db.add(Stage(id=1, order_index=1, title="Chương 1", description="Test"))

            # Seed 6 lessons: Lesson 2 has 4 unison variants (4.1..4.4 -> 1 group -> 4 total), Lesson 6 (Cảm ơn) has 7 sentences
            counts_and_unison = [
                ("Chào hỏi", 2, False),
                ("Giới thiệu tên", 4, True),  # 3 normal + 4 unison variants = 7 raw -> 4 normalized
                ("Hỏi quê quán", 7, False),
                ("Rủ rê", 6, False),
                ("Làm quen", 11, False),
                ("Cảm ơn", 7, False),
            ]
            for idx, (title, norm_cnt, has_unison) in enumerate(counts_and_unison, start=1):
                vl = VideoLesson(id=idx, stage_id=1, title=title, video_url=f"v{idx}.mp4")
                db.add(vl)
                await db.flush()
                if not has_unison:
                    for s_i in range(1, norm_cnt + 1):
                        db.add(SubtitleSentence(lesson_id=vl.id, order_index=s_i, start_time=0, end_time=2, japanese_text=f"文{idx}-{s_i}", vietnamese_text=f"Câu {idx}-{s_i}", sample_audio_url=f"/static/v{idx}/audio_{s_i}.mp3"))
                else:
                    for s_i in range(1, 4):
                        db.add(SubtitleSentence(lesson_id=vl.id, order_index=s_i, start_time=0, end_time=2, japanese_text=f"文2-{s_i}", vietnamese_text=f"Câu 2-{s_i}", sample_audio_url=f"/static/v2/audio_{s_i}.mp3"))
                    for sub_i, txt in enumerate(["宜しくお願いします。", "よろしくお願いしまーす。", "よろしくお願いします。", "よろしくお願いいたします。"], start=1):
                        db.add(SubtitleSentence(lesson_id=vl.id, order_index=3 + sub_i, start_time=0, end_time=2, japanese_text=txt, vietnamese_text="Rất mong được giúp đỡ", sample_audio_url=f"/static/v2/audio_4.{sub_i}.mp3"))
            await db.commit()

            sync_res = await JourneyBuilderService.sync_chapter_journey(db, stage_id=1, video_dir="nonexistent_dir", sentence_threshold=35)
            # Total normalized sentences: 2 + 4 + 7 + 6 + 11 + 7 = 37 (no split on 7-sentence Cảm ơn!)
            self.assertEqual(sync_res["total_sentences"], 37)
            cam_on_node = next(n for n in sync_res["nodes"] if "Cảm ơn" in n["title"])
            self.assertEqual(cam_on_node["sentence_count"], 7)

            # Verify GET /lessons/by-node returns ALL 7 sentences for Cảm ơn and 4 normalized for Giới thiệu tên
            cam_on_out = await get_lesson_by_node(cam_on_node["id"], user_id=1, db=db)
            self.assertEqual(len(cam_on_out.sentences), 7)

            intro_node = next(n for n in sync_res["nodes"] if "Giới thiệu tên" in n["title"])
            intro_out = await get_lesson_by_node(intro_node["id"], user_id=1, db=db)
            self.assertEqual(len(intro_out.sentences), 4)

            # Test Best-Result XP & Stars on replay (Test 3 & Test 4)
            # Run 1: 60% avg -> 1 star, sentence_xp = round(4 * 0.6) = 2 XP, total = 2 XP
            res1 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=intro_node["id"],
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=s.id, best_accuracy=60.0) for s in intro_out.sentences],
                ),
                db=db,
            )
            self.assertEqual(res1.stars_earned, 1)
            self.assertEqual(res1.delta_xp_awarded, 2)
            user = (await db.execute(select(User).where(User.id == 1))).scalars().first()
            self.assertEqual(user.total_stars, 1)
            self.assertEqual(user.total_xp, 2)

            # Run 2: 75% avg -> 2 stars, 3 XP (+1 star, +1 XP delta)
            res2 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=intro_node["id"],
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=s.id, best_accuracy=75.0) for s in intro_out.sentences],
                ),
                db=db,
            )
            self.assertEqual(res2.stars_earned, 2)
            self.assertEqual(res2.delta_xp_awarded, 1)
            await db.refresh(user)
            self.assertEqual(user.total_stars, 2)
            self.assertEqual(user.total_xp, 3)

            # Run 3: 90% avg -> 3 stars, 4 + 5 = 9 XP (+1 star, +6 XP delta)
            res3 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=intro_node["id"],
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=s.id, best_accuracy=90.0) for s in intro_out.sentences],
                ),
                db=db,
            )
            self.assertEqual(res3.stars_earned, 3)
            self.assertEqual(res3.delta_xp_awarded, 6)
            await db.refresh(user)
            self.assertEqual(user.total_stars, 3)
            self.assertEqual(user.total_xp, 9)

            # Run 4 (lower: 50% -> 1 star) & Run 5 (equal: 90% -> 3 stars): ZERO extra XP or stars!
            res4 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=intro_node["id"],
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=s.id, best_accuracy=50.0) for s in intro_out.sentences],
                ),
                db=db,
            )
            self.assertEqual(res4.delta_xp_awarded, 0)
            res5 = await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=intro_node["id"],
                    user_id=1,
                    results=[SentencePracticeResult(sentence_id=s.id, best_accuracy=90.0) for s in intro_out.sentences],
                ),
                db=db,
            )
            self.assertEqual(res5.delta_xp_awarded, 0)
            await db.refresh(user)
            self.assertEqual(user.total_stars, 3)
            self.assertEqual(user.total_xp, 9)

            # Lucky Node one-time claim & journey map sync check (Test 5 & Test 7)
            lucky_node = next(n for n in sync_res["nodes"] if n["node_type"] == "LUCKY")
            c1 = await JourneyBuilderService.claim_lucky_node(lucky_node["id"], user_id=1, db=db)
            self.assertFalse(c1["already_claimed"])
            xp_after_lucky = user.total_xp

            c2 = await JourneyBuilderService.claim_lucky_node(lucky_node["id"], user_id=1, db=db)
            self.assertTrue(c2["already_claimed"])
            await db.refresh(user)
            self.assertEqual(user.total_xp, xp_after_lucky)

            # Verify Journey Map exposes lucky_claimed=True for Web & Mobile sync
            jmap = await get_journey_map(user_id=1, db=db)
            lucky_out = next(n for n in jmap.stages[0].nodes if n.id == lucky_node["id"])
            self.assertTrue(lucky_out.lucky_claimed)
            self.assertIsNotNone(lucky_out.lucky_reward_title)


if __name__ == "__main__":
    unittest.main()
