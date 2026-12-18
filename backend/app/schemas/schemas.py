from pydantic import BaseModel, EmailStr
from typing import List, Optional, Any, Dict
from datetime import datetime

# --- User & Auth ---
class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str
    companion_id: Optional[str] = "sakura"
    daily_minutes: Optional[int] = 10
    target_goal: Optional[str] = "daily_conversation"
    speaking_level: Optional[str] = "zero_beginner"

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserOut(BaseModel):
    id: int
    username: str
    email: EmailStr
    avatar_url: Optional[str]
    companion_id: Optional[str] = "amai"
    daily_minutes: Optional[int] = 10
    ai_provider: Optional[str] = "google_gemini"
    ai_model_id: Optional[str] = "gemini-2.5-flash"
    has_custom_api_key: Optional[bool] = False
    onboarding_completed: Optional[bool] = False
    streak_days: int
    total_xp: int
    available_xp: Optional[int] = 50
    total_stars: int
    level: int
    target_goal: str
    speaking_level: str

    class Config:
        from_attributes = True


# --- Lesson Completion & Watch & Speak XP Formula ---
class SentencePracticeResult(BaseModel):
    sentence_id: int
    best_accuracy: float  # 0 to 100
    attempts_count: int = 1

class CompleteLessonRequest(BaseModel):
    node_id: int
    user_id: int = 1
    results: List[SentencePracticeResult]
    idempotency_key: Optional[str] = None

class StreakCompletionResult(BaseModel):
    streak_increased: bool = False
    previous_streak: int = 0
    current_streak: int = 0
    streak_date: str = ""
    should_play_animation: bool = False


class CompleteLessonResponse(BaseModel):
    node_id: int
    total_sentences: int
    completed_sentences: int
    average_accuracy: float
    stars_earned: int
    additional_stars: int = 0
    sentence_xp: int           # Math.round(sum(best_accuracy/100))
    three_star_bonus: int      # 5 if stars == 3 else 0
    total_earned_xp: int       # sentence_xp + three_star_bonus
    delta_xp_awarded: int      # XP actually credited to user (minus previously awarded)
    total_user_xp: int         # New lifetime XP (for Level)
    available_xp: int          # New spendable XP (for Shop)
    total_user_stars: int = 0
    is_first_completion: bool
    streak_result: Optional[StreakCompletionResult] = None
    message: str


# --- Shop & Inventory ---
class ShopItemOut(BaseModel):
    id: int
    code: str
    name: str
    category: str
    rarity: str
    price_xp: int
    icon: str
    description: Optional[str] = None
    preview_url: Optional[str] = None
    character_type: Optional[str] = None
    is_owned: bool = False
    is_equipped: bool = False

    class Config:
        from_attributes = True

class ShopBuyRequest(BaseModel):
    item_id: Optional[int] = None
    item_code: Optional[str] = None
    user_id: int = 1
    idempotency_key: Optional[str] = None
    bond_points: Optional[int] = 0

class ShopBuyResponse(BaseModel):
    success: bool
    message: str
    item_id: int
    item_code: Optional[str] = None
    price_paid: int
    available_xp: int
    total_xp: Optional[int] = None
    reward_xp: Optional[int] = None
    streak_shields: Optional[int] = None
    already_processed: bool = False

class EquipItemRequest(BaseModel):
    item_id: Optional[int] = None
    item_code: Optional[str] = None
    user_id: int = 1
    is_equipped: bool = True
    character_type: Optional[str] = None

class InventoryMigrationRequest(BaseModel):
    user_id: int = 1
    owned_item_codes: List[str] = []
    equipped_frame_code: Optional[str] = None
    equipped_badge_code: Optional[str] = None
    equipped_outfit_amai: Optional[str] = None
    equipped_outfit_mika: Optional[str] = None
    streak_shields: int = 0


# --- AI Speaking & Chapter Boss ---
class AISpeakingTurnRequest(BaseModel):
    node_id: int
    user_id: int = 1
    user_message: str
    history: List[dict] = []

