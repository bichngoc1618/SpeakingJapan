import logging
import math
from datetime import datetime, date, timedelta
from typing import Tuple, List, Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.models.models import User, Badge, UserBadge, UserNodeProgress, XPLedger

logger = logging.getLogger(__name__)

STREAK_MILESTONES = {
    3: 10,
    7: 25,
    14: 50,
    30: 100,
    60: 200,
    100: 350,
}

class GamificationService:
    @staticmethod
    def calculate_watch_and_speak_xp(
        sentence_accuracies: List[float],
        total_sentences: int
    ) -> Tuple[int, int, float, int, int]:
        """
        P1 Rebalanced Video Shadowing XP & Unified Star Formula:
        - Ngưỡng sao thống nhất (Video Shadowing & AI Speaking):
            < 45%: 0 sao
            45% - < 65%: 1 sao
            65% - < 85%: 2 sao
            >= 85%: 3 sao
        - XP cơ bản (lần đầu): 20 XP nếu >= 1 sao, 5 XP nếu 0 sao (nỗ lực)
        - Thưởng 3 sao: +10 XP (tổng tối đa 30 XP cho Video Shadowing)
        Trả về: (earnedSentenceXp, threeStarBonus, averageAccuracy, stars, totalEarnedXp)
        """
        if not sentence_accuracies or total_sentences <= 0:
            return 0, 0, 0.0, 0, 0

        # Clamp defensively to [0, 100] so invalid scores can never inflate XP
        clamped = [max(0.0, min(100.0, float(acc))) for acc in sentence_accuracies if math.isfinite(float(acc))]
        if not clamped:
            return 0, 0, 0.0, 0, 0

        # 1. averageAccuracy
        avg_accuracy = round(sum(clamped) / total_sentences, 1)

        # 2. Unified Stars (85 / 65 / 45)
        if avg_accuracy >= 85.0:
            stars = 3
        elif avg_accuracy >= 65.0:
            stars = 2
        elif avg_accuracy >= 45.0:
            stars = 1
        else:
            stars = 0

        # 3. Rebalanced Video Shadowing XP (20 base + 10 3-star bonus = 30 XP max)
        earned_sentence_xp = 20 if stars >= 1 else 5
        three_star_bonus = 10 if stars == 3 else 0
        total_earned_xp = earned_sentence_xp + three_star_bonus
        return earned_sentence_xp, three_star_bonus, avg_accuracy, stars, total_earned_xp

    @staticmethod
    def calculate_level(total_xp: int) -> Tuple[int, int, int, float]:
        """
        Hệ thống Level trung tâm dựa trên tổng lifetime XP (total_xp).
        Mua item trong Shop chỉ trừ available_xp, không bao giờ trừ Level!
        Level 1: 0 - 99 XP
        Level 2: 100 - 299 XP
        Level n: tăng dần theo công thức 100 * level XP mỗi cấp.
        Trả về: (level, current_level_xp, next_level_xp_needed, progress_percent)
        """
        level = 1
        remaining_xp = max(0, total_xp)
        xp_needed = 100

        while remaining_xp >= xp_needed:
            remaining_xp -= xp_needed
            level += 1
            xp_needed = 100 * level

        progress_percent = round((remaining_xp / xp_needed) * 100, 1) if xp_needed > 0 else 100.0
        return level, remaining_xp, xp_needed, progress_percent

    @staticmethod
    async def award_xp_atomic(
        user: User,
        amount: int,
        xp_type: str,
        activity_id: str,
        transaction_id: str,
        db: AsyncSession,
        node_id: Optional[int] = None,
    ) -> Tuple[int, bool]:
        """
        Single authoritative, idempotent XP award helper.
        - Rejects non-positive XP (never allows negative XP injection).
        - Deduplicates via XPLedger.transaction_id (unique index).
        - Atomically updates total_xp, available_xp, and authoritative level.
        Returns: (xp_actually_awarded, already_processed)
        """
        xp_int = int(amount or 0)
        if xp_int <= 0:
            return 0, False
        if not transaction_id or not str(transaction_id).strip():
            raise ValueError("transaction_id is required for XP ledger")

        existing = (
            await db.execute(select(XPLedger).where(XPLedger.transaction_id == transaction_id))
        ).scalars().first()
        if existing is not None:
            logger.info(
                "[XP_LEDGER] Duplicate ignored user_id=%s tx=%s type=%s",
                user.id, transaction_id, xp_type,
            )
            return 0, True

        try:
            async with db.begin_nested():
                ledger_entry = XPLedger(
                    user_id=user.id,
                    activity_id=activity_id,
                    node_id=node_id,
                    xp_type=xp_type,
                    amount=xp_int,
                    transaction_id=transaction_id,
                )
                db.add(ledger_entry)
                await db.flush()
        except IntegrityError:
            logger.warning(
                "[XP_LEDGER] Concurrent duplicate blocked user_id=%s tx=%s",
                user.id, transaction_id,
            )
            return 0, True

        old_level = int(user.level or 1)
        user.total_xp = (user.total_xp or 0) + xp_int
        user.available_xp = (user.available_xp if user.available_xp is not None else 0) + xp_int
        new_level, _, _, _ = GamificationService.calculate_level(user.total_xp)
        user.level = new_level

        # P1 Level-Up Reward: +1 free hint per level gained
        if new_level > old_level:
            levels_gained = new_level - old_level
            try:
                from app.models.models import UserHintWallet
                wallet = (
                    await db.execute(select(UserHintWallet).where(UserHintWallet.user_id == user.id))
                ).scalars().first()
                today_str = datetime.utcnow().strftime("%Y-%m-%d")
                if not wallet:
                    db.add(
                        UserHintWallet(
                            user_id=user.id,
                            daily_free_remaining=3,
                            last_reset_date=today_str,
                            purchased_hints=levels_gained,
                        )
                    )
                else:
                    wallet.purchased_hints = int(wallet.purchased_hints or 0) + levels_gained
            except Exception as lvl_err:
                logger.warning("[LEVEL_UP] Hint bonus skipped: %s", lvl_err)

        logger.info(
            "[XP_LEDGER] Credited user_id=%s amount=%s type=%s tx=%s total=%s avail=%s lvl=%s",
            user.id, xp_int, xp_type, transaction_id, user.total_xp, user.available_xp, user.level,
        )
        return xp_int, False

    @staticmethod
    def calculate_stars_and_xp(overall_score: float) -> Tuple[int, int]:
        """Legacy helper for single-sentence feedback (used for display only)"""
        if overall_score >= 90.0:
            stars = 3
            xp = 1
        elif overall_score >= 75.0:
            stars = 2
            xp = 1
        elif overall_score >= 50.0:
            stars = 1
            xp = 1
        else:
            stars = 0
            xp = 0

        return stars, xp

    @staticmethod
    async def update_user_streak(user: User, db: AsyncSession) -> int:
        """
        Duy trì Streak hằng ngày chỉ khi hoàn thành hoạt động thực chất.
        Tự động trao thưởng các mốc Streak Milestones: 3, 7, 14, 30, 60, 100 ngày.
        """
        today_str = date.today().strftime("%Y-%m-%d")
        
        if not user.last_active_date:
            user.streak_days = 1
            user.last_active_date = today_str
        elif user.last_active_date == today_str:
            # Đã học hôm nay rồi
            return user.streak_days
        else:
            last_date = datetime.strptime(user.last_active_date, "%Y-%m-%d").date()
            delta_days = (date.today() - last_date).days

            if delta_days == 1:
                user.streak_days = (user.streak_days or 0) + 1
            elif 2 <= delta_days <= 4 and (user.streak_shields or 0) >= (delta_days - 1):
                needed_shields = delta_days - 1
                missed_str = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
                if user.last_shield_used_date != missed_str:
                    user.streak_shields = max(0, (user.streak_shields or 0) - needed_shields)
                    user.last_shield_used_date = missed_str
                user.streak_days = (user.streak_days or 0) + 1
            elif delta_days > 1:
                # Bỏ lỡ quá số khiên hiện có -> reset về 1
                user.streak_days = 1

            user.last_active_date = today_str

        user.longest_streak = max(int(user.longest_streak or 0), int(user.streak_days or 0))

        # Kiểm tra mốc thưởng Streak Milestone thông qua award_xp_atomic
        streak_val = user.streak_days
        if streak_val in STREAK_MILESTONES:
            bonus = STREAK_MILESTONES[streak_val]
            tx_key = f"streak_milestone_{user.id}_{streak_val}"
            await GamificationService.award_xp_atomic(
                user=user,
                amount=bonus,
                xp_type="streak_milestone",
                activity_id=f"streak_{streak_val}_days",
                transaction_id=tx_key,
                db=db,
            )

        return user.streak_days

    @staticmethod
    async def check_and_award_badges(user: User, db: AsyncSession) -> List[Badge]:
        """
        Checks if user meets requirements for badges and unlocks them.
        """
        newly_unlocked: List[Badge] = []
        
        # Get existing unlocked badge IDs
        existing_result = await db.execute(
            select(UserBadge.badge_id).where(UserBadge.user_id == user.id)
        )
        unlocked_badge_ids = set(existing_result.scalars().all())

        # Query all badges
        all_badges_result = await db.execute(select(Badge))
        all_badges = all_badges_result.scalars().all()

        for badge in all_badges:
            if badge.id in unlocked_badge_ids:
                continue

            should_unlock = False
            if badge.badge_type == "streak" and user.streak_days >= badge.target_value:
                should_unlock = True
            elif badge.badge_type == "xp" and user.total_xp >= badge.target_value:
                should_unlock = True
            elif badge.badge_type == "stars" and user.total_stars >= badge.target_value:
                should_unlock = True

            if should_unlock:
                user_badge = UserBadge(user_id=user.id, badge_id=badge.id)
                db.add(user_badge)
                newly_unlocked.append(badge)

        return newly_unlocked
