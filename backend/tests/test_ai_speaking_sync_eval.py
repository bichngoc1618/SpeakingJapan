import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import AsyncSessionLocal, engine, Base
from app.services.ai_speaking_service import AISpeakingService, CANONICAL_NODE6_TURNS
from app.models.models import AISpeakingSession, AISpeakingReviewSentence, UserNodeProgress, UserHintWallet, User, ShopTransaction
from fastapi import HTTPException


async def run_all_checks():
    async with AsyncSessionLocal() as db:
        # 1. Force-compile Node 6 script to canonical 6-turn synchronized schema
        script = await AISpeakingService.compile_node_script(node_id=6, db=db, force_regenerate=True)
        await db.commit()
        turns = json.loads(script.turns_json)
        assert len(turns) == 6, f"Expected 6 turns, got {len(turns)}"
        for i, t in enumerate(turns, start=1):
            assert t["turn_id"] == i
            assert t["ai_line_jp"] == CANONICAL_NODE6_TURNS[i - 1]["ai_line_jp"]
            assert t["ai_line_vi"] == CANONICAL_NODE6_TURNS[i - 1]["ai_line_vi"]
            assert t["communication_intent"] == CANONICAL_NODE6_TURNS[i - 1]["communication_intent"]
            assert len(t["reference_answers"]) >= 1
            assert len(t["accepted_expressions"]) >= 1

        # Helper to test individual turn evaluation directly against canonical turns
        def eval_turn(turn_idx: int, transcript: str, actual_ai_msg: str = ""):
            t = CANONICAL_NODE6_TURNS[turn_idx]
            ai_msg = actual_ai_msg or t["ai_line_jp"]
            from app.services.ai_speaking_service import _infer_intent_from_ai_message, _normalize_jp
            intent = (
                _infer_intent_from_ai_message(ai_msg, default_intent=t["communication_intent"])
                if _normalize_jp(ai_msg) != _normalize_jp(t["ai_line_jp"])
                else t["communication_intent"]
            )
            return AISpeakingService._evaluate_targets_fallback(
                remaining_sentences=[],
                user_transcript=transcript,
                curr_script_turn=t,
                active_intent=intent,
                actual_ai_message=ai_msg,
            )

        # Case 1: TURN 1: 「こんにちは」 -> PASS
        r1 = eval_turn(0, "こんにちは")
        assert r1["evaluation_outcome"] == "PASS", r1

        # Case 2: TURN 2: 「アオイです」 -> PASS
        r2 = eval_turn(1, "アオイです")
        assert r2["evaluation_outcome"] == "PASS", r2

        # Case 3: TURN 2: 「私はアオイです。よろしくお願いします」 -> PASS
        r3 = eval_turn(1, "私はアオイです。よろしくお願いします")
        assert r3["evaluation_outcome"] == "PASS", r3

        # Case 4: TURN 3: 「ベトナム出身です」 -> PASS (different wording from ベトナムから来ました)
        r4 = eval_turn(2, "ベトナム出身です")
        assert r4["evaluation_outcome"] == "PASS", r4

        # Case 5: TURN 4: 「うん、いいよ！」 -> PASS
        r5 = eval_turn(3, "うん、いいよ！")
        assert r5["evaluation_outcome"] == "PASS", r5

        # Case 6: TURN 4: 「一緒に帰ろう！」 -> PASS
        r6 = eval_turn(3, "一緒に帰ろう！")
        assert r6["evaluation_outcome"] == "PASS", r6

        # Case 7: TURN 5: 「はじめまして。よろしくお願いします」 -> PASS
        r7 = eval_turn(4, "はじめまして。よろしくお願いします")
        assert r7["evaluation_outcome"] == "PASS", r7

        # Case 8: TURN 6: 「ありがとう！」 -> PASS
        r8 = eval_turn(5, "ありがとう！")
        assert r8["evaluation_outcome"] == "PASS", r8

        # Case 9: Off-topic / unrelated answer -> NEEDS_RETRY
        r9 = eval_turn(1, "ベトナムから来ました")  # answering origin when asked for name!
        assert r9["evaluation_outcome"] == "NEEDS_RETRY", r9

        # Case 11: AI rephrases question keeping intent -> evaluates against actual AI line
        r11 = eval_turn(2, "ベトナム出身です", actual_ai_msg="どちらの国から来ましたか？")
        assert r11["evaluation_outcome"] == "PASS", r11

        # Case 12: Alternative valid expression on Turn 2
        r12 = eval_turn(1, "私の名前はアオイです。")
        assert r12["evaluation_outcome"] == "PASS", r12

        # Full end-to-end 6-turn session progression + Case 10 (NO_AUDIO) via process_turn on a clean test user (user_id=999)
        from sqlalchemy import delete
        await db.execute(delete(AISpeakingSession).where(AISpeakingSession.user_id == 999))
        await db.execute(delete(UserNodeProgress).where(UserNodeProgress.user_id == 999))
        for nid in (1, 2, 3, 4, 5, 7):
            db.add(UserNodeProgress(user_id=999, node_id=nid, is_completed=True, stars_earned=3))
        await db.commit()

        sess = await AISpeakingService.start_or_resume_session(user_id=999, node_id=6, db=db)
        sid = sess["session_id"]
        assert sess["current_turn_index"] == 0
        assert sess["current_turn"]["ai_line_jp"] == "こんにちは！今日はいい天気ですね。"

        # Case 10: Empty / low confidence audio -> NO_AUDIO, stays on Turn 1
        no_audio = await AISpeakingService.process_turn(sid, 999, "", 0.1, db)
        assert no_audio["latest_turn"]["evaluation_outcome"] == "NO_AUDIO"
        assert no_audio["current_turn_index"] == 0

        # End-to-end 6 turns: TURN 1 -> 2 -> 3 -> 4 -> 5 -> 6 -> COMPLETED
        utterances = [
            "こんにちは",
            "アオイです",
            "ベトナム出身です",
            "うん、いいよ！",
            "はじめまして。よろしくお願いします",
            "ありがとう！",
        ]
        for idx, utt in enumerate(utterances):
            res = await AISpeakingService.process_turn(sid, 999, utt, 0.95, db)
            assert res["latest_turn"]["evaluation_outcome"] in ("PASS", "PASS_WITH_SUGGESTION"), (idx, res["latest_turn"])
            if idx < 5:
                assert res["current_turn_index"] == idx + 1
                expected_next = CANONICAL_NODE6_TURNS[idx + 1]
                assert res["latest_turn"]["ai_reply_jp"] == expected_next["ai_line_jp"]
                assert res["latest_turn"]["ai_reply_vi"] == expected_next["ai_line_vi"]
            else:
                assert res["status"] == "COMPLETED"
                assert res["is_completed"] is True

        # Ensure new tables exist
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        # Verify 6-turn scene configuration (Hallway, Tanaka, Gift Box)
        assert turns[0]["scene_id"] == "classroom"
        assert turns[1]["scene_id"] == "classroom" and turns[1]["camera_position"] == "closeup"
        assert turns[2]["scene_id"] == "school_yard"
        assert turns[3]["scene_id"] == "school_hallway"
        assert turns[4]["scene_id"] == "school_yard" and "tanaka" in turns[4]["character_assets"]
        assert turns[5]["scene_id"] == "school_yard" and "gift_box" in turns[5]["object_assets"]

        # Test Hint Wallet (3 free/day, re-open free, 0 left -> 402, buy 25 XP)
        await db.execute(delete(AISpeakingReviewSentence).where(AISpeakingReviewSentence.user_id == 999))
        await db.execute(delete(AISpeakingSession).where(AISpeakingSession.user_id == 999))
        await db.execute(delete(UserHintWallet).where(UserHintWallet.user_id == 999))
        await db.execute(delete(ShopTransaction).where(ShopTransaction.user_id == 999))
        await db.execute(delete(User).where(User.id == 999))
        await db.execute(delete(UserNodeProgress).where(UserNodeProgress.user_id == 999))
        db.add(User(id=999, username="test999", email="t999@boru.jp", hashed_password="x", available_xp=30, total_xp=30))
        for nid in (1, 2, 3, 4, 5, 7):
            db.add(UserNodeProgress(user_id=999, node_id=nid, is_completed=True, stars_earned=3))
        await db.commit()

        sess_hint = await AISpeakingService.start_or_resume_session(user_id=999, node_id=6, db=db)
        hsid = sess_hint["session_id"]
        assert sess_hint["hint_wallet"]["total_remaining"] == 3

        h1 = await AISpeakingService.get_hint(hsid, 999, 1, None, db)
        assert h1["wallet"]["daily_free_remaining"] == 2
        # Re-opening level 1 on same turn consumes 0 quota
        h1_reopen = await AISpeakingService.get_hint(hsid, 999, 1, None, db)
        assert h1_reopen["wallet"]["daily_free_remaining"] == 2

        h2 = await AISpeakingService.get_hint(hsid, 999, 2, None, db)
        assert h2["wallet"]["daily_free_remaining"] == 1
        h3 = await AISpeakingService.get_hint(hsid, 999, 3, None, db)
        assert h3["wallet"]["daily_free_remaining"] == 0

        # Move to Turn 2 -> quota exhausted (0 remaining) -> 402 HINT_QUOTA_EXHAUSTED
        await AISpeakingService.process_turn(hsid, 999, "こんにちは", 0.95, db)
        exhausted = False
        try:
            await AISpeakingService.get_hint(hsid, 999, 1, None, db)
        except HTTPException as exc:
            assert exc.status_code == 402
            assert exc.detail["code"] == "HINT_QUOTA_EXHAUSTED"
            exhausted = True
        assert exhausted, "Expected 402 HINT_QUOTA_EXHAUSTED"

        # Buy 1 hint for 25 XP -> available_xp 30 -> 5, purchased_hints 0 -> 1
        from app.api.gamification import ensure_boru_hint_shop_item, buy_shop_item
        from app.schemas.schemas import ShopBuyRequest
        item = await ensure_boru_hint_shop_item(db)
        buy_res = await buy_shop_item(ShopBuyRequest(item_id=item.id, user_id=999, idempotency_key="test_buy_999"), auth_user_id=999, db=db)
        assert buy_res.available_xp == 5
        # Duplicate idempotency key does NOT double-deduct
        buy_dup = await buy_shop_item(ShopBuyRequest(item_id=item.id, user_id=999, idempotency_key="test_buy_999"), auth_user_id=999, db=db)
        assert buy_dup.available_xp == 5
        # Insufficient XP (5 < 25) rejected
        insufficient = False
        try:
            await buy_shop_item(ShopBuyRequest(item_id=item.id, user_id=999, idempotency_key="test_buy_999_2"), auth_user_id=999, db=db)
        except HTTPException as exc:
            assert exc.status_code == 400
            insufficient = True
        assert insufficient

        # Use purchased hint on Turn 2
        h_bought = await AISpeakingService.get_hint(hsid, 999, 1, None, db)
        assert h_bought["wallet"]["purchased_hints"] == 0

        # Clean up test user 999 session, progress & wallet
        await db.execute(delete(AISpeakingSession).where(AISpeakingSession.user_id == 999))
        await db.execute(delete(UserNodeProgress).where(UserNodeProgress.user_id == 999))
        await db.execute(delete(UserHintWallet).where(UserHintWallet.user_id == 999))
        await db.execute(delete(ShopTransaction).where(ShopTransaction.user_id == 999))
        await db.execute(delete(User).where(User.id == 999))
        await db.commit()
        print("ALL 12 CASES + 6-TURN SCENES + HINT WALLET & E2E PASSED!")


if __name__ == "__main__":
    asyncio.run(run_all_checks())
