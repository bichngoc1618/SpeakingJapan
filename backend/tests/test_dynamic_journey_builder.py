import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.models import (
    JourneyNode,
    ShopItem,
    Stage,
    SubtitleSentence,
    User,
    UserNodeProgress,
    VideoLesson,
)
from app.services.journey_builder_service import (
    JourneyBuilderService,
    generate_journey_plan,
    scan_video_directory,
)


class TestDynamicJourneyBuilder(unittest.IsolatedAsyncioTestCase):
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

    def test_01_scan_real_video_folder(self):
        video_dir = r"D:\ĐỒ ÁN TỐT NGHIỆP\video"
        if not os.path.exists(video_dir):
            self.skipTest("Video folder not present in environment")
        scanned = scan_video_directory(video_dir)
        self.assertEqual(len(scanned), 8)
        counts = [item["detected_clip_count"] for item in scanned]
        self.assertEqual(counts, [2, 7, 7, 6, 11, 7, 6, 9])
        self.assertEqual(sum(counts), 55)

    def test_02_35_sentence_checkpoint_splitting_and_carryover(self):
        # Chapter 1 normalized distribution (52 sentences total after 4.1..4.4 unison merge)
        ch1 = [
            {"lesson_id": 1, "title": "Chào hỏi", "sentence_count": 2},
            {"lesson_id": 2, "title": "Giới thiệu tên", "sentence_count": 4},
            {"lesson_id": 3, "title": "Hỏi quê quán", "sentence_count": 7},
            {"lesson_id": 4, "title": "Rủ rê", "sentence_count": 6},
            {"lesson_id": 5, "title": "Làm quen", "sentence_count": 11},
            {"lesson_id": 6, "title": "Cảm ơn", "sentence_count": 7},
            {"lesson_id": 7, "title": "Tạm biệt", "sentence_count": 6},
            {"lesson_id": 8, "title": "Xin lỗi", "sentence_count": 9},
        ]
        plan = generate_journey_plan(ch1, stage_id=1, sentence_threshold=35)
        self.assertEqual(plan["total_sentences"], 52)
        self.assertEqual(plan["ai_speaking_count"], 1)
        self.assertGreaterEqual(plan["lucky_count"], 1)

        vid_sum = sum(n["sentence_count"] for n in plan["nodes"] if n["node_type"] == "VIDEO_SHADOWING")
        self.assertEqual(vid_sum, 52)
        self.assertEqual(plan["nodes"][-1]["node_type"], "CHAPTER_BOSS")
        self.assertEqual(plan["nodes"][-1]["sentence_count"], 52)

        # Single video > 35 (70 sentences -> 2 AI Speaking checkpoints, 0 lost sentences)
        big_plan = generate_journey_plan(
            [{"lesson_id": 10, "title": "Bài Dài", "sentence_count": 70}],
            stage_id=2,
            sentence_threshold=35,
        )
        self.assertEqual(big_plan["ai_speaking_count"], 2)
        self.assertEqual(
            sum(n["sentence_count"] for n in big_plan["nodes"] if n["node_type"] == "VIDEO_SHADOWING"),
            70,
        )

    async def test_03_idempotent_sync_lucky_claim_and_boss_summary(self):
        async with self.SessionLocal() as db:
            db.add(User(id=1, username="tester", email="t@example.com", hashed_password="h", total_xp=0, available_xp=0, total_stars=0))
            db.add(Stage(id=1, order_index=1, title="Chương 1", description="Test"))
            db.add(ShopItem(id=1, code="hat_sakura", name="Mũ Sakura", category="accessory", rarity="rare", price_xp=50, icon="🌸"))

            counts = [2, 7, 7, 6, 11, 7, 6, 9]
            for idx, cnt in enumerate(counts, start=1):
                vl = VideoLesson(id=idx, stage_id=1, title=f"Bài {idx}", video_url=f"v{idx}.mp4")
                db.add(vl)
                await db.flush()
                for s_idx in range(1, cnt + 1):
                    db.add(
                        SubtitleSentence(
                            lesson_id=vl.id,
                            order_index=s_idx,
                            start_time=0.0,
                            end_time=2.0,
                            japanese_text=f"フレーズ {idx}-{s_idx}",
                            vietnamese_text=f"Câu {idx}-{s_idx}",
                        )
                    )
            await db.commit()

            # Sync twice -> node count & IDs remain stable
            s1 = await JourneyBuilderService.sync_chapter_journey(db, stage_id=1, video_dir="nonexistent_dir", sentence_threshold=35)
            # Mark first video node completed
            first_vid = next(n for n in s1["nodes"] if n["node_type"] == "VIDEO_SHADOWING")
            db.add(UserNodeProgress(user_id=1, node_id=first_vid["id"], is_unlocked=True, is_completed=True, stars_earned=3))
            await db.commit()

            s2 = await JourneyBuilderService.sync_chapter_journey(db, stage_id=1, video_dir="nonexistent_dir", sentence_threshold=35)
            self.assertEqual(s1["total_nodes"], s2["total_nodes"])

            # Progress preserved after re-sync
            prog = (await db.execute(select(UserNodeProgress).where(UserNodeProgress.node_id == first_vid["id"]))).scalars().first()
            self.assertTrue(prog.is_completed)

            # Claim Lucky Node idempotently
            lucky = next(n for n in s2["nodes"] if n["node_type"] == "LUCKY")
            claim1 = await JourneyBuilderService.claim_lucky_node(lucky["id"], user_id=1, db=db)
            self.assertFalse(claim1["already_claimed"])
            self.assertGreater(claim1["xp_awarded"], 0)
            claim2 = await JourneyBuilderService.claim_lucky_node(lucky["id"], user_id=1, db=db)
            self.assertTrue(claim2["already_claimed"])

            # Boss summary collects ALL 55 sentences & enforces prerequisites
            from app.api.journey import get_chapter_boss_summary
            boss_info = await get_chapter_boss_summary(stage_id=1, user_id=1, db=db)
            self.assertEqual(boss_info["total_sentences"], 55)
            self.assertFalse(boss_info["is_unlocked"])


if __name__ == "__main__":
    unittest.main()