class AISpeakingTurnResponse(BaseModel):
    ai_reply: str
    ai_translation: str
    ai_furigana: Optional[str] = None
    grammar_tip: Optional[str] = None
    turn_status: str  # 'VALID_RESPONSE', 'OFF_TOPIC', 'NEED_CLARIFICATION'
    is_completed: bool = False
    xp_awarded: int = 0
    next_suggestions: List[str] = []

class ChapterBossTurnRequest(BaseModel):
    chapter_id: int = 1
    user_id: int = 1
    phase: int = 1  # 1: First Meeting, 2: Get to Know, 3: Let's Hang Out, 4: Final
    user_message: str
    history: List[dict] = []

class ChapterBossTurnResponse(BaseModel):
    phase: int
    ai_reply: str
    ai_translation: str
    ai_furigana: Optional[str] = None
    turn_status: str  # 'VALID_RESPONSE', 'OFF_TOPIC', 'NEED_CLARIFICATION'
    next_phase: Optional[int] = None
    is_completed: bool = False
    boss_rank: Optional[str] = None  # Bronze, Silver, Gold
    xp_awarded: int = 0
    badge_unlocked: Optional[str] = None


class OnboardingRequest(BaseModel):
    user_id: int = 1
    companion_id: str = "amai"               # amai, mika
    daily_minutes: int = 10                  # 5, 10, 15, 20, 30
    ai_provider: str = "google_gemini"       # google_gemini, builtin_offline
    ai_model_id: str = "gemini-2.5-flash"   # gemini-2.5-flash, gemini-1.5-flash, kotoha-rule-engine
    custom_api_key: Optional[str] = None     # Optional user Gemini key

class TestAIKeyRequest(BaseModel):
    api_key: str
    model_id: Optional[str] = "gemini-2.5-flash"

class TestAIKeyResponse(BaseModel):
    success: bool
    message: str
    model_id: Optional[str] = None

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    user: UserOut


# --- Video Lesson & Subtitles ---
class SentenceOut(BaseModel):
    id: int
    order_index: int
    start_time: float
    end_time: float
    speaker: str
    japanese_text: str
    furigana_text: Optional[str] = None
    romaji_text: Optional[str] = None
    vietnamese_text: str
    grammar_tip: Optional[str] = None
    sample_audio_url: Optional[str] = None
    original_audio_name: Optional[str] = None
    alignment_confidence: Optional[float] = 1.0
    alignment_status: Optional[str] = "ALIGNED"
    review_notes: Optional[str] = None
    latest_result: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True

class UpdateSentenceTimelineRequest(BaseModel):
    start_time: float
    end_time: float
    alignment_status: Optional[str] = "ALIGNED"
    review_notes: Optional[str] = None


class VideoLessonOut(BaseModel):
    id: int
    title: str
    scenario_context: Optional[str]
    video_url: str
    thumbnail_url: Optional[str]
    duration_seconds: int
    difficulty: str
    sentences: List[SentenceOut] = []

    class Config:
        from_attributes = True


# --- Journey & Map ---
class NodeOut(BaseModel):
    id: int
    order_index: int
    title: str
    description: Optional[str]
    node_type: str  # VIDEO_SHADOWING, AI_SPEAKING, LUCKY, CHAPTER_BOSS
    xp_reward: int
    pos_x: float
    pos_y: float
    is_unlocked: bool = False
    is_completed: bool = False
    stars_earned: int = 0
    high_score: float = 0.0
    node_key: Optional[str] = None
    sentence_count: int = 0
    checkpoint_start_sentence: Optional[int] = None
    checkpoint_end_sentence: Optional[int] = None
    source_lesson_id: Optional[int] = None
    lucky_claimed: bool = False
    lucky_reward_title: Optional[str] = None
    lucky_claimed_at: Optional[str] = None

    class Config:
        from_attributes = True


