from sqlalchemy import Column, Integer, String, Float, Boolean, Text, ForeignKey, DateTime, UniqueConstraint, Index
from sqlalchemy.orm import relationship
from datetime import datetime
from app.core.database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(100), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    avatar_url = Column(String(255), default="default_avatar.png")
    
    # Gamification Attributes (NO HEARTS - Free speech repetition!)
    streak_days = Column(Integer, default=1)
    longest_streak = Column(Integer, default=0)
    streak_shields = Column(Integer, default=0)
    last_shield_used_date = Column(String(20), nullable=True)
    last_active_date = Column(String(20), default=datetime.utcnow().strftime("%Y-%m-%d"))
    last_streak_video_date = Column(String(20), nullable=True)  # Date of first valid Video Lesson completion that triggered Streak
    timezone = Column(String(64), default="Asia/Ho_Chi_Minh")
    total_xp = Column(Integer, default=50)  # Lifetime XP earned (Used for Level calculation)
    available_xp = Column(Integer, default=50)  # Spendable XP (Used in Shop)
    total_stars = Column(Integer, default=0)
    level = Column(Integer, default=1)
    bond_points = Column(Integer, default=0)
    equipped_fx_code = Column(String(64), default="")
    
    # KOTOHA Master Curriculum & AI Configuration
    companion_id = Column(String(50), default="amai")    # amai, mika
    daily_minutes = Column(Integer, default=10)           # 5, 10, 15, 20, 30
    ai_provider = Column(String(50), default="google_gemini")      # google_gemini, builtin_offline
    ai_model_id = Column(String(50), default="gemini-2.5-flash")  # gemini-2.5-flash, gemini-1.5-flash, kotoha-rule-engine
    custom_api_key = Column(String(255), nullable=True)
    onboarding_completed = Column(Boolean, default=False)
    target_goal = Column(String(100), default="daily_conversation")
    speaking_level = Column(String(50), default="zero_beginner")

    created_at = Column(DateTime, default=datetime.utcnow)


    # Relationships
    user_nodes = relationship("UserNodeProgress", back_populates="user", cascade="all, delete-orphan")
    speaking_records = relationship("UserSpeakingRecord", back_populates="user", cascade="all, delete-orphan")
    user_badges = relationship("UserBadge", back_populates="user", cascade="all, delete-orphan")


class Stage(Base):
    __tablename__ = "stages"

    id = Column(Integer, primary_key=True, index=True)
    order_index = Column(Integer, unique=True, nullable=False)
    title = Column(String(100), nullable=False)
    description = Column(String(255), nullable=True)
    banner_color = Column(String(50), default="#059669")
    icon = Column(String(50), default="book")

    nodes = relationship("JourneyNode", back_populates="stage", order_by="JourneyNode.order_index")


class JourneyNode(Base):
    __tablename__ = "journey_nodes"

    id = Column(Integer, primary_key=True, index=True)
    stage_id = Column(Integer, ForeignKey("stages.id"), nullable=False)
    order_index = Column(Integer, nullable=False)
    title = Column(String(100), nullable=False)
    description = Column(String(255), nullable=True)
    
    # Type: 'VIDEO_SHADOWING', 'AI_SPEAKING', 'LUCKY', 'CHAPTER_BOSS', 'ROLEPLAY', 'CHEST', 'BOSS'
    node_type = Column(String(50), default="VIDEO_SHADOWING")
    xp_reward = Column(Integer, default=20)
    node_key = Column(String(120), nullable=True, index=True)
    sentence_count = Column(Integer, default=0)
    checkpoint_start_sentence = Column(Integer, nullable=True)  # 0-based inclusive slice offset for >35 sentence videos
    checkpoint_end_sentence = Column(Integer, nullable=True)    # 0-based exclusive slice offset
    source_lesson_id = Column(Integer, nullable=True)           # Linked VideoLesson ID even for sliced nodes
    
    # Coordinates for Zigzag rendering
    pos_x = Column(Float, default=0.5)  # 0.0 (left) to 1.0 (right)
    pos_y = Column(Float, default=0.0)

    stage = relationship("Stage", back_populates="nodes")
    video_lesson = relationship("VideoLesson", back_populates="node", uselist=False)
    roleplay_scenario = relationship("RoleplayScenario", back_populates="node", uselist=False)
    user_progress = relationship("UserNodeProgress", back_populates="node")


