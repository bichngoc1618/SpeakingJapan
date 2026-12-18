import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.models import (
    AISpeakingSession,
    JourneyNode,
    Stage,
    SubtitleSentence,
    User,
    UserNodeProgress,
    VideoLesson,
    XPLedger,
)
from app.services.ai_speaking_service import AISpeakingService, EMPTY_STATE_JP
from sqlalchemy import select


class TestAISpeakingQuest(unittest.IsolatedAsyncioTestCase):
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
        await self._seed_fixture()

    async def asyncTearDown(self):
        self._ai_patcher.stop()
        await self.engine.dispose()

    async def _seed_fixture(self):
        async with self.SessionLocal() as db:
            db.add(User(id=1, username="tester", email="tester@example.com", hashed_password="test_hash", total_xp=0, available_xp=0, total_stars=0))
            db.add(Stage(id=1, order_index=1, title="Mùa Xuân", description="Test Stage"))
            db.add_all([
                JourneyNode(id=1, stage_id=1, order_index=1, title="Ải 1.1 • Chào hỏi", node_type="VIDEO_SHADOWING"),
                JourneyNode(id=2, stage_id=1, order_index=2, title="Ải 1.2 • Giới thiệu", node_type="VIDEO_SHADOWING"),
                JourneyNode(id=6, stage_id=1, order_index=6, title="Ải 1.6 • AI Speaking 1", node_type="AI_SPEAKING"),
                JourneyNode(id=3, stage_id=1, order_index=8, title="Ải 1.8 • Quê quán", node_type="VIDEO_SHADOWING"),
                JourneyNode(id=10, stage_id=1, order_index=10, title="Ải 1.10 • AI Speaking 2", node_type="AI_SPEAKING"),
            ])
            db.add_all([
                VideoLesson(id=1, node_id=1, title="Bài 1: Chào hỏi", video_url="v1.mp4"),
                VideoLesson(id=2, node_id=2, title="Bài 2: Giới thiệu", video_url="v2.mp4"),
                VideoLesson(id=3, node_id=3, title="Bài 3: Quê quán", video_url="v3.mp4"),
            ])
            db.add_all([
                SubtitleSentence(id=101, lesson_id=1, order_index=1, start_time=0, end_time=2, japanese_text="こんにちは。", vietnamese_text="Xin chào."),
                SubtitleSentence(id=102, lesson_id=2, order_index=1, start_time=0, end_time=2, japanese_text="はじめまして、田中です。", vietnamese_text="Rất vui được gặp bạn, tôi là Tanaka."),
                SubtitleSentence(id=103, lesson_id=3, order_index=1, start_time=0, end_time=2, japanese_text="ベトナムから来ました。", vietnamese_text="Tôi đến từ Việt Nam."),
            ])
            await db.commit()

    async def test_01_empty_targets_blocks_empty_session(self):
        async with self.SessionLocal() as db:
            preview = await AISpeakingService.get_preview(user_id=1, node_id=6, db=db)
            self.assertFalse(preview["has_targets"])
            self.assertEqual(preview["empty_message_jp"], EMPTY_STATE_JP)

            with self.assertRaises(HTTPException) as ctx:
                await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            self.assertEqual(ctx.exception.status_code, 400)

            sessions = (await db.execute(select(AISpeakingSession))).scalars().all()
            self.assertEqual(len(sessions), 0)

    async def test_02_snapshot_excludes_incomplete_and_prior_completed(self):
        async with self.SessionLocal() as db:
            # Complete Video 1 & 2, leave Video 3 incomplete
            db.add_all([
                UserNodeProgress(user_id=1, node_id=1, is_unlocked=True, is_completed=True, stars_earned=3),
                UserNodeProgress(user_id=1, node_id=2, is_unlocked=True, is_completed=True, stars_earned=3),
                UserNodeProgress(user_id=1, node_id=3, is_unlocked=True, is_completed=False, stars_earned=0),
            ])
            await db.commit()

            session_data = await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            target_ids = [t["sentence_id"] for t in session_data["targets"]]
            self.assertEqual(target_ids, [101, 102])

            # Snapshot remains fixed even if Video 3 is completed mid-session
            prog3 = (await db.execute(select(UserNodeProgress).where(UserNodeProgress.node_id == 3))).scalars().first()
            prog3.is_completed = True
            await db.commit()
            resumed = await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            self.assertEqual([t["sentence_id"] for t in resumed["targets"]], [101, 102])

            # Progressive Hint test: skipping directly to level 3 is clamped to level 1
            hint_clamped = await AISpeakingService.get_hint(session_data["session_id"], user_id=1, level=3, target_sentence_id=101, db=db)
            self.assertEqual(hint_clamped["level"], 1)
            self.assertIsNone(hint_clamped["example_jp"])
            self.assertTrue(hint_clamped["has_next_level"])

            # Level 2 reveals structure only (no full example)
            hint2 = await AISpeakingService.get_hint(session_data["session_id"], user_id=1, level=2, target_sentence_id=101, db=db)
            self.assertEqual(hint2["level"], 2)
            self.assertIsNone(hint2["example_jp"])

            # Level 3 reveals full example, and immediate verbatim parrot is blocked
            hint3 = await AISpeakingService.get_hint(session_data["session_id"], user_id=1, level=3, target_sentence_id=101, db=db)
            self.assertEqual(hint3["level"], 3)
            self.assertEqual(hint3["example_jp"], "こんにちは。")
            self.assertFalse(hint3["has_next_level"])

            parrot_turn = await AISpeakingService.process_turn(
                session_data["session_id"], user_id=1, user_transcript="こんにちは。", asr_confidence=0.95, db=db
            )
            self.assertEqual(parrot_turn["mastered_count"], 0)

            # Test ASR error & Vietnamese rejection
            asr_err = await AISpeakingService.process_turn(
                session_data["session_id"], user_id=1, user_transcript="あ", asr_confidence=0.2, db=db
            )
            self.assertEqual(asr_err["latest_turn"]["evaluation_status"], "ASR_ERROR")

            vi_turn = await AISpeakingService.process_turn(
                session_data["session_id"], user_id=1, user_transcript="Xin chào bạn nhé", asr_confidence=0.95, db=db
            )
            self.assertEqual(vi_turn["latest_turn"]["evaluation_status"], "IRRELEVANT")

            # Now master both targets in one natural combined Japanese utterance!
            multi_turn = await AISpeakingService.process_turn(
                session_data["session_id"],
                user_id=1,
                user_transcript="こんにちは！はじめまして、田中です！",
                asr_confidence=0.96,
                db=db,
            )
            self.assertEqual(multi_turn["mastered_count"], 2)
            self.assertEqual(multi_turn["status"], "COMPLETED")
            self.assertTrue(multi_turn["is_completed"])

            # Idempotent complete check: calling complete_session again must NOT double XP
            user_before = (await db.execute(select(User).where(User.id == 1))).scalars().first()
            xp_before = user_before.total_xp
            dup = await AISpeakingService.complete_session(session_data["session_id"], user_id=1, db=db)
            self.assertTrue(dup["already_completed"])
            user_after = (await db.execute(select(User).where(User.id == 1))).scalars().first()
            self.assertEqual(user_after.total_xp, xp_before)

            # Next AI Speaking node (10) should ONLY include newly completed Video 3 (sentence 103)
            next_preview = await AISpeakingService.get_preview(user_id=1, node_id=10, db=db)
            self.assertTrue(next_preview["has_targets"])
            self.assertEqual(next_preview["total_targets"], 1)

            next_session = await AISpeakingService.start_or_resume_session(user_id=1, node_id=10, db=db)
            self.assertEqual([t["sentence_id"] for t in next_session["targets"]], [103])
            opening_jp = next_session["history"][0]["japanese"]
            self.assertIn("どこから来ましたか", opening_jp)

            # Partial answer in context ("ベトナムです") should praise & ask for 「〜から来ました」 without changing topic
            partial = await AISpeakingService.process_turn(
                next_session["session_id"], user_id=1, user_transcript="ベトナムです。", asr_confidence=0.95, db=db
            )
            self.assertEqual(partial["latest_turn"]["evaluation_status"], "PARTIALLY_CORRECT")
            self.assertIn("から来ました", partial["latest_turn"]["feedback_short"])
            self.assertEqual(partial["mastered_count"], 0)

            # Complete with full expression
            done_turn = await AISpeakingService.process_turn(
                next_session["session_id"], user_id=1, user_transcript="ベトナムから来ました。", asr_confidence=0.96, db=db
            )
            self.assertEqual(done_turn["latest_turn"]["evaluation_status"], "CORRECT")
            self.assertEqual(done_turn["mastered_count"], 1)

    async def test_03_pause_resume_and_abandon(self):
        async with self.SessionLocal() as db:
            db.add(UserNodeProgress(user_id=1, node_id=1, is_unlocked=True, is_completed=True, stars_earned=3))
            await db.commit()

            s1 = await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            paused = await AISpeakingService.pause_session(s1["session_id"], user_id=1, db=db)
            self.assertEqual(paused["status"], "PAUSED")

            resumed = await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            self.assertEqual(resumed["session_id"], s1["session_id"])
            self.assertTrue(resumed["resumed"])

            abandoned = await AISpeakingService.abandon_session(s1["session_id"], user_id=1, db=db)
            self.assertEqual(abandoned["status"], "ABANDONED")

            # After abandon, sentences remain eligible for a fresh session
            s2 = await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            self.assertNotEqual(s2["session_id"], s1["session_id"])
            self.assertEqual([t["sentence_id"] for t in s2["targets"]], [101])

    async def test_04_precompiled_script_reused_without_regeneration(self):
        async with self.SessionLocal() as db:
            db.add(UserNodeProgress(user_id=1, node_id=1, is_unlocked=True, is_completed=True, stars_earned=3))
            await db.commit()

            # Compile once during node prep
            script = await AISpeakingService.compile_node_script(node_id=6, db=db)
            await db.commit()
            self.assertEqual(script.node_id, 6)
            self.assertEqual(script.status, "READY")
            self.assertEqual(script.script_version, 1)

            # Reset mock call count -> opening preview & starting session MUST NOT call _call_ai_json again!
            AISpeakingService._call_ai_json.reset_mock()
            preview = await AISpeakingService.get_preview(user_id=1, node_id=6, db=db)
            self.assertEqual(preview["script_version"], 1)
            session = await AISpeakingService.start_or_resume_session(user_id=1, node_id=6, db=db)
            self.assertEqual(session["script_version"], 1)
            self.assertIsNotNone(session["current_turn"])
            AISpeakingService._call_ai_json.assert_not_called()

            # Pre-compiled per-turn 3-level hints
            h1 = await AISpeakingService.get_hint(session["session_id"], user_id=1, level=1, target_sentence_id=None, db=db)
            self.assertEqual(h1["level"], 1)
            self.assertIn("Hiểu tình huống", h1["hint_title"])
            self.assertIsNone(h1["example_jp"])


if __name__ == "__main__":
    unittest.main()