class StageOut(BaseModel):
    id: int
    order_index: int
    title: str
    description: Optional[str]
    banner_color: str
    icon: str
    nodes: List[NodeOut] = []

    class Config:
        from_attributes = True


class JourneyMapOut(BaseModel):
    stages: List[StageOut]
    current_node_id: Optional[int]
    user_streak: int
    user_xp: int
    user_available_xp: int = 0
    user_stars: int
    user_streak_shields: int = 0
    user_longest_streak: int = 0


# --- Speaking & AI Assessment ---
class WordFeedback(BaseModel):
    word: str
    status: str  # 'correct', 'warning', 'error', 'unconfident'
    expected_reading: Optional[str] = None
    reading_kana: Optional[str] = None
    score: Optional[float] = None
    start: Optional[float] = None
    end: Optional[float] = None
    confidence: Optional[float] = None
    error_reason: Optional[str] = None
    recognized_text: Optional[str] = None

class SpeechEvaluationRequest(BaseModel):
    sentence_id: int
    transcribed_text: Optional[str] = None  # text if frontend already used STT
    # If sending raw audio, multipart form endpoint is used

class SpeechEvaluationResponse(BaseModel):
    sentence_id: int
    transcribed_text: str
    target_text: str
    accuracy_score: float  # 0 - 100
    fluency_score: float   # 0 - 100
    pronunciation_score: float # 0 - 100
    overall_score: float   # 0 - 100

    # 4-Axis Multi-dimensional Metrics
    phoneme_score: Optional[float] = None
    pitch_score: Optional[float] = None
    mora_score: Optional[float] = None
    pause_score: Optional[float] = None
    mora_pacing: Optional[float] = None
    pitch_pattern: Optional[str] = None
    rhythm_score: Optional[float] = None
    completeness_score: Optional[float] = None
    user_audio_url: Optional[str] = None
    strengths: Optional[List[str]] = None
    improvements: Optional[List[str]] = None
    smart_feedback: Optional[Dict[str, Any]] = None
    component_scores: Optional[Dict[str, Any]] = None

    words_feedback: List[WordFeedback]
    morae_feedback: Optional[List[Dict[str, Any]]] = None
    ai_advice: str
    xp_earned: int
    stars_awarded: int     # 1, 2, or 3
    is_passed: bool
    status: Optional[str] = "success"
    need_rerecord: Optional[bool] = False
    error_code: Optional[str] = None
    confidence: Optional[float] = None
    job_id: Optional[str] = None
    stage: Optional[str] = "detail"
    is_detail_ready: Optional[bool] = True


# --- Roleplay ---
class RoleplayScenarioOut(BaseModel):
    id: int
    title: str
    topic: str
    user_role: str
    ai_role: str
    context_description: str
    initial_ai_message: str
    initial_ai_translation: Optional[str]
    suggested_answers: List[str] = []

class RoleplayMessageRequest(BaseModel):
    scenario_id: int
    user_message: str
    history: List[dict] = []  # [{"role": "user"|"assistant", "content": "..."}]

class RoleplayMessageResponse(BaseModel):
    ai_reply: str
    ai_translation: str
    ai_furigana: Optional[str]
    grammar_tip: Optional[str]
    speaking_rating: Optional[str] = None
    next_suggestions: List[str] = []


# --- Assistant Q&A (Siri / Google Assistant Mode) ---
class AssistantAskRequest(BaseModel):
    question: str
    user_id: int = 1
    language: Optional[str] = "auto"
    history: List[dict] = []

class AssistantAskResponse(BaseModel):
    japanese_reply: str
    romaji_reply: str
    vietnamese_explanation: str
    example_sentence: Optional[str] = None
    cultural_tip: Optional[str] = None
    quick_suggestions: List[str] = []


# --- Badges & Gamification ---
class BadgeOut(BaseModel):
    id: int
    code: str
    title: str
    description: str
    icon: str
    is_unlocked: bool = False
    unlocked_at: Optional[datetime] = None

    class Config:
        from_attributes = True