class UserNodeProgress(Base):
    __tablename__ = "user_node_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "node_id", name="uq_user_node_progress_user_node"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=False, index=True)
    is_unlocked = Column(Boolean, default=False)
    is_completed = Column(Boolean, default=False)
    stars_earned = Column(Integer, default=0)  # 0 to 3 stars
    high_score = Column(Float, default=0.0)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="user_nodes")
    node = relationship("JourneyNode", back_populates="user_progress")


class VideoLesson(Base):
    __tablename__ = "video_lessons"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=True)
    stage_id = Column(Integer, nullable=True, index=True)
    source_folder = Column(String(255), nullable=True)
    title = Column(String(150), nullable=False)
    scenario_context = Column(Text, nullable=True)
    video_url = Column(String(255), nullable=False)
    thumbnail_url = Column(String(255), nullable=True)
    duration_seconds = Column(Integer, default=60)
    difficulty = Column(String(50), default="N5-N4")

    node = relationship("JourneyNode", back_populates="video_lesson")
    sentences = relationship("SubtitleSentence", back_populates="lesson", order_by="SubtitleSentence.order_index")


class SubtitleSentence(Base):
    __tablename__ = "subtitle_sentences"

    id = Column(Integer, primary_key=True, index=True)
    lesson_id = Column(Integer, ForeignKey("video_lessons.id"), nullable=False)
    order_index = Column(Integer, nullable=False)
    start_time = Column(Float, nullable=False)  # in seconds (e.g., 2.5)
    end_time = Column(Float, nullable=False)    # in seconds (e.g., 6.2)
    speaker = Column(String(50), default="Nhân vật A")
    
    japanese_text = Column(String(255), nullable=False)
    furigana_text = Column(String(500), nullable=True)  # JSON or ruby annotation
    romaji_text = Column(String(255), nullable=True)
    vietnamese_text = Column(String(255), nullable=False)
    grammar_tip = Column(Text, nullable=True)
    sample_audio_url = Column(String(255), nullable=True)
    original_audio_name = Column(String(100), nullable=True)
    alignment_confidence = Column(Float, default=1.0)
    alignment_status = Column(String(50), default="ALIGNED")  # 'ALIGNED' | 'NEEDS_REVIEW' | 'FAILED'
    review_notes = Column(Text, nullable=True)

    lesson = relationship("VideoLesson", back_populates="sentences")
    speaking_records = relationship("UserSpeakingRecord", back_populates="sentence")


class UserSpeakingRecord(Base):
    __tablename__ = "user_speaking_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    sentence_id = Column(Integer, ForeignKey("subtitle_sentences.id"), nullable=False)
    
    user_audio_url = Column(String(255), nullable=True)
    transcribed_text = Column(String(255), nullable=True)
    
    # Detailed AI assessment scores (0-100)
    accuracy_score = Column(Float, default=0.0)
    fluency_score = Column(Float, default=0.0)
    pronunciation_score = Column(Float, default=0.0)
    pitch_score = Column(Float, default=0.0)
    rhythm_score = Column(Float, default=0.0)
    completeness_score = Column(Float, default=0.0)
    overall_score = Column(Float, default=0.0)
    
    # Word-level color feedback JSON: [{"word": "こんにちは", "status": "correct"}, ...]
    word_feedback_json = Column(Text, nullable=True)
    ai_advice = Column(Text, nullable=True)
    
    created_at = Column(DateTime, default=datetime.utcnow)


    user = relationship("User", back_populates="speaking_records")
    sentence = relationship("SubtitleSentence", back_populates="speaking_records")


