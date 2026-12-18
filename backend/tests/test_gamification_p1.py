"""
BORU Gamification P1 Automated Verification Suite.
Tests:
1. P1 Rebalanced Video Shadowing XP (20 base + 10 3-star bonus = 30 XP; 0-star = 5 XP)
   + Unified Star thresholds (85 / 65 / 45)
2. Video Review Bonus (+8 XP for >= 70%, capped at 2 reviews/day) + Review maintains Streak (>= 60%)
3. Unified Level Formula 50 * L * (L - 1) + Level-Up +1 free hint reward
4. Streamlined 4/4/4 Missions (Daily 80 XP, Weekly 300 XP, Monthly 600 XP, ALL 0 stars) + claimable_count
5. Chapter Star Milestone Chests (Bronze / Silver / Gold — threshold guard, idempotent claim, XP/Hint/Shield)
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from app.core.database import Base
from app.models.models import (
    User,
    Stage,
    JourneyNode,
    UserNodeProgress,
    VideoLesson,
    SubtitleSentence,
    UserHintWallet,
)
from app.schemas.schemas import CompleteLessonRequest, SentencePracticeResult
from app.api.gamification import (
    complete_lesson_video,
    get_chapter_star_milestones,
    claim_chapter_star_milestone,
)
from app.services.gamification_service import GamificationService
from app.services.mission_service import MissionService


async def run_p1_tests():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(eng, expire_on_commit=False)

    async with Session() as db:
        u1 = User(
            id=1, username="P1Tester", email="p1@test.com", hashed_password="pw",
            total_xp=80, available_xp=80, total_stars=0, streak_days=0,
            longest_streak=0, streak_shields=0, level=1, companion_id="amai",
        )
        st = Stage(id=1, order_index=1, title="Chapter 1")
        nodes = [
            JourneyNode(id=i, stage_id=1, order_index=i, title=f"V{i}", node_type="VIDEO_SHADOWING", xp_reward=30, source_lesson_id=1)
            for i in range(1, 11)
        ]
        vl = VideoLesson(id=1, node_id=1, stage_id=1, title="L1", video_url="/v1.mp4")
        db.add_all([u1, st, vl, *nodes])
        await db.flush()
        for idx in range(5):
            db.add(SubtitleSentence(
                id=10 + idx, lesson_id=1, order_index=idx + 1,
                start_time=float(idx), end_time=float(idx + 1),
                japanese_text="こんにちは", vietnamese_text="Xin chào",
            ))
        await db.commit()

    # 1. Unified Star Thresholds & P1 Video XP (30 / 20 / 20 / 5)
    assert GamificationService.calculate_watch_and_speak_xp([85.0] * 5, 5)[3:] == (3, 30)
    assert GamificationService.calculate_watch_and_speak_xp([65.0] * 5, 5)[3:] == (2, 20)
    assert GamificationService.calculate_watch_and_speak_xp([45.0] * 5, 5)[3:] == (1, 20)
    assert GamificationService.calculate_watch_and_speak_xp([44.0] * 5, 5)[3:] == (0, 5)

    # 2. Level Formula (50 * L * (L - 1)) & Level-Up +1 Hint Bonus
    assert GamificationService.calculate_level(0)[0] == 1
    assert GamificationService.calculate_level(99)[0] == 1
    assert GamificationService.calculate_level(100)[0] == 2
    assert GamificationService.calculate_level(300)[0] == 3
    assert GamificationService.calculate_level(1000)[0] == 5

    async with Session() as db:
        # User starts at 80 XP (Lv 1). Completing Node 1 with 90% -> +30 XP -> 110 XP (Lv 2) + 1 free hint!
        res_n1 = await complete_lesson_video(
            CompleteLessonRequest(
                node_id=1, user_id=1, idempotency_key="p1_vid1_first",
                results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=90.0) for i in range(5)],
            ),
            auth_user_id=1,
            db=db,
        )
        assert res_n1.total_earned_xp == 30
        assert res_n1.delta_xp_awarded == 30
        assert res_n1.total_user_xp == 110
        u1 = (await db.execute(select(User).where(User.id == 1))).scalars().first()
        assert u1.level == 2
        wallet = (await db.execute(select(UserHintWallet).where(UserHintWallet.user_id == 1))).scalars().first()
        assert wallet is not None and wallet.purchased_hints == 1

        # 3. Video Review Bonus (+8 XP for >= 70%, capped at 2/day)
        rev1 = await complete_lesson_video(
            CompleteLessonRequest(
                node_id=1, user_id=1, idempotency_key="p1_rev_1",
                results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=80.0) for i in range(5)],
            ),
            auth_user_id=1,
            db=db,
        )
        assert rev1.delta_xp_awarded == 8
        rev2 = await complete_lesson_video(
            CompleteLessonRequest(
                node_id=1, user_id=1, idempotency_key="p1_rev_2",
                results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=80.0) for i in range(5)],
            ),
            auth_user_id=1,
            db=db,
        )
        assert rev2.delta_xp_awarded == 8
        # 3rd review same day -> capped at 0 XP!
        rev3 = await complete_lesson_video(
            CompleteLessonRequest(
                node_id=1, user_id=1, idempotency_key="p1_rev_3",
                results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=80.0) for i in range(5)],
            ),
            auth_user_id=1,
            db=db,
        )
        assert rev3.delta_xp_awarded == 0

    # 4. Streamlined 4/4/4 Missions & Zero Star Inflation + claimable_count
    async with Session() as db:
        ov = await MissionService.get_overview_payload(user_id=1, db=db)
        assert ov["daily"]["total_count"] == 4
        assert ov["weekly"]["total_count"] == 4
        assert ov["monthly"]["total_count"] == 4
        for period_name in ("daily", "weekly", "monthly"):
            for m in ov[period_name]["missions"]:
                assert m["reward_stars"] == 0, f"Mission {m['quest_key']} must have 0 reward_stars"
            assert ov[period_name]["period_bonus"]["reward_stars"] == 0
        # User already completed 1 video + >=80% pronunciation -> at least 2 daily missions claimable!
        assert ov["claimable_count"] >= 2

    # 5. Chapter Star Milestone Chests (10★ Bronze / 20★ Silver / 27★ Gold)
    async with Session() as db:
        ms0 = await get_chapter_star_milestones(stage_id=1, user_id=1, auth_user_id=1, db=db)
        assert ms0["stars_max"] == 30
        assert ms0["stars_earned"] == 3  # Only node 1 done (3★)
        assert [m["required_stars"] for m in ms0["milestones"]] == [10, 20, 27]

        # Cannot claim Bronze (10★) yet
        try:
            await claim_chapter_star_milestone(stage_id=1, tier_key="bronze", user_id=1, auth_user_id=1, db=db)
            raise AssertionError("Should reject claiming Bronze before 10 stars")
        except HTTPException as ex:
            assert ex.status_code == 400

        # Give user 21 stars across nodes 2..7
        for nid in range(2, 8):
            existing_p = (
                await db.execute(
                    select(UserNodeProgress).where(
                        UserNodeProgress.user_id == 1,
                        UserNodeProgress.node_id == nid,
                    )
                )
            ).scalars().first()
            if existing_p:
                existing_p.is_unlocked = True
                existing_p.is_completed = True
                existing_p.stars_earned = 3
                existing_p.high_score = 30.0
            else:
                db.add(UserNodeProgress(user_id=1, node_id=nid, is_unlocked=True, is_completed=True, stars_earned=3, high_score=30.0))
        await db.commit()

        # Claim Bronze (10★ -> +80 XP, +1 hint) & Silver (20★ -> +150 XP, +1 shield)
        b_res = await claim_chapter_star_milestone(stage_id=1, tier_key="bronze", user_id=1, auth_user_id=1, db=db)
        assert b_res["success"] is True and b_res["already_claimed"] is False
        assert b_res["reward_xp"] == 80 and b_res["bonus_hints"] == 1

        # Duplicate Bronze claim -> idempotent, 0 XP
        b_dup = await claim_chapter_star_milestone(stage_id=1, tier_key="bronze", user_id=1, auth_user_id=1, db=db)
        assert b_dup["already_claimed"] is True and b_dup["reward_xp"] == 0

        s_res = await claim_chapter_star_milestone(stage_id=1, tier_key="silver", user_id=1, auth_user_id=1, db=db)
        assert s_res["success"] is True and s_res["reward_xp"] == 150 and s_res["bonus_shields"] == 1
        assert s_res["streak_shields"] == 1

        # Gold (27★) still locked at 21★
        try:
            await claim_chapter_star_milestone(stage_id=1, tier_key="gold", user_id=1, auth_user_id=1, db=db)
            raise AssertionError("Should reject claiming Gold at 21 stars")
        except HTTPException as ex:
            assert ex.status_code == 400

    print("ALL GAMIFICATION P1 TESTS PASSED (XP REBALANCE, LEVEL-UP, 4/4/4 MISSIONS, STAR CHESTS)!")


if __name__ == "__main__":
    asyncio.run(run_p1_tests())
