"""
Phase G Automated Regression Suite for BORU Gamification P0 Stabilization.
Covers: XP idempotency & bounds, Stars (0/1/2/3 & journey map), Shop & Inventory
atomicity & Amai/Mika separation, AsyncStorage Migration, Mystery Chest, and Streak Shield.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta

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
    XPLedger,
    ShopItem,
    UserInventory,
    AISpeakingSession,
)
from app.schemas.schemas import (
    CompleteLessonRequest,
    SentencePracticeResult,
    ShopBuyRequest,
    EquipItemRequest,
    InventoryMigrationRequest,
)
from app.api.gamification import (
    complete_lesson_video,
    buy_shop_item,
    equip_shop_item,
    migrate_client_inventory,
    get_user_inventory,
    claim_chest,
    MYSTERY_CHEST_REWARD_POOL,
)
from app.api.journey import get_journey_map
from app.services.gamification_service import GamificationService
from app.services.quest_service import QuestService
from app.services.ai_speaking_service import AISpeakingService


async def run_all_tests():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(eng, expire_on_commit=False)

    # Seed baseline users, stage, video node, boss node, chest node
    async with Session() as db:
        u1 = User(
            id=1, username="User1", email="u1@test.com", hashed_password="pw",
            total_xp=1000, available_xp=1000, total_stars=0, streak_days=1,
            longest_streak=1, streak_shields=0, level=1, companion_id="amai",
        )
        u2 = User(
            id=2, username="User2", email="u2@test.com", hashed_password="pw",
            total_xp=50, available_xp=50, total_stars=0, streak_days=1,
            longest_streak=1, streak_shields=0, level=1, companion_id="mika",
        )
        st = Stage(id=1, order_index=1, title="Chapter 1")
        n_vid = JourneyNode(id=1, stage_id=1, order_index=1, title="Video 1", node_type="VIDEO_SHADOWING", xp_reward=20, source_lesson_id=1)
        n_ai = JourneyNode(id=2, stage_id=1, order_index=2, title="AI Review", node_type="AI_SPEAKING", xp_reward=50)
        n_chest = JourneyNode(id=3, stage_id=1, order_index=3, title="Lucky Chest", node_type="LUCKY", xp_reward=20)
        vl = VideoLesson(id=1, node_id=1, stage_id=1, title="Lesson 1", video_url="/v1.mp4")
        db.add_all([u1, u2, st, n_vid, n_ai, n_chest, vl])
        await db.flush()
        for idx in range(5):
            db.add(SubtitleSentence(
                id=10 + idx, lesson_id=1, order_index=idx + 1,
                start_time=float(idx), end_time=float(idx + 1),
                japanese_text="こんにちは", vietnamese_text="Xin chào",
            ))
        await db.commit()

    # ==========================================================
    # 1. XP BOUNDS, IDEMPOTENCY (10x REPEAT), NEGATIVE & >100
    # ==========================================================
    async with Session() as db:
        # 1a. Reject accuracy > 100
        try:
            await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=1, user_id=1,
                    results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=100000.0) for i in range(5)],
                ),
                auth_user_id=1,
                db=db,
            )
            raise AssertionError("Should reject accuracy > 100")
        except HTTPException as ex:
            assert ex.status_code == 400

        # 1b. Reject negative accuracy
        try:
            await complete_lesson_video(
                CompleteLessonRequest(
                    node_id=1, user_id=1,
                    results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=-25.0) for i in range(5)],
                ),
                auth_user_id=1,
                db=db,
            )
            raise AssertionError("Should reject negative accuracy")
        except HTTPException as ex:
            assert ex.status_code == 400

        # 1c. Reject negative XP in award_xp_atomic
        u1 = (await db.execute(select(User).where(User.id == 1))).scalars().first()
        neg_awarded, _ = await GamificationService.award_xp_atomic(
            u1, -500, "test", "act", "tx_neg_1", db
        )
        assert neg_awarded == 0 and u1.total_xp == 1000

        # 1d. Complete node 1 with 55% (1 star) then repeat 10 times -> credited ONCE!
        req_1star = CompleteLessonRequest(
            node_id=1, user_id=1,
            results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=55.0) for i in range(5)],
        )
        res1 = await complete_lesson_video(req_1star, auth_user_id=1, db=db)
        assert res1.stars_earned == 1
        assert res1.delta_xp_awarded == 20  # P1 rebalanced base Video XP = 20
        xp_after_first = res1.total_user_xp
        assert xp_after_first == 1020

        for _ in range(10):
            res_dup = await complete_lesson_video(req_1star, auth_user_id=1, db=db)
            assert res_dup.delta_xp_awarded == 0
            assert res_dup.additional_stars == 0
            assert res_dup.total_user_xp == xp_after_first

        # 1e. Replay with HIGHER score (90% -> 3 stars): awards ONLY delta XP and delta stars
        req_3star = CompleteLessonRequest(
            node_id=1, user_id=1,
            results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=90.0) for i in range(5)],
        )
        res_up = await complete_lesson_video(req_3star, auth_user_id=1, db=db)
        assert res_up.stars_earned == 3
        assert res_up.additional_stars == 2  # 3 - 1
        assert res_up.total_earned_xp == 30  # P1: 20 base + 10 3-star bonus = 30
        assert res_up.delta_xp_awarded == 10  # 30 - 20

        # 1f. Replay with LOWER score (70% -> 2 stars): keeps 3 stars & awards 0 XP/stars
        req_lower = CompleteLessonRequest(
            node_id=1, user_id=1,
            results=[SentencePracticeResult(sentence_id=10 + i, best_accuracy=70.0) for i in range(5)],
        )
        res_low = await complete_lesson_video(req_lower, auth_user_id=1, db=db)
        assert res_low.delta_xp_awarded == 0
        assert res_low.additional_stars == 0
        prog_n1 = (await db.execute(select(UserNodeProgress).where(UserNodeProgress.user_id == 1, UserNodeProgress.node_id == 1))).scalars().first()
        assert prog_n1.stars_earned == 3  # best stars preserved!

        # 1g. Legacy claim-chest rejects non-existent node & non-chest node
        try:
            await claim_chest(node_id=99999, user_id=1, auth_user_id=1, db=db)
            raise AssertionError("Should reject nonexistent node_id")
        except HTTPException as ex:
            assert ex.status_code == 404
        try:
            await claim_chest(node_id=1, user_id=1, auth_user_id=1, db=db)
            raise AssertionError("Should reject VIDEO_SHADOWING node on claim-chest")
        except HTTPException as ex:
            assert ex.status_code == 400

    # ==========================================================
    # 2. STARS: 0, 1, 2, 3 & JOURNEY MAP 0-STAR PRESERVATION
    # ==========================================================
    assert GamificationService.calculate_watch_and_speak_xp([40.0] * 5, 5)[3] == 0
    assert GamificationService.calculate_watch_and_speak_xp([50.0] * 5, 5)[3] == 1
    assert GamificationService.calculate_watch_and_speak_xp([70.0] * 5, 5)[3] == 2
    assert GamificationService.calculate_watch_and_speak_xp([90.0] * 5, 5)[3] == 3

    async with Session() as db:
        # Mark node 2 completed with 0 stars (updating unlocked row created by node 1 completion)
        prog2 = (await db.execute(select(UserNodeProgress).where(UserNodeProgress.user_id == 1, UserNodeProgress.node_id == 2))).scalars().first()
        if prog2:
            prog2.is_unlocked = True
            prog2.is_completed = True
            prog2.stars_earned = 0
            prog2.high_score = 20.0
        else:
            db.add(UserNodeProgress(user_id=1, node_id=2, is_unlocked=True, is_completed=True, stars_earned=0, high_score=20.0))
        await db.commit()
        jmap = await get_journey_map(user_id=1, db=db)
        node2_out = next(n for n in jmap.stages[0].nodes if n.id == 2)
        assert node2_out.is_completed is True
        assert node2_out.stars_earned == 0, f"Expected 0 stars, got {node2_out.stars_earned}"
        assert jmap.user_available_xp == jmap.user_xp  # before spending

    # ==========================================================
    # 3. SHOP, INVENTORY, ATOMICITY, AMAI/MIKA & MIGRATION
    # ==========================================================
    async with Session() as db:
        # 3a. Buy amai_2 (650 XP) with idempotency key
        u1_before = (await db.execute(select(User).where(User.id == 1))).scalars().first()
        avail_before = u1_before.available_xp
        total_before = u1_before.total_xp

        buy1 = await buy_shop_item(ShopBuyRequest(item_code="amai_2", user_id=1, idempotency_key="buy_amai2_k1"), auth_user_id=1, db=db)
        assert buy1.success is True
        assert buy1.price_paid == 650
        assert buy1.available_xp == avail_before - 650
        assert buy1.total_xp == total_before  # total_xp NEVER reduced!

        # 3b. Duplicate click with same idempotency_key -> idempotent, NO second deduction!
        buy1_dup = await buy_shop_item(ShopBuyRequest(item_code="amai_2", user_id=1, idempotency_key="buy_amai2_k1"), auth_user_id=1, db=db)
        assert buy1_dup.already_processed is True
        assert buy1_dup.available_xp == avail_before - 650

        # 3c. Re-buy same non-consumable with new key -> HTTP 400
        try:
            await buy_shop_item(ShopBuyRequest(item_code="amai_2", user_id=1, idempotency_key="buy_amai2_k2"), auth_user_id=1, db=db)
            raise AssertionError("Should block re-buying owned collectible")
        except HTTPException as ex:
            assert ex.status_code == 400

        # 3d. User 2 (50 XP) tries to buy amai_2 (650 XP) -> HTTP 400 insufficient XP
        try:
            await buy_shop_item(ShopBuyRequest(item_code="amai_2", user_id=2, idempotency_key="u2_fail"), auth_user_id=2, db=db)
            raise AssertionError("Should reject insufficient XP")
        except HTTPException as ex:
            assert ex.status_code == 400
        u2_after = (await db.execute(select(User).where(User.id == 2))).scalars().first()
        assert u2_after.available_xp == 50  # unchanged

        # 3e. Cross-character equip block: amai_2 on mika -> HTTP 400
        try:
            await equip_shop_item(EquipItemRequest(item_code="amai_2", user_id=1, is_equipped=True, character_type="mika"), auth_user_id=1, db=db)
            raise AssertionError("Should reject equipping Amai outfit on Mika")
        except HTTPException as ex:
            assert ex.status_code == 400

        # 3f. Equip unowned mika_2 -> HTTP 404
        try:
            await equip_shop_item(EquipItemRequest(item_code="mika_2", user_id=1, is_equipped=True, character_type="mika"), auth_user_id=1, db=db)
            raise AssertionError("Should reject equipping unowned outfit")
        except HTTPException as ex:
            assert ex.status_code == 404

        # 3g. Equip owned amai_2 on amai -> OK, default mika on mika -> OK
        eq_ok = await equip_shop_item(EquipItemRequest(item_code="amai_2", user_id=1, is_equipped=True, character_type="amai"), auth_user_id=1, db=db)
        assert eq_ok["success"] is True and eq_ok["is_equipped"] is True
        eq_def = await equip_shop_item(EquipItemRequest(item_code="mika", user_id=1, is_equipped=True, character_type="mika"), auth_user_id=1, db=db)
        assert eq_def["success"] is True

        # 3h. AsyncStorage Migration: preserves XP untouched, adds valid items, skips duplicates
        xp_pre_mig = (await db.execute(select(User).where(User.id == 1))).scalars().first().available_xp
        mig = await migrate_client_inventory(
            InventoryMigrationRequest(
                user_id=1,
                owned_item_codes=["amai_2", "avatar_frame_sky_wave", "invalid_fake_code", "mystery_chest"],
                equipped_frame_code="avatar_frame_sky_wave",
                streak_shields=0,
            ),
            auth_user_id=1,
            db=db,
        )
        assert mig["success"] is True
        assert "avatar_frame_sky_wave" in mig["owned_codes"]
        assert "invalid_fake_code" not in mig["owned_codes"]
        assert mig["available_xp"] == xp_pre_mig

    # ==========================================================
    # 4. MYSTERY CHEST & STREAK SHIELD (ATOMICITY & 1-DAY GUARD)
    # ==========================================================
    async with Session() as db:
        u1 = (await db.execute(select(User).where(User.id == 1))).scalars().first()
        u1.available_xp = 500
        await db.commit()

        # 4a. Buy Mystery Chest (150 XP)
        ch1 = await buy_shop_item(ShopBuyRequest(item_code="mystery_chest", user_id=1, idempotency_key="chest_k1"), auth_user_id=1, db=db)
        assert ch1.success is True
        assert ch1.reward_xp in MYSTERY_CHEST_REWARD_POOL
        assert ch1.available_xp == 500 - 150 + ch1.reward_xp
        assert ch1.total_xp == total_before  # NO Level/total_xp inflation!

        # 4b. Repeat same idempotency_key -> NO double open, same reward_xp!
        ch1_dup = await buy_shop_item(ShopBuyRequest(item_code="mystery_chest", user_id=1, idempotency_key="chest_k1"), auth_user_id=1, db=db)
        assert ch1_dup.already_processed is True
        assert ch1_dup.reward_xp == ch1.reward_xp
        assert ch1_dup.available_xp == ch1.available_xp

        # 4c. Buy Streak Shield (200 XP)
        avail_pre_sh = ch1.available_xp
        sh_res = await buy_shop_item(ShopBuyRequest(item_code="streak_shield", user_id=1, idempotency_key="shield_k1"), auth_user_id=1, db=db)
        assert sh_res.success is True
        assert sh_res.streak_shields == 1
        assert sh_res.available_xp == avail_pre_sh - 200

        # 4d. Miss 1 day -> shield protects streak & consumes ONLY 1 shield
        u1 = (await db.execute(select(User).where(User.id == 1))).scalars().first()
        now_utc = datetime(2026, 12, 16, 10, 0, 0)
        u1.streak_days = 5
        u1.streak_shields = 2
        u1.last_streak_video_date = "2026-12-14"  # missed 2026-12-15!
        u1.last_shield_used_date = None
        sr1 = QuestService.evaluate_video_streak(u1, is_first_completion=True, now_utc=now_utc)
        assert sr1["streak_increased"] is True
        assert sr1["shield_used"] is True
        assert sr1["current_streak"] == 6
        assert u1.streak_shields == 1  # consumed exactly 1!
        assert u1.last_shield_used_date == "2026-12-15"

        # 4e. Calling again on same day -> does NOT consume another shield or increment streak
        sr2 = QuestService.evaluate_video_streak(u1, is_first_completion=True, now_utc=now_utc)
        assert sr2["streak_increased"] is False
        assert u1.streak_shields == 1

        # 4f. Brand new user (last_streak_video_date=None) -> starts at 1, NEVER jumps 1 -> 2!
        u2 = (await db.execute(select(User).where(User.id == 2))).scalars().first()
        u2.streak_days = 1
        u2.last_streak_video_date = None
        u2.last_active_date = None
        sr_new = QuestService.evaluate_video_streak(u2, is_first_completion=True, now_utc=now_utc)
        assert sr_new["current_streak"] == 1

        await db.commit()

    # ==========================================================
    # 5. PERSISTENCE AFTER "RESTART" (FRESH SESSION)
    # ==========================================================
    async with Session() as db:
        inv_after = await get_user_inventory(user_id=1, auth_user_id=1, db=db)
        codes = {it["code"] for it in inv_after}
        assert "amai_2" in codes and "avatar_frame_sky_wave" in codes
        u1_final = (await db.execute(select(User).where(User.id == 1))).scalars().first()
        assert u1_final.streak_shields == 1
        assert u1_final.streak_days == 6
        assert u1_final.longest_streak == 6

    print("ALL PHASE G P0 REGRESSION TESTS PASSED (XP, STARS, SHOP, INVENTORY, CHEST, SHIELD, RESTART)!")


if __name__ == "__main__":
    asyncio.run(run_all_tests())