class RoleplayScenario(Base):
    __tablename__ = "roleplay_scenarios"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=True)
    title = Column(String(150), nullable=False)
    topic = Column(String(100), nullable=False)
    user_role = Column(String(100), nullable=False)
    ai_role = Column(String(100), nullable=False)
    context_description = Column(Text, nullable=False)
    initial_ai_message = Column(Text, nullable=False)
    initial_ai_translation = Column(Text, nullable=True)
    suggested_answers_json = Column(Text, nullable=True)

    node = relationship("JourneyNode", back_populates="roleplay_scenario")


class Badge(Base):
    __tablename__ = "badges"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), unique=True, nullable=False)
    title = Column(String(100), nullable=False)
    description = Column(String(255), nullable=False)
    icon = Column(String(50), default="award")
    badge_type = Column(String(50), default="streak")
    target_value = Column(Integer, default=1)

    user_badges = relationship("UserBadge", back_populates="badge")


class UserBadge(Base):
    __tablename__ = "user_badges"
    __table_args__ = (
        UniqueConstraint("user_id", "badge_id", name="uq_user_badges_user_badge"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    badge_id = Column(Integer, ForeignKey("badges.id"), nullable=False)
    unlocked_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="user_badges")
    badge = relationship("Badge", back_populates="user_badges")


class XPLedger(Base):
    """
    Sổ cái ghi nhận mọi giao dịch cộng XP với transaction_id idempotency.
    Chống cộng trùng XP do refresh, double click, hoặc gọi lặp API.
    """
    __tablename__ = "xp_ledger"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    activity_id = Column(String(100), nullable=False)  # vd: "video_node_1", "ai_speaking_1"
    node_id = Column(Integer, nullable=True)
    xp_type = Column(String(50), nullable=False)  # "sentence_speaking", "three_star_bonus", "ai_speaking", "chapter_boss"
    amount = Column(Integer, nullable=False)
    transaction_id = Column(String(100), unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)



class ShopItem(Base):
    """Vật phẩm trang phục, phụ kiện trong Shop mua bằng Available XP"""
    __tablename__ = "shop_items"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    category = Column(String(50), default="outfit")  # outfit, accessory, hair, pet
    rarity = Column(String(50), default="common")    # common, rare, epic, legendary
    price_xp = Column(Integer, nullable=False)
    icon = Column(String(50), default="shirt")
    description = Column(String(255), nullable=True)
    preview_url = Column(String(255), nullable=True)
    character_type = Column(String(30), nullable=True)  # None (shared) | "amai" | "mika"


class UserInventory(Base):
    """Tủ đồ vật phẩm mà người dùng đã mua và sở hữu"""
    __tablename__ = "user_inventory"
    __table_args__ = (
        UniqueConstraint("user_id", "item_id", name="uq_user_inventory_user_item"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    item_id = Column(Integer, ForeignKey("shop_items.id"), nullable=False)
    is_equipped = Column(Boolean, default=False)
    acquired_at = Column(DateTime, default=datetime.utcnow)

    item = relationship("ShopItem")


class ShopTransaction(Base):
    """Lịch sử giao dịch mua đồ trong Shop trừ Available XP"""
    __tablename__ = "shop_transactions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    item_id = Column(Integer, ForeignKey("shop_items.id"), nullable=False)
    price_xp = Column(Integer, nullable=False)
    transaction_id = Column(String(100), unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)



class AISpeakingSession(Base):
    """Lưu lịch sử, snapshot mục tiêu và trạng thái phiên AI Speaking – BORU Conversation Quest"""
    __tablename__ = "ai_speaking_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    node_id = Column(Integer, nullable=False, index=True)
    status = Column(String(30), default="IN_PROGRESS", nullable=False)  # IN_PROGRESS, PAUSED, COMPLETED, ABANDONED
    scenario_title = Column(String(200), nullable=True)
    scenario_context = Column(Text, nullable=True)
    script_id = Column(Integer, nullable=True)
    script_version = Column(Integer, default=1)
    current_turn_index = Column(Integer, default=0)
    topics_json = Column(Text, nullable=True)  # JSON list of topic strings
    source_video_ids_json = Column(Text, nullable=True)  # JSON list of VideoLesson IDs
    total_targets = Column(Integer, default=0)
    mastered_count = Column(Integer, default=0)
    turns_count = Column(Integer, default=0)
    is_completed = Column(Boolean, default=False)
    xp_earned = Column(Integer, default=0)
    stars_earned = Column(Integer, default=0)
    feedback_summary = Column(Text, nullable=True)
    conversation_history_json = Column(Text, nullable=True)  # JSON list of dialogue turns
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    review_sentences = relationship(
        "AISpeakingReviewSentence",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="AISpeakingReviewSentence.order_index"
    )
    attempts = relationship(
        "AISpeakingAttempt",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="AISpeakingAttempt.turn_index"
    )


class AISpeakingReviewSentence(Base):
    """Snapshot cố định các câu mục tiêu từ Video Lesson đã hoàn thành cho mỗi phiên AI Speaking"""
    __tablename__ = "ai_speaking_review_sentences"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("ai_speaking_sessions.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    sentence_id = Column(Integer, ForeignKey("subtitle_sentences.id"), nullable=False, index=True)
    video_lesson_id = Column(Integer, ForeignKey("video_lessons.id"), nullable=False)
    node_id = Column(Integer, nullable=False)
    order_index = Column(Integer, default=0)
    japanese_text = Column(Text, nullable=False)
    furigana_text = Column(Text, nullable=True)
    romaji_text = Column(Text, nullable=True)
    vietnamese_text = Column(Text, nullable=False)
    grammar_tip = Column(Text, nullable=True)
    topic_label = Column(String(120), nullable=True)
    status = Column(String(20), default="PENDING", nullable=False)  # PENDING, PROMPTED, MASTERED
    attempts_count = Column(Integer, default=0)
    max_hint_level_used = Column(Integer, default=0)
    last_revealed_level3_at_turn = Column(Integer, nullable=True)  # Anti-copy guard
    mastered_at = Column(DateTime, nullable=True)
    mastered_utterance = Column(Text, nullable=True)

    session = relationship("AISpeakingSession", back_populates="review_sentences")


class AISpeakingAttempt(Base):
    """Lịch sử từng lượt nói của người dùng và đánh giá ngữ nghĩa từ AI trong phiên"""
    __tablename__ = "ai_speaking_attempts"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("ai_speaking_sessions.id"), nullable=False, index=True)
    turn_index = Column(Integer, nullable=False)
    user_transcript = Column(Text, nullable=False)
    asr_confidence = Column(Float, nullable=True)
    evaluation_status = Column(String(30), nullable=False)  # CORRECT, PARTIALLY_CORRECT, INCORRECT, IRRELEVANT, UNCERTAIN, ASR_ERROR
    matched_sentence_ids_json = Column(Text, nullable=True)
    feedback_short = Column(Text, nullable=True)
    ai_reply_jp = Column(Text, nullable=False)
    ai_reply_furigana = Column(Text, nullable=True)
    ai_reply_vi = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


    session = relationship("AISpeakingSession", back_populates="attempts")


class ChapterBossSession(Base):
    """Lưu tiến trình 4 Phase và kết quả xếp hạng Chapter Boss"""
    __tablename__ = "chapter_boss_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    chapter_id = Column(Integer, default=1)
    current_phase = Column(Integer, default=1)  # 1: First Meeting, 2: Get to Know, 3: Let's Hang Out, 4: Final
    rank = Column(String(20), nullable=True)    # Bronze, Silver, Gold
    is_completed = Column(Boolean, default=False)
    xp_earned = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class LuckyRewardLog(Base):
    """Lưu phần thưởng Lucky Node đã mở (idempotent theo user_id + node_id)"""
    __tablename__ = "lucky_reward_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "node_id", name="uq_lucky_reward_logs_user_node"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=False, index=True)
    reward_type = Column(String(50), nullable=False)  # XP, CHEST, AVATAR_ITEM, AVATAR_FRAME, LIMITED_ITEM
    reward_title = Column(String(150), nullable=False)
    reward_description = Column(String(255), nullable=True)
    xp_awarded = Column(Integer, default=0)
    stars_awarded = Column(Integer, default=0)
    shop_item_id = Column(Integer, ForeignKey("shop_items.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)



class DailyQuestProgress(Base):
    """Tiến độ nhiệm vụ hằng ngày theo ngày học múi giờ Asia/Ho_Chi_Minh"""
    __tablename__ = "daily_quest_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "quest_date", "quest_key", name="uq_daily_quest_progress_user_date_key"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    quest_date = Column(String(20), nullable=False, index=True)  # YYYY-MM-DD
    quest_key = Column(String(60), nullable=False, index=True)
    progress_value = Column(Integer, default=0)
    target_value = Column(Integer, default=1)
    reward_xp = Column(Integer, default=10)
    status = Column(String(30), default="NOT_STARTED", nullable=False)  # NOT_STARTED, IN_PROGRESS, COMPLETED_UNCLAIMED, CLAIMED
    claimed_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DailyQuestEventLog(Base):
    """Chống ghi nhận trùng sự kiện nhiệm vụ trong ngày (video cũ, câu trùng, AI Speaking cũ)"""
    __tablename__ = "daily_quest_event_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    quest_date = Column(String(20), nullable=False, index=True)
    quest_key = Column(String(60), nullable=False)
    event_key = Column(String(150), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)



class UserStudyTimeLog(Base):
    """Thời gian học thực tế (chỉ tính khi người dùng chủ động học, chống trùng giữa các màn hình)"""
    __tablename__ = "user_study_time_logs"
    __table_args__ = (
        UniqueConstraint("user_id", "study_date", name="uq_user_study_time_logs_user_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    study_date = Column(String(20), nullable=False, index=True)  # YYYY-MM-DD
    active_seconds = Column(Integer, default=0)
    last_heartbeat_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class NodeConversationScript(Base):
    """Kịch bản hội thoại được AI biên soạn trước và gắn cố định với từng AI Speaking / Boss Node"""
    __tablename__ = "node_conversation_scripts"

    id = Column(Integer, primary_key=True, index=True)
    node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=False, unique=True, index=True)
    stage_id = Column(Integer, nullable=False, index=True)
    node_type = Column(String(50), nullable=False)  # AI_SPEAKING, CHAPTER_BOSS
    source_lesson_ids_json = Column(Text, nullable=False, default="[]")
    source_sentence_ids_json = Column(Text, nullable=False, default="[]")
    source_hash = Column(String(64), nullable=False, index=True)
    script_version = Column(Integer, default=1, nullable=False)
    status = Column(String(30), default="READY", nullable=False)  # READY, INVALID, DRAFT
    scenario_title = Column(String(200), nullable=False)
    scenario_context = Column(Text, nullable=False)
    user_role = Column(String(120), nullable=False, default="Người học tiếng Nhật")
    ai_role = Column(String(120), nullable=False, default="BORU (Người bạn Nhật Bản)")
    turns_json = Column(Text, nullable=False, default="[]")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class UserHintWallet(Base):
    """Ví lượt gợi ý AI Speaking: 3 lượt miễn phí cho mỗi Node + lượt mua thêm từ Shop (25 XP/lượt)"""
    __tablename__ = "user_hint_wallets"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True, index=True)
    daily_free_remaining = Column(Integer, default=3, nullable=False)
    last_reset_date = Column(String(10), nullable=False)  # Local YYYY-MM-DD
    purchased_hints = Column(Integer, default=0, nullable=False)
    per_node_free_json = Column(Text, nullable=True, default="{}")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MissionTemplate(Base):
    """Cấu hình mẫu nhiệm vụ cho Daily, Weekly và Monthly Missions"""
    __tablename__ = "mission_templates"

    id = Column(Integer, primary_key=True, index=True)
    template_key = Column(String(80), unique=True, nullable=False, index=True)
    title = Column(String(150), nullable=False)
    description = Column(Text, nullable=False)
    mission_type = Column(String(50), nullable=False, index=True)
    period_type = Column(String(20), nullable=False, index=True)  # daily, weekly, monthly
    target_value = Column(Integer, default=1, nullable=False)
    reward_xp = Column(Integer, default=10, nullable=False)
    reward_stars = Column(Integer, default=0, nullable=False)
    reward_item_id = Column(Integer, ForeignKey("shop_items.id"), nullable=True)
    icon = Column(String(60), default="sparkles")
    unit = Column(String(30), default="lần")
    sort_order = Column(Integer, default=0)
    is_active = Column(Boolean, default=True, nullable=False)
    availability_conditions = Column(Text, nullable=True)  # JSON conditions
    created_at = Column(DateTime, default=datetime.utcnow)


class MissionPeriod(Base):
    """Chu kỳ nhiệm vụ theo timezone người dùng (Daily / Weekly / Monthly)"""
    __tablename__ = "mission_periods"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    period_type = Column(String(20), nullable=False, index=True)  # daily, weekly, monthly
    period_key = Column(String(30), nullable=False, index=True)  # YYYY-MM-DD, YYYY-Www, YYYY-MM
    period_start = Column(DateTime, nullable=False)
    period_end = Column(DateTime, nullable=False)
    timezone = Column(String(64), default="Asia/Ho_Chi_Minh", nullable=False)
    completion_bonus_claimed = Column(Boolean, default=False, nullable=False)
    completion_bonus_xp = Column(Integer, default=0, nullable=False)
    completion_bonus_stars = Column(Integer, default=0, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class UserMission(Base):
    """Tiến độ nhiệm vụ cụ thể của người dùng trong một chu kỳ"""
    __tablename__ = "user_missions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    mission_template_id = Column(Integer, ForeignKey("mission_templates.id"), nullable=False, index=True)
    template_key = Column(String(80), nullable=False, index=True)
    period_id = Column(Integer, ForeignKey("mission_periods.id"), nullable=False, index=True)
    period_type = Column(String(20), nullable=False, index=True)  # daily, weekly, monthly
    period_key = Column(String(30), nullable=False, index=True)
    period_start = Column(DateTime, nullable=False)
    period_end = Column(DateTime, nullable=False)
    current_progress = Column(Integer, default=0, nullable=False)
    target_progress = Column(Integer, default=1, nullable=False)
    reward_xp = Column(Integer, default=10, nullable=False)
    reward_stars = Column(Integer, default=0, nullable=False)
    reward_item_id = Column(Integer, ForeignKey("shop_items.id"), nullable=True)
    status = Column(String(30), default="IN_PROGRESS", nullable=False, index=True)  # LOCKED, IN_PROGRESS, COMPLETED_UNCLAIMED, CLAIMED, EXPIRED
    claimed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MissionEvent(Base):
    """Nhật ký sự kiện học tập thực tế (Event-driven + chống cộng trùng)"""
    __tablename__ = "mission_events"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    event_type = Column(String(60), nullable=False, index=True)
    event_reference_id = Column(String(120), nullable=False)
    idempotency_key = Column(String(200), unique=True, nullable=False, index=True)
    event_payload = Column(Text, nullable=True)
    processed_at = Column(DateTime, default=datetime.utcnow)


class MissionRewardClaim(Base):
    """Lịch sử nhận thưởng nhiệm vụ & thưởng hoàn thành chu kỳ (Idempotent)"""
    __tablename__ = "mission_reward_claims"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    mission_id = Column(Integer, ForeignKey("user_missions.id"), nullable=True, index=True)
    period_id = Column(Integer, ForeignKey("mission_periods.id"), nullable=True, index=True)
    claim_type = Column(String(30), default="mission", nullable=False)  # mission | period_bonus
    template_key = Column(String(80), nullable=False)
    period_type = Column(String(20), nullable=False)
    reward_xp = Column(Integer, default=0, nullable=False)
    reward_stars = Column(Integer, default=0, nullable=False)
    reward_item_id = Column(Integer, ForeignKey("shop_items.id"), nullable=True)
    transaction_id = Column(String(120), nullable=False)
    idempotency_key = Column(String(160), unique=True, nullable=False, index=True)
    claimed_at = Column(DateTime, default=datetime.utcnow)


class ChapterStarMilestoneClaim(Base):
    """P1: Rương Cột Mốc Sao theo từng Chương (Bronze / Silver / Gold — Idempotent)"""
    __tablename__ = "chapter_star_milestone_claims"
    __table_args__ = (
        UniqueConstraint("user_id", "stage_id", "tier_key", name="uq_chapter_star_milestone_claim"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    stage_id = Column(Integer, ForeignKey("stages.id"), nullable=False, index=True)
    tier_key = Column(String(20), nullable=False)  # bronze | silver | gold
    required_stars = Column(Integer, nullable=False)
    reward_xp = Column(Integer, default=0, nullable=False)
    bonus_hints = Column(Integer, default=0, nullable=False)
    bonus_shields = Column(Integer, default=0, nullable=False)
    claimed_at = Column(DateTime, default=datetime.utcnow)


class WordDictionaryCache(Base):
    """Cache từ điển Nhật-Việt chung toàn hệ thống (giảm gần như 0 token khi tra nghĩa)"""
    __tablename__ = "word_dictionary_cache"

    id = Column(Integer, primary_key=True, index=True)
    lookup_key = Column(String(160), unique=True, nullable=False, index=True)
    word_surface = Column(String(160), nullable=False)
    reading_kana = Column(String(200), nullable=True)
    romaji = Column(String(240), nullable=True)
    meaning_vi = Column(String(300), nullable=False)
    pos_label = Column(String(80), nullable=True)
    source = Column(String(30), default="builtin", nullable=False)  # builtin | ai
    created_at = Column(DateTime, default=datetime.utcnow)


class UserNotedWord(Base):
    """Từ / cụm từ tiếng Nhật người dùng dùng bút highlight lưu vào Sổ tay"""
    __tablename__ = "user_noted_words"
    __table_args__ = (
        UniqueConstraint("user_id", "word_surface", name="uq_user_noted_word_surface"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    word_surface = Column(String(160), nullable=False, index=True)
    reading_kana = Column(String(200), nullable=True)
    romaji = Column(String(240), nullable=True)
    meaning_vi = Column(String(300), nullable=False, default="")
    pos_label = Column(String(80), nullable=True)
    user_note = Column(Text, nullable=True)
    source_sentence_id = Column(Integer, ForeignKey("subtitle_sentences.id"), nullable=True)
    source_sentence_jp = Column(Text, nullable=True)
    source_sentence_vi = Column(Text, nullable=True)
    source_node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=True)
    lesson_title = Column(String(200), nullable=True)
    is_mastered = Column(Boolean, default=False, nullable=False)
    is_favorite = Column(Boolean, default=False, nullable=False)
    review_level = Column(Integer, default=0, nullable=False)  # 0..4 SRS level
    review_count = Column(Integer, default=0, nullable=False)
    next_review_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class UserSavedSentence(Base):
    """Câu hội thoại người dùng chủ động bookmark lưu vào Sổ tay cá nhân"""
    __tablename__ = "user_saved_sentences"
    __table_args__ = (
        UniqueConstraint("user_id", "japanese_text", name="uq_user_saved_sentence_jp"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    sentence_id = Column(Integer, ForeignKey("subtitle_sentences.id"), nullable=True)
    node_id = Column(Integer, ForeignKey("journey_nodes.id"), nullable=True)
    lesson_title = Column(String(200), nullable=True)
    japanese_text = Column(Text, nullable=False)
    romaji_text = Column(Text, nullable=True)
    vietnamese_text = Column(Text, nullable=False, default="")
    user_note = Column(Text, nullable=True)
    is_mastered = Column(Boolean, default=False, nullable=False)
    is_favorite = Column(Boolean, default=False, nullable=False)
    review_level = Column(Integer, default=0, nullable=False)
    review_count = Column(Integer, default=0, nullable=False)
    next_review_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)




