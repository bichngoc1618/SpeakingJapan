import hashlib
import json
import logging
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.models import (
    AISpeakingAttempt,
    AISpeakingReviewSentence,
    AISpeakingSession,
    JourneyNode,
    NodeConversationScript,
    Stage,
    SubtitleSentence,
    User,
    UserHintWallet,
    UserNodeProgress,
    VideoLesson,
    XPLedger,
)
from app.services.gamification_service import GamificationService

logger = logging.getLogger(__name__)

EMPTY_STATE_JP = "まずはビデオレッスンを完成させましょう！"
EMPTY_STATE_VI = "Hãy hoàn thành một bài học video trước nhé!"
INTRO_GREETING_JP = "こんにちは！今日は今まで勉強した日本語を使って、一緒に会話してみましょう！"
INTRO_GREETING_VI = "Xin chào! Hôm nay chúng ta hãy cùng sử dụng tiếng Nhật đã học để trò chuyện nhé!"

LOCAL_AI_URL = "http://127.0.0.1:8001/api/assistant/chat"


def _strip_think_tags(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"```json\s*|\s*```", "", cleaned).strip()
    return cleaned


def _normalize_jp(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text).strip().lower()
    s = re.sub(r"[。、！？!?,.\s　「」『』（）()…・〜~ー-]+", "", s)
    return s


def _katakana_to_hiragana(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


_KANJI_EVAL_MAP: List[Tuple[str, str]] = [
    ("初めまして", "はじめまして"),
    ("初め", "はじめ"),
    ("宜しく", "よろしく"),
    ("お願い", "おねがい"),
    ("願い", "ねがい"),
    ("致し", "いたし"),
    ("嬉しい", "うれしい"),
    ("嬉し", "うれし"),
    ("有り難う", "ありがとう"),
    ("有難う", "ありがとう"),
    ("申し訳", "もうしわけ"),
    ("恐れ入", "おそれい"),
    ("助かり", "たすかり"),
    ("頂き", "いただき"),
    ("戴き", "いただき"),
    ("ご馳走", "ごちそう"),
    ("大丈夫", "だいじょうぶ"),
    ("一緒", "いっしょ"),
    ("元気", "げんき"),
    ("天気", "てんき"),
    ("暖か", "あたたか"),
    ("温か", "あたたか"),
    ("気持ち", "きもち"),
    ("晴れ", "はれ"),
    ("名前", "なまえ"),
    ("申します", "もうします"),
    ("言います", "いいます"),
    ("出身", "しゅっしん"),
    ("生まれ", "うまれ"),
    ("参り", "まいり"),
    ("来ました", "きました"),
    ("来ます", "きます"),
    ("行きま", "いきま"),
    ("行こう", "いこう"),
    ("行け", "いけ"),
    ("帰りま", "かえりま"),
    ("帰ろう", "かえろう"),
    ("帰れ", "かえれ"),
    ("用事", "ようじ"),
    ("予定", "よてい"),
    ("都合", "つごう"),
    ("部活", "ぶかつ"),
    ("仕事", "しごと"),
    ("残業", "ざんぎょう"),
    ("無理", "むり"),
    ("今度", "こんど"),
    ("明日", "あした"),
    ("お先", "おさき"),
    ("先に", "さきに"),
    ("気をつけ", "きをつけ"),
    ("一人", "ひとり"),
    ("二人", "ふたり"),
    ("一つ", "ひとつ"),
    ("二つ", "ふたつ"),
    ("お水", "おみず"),
    ("注文", "ちゅうもん"),
]


def _canonicalize_jp_for_eval(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text).strip()
    for k, v in _KANJI_EVAL_MAP:
        s = s.replace(k, v)
    s = _katakana_to_hiragana(s)
    return _normalize_jp(s)


_NON_NAME_WORDS = {
    "わからない", "わかりません", "しらない", "しりません", "いいてんき", "げんき",
    "がくせい", "せんせい", "かいしゃいん", "だいじょうぶ", "そう", "そうです",
    "ちがいます", "すみません", "ごめんなさい", "ごめん", "もういちど", "なに",
    "なん", "どこ", "だれ", "しゅっしん", "べとなむ", "にほん", "ありがとう",
    "いいです", "あなた", "わたし", "ぼく", "おれ", "はい", "いいえ",
}


def _extract_spoken_name(transcript: str) -> Optional[str]:
    if not transcript:
        return None
    s = unicodedata.normalize("NFKC", transcript).strip()
    # Strip leading greetings and first-person topic phrases repeatedly
    lead_pat = re.compile(
        r"^(?:はじめまして|初めまして|こんにちは|こんばんは|おはようございます|おはよう|"
        r"あ、|あっ、|えっと、|えーと、|あの、|はい、|うん、|"
        r"私の名前は|わたしのなまえは|名前は|なまえは|私は|わたしは|ぼくは|僕は|俺は|おれは|"
        r"[。、．，.!！?？\s　])+"
    )
    trail_pat = re.compile(
        r"(?:どうぞよろしくお願いします|どうぞよろしくおねがいします|どうぞよろしく|"
        r"宜しくお願い致します|宜しくお願いします|よろしくお願いします|よろしくおねがいします|よろしくね|よろしく|"
        r"と申します|ともうします|といいます|と言います|です|だよ|だ|ちゃん|くん|さん|"
        r"[。、．，.!！?？\s　])+$"
    )
    prev = None
    while s and s != prev:
        prev = s
        s = lead_pat.sub("", s).strip()
        s = trail_pat.sub("", s).strip()
    if not s or len(s) > 16:
        return None
    canon = _canonicalize_jp_for_eval(s)
    if not canon or canon in _NON_NAME_WORDS:
        return None
    if any(bad in canon for bad in ("からきま", "しゅっしん", "わかりま", "てんき", "もういちど", "おねがい")):
        return None
    return s


_VN_NAME_KATAKANA: Dict[str, str] = {
    "ngoc": "ゴック", "minh": "ミン", "nam": "ナム", "linh": "リン", "an": "アン",
    "anh": "アイン", "huong": "フオン", "phuong": "フオン", "thao": "タオ", "trang": "チャン",
    "huy": "フイ", "tuan": "トゥアン", "lan": "ラン", "mai": "マイ", "ha": "ハ",
    "duc": "ドゥック", "long": "ロン", "quynh": "クイン", "dung": "ズン", "khanh": "カイン",
    "vy": "ヴィ", "vi": "ヴィ", "yen": "イェン", "nhi": "ニー", "uyen": "ウエン",
    "thanh": "タイン", "thinh": "ティン", "dat": "ダット", "phuc": "フック", "loc": "ロック",
    "hoa": "ホア", "hung": "フン", "hai": "ハイ", "son": "ソン", "quan": "クアン",
    "kien": "キエン", "중": "チュン", "trung": "チュン", "hieu": "ヒエウ", "hoang": "ホアン",
    "bao": "バオ", "chau": "チャウ", "giang": "ザン", "ngan": "ガン", "thu": "トゥー",
    "thuy": "トゥイ", "tam": "タム", "tai": "タイ", "tien": "ティエン", "tri": "チー",
    "vinh": "ヴィン", "khoa": "コア", "khang": "カン", "lam": "ラム", "my": "ミー",
}


def _strip_vn_accents(text: str) -> str:
    s = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


_KATAKANA_TO_VI_DISPLAY: Dict[str, str] = {
    "アオイ": "Aoi", "ミカ": "Mika", "アマイ": "Amai", "タナカ": "Tanaka",
    "ゴック": "Ngọc", "ミン": "Minh", "ナム": "Nam", "リン": "Linh", "アン": "An",
    "アイン": "Anh", "フオン": "Hương", "タオ": "Thảo", "チャン": "Trang", "フイ": "Huy",
    "トゥアン": "Tuấn", "ラン": "Lan", "マイ": "Mai", "ハ": "Hà", "ドゥック": "Đức",
    "ロン": "Long", "クイン": "Quỳnh", "ズン": "Dũng", "カイン": "Khánh", "ヴィ": "Vy",
}


def _format_user_name_for_jp_vi(raw_name: str) -> Tuple[str, str]:
    """Return (short_display_vi, natural_jp_name_for_tts)."""
    clean = (raw_name or "").strip()
    if _contains_japanese(clean):
        vi_disp = _KATAKANA_TO_VI_DISPLAY.get(clean, clean)
        return (vi_disp, clean)
    parts = [p for p in re.split(r"\s+", clean) if p]
    given_vi = parts[-1] if parts else clean
    ascii_key = re.sub(r"[^a-zA-Z]", "", _strip_vn_accents(given_vi)).lower()
    jp_kata = _VN_NAME_KATAKANA.get(ascii_key)
    if jp_kata:
        return (given_vi, jp_kata)
    ascii_clean = _strip_vn_accents(given_vi)
    return (given_vi, ascii_clean or given_vi)


def _contains_japanese(text: str) -> bool:
    if not text:
        return False
    return bool(re.search(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", text))


def _is_likely_vietnamese_only(text: str) -> bool:
    if not text or _contains_japanese(text):
        return False
    # Contains Vietnamese diacritics or ASCII Latin words without Japanese
    return bool(re.search(r"[a-zA-Zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", text, re.IGNORECASE))


def _derive_topic_label(node_title: Optional[str], lesson_title: Optional[str]) -> str:
    raw = (node_title or lesson_title or "Giao tiếp tiếng Nhật").strip()
    # Strip prefixes like "Ải 1.1 • " or "Bài 1:"
    if "•" in raw:
        raw = raw.split("•", 1)[1].strip()
    elif ":" in raw:
        raw = raw.split(":", 1)[1].strip()
    return raw or "Giao tiếp tiếng Nhật"


def _build_keyword_hint_dict(ref_sent: Dict[str, Any]) -> str:
    jp = (ref_sent.get("japanese_text") or "").strip()
    vi = (ref_sent.get("vietnamese_text") or "").strip()
    tokens = [t for t in re.split(r"[、。！？\s　]+", jp) if t]
    if "ベトナム" in jp:
        return "ベトナム / 〜から来ました (đến từ Việt Nam)"
    if "アオイ" in jp:
        return "私はアオイです / 〜です (Giới thiệu tên)"
    if "田中" in jp:
        return "はじめまして / 田中です (Làm quen)"
    key = tokens[0] if tokens else jp
    return f"「{key}」 ({vi})"


def _build_keyword_hint(sentence: AISpeakingReviewSentence) -> str:
    jp = sentence.japanese_text.strip()
    tokens = [t for t in re.split(r"[、。！？\s　]+", jp) if t]
    if "ベトナム" in jp:
        return "ベトナム (Việt Nam)"
    if "アオイ" in jp:
        return "アオイ (Tên riêng: Aoi)"
    if "田中" in jp:
        return "田中 (Tên riêng: Tanaka)"
    key = tokens[0] if tokens else jp
    return f"「{key}」 ({sentence.vietnamese_text})"


def _build_structure_hint(
    sentence: AISpeakingReviewSentence,
    last_user_transcript: Optional[str] = None,
) -> str:
    jp = sentence.japanese_text.strip()
    masked = jp
    replacements = [
        (r"ベトナム|日本|東京|大阪|ハノイ|ホーチミン", "_____"),
        (r"アオイ|田中|さくら|山田|先生|さん", "_____"),
        (r"私|わたし|ぼく", "_____"),
    ]
    for pattern, repl in replacements:
        masked_try = re.sub(pattern, repl, masked, count=1)
        if masked_try != masked:
            masked = masked_try
            break
    if masked == jp and len(jp) > 4:
        cut = max(2, len(jp) // 2)
        masked = "_____ " + jp[cut:]
    if last_user_transcript and _contains_japanese(last_user_transcript):
        return f"Bạn đã có từ khóa rồi! Thử ghép vào khung: 「{masked}」"
    return f"「{masked}」"


def _natural_question_for_target(
    target_jp: str,
    target_vi: str = "",
    variant: int = 0,
) -> Tuple[str, str, str]:
    """Generate a short, natural Japanese friend question (3-15 words) matching the target."""
    jp = target_jp or ""
    if any(k in jp for k in ("こんにちは", "おはよう", "こんばんは")):
        if variant == 0:
            return ("こんにちは！お元気ですか？", "こんにちは！おげんきですか？", "Xin chào! Bạn khỏe không?")
        return ("こんにちは！今日はいい天気ですね。", "こんにちは！きょうは いいてんきですね。", "Chào bạn! Hôm nay trời đẹp quá nhỉ.")
    if any(k in jp for k in ("アオイ", "田中", "名前", "はじめまして")):
        if variant == 0:
            return ("はじめまして！お名前は？", "はじめまして！おなまえは？", "Rất vui được gặp bạn! Bạn tên là gì?")
        return ("すみません、お名前を教えてくれますか？", "すみません、おなまえを おしえてくれますか？", "Xin lỗi, bạn cho mình biết tên được không?")
    if any(k in jp for k in ("から来", "出身")):
        if variant == 0:
            return ("そうなんですね！どこから来ましたか？", "そうなんですね！どこから きましたか？", "Vậy à! Bạn đến từ đâu thế?")
        return ("出身はどこですか？", "しゅっしんは どこですか？", "Quê quán của bạn ở đâu vậy?")
    if any(k in jp for k in ("一緒", "帰")):
        if variant == 0:
            return ("授業が終わりましたね。これから帰りますか？", "じゅぎょうが おわりましたね。これから かえりますか？", "Tan học rồi nhỉ. Bây giờ bạn về chưa?")
        return ("もう帰る時間ですね！", "もう かえる じかんですね！", "Đến giờ về rồi nhỉ!")
    if any(k in jp for k in ("ありがとう",)):
        return ("はい、これどうぞ！お土産です。", "はい、これ どうぞ！おみやげです。", "Nè, tặng bạn món quà nhỏ này!")
    if any(k in jp for k in ("さようなら", "また明日")):
        return ("そろそろ帰りますね。また明日！", "そろそろ かえりますね。また あした！", "Mình về đây nhé. Hẹn gặp lại ngày mai!")
    if any(k in jp for k in ("ごめんなさい", "すみません")):
        return ("あ、大丈夫ですか？ミルクがこぼれましたよ。", "あ、だいじょうぶですか？", "Ôi, bạn có sao không? Sữa bị đổ rồi kìa.")
    # Generic natural short prompt
    return ("そうなんですね！もう少し教えてくれますか？", "そうなんですね！もうすこし おしえてくれますか？", f"Vậy à! Bạn nói thêm về ý \"{target_vi}\" nhé!")


CANONICAL_NODE6_TURNS: List[Dict[str, Any]] = [
    {
        "turn_id": 1,
        "turn_index": 1,
        "lesson_id": 1,
        "scene_id": "classroom",
        "camera_position": "medium",
        "scene_assets": ["classroom_window", "sunbeams", "schoolyard_view"],
        "character_assets": ["boru"],
        "object_assets": [],
        "animation_triggers": ["hello", "sunlight"],
        "goal": "Chào hỏi buổi chiều",
        "required_action": "Đáp lại lời chào buổi chiều với BORU",
        "ai_message": "こんにちは！今日はいい天気ですね。",
        "ai_translation": "Chào bạn! Hôm nay thời tiết đẹp quá nhỉ.",
        "ai_line_jp": "こんにちは！今日はいい天気ですね。",
        "ai_line_furigana": "こんにちは！きょうは いいてんきですね。",
        "ai_line_vi": "Chào bạn! Hôm nay thời tiết đẹp quá nhỉ.",
        "communication_intent": "greeting",
        "expected_response_meaning": "Người học đáp lại lời chào",
        "expected_meaning": "Người học đáp lại lời chào",
        "reference_answers": ["こんにちは。"],
        "accepted_expressions": [
            "こんにちは。",
            "はい、こんにちは。",
            "こんにちは！いい天気ですね。",
        ],
        "accepted_intents": ["greeting_response"],
        "required_information": ["greeting"],
        "optional_information": ["weather_comment"],
        "evaluation_rules": "Chỉ cần người học đáp lại lời chào (ví dụ: こんにちは). Không bắt buộc bình luận thời tiết.",
        "next_turn_id": 2,
        "target_sentence_ids": [1, 2],
        "hint_translation": "BORU đang chào bạn và nhận xét hôm nay thời tiết đẹp.",
        "hint_grammar": "Có thể dùng cách đáp lại lời chào đơn giản:\n「こんにちは」",
        "hint_answer": "こんにちは。",
        "hints": {
            "level_1_situation": "BORU đang chào bạn và nhận xét hôm nay thời tiết đẹp.",
            "level_2_keywords": "Có thể dùng cách đáp lại lời chào đơn giản:\n「こんにちは」",
            "level_3_example_jp": "こんにちは。",
            "level_3_example_furigana": "こんにちは。",
            "level_3_example_vi": "Chào bạn ạ.",
        },
    },
    {
        "turn_id": 2,
        "turn_index": 2,
        "lesson_id": 2,
        "scene_id": "classroom",
        "camera_position": "closeup",
        "scene_assets": ["classroom_window", "chalkboard"],
        "character_assets": ["boru"],
        "object_assets": [],
        "animation_triggers": ["talk"],
        "goal": "Giới thiệu tên",
        "required_action": "Trả lời câu hỏi về tên của bạn",
        "ai_message": "はじめまして！お名前は何ですか？",
        "ai_translation": "Rất vui được gặp bạn! Bạn tên là gì?",
        "ai_line_jp": "はじめまして！お名前は何ですか？",
        "ai_line_furigana": "はじめまして！おなまえは なんですか？",
        "ai_line_vi": "Rất vui được gặp bạn! Bạn tên là gì?",
        "communication_intent": "self_introduction_name",
        "expected_response_meaning": "Người học giới thiệu tên bản thân",
        "expected_meaning": "Người học giới thiệu tên bản thân",
        "reference_answers": ["私はアオイです。よろしくお願いします。"],
        "accepted_expressions": [
            "私はアオイです。よろしくお願いします。",
            "アオイです。",
            "私の名前はアオイです。",
            "アオイと申します。よろしくお願いします。",
            "私はアオイです。",
        ],
        "accepted_intents": ["state_name", "self_introduction"],
        "required_information": ["name"],
        "optional_information": ["polite_closing"],
        "evaluation_rules": "Đạt nếu người học giới thiệu được tên (như アオイです / 私は〜です / 私の名前は〜です). Không bắt buộc phải nói thêm よろしくお願いします.",
        "next_turn_id": 3,
        "target_sentence_ids": [3, 4, 5, 6],
        "hint_translation": "Bạn tên là gì?",
        "hint_grammar": "「私は～です」\nGiải thích: Dùng để giới thiệu tên hoặc thông tin bản thân.",
        "hint_answer": "私はアオイです。",
        "hints": {
            "level_1_situation": "Bạn tên là gì?",
            "level_2_keywords": "「私は～です」\nGiải thích: Dùng để giới thiệu tên hoặc thông tin bản thân.",
            "level_3_example_jp": "私はアオイです。",
            "level_3_example_furigana": "私（わたし）はアオイです。",
            "level_3_example_vi": "Tôi tên là Aoi.",
        },
    },
    {
        "turn_id": 3,
        "turn_index": 3,
        "lesson_id": 3,
        "scene_id": "school_yard",
        "camera_position": "wide",
        "scene_assets": ["sakura_trees", "school_building", "sakura_petals"],
        "character_assets": ["boru"],
        "object_assets": [],
        "animation_triggers": ["sakura_petals"],
        "goal": "Hỏi quê quán",
        "required_action": "Trả lời quốc gia hoặc quê quán của bạn",
        "ai_message": "アオイさんですね！どこから来ましたか？",
        "ai_translation": "Bạn là Aoi nhỉ! Bạn đến từ đâu?",
        "ai_line_jp": "アオイさんですね！どこから来ましたか？",
        "ai_line_furigana": "アオイさんですね！どこから きましたか？",
        "ai_line_vi": "Bạn là Aoi nhỉ! Bạn đến từ đâu?",
        "communication_intent": "origin_inquiry",
        "expected_response_meaning": "Người học nói về quốc gia hoặc quê quán",
        "expected_meaning": "Người học nói về quốc gia hoặc quê quán",
        "reference_answers": ["ベトナムから来ました。よろしくね。"],
        "accepted_expressions": [
            "ベトナムから来ました。",
            "私はベトナムから来ました。",
            "ベトナム出身です。",
            "ベトナムから来ました。よろしくお願いします。",
            "ベトナムから来ました。よろしくね。",
        ],
        "accepted_intents": ["state_origin"],
        "required_information": ["country_or_origin"],
        "optional_information": ["friendly_closing"],
        "evaluation_rules": "Đạt nếu nêu được nơi đến/quốc gia (ví dụ ベトナムから来ました / ベトナム出身です). Không bắt buộc nhắc lại tên hay thêm よろしくね.",
        "next_turn_id": 4,
        "target_sentence_ids": [10, 11, 12, 13, 14, 15, 16],
        "hint_translation": "Bạn đến từ đâu?",
        "hint_grammar": "「～から来ました」\nCấu trúc: Tên quốc gia + から来ました.\nGiải thích: Dùng để diễn đạt mình đến từ đâu.",
        "hint_answer": "ベトナムから来ました。",
        "hints": {
            "level_1_situation": "Bạn đến từ đâu?",
            "level_2_keywords": "「～から来ました」\nCấu trúc: Tên quốc gia + から来ました.\nGiải thích: Dùng để diễn đạt mình đến từ đâu.",
            "level_3_example_jp": "ベトナムから来ました。",
            "level_3_example_furigana": "ベトナムから来（き）ました。",
            "level_3_example_vi": "Mình đến từ Việt Nam.",
        },
    },
    {
        "turn_id": 4,
        "turn_index": 4,
        "lesson_id": 4,
        "scene_id": "school_hallway",
        "camera_position": "medium",
        "scene_assets": ["hallway_doors", "afternoon_sun", "exit_door"],
        "character_assets": ["boru"],
        "object_assets": [],
        "animation_triggers": ["invite_walk"],
        "goal": "Rủ nhau cùng về",
        "required_action": "Chấp nhận lời mời cùng về",
        "ai_message": "授業が終わりましたね！もう帰るの？よかったら一緒に帰らない？",
        "ai_translation": "Tan học rồi nhỉ! Cậu về luôn bây giờ hả? Nếu được thì chúng mình cùng về nhé?",
        "ai_line_jp": "授業が終わりましたね！もう帰るの？よかったら一緒に帰らない？",
        "ai_line_furigana": "じゅぎょうが おわりましたね！もう かえるの？よかったら いっしょに かえらない？",
        "ai_line_vi": "Tan học rồi nhỉ! Cậu về luôn bây giờ hả? Nếu được thì chúng mình cùng về nhé?",
        "communication_intent": "invitation_to_go_home",
        "expected_response_meaning": "Người học hiểu và chấp nhận lời mời cùng về",
        "expected_meaning": "Người học hiểu và chấp nhận lời mời cùng về",
        "reference_answers": ["うん、いいよ、行こう！"],
        "accepted_expressions": [
            "うん、いいよ！",
            "いいよ、行こう！",
            "うん、一緒に帰ろう！",
            "もちろん！行こう！",
            "うん、帰ろう！",
            "うん、いいよ、行こう！",
        ],
        "accepted_intents": ["accept_invitation"],
        "required_information": ["accept_or_respond_invitation"],
        "optional_information": [],
        "evaluation_rules": "Đạt nếu người học đồng ý/chấp nhận lời mời cùng về một cách tự nhiên. Không yêu cầu giới thiệu lại tên hay quê quán.",
        "next_turn_id": 5,
        "target_sentence_ids": [17, 18, 19, 20, 21, 22],
        "hint_translation": "BORU hỏi bạn có muốn cùng về không.",
        "hint_grammar": "「いいよ」 = Được chứ.\n「一緒に帰ろう」 = Cùng về nhé.\nGiải thích: Có thể dùng cách diễn đạt thân mật để đồng ý lời mời.",
        "hint_answer": "うん、いいよ！行こう！",
        "hints": {
            "level_1_situation": "BORU hỏi bạn có muốn cùng về không.",
            "level_2_keywords": "「いいよ」 = Được chứ.\n「一緒に帰ろう」 = Cùng về nhé.\nGiải thích: Có thể dùng cách diễn đạt thân mật để đồng ý lời mời.",
            "level_3_example_jp": "うん、いいよ！行こう！",
            "level_3_example_furigana": "うん、いいよ！行（い）こう！",
            "level_3_example_vi": "Được chứ! Chúng mình đi thôi!",
        },
    },
    {
        "turn_id": 5,
        "turn_index": 5,
        "lesson_id": 5,
        "scene_id": "school_yard",
        "camera_position": "wide",
        "scene_assets": ["sakura_trees", "school_gate"],
        "character_assets": ["boru", "tanaka"],
        "object_assets": [],
        "animation_triggers": ["tanaka_enter", "wave"],
        "goal": "Làm quen bạn mới",
        "required_action": "Chào hỏi và giới thiệu bản thân với người mới",
        "ai_message": "あ、田中さんだ！こちらの方は私の友達です。挨拶しましょう！",
        "ai_translation": "A, bạn Tanaka kìa! Đây là bạn của mình. Hãy chào làm quen nhé!",
        "ai_line_jp": "あ、田中さんだ！こちらの方は私の友達です。挨拶しましょう！",
        "ai_line_furigana": "あ、たなかさんだ！こちらのかたは わたしのともだちです。あいさつしましょう！",
        "ai_line_vi": "A, bạn Tanaka kìa! Đây là bạn của mình. Hãy chào làm quen nhé!",
        "communication_intent": "meet_new_friend",
        "expected_response_meaning": "Người học chào hỏi và giới thiệu bản thân với người mới",
        "expected_meaning": "Người học chào hỏi và giới thiệu bản thân với người mới",
        "reference_answers": ["はじめまして。アオイです。よろしくお願いします。"],
        "accepted_expressions": [
            "はじめまして。アオイです。よろしくお願いします。",
            "はじめまして。よろしくお願いします。",
            "アオイです。よろしくお願いします。",
            "はじめまして！",
        ],
        "accepted_intents": ["greet_new_friend", "self_introduction"],
        "required_information": ["first_meeting_greeting"],
        "optional_information": ["name"],
        "evaluation_rules": "Đạt nếu người học chào làm quen với người mới gặp (はじめまして / よろしくお願いします / giới thiệu tên). Không yêu cầu trả lời thời tiết hay quê quán.",
        "next_turn_id": 6,
        "target_sentence_ids": [23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33],
        "hint_translation": "BORU đang giới thiệu bạn của mình. Hãy chào hỏi người mới.",
        "hint_grammar": "「はじめまして」 = Rất vui được gặp bạn lần đầu.\n「よろしくお願いします」 = Mong được giúp đỡ / Rất mong được làm quen.",
        "hint_answer": "はじめまして。アオイです。よろしくお願いします。",
        "hints": {
            "level_1_situation": "BORU đang giới thiệu bạn của mình. Hãy chào hỏi người mới.",
            "level_2_keywords": "「はじめまして」 = Rất vui được gặp bạn lần đầu.\n「よろしくお願いします」 = Mong được giúp đỡ / Rất mong được làm quen.",
            "level_3_example_jp": "はじめまして。アオイです。よろしくお願いします。",
            "level_3_example_furigana": "はじめまして。アオイです。よろしくお願（ねが）いします。",
            "level_3_example_vi": "Rất vui được gặp bạn. Mình là Aoi. Rất mong được bạn giúp đỡ.",
        },
    },
    {
        "turn_id": 6,
        "turn_index": 6,
        "lesson_id": 6,
        "scene_id": "school_yard",
        "camera_position": "medium",
        "scene_assets": ["sakura_trees"],
        "character_assets": ["boru"],
        "object_assets": ["gift_box"],
        "animation_triggers": ["gift_box_open", "sparkles"],
        "goal": "Nhận quà và cảm ơn",
        "required_action": "Cảm ơn khi nhận quà",
        "ai_message": "あ、田中さんがプレゼントをくれましたよ！何かお礼を言いましょう！",
        "ai_translation": "Ồ, Tanaka cho cậu quà kìa! Hãy nói gì với cậu ấy nhé!",
        "ai_line_jp": "あ、田中さんがプレゼントをくれましたよ！何かお礼を言いましょう！",
        "ai_line_furigana": "あ、たなかさんが プレゼントを くれましたよ！なにか おれいを いいましょう！",
        "ai_line_vi": "Ồ, Tanaka cho cậu quà kìa! Hãy nói gì với cậu ấy nhé!",
        "communication_intent": "gratitude_for_gift",
        "expected_response_meaning": "Người học bày tỏ sự cảm ơn khi nhận quà",
        "expected_meaning": "Người học bày tỏ sự cảm ơn khi nhận quà",
        "reference_answers": ["ありがとうございます！"],
        "accepted_expressions": [
            "ありがとうございます！",
            "どうもありがとうございます。",
            "ありがとう！",
            "わあ、ありがとうございます！",
            "うれしいです。ありがとうございます！",
        ],
        "accepted_intents": ["express_gratitude"],
        "required_information": ["gratitude"],
        "optional_information": ["happiness_reaction"],
        "evaluation_rules": "Đạt nếu người học nói lời cảm ơn tự nhiên (ありがとう / ありがとうございます). Không bắt buộc nhắc lại tên món quà.",
        "next_turn_id": None,
        "target_sentence_ids": [34, 35, 36, 37, 38, 39, 40],
        "hint_translation": "BORU đang tặng bạn bánh kẹo. Hãy nói lời cảm ơn.",
        "hint_grammar": "「ありがとうございます」 = Cảm ơn bạn.\n「どうもありがとうございます」 = Cảm ơn bạn rất nhiều.",
        "hint_answer": "ありがとうございます！",
        "hints": {
            "level_1_situation": "BORU đang tặng bạn bánh kẹo. Hãy nói lời cảm ơn.",
            "level_2_keywords": "「ありがとうございます」 = Cảm ơn bạn.\n「どうもありがとうございます」 = Cảm ơn bạn rất nhiều.",
            "level_3_example_jp": "ありがとうございます！",
            "level_3_example_furigana": "ありがとうございます！",
            "level_3_example_vi": "Cảm ơn bạn nhiều lắm!",
        },
    },
]

CANONICAL_CHAPTER1_PART2_TURNS: List[Dict[str, Any]] = [
    {
        "turn_id": 1,
        "turn_index": 1,
        "lesson_id": 5,
        "scene_id": "school_gate",
        "camera_position": "medium",
        "speaker": "ai",
        "ai_line_ja": "あ、おはようございます！今日もいい天気ですね。",
        "ai_line_furi": "あ、おはようございます！きょうもいい てんきですね。",
        "ai_line_vi": "À, chào buổi sáng! Hôm nay trời đẹp quá nhỉ.",
        "goal": "Chào buổi sáng lịch sự lại với bạn mới ở cổng trường",
        "communication_intent": "greeting",
        "target_sentence": "おはようございます。",
        "target_romaji": "Ohayou gozaimasu.",
        "target_meaning": "Chào buổi sáng ạ.",
        "expected_user_response": "おはようございます。",
        "accepted_expressions": ["おはよう", "おはようございます", "こんにちは", "いい天気ですね", "そうですね"],
        "hint_level_1": "Hãy đáp lại lời chào buổi sáng lịch sự bằng tiếng Nhật.",
        "hint_level_2": "Bạn có thể nói: 'Ohayou gozaimasu.'",
        "hint_level_3": "おはようございます。",
    },
    {
        "turn_id": 2,
        "turn_index": 2,
        "lesson_id": 6,
        "scene_id": "school_gate",
        "camera_position": "medium",
        "speaker": "ai",
        "ai_line_ja": "これ、日本のキャンディです。よかったらどうぞ！",
        "ai_line_furi": "これ、にほんのキャンディです。よかったらどうぞ！",
        "ai_line_vi": "Đây là kẹo Nhật Bản nè. Nếu thích thì mời cậu nhé!",
        "goal": "Cảm ơn lịch sự khi nhận món quà nhỏ",
        "communication_intent": "gratitude",
        "target_sentence": "ありがとうございます！",
        "target_romaji": "Arigatou gozaimasu!",
        "target_meaning": "Cảm ơn rất nhiều ạ!",
        "expected_user_response": "ありがとうございます！",
        "accepted_expressions": ["ありがとう", "ありがとうございます", "いただきます", "うれしいです", "すみません、ありがとう"],
        "hint_level_1": "Bạn hãy nói lời cảm ơn khi được tặng kẹo.",
        "hint_level_2": "Bạn có thể nói: 'Arigatou gozaimasu!'",
        "hint_level_3": "ありがとうございます！",
    },
    {
        "turn_id": 3,
        "turn_index": 3,
        "lesson_id": 8,
        "scene_id": "school_gate",
        "camera_position": "medium",
        "speaker": "ai",
        "ai_line_ja": "あっ、ごめんなさい！かばんにぶつかってしまいました！",
        "ai_line_furi": "あっ、ごめんなさい！かばんに ぶつかってしまいました！",
        "ai_line_vi": "Á, mình xin lỗi! Mình lỡ va vào cặp của cậu rồi!",
        "goal": "Trấn an bạn rằng không sao đâu",
        "communication_intent": "reassure_apology",
        "target_sentence": "大丈夫ですよ。",
        "target_romaji": "Daijoubu desu yo.",
        "target_meaning": "Không sao đâu ạ.",
        "expected_user_response": "大丈夫ですよ。",
        "accepted_expressions": ["大丈夫", "だいじょうぶ", "大丈夫だよ", "大丈夫です", "気にしないで", "いいえ"],
        "hint_level_1": "Hãy trấn an bạn rằng bạn không sao đâu.",
        "hint_level_2": "Bạn có thể nói: 'Daijoubu desu yo.'",
        "hint_level_3": "大丈夫ですよ。",
    },
    {
        "turn_id": 4,
        "turn_index": 4,
        "lesson_id": 8,
        "scene_id": "school_gate",
        "camera_position": "medium",
        "speaker": "ai",
        "ai_line_ja": "よかったです！ところで、もうすぐ授業が終わりますね。このあと一緒に帰りませんか？",
        "ai_line_furi": "よかったです！ところで、もうすぐ じゅぎょうが おわりますね。このあと いっしょに かえりませんか？",
        "ai_line_vi": "May quá! Mà sắp hết giờ học rồi nhỉ. Lát nữa cùng về nhé?",
        "goal": "Đồng ý hoặc từ chối lịch sự lời rủ về chung",
        "communication_intent": "invitation_to_go_home",
        "target_sentence": "いいですね！一緒に帰りましょう。",
        "target_romaji": "Ii desu ne! Issho ni kaerimashou.",
        "target_meaning": "Hay quá! Cùng về nhé.",
        "expected_user_response": "いいですね！一緒に帰りましょう。",
        "accepted_expressions": ["いいですね", "はい", "行きましょう", "帰りましょう", "いいですよ", "ごめんなさい", "すみません"],
        "hint_level_1": "Hãy đồng ý vui vẻ hoặc từ chối lịch sự lời rủ.",
        "hint_level_2": "Bạn có thể nói: 'Ii desu ne! Issho ni kaerimashou.'",
        "hint_level_3": "いいですね！一緒に帰りましょう。",
    },
    {
        "turn_id": 5,
        "turn_index": 5,
        "lesson_id": 7,
        "scene_id": "school_gate",
        "camera_position": "medium",
        "speaker": "ai",
        "ai_line_ja": "私はここで右に曲がります。今日は楽しかったです。また明日ね！",
        "ai_line_furi": "わたしは ここで みぎに まがります。きょうは たのしかったです。また あしたね！",
        "ai_line_vi": "Mình rẽ phải ở đây nhé. Hôm nay vui lắm. Hẹn gặp lại ngày mai nha!",
        "goal": "Chào tạm biệt và hẹn gặp lại vào ngày mai",
        "communication_intent": "farewell",
        "target_sentence": "また明日ね！さようなら。",
        "target_romaji": "Mata ashita ne! Sayounara.",
        "target_meaning": "Hẹn gặp lại ngày mai nhé! Tạm biệt.",
        "expected_user_response": "また明日ね！",
        "accepted_expressions": ["また明日", "またあした", "さようなら", "バイバイ", "じゃあね", "お疲れ様"],
        "hint_level_1": "Hãy chào tạm biệt và hẹn gặp lại bạn vào ngày mai.",
        "hint_level_2": "Bạn có thể nói: 'Mata ashita ne!'",
        "hint_level_3": "また明日ね！",
    },
]


CANONICAL_CHAPTER1_BOSS_TURNS: List[Dict[str, Any]] = [
    {
        "turn_id": 1,
        "turn_index": 1,
        "step_id": "1_greeting",
        "stage_number": 1,
        "total_stages": 6,
        "stage_label": "Giai đoạn 1 • Chào hỏi",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": False,
        "goal": "Chào hỏi buổi chiều",
        "required_action": "Đáp lại lời chào của {AI1_VI}",
        "ai_speaker": "ai1",
        "ai_message": "こんにちは！",
        "ai_translation": "Xin chào!",
        "ai_line_jp": "こんにちは！",
        "ai_line_furigana": "こんにちは！",
        "ai_line_vi": "Xin chào!",
        "dialogue_sequence": [
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "こんにちは！",
                "furigana": "こんにちは！",
                "vietnamese": "Xin chào!",
                "animation": "hello",
            }
        ],
        "communication_intent": "greeting",
        "expected_meaning": "Người học đáp lại lời chào",
        "reference_answers": ["こんにちは！"],
        "accepted_expressions": ["こんにちは", "おはようございます", "こんばんは", "はい、こんにちは"],
        "target_sentence_ids": [1, 2],
        "hints": {
            "level_1_situation": "{AI1_VI} đang chào bạn. Hãy chào lại một cách tự nhiên.",
            "level_2_keywords": "「こんにちは」 = Xin chào.",
            "level_3_example_jp": "こんにちは！",
            "level_3_example_furigana": "こんにちは！",
            "level_3_example_vi": "Xin chào!",
        },
    },
    {
        "turn_id": 2,
        "turn_index": 2,
        "step_id": "2_intro_name",
        "stage_number": 2,
        "total_stages": 6,
        "stage_label": "Giai đoạn 2 • Giới thiệu tên",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Giới thiệu tên với {AI2_VI}",
        "required_action": "Chào làm quen và giới thiệu tên của bạn",
        "ai_speaker": "ai2",
        "ai_message": "はじめまして。{AI2_JP}です。お名前は何ですか。",
        "ai_translation": "Rất vui được gặp bạn. Mình là {AI2_VI}. Bạn tên là gì?",
        "ai_line_jp": "はじめまして。{AI2_JP}です。お名前は何ですか。",
        "ai_line_furigana": "はじめまして。{AI2_FURI}です。おなまえは なんですか。",
        "ai_line_vi": "Rất vui được gặp bạn. Mình là {AI2_VI}. Bạn tên là gì?",
        "dialogue_sequence": [
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "あっ、ちょうどいいところに！こちらはクラブの友達です。",
                "furigana": "あっ、ちょうど いいところに！こちらは クラブの ともだちです。",
                "vietnamese": "A, đúng lúc quá! Đây là bạn cùng câu lạc bộ với mình.",
                "animation": "say",
            },
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "はじめまして。{AI2_JP}です。お名前は何ですか。",
                "furigana": "はじめまして。{AI2_FURI}です。おなまえは なんですか。",
                "vietnamese": "Rất vui được gặp bạn. Mình là {AI2_VI}. Bạn tên là gì?",
                "animation": "bow_then_say",
            },
        ],
        "communication_intent": "self_introduction_name",
        "expected_meaning": "Người học chào hỏi và giới thiệu tên bản thân",
        "reference_answers": ["はじめまして。{USER_NAME_JP}です。"],
        "accepted_expressions": ["はじめまして", "私は", "私の名前は", "と申します", "です"],
        "target_sentence_ids": [3, 4, 5, 6, 23, 24],
        "hints": {
            "level_1_situation": "{AI2_VI} vừa giới thiệu tên và hỏi tên bạn. Hãy giới thiệu tên của mình.",
            "level_2_keywords": "「はじめまして」 = Rất vui được gặp bạn.\n「〜です」 = Mình là ~.",
            "level_3_example_jp": "はじめまして。{USER_NAME_JP}です。",
            "level_3_example_furigana": "はじめまして。{USER_NAME_JP}です。",
            "level_3_example_vi": "Rất vui được gặp bạn. Mình là {USER_NAME_VI}.",
        },
    },
    {
        "turn_id": 3,
        "turn_index": 3,
        "step_id": "2_yoroshiku",
        "stage_number": 2,
        "total_stages": 6,
        "stage_label": "Giai đoạn 2 • Làm quen",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Đáp lại lời chào làm quen",
        "required_action": "Nói lời mong được giúp đỡ (よろしくお願いします)",
        "ai_speaker": "ai2",
        "ai_message": "よろしくお願いします。",
        "ai_translation": "Mong được bạn giúp đỡ.",
        "ai_line_jp": "よろしくお願いします。",
        "ai_line_furigana": "よろしく おねがいします。",
        "ai_line_vi": "Mong được bạn giúp đỡ.",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "よろしくお願いします。",
                "furigana": "よろしく おねがいします。",
                "vietnamese": "Mong được bạn giúp đỡ.",
                "animation": "bow",
            }
        ],
        "communication_intent": "yoroshiku_response",
        "expected_meaning": "Người học đáp lại よろしくお願いします",
        "reference_answers": ["よろしくお願いします。"],
        "accepted_expressions": ["よろしくお願いします", "よろしくおねがいします", "よろしく", "こちらこそ"],
        "target_sentence_ids": [25, 26],
        "hints": {
            "level_1_situation": "{AI2_VI} vừa nói mong được bạn giúp đỡ. Hãy đáp lại tương tự.",
            "level_2_keywords": "「よろしくお願いします」 = Mong được bạn giúp đỡ.",
            "level_3_example_jp": "よろしくお願いします。",
            "level_3_example_furigana": "よろしく おねがいします。",
            "level_3_example_vi": "Mong được bạn giúp đỡ.",
        },
    },
    {
        "turn_id": 4,
        "turn_index": 4,
        "step_id": "3_hometown_answer",
        "stage_number": 3,
        "total_stages": 6,
        "stage_label": "Giai đoạn 3 • Hỏi quê quán",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Trả lời quê quán của bạn",
        "required_action": "Nói quốc gia hoặc quê quán của bạn",
        "ai_speaker": "ai2",
        "ai_message": "{USER_NAME_SAN_WA}どこの出身ですか。",
        "ai_translation": "Bạn đến từ đâu?",
        "ai_line_jp": "{USER_NAME_SAN_WA}どこの出身ですか。",
        "ai_line_furigana": "{USER_NAME_SAN_WA}どこの しゅっしんですか。",
        "ai_line_vi": "Bạn đến từ đâu?",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "{USER_NAME_SAN_WA}どこの出身ですか。",
                "furigana": "{USER_NAME_SAN_WA}どこの しゅっしんですか。",
                "vietnamese": "Bạn đến từ đâu?",
                "animation": "say",
            }
        ],
        "communication_intent": "origin_inquiry",
        "expected_meaning": "Người học trả lời quê quán hoặc quốc gia",
        "reference_answers": ["ベトナム出身です。"],
        "accepted_expressions": ["ベトナム出身です", "ベトナムから来ました", "出身です", "から来ました"],
        "target_sentence_ids": [10, 11, 12, 13, 14, 15, 16],
        "hints": {
            "level_1_situation": "{AI2_VI} đang hỏi bạn đến từ đâu. Hãy trả lời tên quốc gia hoặc quê hương bạn.",
            "level_2_keywords": "「〜出身です」 / 「〜から来ました」 = Mình đến từ ~.",
            "level_3_example_jp": "ベトナム出身です。",
            "level_3_example_furigana": "ベトナム しゅっしんです。",
            "level_3_example_vi": "Mình đến từ Việt Nam.",
        },
    },
    {
        "turn_id": 5,
        "turn_index": 5,
        "step_id": "3_hometown_ask_back",
        "stage_number": 3,
        "total_stages": 6,
        "stage_label": "Giai đoạn 3 • Hỏi lại quê quán",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Chủ động hỏi lại quê quán của {AI2_VI}",
        "required_action": "Hỏi xem {AI2_VI} đến từ đâu",
        "prompt_text": "Hãy chủ động hỏi lại xem {AI2_VI} đến từ đâu nhé! (Ví dụ: {AI2_JP}さんは？)",
        "ai_speaker": "ai2",
        "ai_message": "へえ、そうなんですね！私の出身も聞いてみて！",
        "ai_translation": "Ồ, vậy à! Hãy thử hỏi quê quán của mình nữa nhé!",
        "ai_line_jp": "へえ、そうなんですね！私の出身も聞いてみて！",
        "ai_line_furigana": "へえ、そうなんですね！わたしの しゅっしんも きいてみて！",
        "ai_line_vi": "Ồ, vậy à! Hãy thử hỏi quê quán của mình nữa nhé!",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "へえ、そうなんですね！私の出身も聞いてみて！",
                "furigana": "へえ、そうなんですね！わたしの しゅっしんも きいてみて！",
                "vietnamese": "Ồ, vậy à! Hãy thử hỏi quê quán của mình nữa nhé!",
                "animation": "say",
            }
        ],
        "communication_intent": "ask_hometown_back",
        "expected_meaning": "Người học hỏi lại quê quán của đối phương",
        "reference_answers": ["{AI2_JP}さんはどこの出身ですか。"],
        "accepted_expressions": ["どこの出身ですか", "どこから来ましたか", "出身はどこですか", "お国はどちらですか", "{AI2_JP}さんは"],
        "target_sentence_ids": [10, 11],
        "hints": {
            "level_1_situation": "Hãy hỏi lại xem {AI2_VI} đến từ đâu nhé!",
            "level_2_keywords": "「{AI2_JP}さんはどこの出身ですか」 = {AI2_VI} đến từ đâu?",
            "level_3_example_jp": "{AI2_JP}さんはどこの出身ですか。",
            "level_3_example_furigana": "{AI2_FURI}さんは どこの しゅっしんですか。",
            "level_3_example_vi": "{AI2_VI} đến từ đâu?",
        },
    },
    {
        "turn_id": 6,
        "turn_index": 6,
        "step_id": "3_hometown_react",
        "stage_number": 3,
        "total_stages": 6,
        "stage_label": "Giai đoạn 3 • Phản hồi",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Phản hồi thông tin quê quán",
        "required_action": "Đáp lại tự nhiên khi biết {AI2_VI} đến từ Nhật Bản",
        "ai_speaker": "ai2",
        "ai_message": "日本出身です。",
        "ai_translation": "Mình đến từ Nhật Bản.",
        "ai_line_jp": "日本出身です。",
        "ai_line_furigana": "にほん しゅっしんです。",
        "ai_line_vi": "Mình đến từ Nhật Bản.",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "日本出身です。",
                "furigana": "にほん しゅっしんです。",
                "vietnamese": "Mình đến từ Nhật Bản.",
                "animation": "say",
            }
        ],
        "communication_intent": "hometown_reaction",
        "expected_meaning": "Người học phản hồi tự nhiên (ví dụ: そうですか！)",
        "reference_answers": ["そうですか！"],
        "accepted_expressions": ["そうですか", "そうなんですね", "へえ", "いいですね", "すごいですね"],
        "target_sentence_ids": [12],
        "hints": {
            "level_1_situation": "{AI2_VI} vừa nói cô ấy đến từ Nhật Bản. Hãy đáp lại một câu ngắn.",
            "level_2_keywords": "「そうですか！」 = Vậy à!",
            "level_3_example_jp": "そうですか！",
            "level_3_example_furigana": "そうですか！",
            "level_3_example_vi": "Vậy à!",
        },
    },
    {
        "turn_id": 7,
        "turn_index": 7,
        "step_id": "4_candy",
        "stage_number": 4,
        "total_stages": 6,
        "stage_label": "Giai đoạn 4 • Mời kẹo & Cảm ơn",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "object_assets": ["gift_box"],
        "goal": "Cảm ơn khi được mời kẹo",
        "required_action": "Nói lời cảm ơn với {AI1_VI}",
        "ai_speaker": "ai1",
        "ai_message": "二人とも、あめをどうぞ！",
        "ai_translation": "Hai bạn, mời ăn kẹo nhé!",
        "ai_line_jp": "二人とも、あめをどうぞ！",
        "ai_line_furigana": "ふたりとも、あめを どうぞ！",
        "ai_line_vi": "Hai bạn, mời ăn kẹo nhé!",
        "dialogue_sequence": [
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "二人とも、あめをどうぞ！",
                "furigana": "ふたりとも、あめを どうぞ！",
                "vietnamese": "Hai bạn, mời ăn kẹo nhé!",
                "animation": "hello",
            }
        ],
        "communication_intent": "gratitude_for_gift",
        "expected_meaning": "Người học nói lời cảm ơn",
        "reference_answers": ["ありがとうございます！"],
        "accepted_expressions": ["ありがとうございます", "ありがとう", "どうもありがとう", "うれしいです"],
        "target_sentence_ids": [34, 35, 36, 37, 38, 39, 40],
        "hints": {
            "level_1_situation": "{AI1_VI} đang mời kẹo. Hãy nói lời cảm ơn!",
            "level_2_keywords": "「ありがとうございます」 / 「ありがとう」 = Cảm ơn bạn.",
            "level_3_example_jp": "ありがとうございます！",
            "level_3_example_furigana": "ありがとうございます！",
            "level_3_example_vi": "Cảm ơn bạn!",
        },
    },
    {
        "turn_id": 8,
        "turn_index": 8,
        "step_id": "5_apology",
        "stage_number": 5,
        "total_stages": 6,
        "stage_label": "Giai đoạn 5 • Sự cố & Xin lỗi",
        "scene_id": "school_yard",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Xin lỗi khi vô tình giẫm phải chân {AI1_VI}",
        "required_action": "Nói lời xin lỗi với {AI1_VI}",
        "event_text": "Bạn vô tình giẫm phải chân {AI1_VI}!",
        "prompt_text": "{AI1_VI} đang bị đau. Hãy nói lời xin lỗi!",
        "ai_speaker": "ai1",
        "ai_message": "あっ！痛い！足を踏まれました！",
        "ai_translation": "A! Đau quá! Chân mình bị giẫm rồi!",
        "ai_line_jp": "あっ！痛い！足を踏まれました！",
        "ai_line_furigana": "あっ！いたい！あしを ふまれました！",
        "ai_line_vi": "A! Đau quá! Chân mình bị giẫm rồi!",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "ありがとうございます、{AI1_JP}さん！",
                "furigana": "ありがとうございます、{AI1_FURI}さん！",
                "vietnamese": "Cảm ơn {AI1_VI}!",
                "animation": "bow",
            },
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "どういたしまして！",
                "furigana": "どういたしまして！",
                "vietnamese": "Không có gì!",
                "animation": "wink",
            },
            {
                "speaker": "event",
                "speaker_name": "Sự kiện",
                "event_text": "Bạn vô tình giẫm phải chân {AI1_VI}!",
            },
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "あっ！痛い！",
                "furigana": "あっ！いたい！",
                "vietnamese": "A! Đau quá!",
                "animation": "say",
            },
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "足を踏まれました！",
                "furigana": "あしを ふまれました！",
                "vietnamese": "Chân mình bị giẫm rồi!",
                "animation": "say",
            },
        ],
        "communication_intent": "apology_incident",
        "expected_meaning": "Người học nói lời xin lỗi",
        "reference_answers": ["ごめんなさい！"],
        "accepted_expressions": ["ごめんなさい", "すみません", "ごめんね", "ごめん", "申し訳ありません"],
        "target_sentence_ids": [41, 42, 43],
        "hints": {
            "level_1_situation": "Bạn vừa vô tình giẫm phải chân {AI1_VI}. Hãy nhanh chóng nói lời xin lỗi.",
            "level_2_keywords": "「ごめんなさい」 / 「すみません」 / 「ごめんね」 = Xin lỗi.",
            "level_3_example_jp": "ごめんなさい！",
            "level_3_example_furigana": "ごめんなさい！",
            "level_3_example_vi": "Mình xin lỗi!",
        },
    },
    {
        "turn_id": 9,
        "turn_index": 9,
        "step_id": "6_invitation",
        "stage_number": 6,
        "total_stages": 6,
        "stage_label": "Giai đoạn 6 • Rủ nhau cùng về",
        "scene_id": "school_hallway",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Phản hồi lời mời cùng về",
        "required_action": "Đồng ý hoặc từ chối lịch sự lời mời cùng về",
        "ai_speaker": "ai2",
        "ai_message": "もう遅いですね。一緒に帰りませんか。",
        "ai_translation": "Muộn rồi nhỉ. Chúng ta cùng về nhé?",
        "ai_line_jp": "もう遅いですね。一緒に帰りませんか。",
        "ai_line_furigana": "もう おそいですね。いっしょに かえりませんか。",
        "ai_line_vi": "Muộn rồi nhỉ. Chúng ta cùng về nhé?",
        "dialogue_sequence": [
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "ううん、大丈夫ですよ。",
                "furigana": "ううん、だいじょうぶですよ。",
                "vietnamese": "Không sao đâu.",
                "animation": "say",
            },
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "もう遅いですね。",
                "furigana": "もう おそいですね。",
                "vietnamese": "Muộn rồi nhỉ.",
                "animation": "say",
            },
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "一緒に帰りませんか。",
                "furigana": "いっしょに かえりませんか。",
                "vietnamese": "Chúng ta cùng về nhé?",
                "animation": "say",
            },
        ],
        "communication_intent": "invitation_to_go_home",
        "expected_meaning": "Người học đồng ý hoặc từ chối lịch sự lời rủ cùng về",
        "reference_answers": ["いいですね。一緒に帰りましょう！", "すみません。今日はちょっと…。"],
        "accepted_expressions": [
            "いいですね。一緒に帰りましょう",
            "はい、ぜひ",
            "いいですね",
            "一緒に帰りましょう",
            "いいよ",
            "すみません。今日はちょっと",
            "今日は帰れません",
            "すみません、今日はちょっと",
        ],
        "target_sentence_ids": [17, 18, 19, 20, 21, 22],
        "hints": {
            "level_1_situation": "{AI2_VI} rủ bạn cùng về. Bạn có thể đồng ý hoặc từ chối khéo.",
            "level_2_keywords": "Đồng ý: 「いいですね」「一緒に帰りましょう」「はい、ぜひ」\nTừ chối: 「すみません、今日はちょっと…」",
            "level_3_example_jp": "いいですね。一緒に帰りましょう！",
            "level_3_example_furigana": "いいですね。いっしょに かえりましょう！",
            "level_3_example_vi": "Hay đấy. Chúng ta cùng về thôi!",
        },
    },
    {
        "turn_id": 10,
        "turn_index": 10,
        "step_id": "6_refuse_followup",
        "stage_number": 6,
        "total_stages": 6,
        "stage_label": "Giai đoạn 6 • Hẹn lần sau",
        "scene_id": "school_hallway",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Hẹn lần sau cùng về",
        "required_action": "Đồng ý hẹn lần sau cùng về với {AI2_VI}",
        "ai_speaker": "ai2",
        "ai_message": "そうですか。また今度一緒に帰りましょう！",
        "ai_translation": "Vậy à. Lần sau chúng ta cùng về nhé!",
        "ai_line_jp": "そうですか。また今度一緒に帰りましょう！",
        "ai_line_furigana": "そうですか。また こんど いっしょに かえりましょう！",
        "ai_line_vi": "Vậy à. Lần sau chúng ta cùng về nhé!",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "そうですか。また今度一緒に帰りましょう！",
                "furigana": "そうですか。また こんど いっしょに かえりましょう！",
                "vietnamese": "Vậy à. Lần sau chúng ta cùng về nhé!",
                "animation": "say",
            }
        ],
        "communication_intent": "accept_next_time",
        "expected_meaning": "Người học đồng ý hẹn lần sau (ví dụ: はい、ぜひ！)",
        "reference_answers": ["はい、ぜひ！"],
        "accepted_expressions": ["はい、ぜひ", "ぜひ", "はい", "お願いします", "また今度", "うん"],
        "target_sentence_ids": [17, 18],
        "hints": {
            "level_1_situation": "{AI2_VI} hẹn lần sau sẽ cùng về. Hãy đáp lại nhiệt tình nhé!",
            "level_2_keywords": "「はい、ぜひ！」 = Vâng, nhất định rồi!",
            "level_3_example_jp": "はい、ぜひ！",
            "level_3_example_furigana": "はい、ぜひ！",
            "level_3_example_vi": "Vâng, nhất định rồi!",
        },
    },
    {
        "turn_id": 11,
        "turn_index": 11,
        "step_id": "6_goodbye",
        "stage_number": 6,
        "total_stages": 6,
        "stage_label": "Giai đoạn 6 • Chào tạm biệt",
        "scene_id": "school_hallway",
        "camera_position": "medium",
        "ai2_visible": True,
        "goal": "Chào tạm biệt bạn bè",
        "required_action": "Nói lời chào tạm biệt trước khi kết thúc",
        "ai_speaker": "ai1",
        "ai_message": "じゃあ、また明日！",
        "ai_translation": "Vậy nhé, hẹn gặp lại ngày mai!",
        "ai_line_jp": "じゃあ、また明日！",
        "ai_line_furigana": "じゃあ、また あした！",
        "ai_line_vi": "Vậy nhé, hẹn gặp lại ngày mai!",
        "dialogue_sequence": [
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "ありがとうございます！",
                "furigana": "ありがとうございます！",
                "vietnamese": "Cảm ơn bạn!",
                "animation": "bow",
            },
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "じゃあ、みんなで帰りましょう！",
                "furigana": "じゃあ、みんなで かえりましょう！",
                "vietnamese": "Vậy chúng ta cùng về nhé!",
                "animation": "say",
            },
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "今日は楽しかったですね！",
                "furigana": "きょうは たのしかったですね！",
                "vietnamese": "Hôm nay vui thật nhỉ!",
                "animation": "wink",
            },
            {
                "speaker": "ai2",
                "speaker_name": "{AI2_VI}",
                "japanese": "そうですね！",
                "furigana": "そうですね！",
                "vietnamese": "Đúng vậy!",
                "animation": "say",
            },
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "じゃあ、また明日！",
                "furigana": "じゃあ、また あした！",
                "vietnamese": "Vậy nhé, hẹn gặp lại ngày mai!",
                "animation": "hello",
            },
        ],
        "dialogue_sequence_branch_b": [
            {
                "speaker": "ai1",
                "speaker_name": "{AI1_VI}",
                "japanese": "じゃあ、またね！",
                "furigana": "じゃあ、またね！",
                "vietnamese": "Vậy nhé, hẹn gặp lại!",
                "animation": "hello",
            }
        ],
        "communication_intent": "farewell",
        "expected_meaning": "Người học nói lời chào tạm biệt",
        "reference_answers": ["また明日！", "またね！さようなら！"],
        "accepted_expressions": ["また明日", "またあした", "またね", "さようなら", "バイバイ", "気をつけて"],
        "target_sentence_ids": [27, 28, 29, 30, 31, 32, 33],
        "hints": {
            "level_1_situation": "Đã đến lúc chia tay. Hãy nói lời chào tạm biệt với {AI1_VI} và {AI2_VI}!",
            "level_2_keywords": "「また明日」 / 「またね」 / 「さようなら」 = Hẹn gặp lại / Tạm biệt.",
            "level_3_example_jp": "また明日！",
            "level_3_example_furigana": "また あした！",
            "level_3_example_vi": "Hẹn gặp lại ngày mai!",
        },
    },
]


CANONICAL_NODE15_RAMEN_TURNS: List[Dict[str, Any]] = [
    {
        "turn_id": 1,
        "turn_index": 1,
        "scene_id": "japanese_street",
        "camera_position": "medium",
        "goal": "Báo số người khi vào quán",
        "required_action": "Nói số người đi ăn (ví dụ: 1 người hoặc 2 người)",
        "ai_line_jp": "いらっしゃいませ！何名様ですか？",
        "ai_line_furigana": "いらっしゃいませ！なんめいさまですか？",
        "ai_line_vi": "Xin kính chào quý khách! Quý khách đi mấy người ạ?",
        "communication_intent": "party_size",
        "expected_meaning": "Người học cho biết đi mấy người (一人です / 二人です)",
        "reference_answers": ["一人です。"],
        "accepted_expressions": ["一人です", "ひとりです", "二人です", "ふたりです", "三人です", "一人お願いします"],
        "target_sentence_ids": [9001],
        "hints": {
            "level_1_situation": "Nhân viên quán Ramen hỏi bạn đi mấy người. Hãy nói số người đi cùng bạn (ví dụ: đi một mình).",
            "level_2_keywords": "「一人（ひとり）です」 = Đi 1 người.\n「二人（ふたり）です」 = Đi 2 người.",
            "level_3_example_jp": "一人です。",
            "level_3_example_furigana": "ひとりです。",
            "level_3_example_vi": "Tôi đi một người ạ.",
        },
    },
    {
        "turn_id": 2,
        "turn_index": 2,
        "scene_id": "japanese_street",
        "camera_position": "medium",
        "goal": "Chọn chỗ ngồi quầy bar hoặc bàn",
        "required_action": "Chọn ngồi ghế quầy bar (カウンター席) hoặc bàn (テーブル席)",
        "ai_line_jp": "カウンター席とテーブル席、どちらがいいですか？",
        "ai_line_furigana": "カウンターせきと テーブルせき、どちらが いいですか？",
        "ai_line_vi": "Ghế quầy bar và ghế bàn, quý khách thích ngồi bên nào ạ?",
        "communication_intent": "seat_choice",
        "expected_meaning": "Người học chọn chỗ ngồi mong muốn",
        "reference_answers": ["カウンター席でお願いします。"],
        "accepted_expressions": ["カウンター席でお願いします", "カウンターでお願いします", "カウンター席がいいです", "テーブル席でお願いします", "どちらでもいいです"],
        "target_sentence_ids": [9002],
        "hints": {
            "level_1_situation": "Đầu bếp hỏi bạn muốn ngồi quầy bar hay ngồi bàn. Hãy nêu lựa chọn của bạn.",
            "level_2_keywords": "「カウンター席（せき）」 = Ghế quầy bar.\n「〜でお願いします」 = Cho tôi chọn ~.",
            "level_3_example_jp": "カウンター席でお願いします。",
            "level_3_example_furigana": "カウンターせきで おねがいします。",
            "level_3_example_vi": "Cho tôi ngồi ở quầy bar nhé.",
        },
    },
    {
        "turn_id": 3,
        "turn_index": 3,
        "scene_id": "japanese_street",
        "camera_position": "closeup",
        "goal": "Gọi món mì Ramen",
        "required_action": "Gọi món mì hoặc đồ uống bạn muốn dùng",
        "ai_line_jp": "ご注文はお決まりですか？",
        "ai_line_furigana": "ごちゅうもんは おきまりですか？",
        "ai_line_vi": "Quý khách đã chọn được món chưa ạ?",
        "communication_intent": "order_food",
        "expected_meaning": "Người học gọi món ăn (ví dụ: 1 bát mì Ramen)",
        "reference_answers": ["ラーメンを一つお願いします。"],
        "accepted_expressions": ["ラーメンを一つお願いします", "ラーメンをお願いします", "味噌ラーメンをください", "これをください", "さくらアイスラテをお願いします"],
        "target_sentence_ids": [9003],
        "hints": {
            "level_1_situation": "Đầu bếp hỏi bạn muốn gọi món gì. Hãy gọi một phần mì Ramen nhé!",
            "level_2_keywords": "「ラーメンを一つ（ひとつ）」 = 1 phần mì Ramen.\n「〜をお願いします / 〜をください」 = Cho tôi ~.",
            "level_3_example_jp": "ラーメンを一つお願いします。",
            "level_3_example_furigana": "ラーメンを ひとつ おねがいします。",
            "level_3_example_vi": "Cho tôi một bát mì Ramen ạ.",
        },
    },
    {
        "turn_id": 4,
        "turn_index": 4,
        "scene_id": "japanese_street",
        "camera_position": "medium",
        "goal": "Gọi thêm nước hoặc từ chối lịch sự",
        "required_action": "Xin thêm nước lọc hoặc nói không cần thêm đồ uống",
        "ai_line_jp": "かしこまりました！お飲み物はいかがですか？",
        "ai_line_furigana": "かしこまりました！おのみものは いかがですか？",
        "ai_line_vi": "Vâng ạ! Quý khách có dùng thêm đồ uống gì không ạ?",
        "communication_intent": "drink_offer",
        "expected_meaning": "Người học gọi nước hoặc từ chối lịch sự (お水をお願いします / 大丈夫です)",
        "reference_answers": ["お水をお願いします。"],
        "accepted_expressions": ["お水をお願いします", "お水をください", "お茶をお願いします", "大丈夫です", "いいえ、大丈夫です"],
        "target_sentence_ids": [9004],
        "hints": {
            "level_1_situation": "Bạn có thể gọi một ly nước lọc miễn phí hoặc từ chối khéo nếu không uống thêm.",
            "level_2_keywords": "Gọi nước: 「お水（おみず）をお願いします」\nTừ chối lịch sự: 「大丈夫（だいじょうぶ）です」",
            "level_3_example_jp": "お水をお願いします。",
            "level_3_example_furigana": "おみずを おねがいします。",
            "level_3_example_vi": "Cho tôi xin nước lọc nhé.",
        },
    },
    {
        "turn_id": 5,
        "turn_index": 5,
        "scene_id": "japanese_street",
        "camera_position": "medium",
        "goal": "Thanh toán và cảm ơn sau bữa ăn",
        "required_action": "Yêu cầu thanh toán hoặc cảm ơn sau bữa ăn ngon",
        "ai_line_jp": "お会計は900円になります。ありがとうございました！",
        "ai_line_furigana": "おかいけいは きゅうひゃくえんに なります。ありがとうございました！",
        "ai_line_vi": "Tổng thanh toán của quý khách là 900 yên ạ. Xin cảm ơn quý khách!",
        "communication_intent": "checkout_thanks",
        "expected_meaning": "Người học nói cảm ơn sau bữa ăn (ごちそうさまでした / ありがとうございます)",
        "reference_answers": ["ごちそうさまでした！ありがとうございます。"],
        "accepted_expressions": ["ごちそうさまでした", "ありがとうございます", "カードでお願いします", "現金でお願いします", "おいしかったです"],
        "target_sentence_ids": [9005],
        "hints": {
            "level_1_situation": "Bữa ăn đã xong và đầu bếp báo giá thanh toán. Hãy cảm ơn vì bữa ăn ngon nhé!",
            "level_2_keywords": "「ごちそうさまでした」 = Cảm ơn vì bữa ăn ngon.\n「ありがとうございます」 = Cảm ơn ạ.",
            "level_3_example_jp": "ごちそうさまでした！ありがとうございます。",
            "level_3_example_furigana": "ごちそうさまでした！ありがとうございます。",
            "level_3_example_vi": "Cảm ơn vì bữa ăn rất ngon! Xin cảm ơn ạ.",
        },
    },
]


def _resolve_boss_roles(companion_id: Optional[str], user_name: Optional[str]) -> Dict[str, str]:
    comp_lower = str(companion_id or "mika").lower()
    if "amai" in comp_lower:
        ai1 = {"AI1_ID": "amai", "AI1_JP": "アマイ", "AI1_FURI": "あまい", "AI1_VI": "Amai"}
        ai2 = {"AI2_ID": "mika", "AI2_JP": "ミカ", "AI2_FURI": "みか", "AI2_VI": "Mika"}
    else:
        ai1 = {"AI1_ID": "mika", "AI1_JP": "ミカ", "AI1_FURI": "みか", "AI1_VI": "Mika"}
        ai2 = {"AI2_ID": "amai", "AI2_JP": "アマイ", "AI2_FURI": "あまい", "AI2_VI": "Amai"}

    clean_name = (user_name or "").strip()
    is_generic = not clean_name or clean_name.lower() in (
        "học viên boru", "hoc vien boru", "user", "guest", "bạn", "あなた", "〇〇",
    )
    if is_generic:
        uname_jp = "〇〇"
        uname_vi = "[Tên bạn]"
        uname_san_wa = ""
    else:
        short_vi, jp_spoken = _format_user_name_for_jp_vi(clean_name)
        uname_jp = jp_spoken
        uname_vi = short_vi
        uname_san_wa = f"{jp_spoken}さんは"

    return {
        **ai1,
        **ai2,
        "USER_NAME_JP": uname_jp,
        "USER_NAME_VI": uname_vi,
        "USER_NAME_SAN_WA": uname_san_wa,
    }


def _render_boss_value(val: Any, roles: Dict[str, str]) -> Any:
    if isinstance(val, str):
        out = val
        for k, v in roles.items():
            out = out.replace("{" + k + "}", v)
        return out
    if isinstance(val, list):
        return [_render_boss_value(item, roles) for item in val]
    if isinstance(val, dict):
        return {k: _render_boss_value(v, roles) for k, v in val.items()}
    return val


def _extract_boss_meta(history: List[Dict[str, Any]]) -> Dict[str, Any]:
    for item in history:
        if isinstance(item, dict) and item.get("role") == "meta":
            return dict(item)
    return {}


def _set_boss_meta(history: List[Dict[str, Any]], updates: Dict[str, Any]) -> List[Dict[str, Any]]:
    for item in history:
        if isinstance(item, dict) and item.get("role") == "meta":
            item.update(updates)
            return history
    history.insert(0, {"role": "meta", **updates})
    return history


def _infer_intent_from_ai_message(ai_msg: str, default_intent: str = "greeting") -> str:
    msg = (ai_msg or "").strip()
    if not msg:
        return default_intent
    if any(k in msg for k in ("どこから", "出身", "お国", "どちらから")):
        return "origin_inquiry"
    if any(k in msg for k in ("お名前", "名前は何", "なんといいますか", "自己紹介")):
        return "self_introduction_name"
    if any(k in msg for k in ("一緒に帰", "帰らない", "帰りませんか", "帰ろう")):
        return "invitation_to_go_home"
    if any(k in msg for k in ("友達です", "こちらの方", "紹介", "挨拶しましょ")):
        return "meet_new_friend"
    if any(k in msg for k in ("どうぞ", "あげます", "プレゼント", "お菓子")):
        return "gratitude_for_gift"
    if any(k in msg for k in ("右に曲が", "また明日", "さようなら", "気をつけて")):
        return "farewell"
    if any(k in msg for k in ("牛乳", "ごめん", "すみません", "大丈夫")):
        return "apology_or_comfort"
    if any(k in msg for k in ("こんにちは", "おはよう", "こんばんは", "いい天気")):
        return "greeting"
    return default_intent


class AISpeakingService:
    @classmethod
    async def collect_eligible_targets(
        cls,
        user_id: int,
        db: AsyncSession,
        node_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Thu thập các câu thoại thuộc phạm vi ôn tập của Node hiện tại (nếu có node_id),
        chỉ từ các bài Video đã hoàn thành trước Node đó, hoặc từ kịch bản đóng vai tự thân (ví dụ Node 15 Chương 2).
        """
        scoped_sentence_ids: Optional[set] = None
        target_node: Optional[JourneyNode] = None
        if node_id is not None:
            try:
                scope = await cls.compute_node_source_scope(node_id=node_id, db=db)
                target_node = scope["node"]
                if scope["source_sentence_ids"]:
                    scoped_sentence_ids = set(scope["source_sentence_ids"])
            except Exception:
                target_node = None

        # Standalone Roleplay Node without prior video lessons in that stage (e.g. Stage 2 Node 15 Ramen Chef)
        if target_node and target_node.stage_id == 2 and target_node.node_type in ("ROLEPLAY", "AI_SPEAKING", "CHAPTER_BOSS"):
            synth_targets = [
                {
                    "sentence_id": t["target_sentence_ids"][0],
                    "video_lesson_id": 0,
                    "node_id": target_node.id,
                    "japanese_text": t["reference_answers"][0],
                    "furigana_text": t["hints"]["level_3_example_furigana"],
                    "romaji_text": "",
                    "vietnamese_text": t["hints"]["level_3_example_vi"],
                    "grammar_tip": t["hints"]["level_2_keywords"],
                    "topic_label": t["goal"],
                }
                for t in CANONICAL_NODE15_RAMEN_TURNS
            ]
            return {
                "has_targets": True,
                "empty_message_jp": None,
                "empty_message_vi": None,
                "total_targets": len(synth_targets),
                "completed_videos_count": 3,
                "source_video_ids": [],
                "topics": [t["goal"] for t in CANONICAL_NODE15_RAMEN_TURNS],
                "targets": synth_targets,
            }

        already_reviewed_ids = set()

        # 2. Completed Video Lessons (including sliced nodes via source_lesson_id) for this user
        from sqlalchemy import or_
        completed_prog_res = await db.execute(
            select(UserNodeProgress, JourneyNode, VideoLesson)
            .join(JourneyNode, JourneyNode.id == UserNodeProgress.node_id)
            .join(
                VideoLesson,
                or_(
                    VideoLesson.id == JourneyNode.source_lesson_id,
                    VideoLesson.node_id == JourneyNode.id,
                ),
            )
            .options(selectinload(VideoLesson.sentences))
            .where(
                UserNodeProgress.user_id == user_id,
                UserNodeProgress.is_completed == True,  # noqa: E712
                JourneyNode.node_type == "VIDEO_SHADOWING",
            )
            .order_by(JourneyNode.order_index.asc(), VideoLesson.id.asc())
        )
        rows = completed_prog_res.all()

        seen_sentence_ids = set()
        targets: List[Dict[str, Any]] = []
        source_video_ids: List[int] = []
        topics: List[str] = []

        for _prog, node, lesson in rows:
            topic_label = _derive_topic_label(node.title, lesson.title)
            lesson_has_new = False
            from app.services.sentence_normalizer import normalize_lesson_sentences
            norm_entries = normalize_lesson_sentences(lesson.sentences or [])
            sorted_sentences = [e["sentence"] for e in norm_entries]
            if node.checkpoint_start_sentence is not None or node.checkpoint_end_sentence is not None:
                start_idx = node.checkpoint_start_sentence or 0
                end_idx = node.checkpoint_end_sentence
                sorted_sentences = sorted_sentences[start_idx:end_idx]
            for sent in sorted_sentences:
                if scoped_sentence_ids is not None and sent.id not in scoped_sentence_ids:
                    continue
                if sent.id in already_reviewed_ids or sent.id in seen_sentence_ids:
                    continue
                if not sent.japanese_text or not sent.japanese_text.strip():
                    continue
                seen_sentence_ids.add(sent.id)
                lesson_has_new = True
                targets.append(
                    {
                        "sentence_id": sent.id,
                        "video_lesson_id": lesson.id,
                        "node_id": node.id,
                        "japanese_text": sent.japanese_text.strip(),
                        "furigana_text": (sent.furigana_text or sent.japanese_text).strip(),
                        "romaji_text": (sent.romaji_text or "").strip(),
                        "vietnamese_text": (sent.vietnamese_text or "").strip(),
                        "grammar_tip": (sent.grammar_tip or "").strip() or None,
                        "topic_label": topic_label,
                    }
                )
            if lesson_has_new:
                if lesson.id not in source_video_ids:
                    source_video_ids.append(lesson.id)
                if topic_label not in topics:
                    topics.append(topic_label)

        has_targets = len(targets) > 0
        return {
            "has_targets": has_targets,
            "empty_message_jp": None if has_targets else EMPTY_STATE_JP,
            "empty_message_vi": None if has_targets else EMPTY_STATE_VI,
            "total_targets": len(targets),
            "completed_videos_count": len(source_video_ids),
            "source_video_ids": source_video_ids,
            "topics": topics,
            "targets": targets,
        }

    @classmethod
    async def compute_node_source_scope(
        cls,
        node_id: int,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """
        Determine exact VideoLesson & normalized SubtitleSentence scope for an AI_SPEAKING or CHAPTER_BOSS node.
        - AI_SPEAKING node k: all VIDEO_SHADOWING nodes in the same stage after the previous AI_SPEAKING node and before node k.
        - CHAPTER_BOSS: all VIDEO_SHADOWING nodes in the same stage.
        """
        node = (await db.execute(select(JourneyNode).where(JourneyNode.id == node_id))).scalars().first()
        if not node:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy Node {node_id}")

        stage_nodes_res = await db.execute(
            select(JourneyNode)
            .where(JourneyNode.stage_id == node.stage_id)
            .order_by(JourneyNode.order_index.asc())
        )
        stage_nodes = stage_nodes_res.scalars().all()

        is_boss = node.node_type in ("CHAPTER_BOSS", "BOSS")
        scoped_video_nodes: List[JourneyNode] = []
        if is_boss:
            scoped_video_nodes = [n for n in stage_nodes if n.node_type == "VIDEO_SHADOWING"]
        else:
            for n in stage_nodes:
                if n.id == node.id:
                    break
                if n.node_type == "AI_SPEAKING":
                    scoped_video_nodes.clear()
                elif n.node_type == "VIDEO_SHADOWING":
                    scoped_video_nodes.append(n)

        from app.services.sentence_normalizer import normalize_lesson_sentences

        source_lesson_ids: List[int] = []
        source_sentence_ids: List[int] = []
        source_sentences: List[Dict[str, Any]] = []
        topics: List[str] = []
        seen_sent_ids = set()

        for vnode in scoped_video_nodes:
            lesson = None
            if vnode.source_lesson_id:
                lesson = (
                    await db.execute(
                        select(VideoLesson)
                        .options(selectinload(VideoLesson.sentences))
                        .where(VideoLesson.id == vnode.source_lesson_id)
                    )
                ).scalars().first()
            if not lesson:
                lesson = (
                    await db.execute(
                        select(VideoLesson)
                        .options(selectinload(VideoLesson.sentences))
                        .where(VideoLesson.node_id == vnode.id)
                    )
                ).scalars().first()
            if not lesson:
                continue

            topic_label = _derive_topic_label(vnode.title, lesson.title)
            if topic_label not in topics:
                topics.append(topic_label)
            if lesson.id not in source_lesson_ids:
                source_lesson_ids.append(lesson.id)

            norm_entries = normalize_lesson_sentences(lesson.sentences or [])
            if vnode.checkpoint_start_sentence is not None or vnode.checkpoint_end_sentence is not None:
                norm_entries = norm_entries[vnode.checkpoint_start_sentence or 0 : vnode.checkpoint_end_sentence]

            for entry in norm_entries:
                s = entry["sentence"]
                if s.id in seen_sent_ids or not (s.japanese_text or "").strip():
                    continue
                seen_sent_ids.add(s.id)
                source_sentence_ids.append(s.id)
                source_sentences.append(
                    {
                        "sentence_id": s.id,
                        "video_lesson_id": lesson.id,
                        "node_id": vnode.id,
                        "japanese_text": s.japanese_text.strip(),
                        "furigana_text": (s.furigana_text or s.japanese_text).strip(),
                        "romaji_text": (s.romaji_text or "").strip(),
                        "vietnamese_text": (s.vietnamese_text or "").strip(),
                        "grammar_tip": (s.grammar_tip or "").strip() or None,
                        "topic_label": topic_label,
                    }
                )

        canonical_digest = ""
        if node.id == 6 and node.node_type == "AI_SPEAKING":
            canonical_digest = hashlib.sha256(
                json.dumps(CANONICAL_NODE6_TURNS, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()[:16]
        elif node.stage_id == 1 and node.node_type == "AI_SPEAKING" and node.id != 6:
            canonical_digest = hashlib.sha256(
                json.dumps(CANONICAL_CHAPTER1_PART2_TURNS, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()[:16]
        elif node.stage_id == 1 and node.node_type in ("CHAPTER_BOSS", "BOSS"):
            canonical_digest = hashlib.sha256(
                json.dumps(CANONICAL_CHAPTER1_BOSS_TURNS, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()[:16]
        elif node.stage_id == 2 and node.node_type in ("ROLEPLAY", "AI_SPEAKING", "CHAPTER_BOSS"):
            canonical_digest = hashlib.sha256(
                json.dumps(CANONICAL_NODE15_RAMEN_TURNS, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()[:16]

        hash_payload = json.dumps(
            {
                "node_id": node.id,
                "node_type": node.node_type,
                "sentence_ids": source_sentence_ids,
                "canonical_digest": canonical_digest,
            },
            sort_keys=True,
        )
        source_hash = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()
        return {
            "node": node,
            "source_lesson_ids": source_lesson_ids,
            "source_sentence_ids": source_sentence_ids,
            "source_sentences": source_sentences,
            "topics": topics,
            "source_hash": source_hash,
        }

    @classmethod
    async def compile_node_script(
        cls,
        node_id: int,
        db: AsyncSession,
        force_regenerate: bool = False,
    ) -> NodeConversationScript:
        """
        Pre-compile & validate a complete conversation script + 3-level per-turn hints
        using BORU's configured AI model, and store it permanently on the Node ID.
        Never regenerates if an up-to-date READY script already exists (unless force_regenerate=True).
        """
        scope = await cls.compute_node_source_scope(node_id=node_id, db=db)
        node: JourneyNode = scope["node"]
        source_sentences: List[Dict[str, Any]] = scope["source_sentences"]
        source_sentence_ids: List[int] = scope["source_sentence_ids"]
        source_lesson_ids: List[int] = scope["source_lesson_ids"]
        source_hash: str = scope["source_hash"]
        topics: List[str] = scope["topics"]

        existing = (
            await db.execute(
                select(NodeConversationScript).where(NodeConversationScript.node_id == node_id)
            )
        ).scalars().first()

        if (
            existing
            and not force_regenerate
            and existing.status == "READY"
            and existing.source_hash == source_hash
            and existing.turns_json
            and len(json.loads(existing.turns_json)) > 0
        ):
            return existing

        # Keep canonical 6-turn synchronized script for Node 6
        if node.id == 6 and node.node_type == "AI_SPEAKING":
            compiled = {
                "scenario_title": "Tan học cùng BORU tại Tokyo",
                "scenario_context": "Hội thoại 6 lượt cùng BORU: chào hỏi, giới thiệu tên, hỏi quê quán, rủ nhau cùng về, làm quen bạn mới và cảm ơn khi nhận quà.",
                "user_role": "Du học sinh tại Nhật",
                "ai_role": "BORU (Người bạn Nhật Bản)",
                "turns": CANONICAL_NODE6_TURNS,
            }
        elif node.stage_id == 1 and node.node_type == "AI_SPEAKING" and node.id != 6:
            compiled = {
                "scenario_title": "Luyện hội thoại 2 • Bạn mới, Cảm ơn & Tạm biệt",
                "scenario_context": "Hội thoại 5 lượt ở cổng trường: chào buổi sáng, cảm ơn khi nhận kẹo, trấn an khi bạn xin lỗi, nhận lời rủ về và hẹn gặp lại ngày mai.",
                "user_role": "Du học sinh tại Nhật",
                "ai_role": "BORU (Người bạn Nhật Bản)",
                "turns": CANONICAL_CHAPTER1_PART2_TURNS,
            }
        elif node.stage_id == 1 and node.node_type in ("CHAPTER_BOSS", "BOSS"):
            compiled = {
                "scenario_title": "FINAL REVIEW – クラブの友達と会う",
                "scenario_context": "Gặp gỡ bạn cùng câu lạc bộ: một buổi chiều tại trường học, cùng trò chuyện, làm quen, mời kẹo, xử lý sự cố và rủ nhau về.",
                "user_role": "Học viên (Tham gia bằng giọng nói)",
                "ai_role": "Mika & Amai (Bạn cùng câu lạc bộ)",
                "turns": CANONICAL_CHAPTER1_BOSS_TURNS,
            }
        elif node.stage_id == 2 and node.node_type in ("ROLEPLAY", "AI_SPEAKING", "CHAPTER_BOSS"):
            compiled = {
                "scenario_title": "Quán Mì Ramen Shinjuku",
                "scenario_context": "Bước vào quán Ramen truyền thống tại Tokyo: báo số người, chọn chỗ ngồi quầy bar, gọi món, chọn đồ uống và cảm ơn sau bữa ăn.",
                "user_role": "Thực khách tại Tokyo",
                "ai_role": "Đầu bếp Ramen",
                "turns": CANONICAL_NODE15_RAMEN_TURNS,
            }
        else:
            # Compose using BORU's configured AI model (with validated grounded fallback)
            topics_str = ", ".join(topics[:5]) if topics else "Giao tiếp tiếng Nhật"
            sentences_for_ai = [
                {
                    "sentence_id": s["sentence_id"],
                    "jp": s["japanese_text"],
                    "vi": s["vietnamese_text"],
                    "topic": s["topic_label"],
                }
                for s in source_sentences
            ]

            ai_prompt = (
                "Bạn là BORU AI Curriculum Designer (sử dụng model hiện tại của BORU).\n"
                f"Hãy sáng tác 1 kịch bản hội thoại thống nhất, tự nhiên cho Node '{node.title}' ({node.node_type}).\n"
                f"Chủ đề: {topics_str}.\n"
                f"Danh sách câu nguồn đã học (CHỈ sử dụng từ phạm vi này): {json.dumps(sentences_for_ai, ensure_ascii=False)}\n"
                "Yêu cầu:\n"
                "1. Tạo câu chuyện có bối cảnh rõ ràng, vai người học và vai BORU.\n"
                "2. Chia thành các lượt hội thoại ngắn (mỗi lượt BORU hỏi tối đa 1 câu 3-15 từ tiếng Nhật).\n"
                "3. Mỗi lượt PHẢI có mục đích (goal), yêu cầu phản hồi (required_action), target_sentence_ids thuộc danh sách trên, "
                "và 3 cấp gợi ý: level_1_situation (không lộ đáp án), level_2_keywords, level_3_example_jp + level_3_example_vi.\n"
                "Trả về JSON duy nhất:\n"
                '{"scenario_title":"...","scenario_context":"...","user_role":"...","ai_role":"...",'
                '"turns":[{"turn_index":1,"goal":"...","required_action":"...","ai_line_jp":"...","ai_line_furigana":"...","ai_line_vi":"...",'
                '"target_sentence_ids":[1],"accepted_expressions":["..."],'
                '"hints":{"level_1_situation":"...","level_2_keywords":"...","level_3_example_jp":"...","level_3_example_furigana":"...","level_3_example_vi":"..."}}]}'
            )
            parsed = await cls._call_ai_json(ai_prompt)
            compiled = cls._validate_and_repair_script(
                parsed=parsed,
                source_sentences=source_sentences,
                topics=topics,
                node=node,
            )

        if existing:
            existing.stage_id = node.stage_id
            existing.node_type = node.node_type
            existing.source_lesson_ids_json = json.dumps(source_lesson_ids)
            existing.source_sentence_ids_json = json.dumps(source_sentence_ids)
            existing.source_hash = source_hash
            existing.script_version = (existing.script_version or 1) + 1
            existing.status = "READY"
            existing.scenario_title = compiled["scenario_title"]
            existing.scenario_context = compiled["scenario_context"]
            existing.user_role = compiled["user_role"]
            existing.ai_role = compiled["ai_role"]
            existing.turns_json = json.dumps(compiled["turns"], ensure_ascii=False)
            script_row = existing
        else:
            script_row = NodeConversationScript(
                node_id=node.id,
                stage_id=node.stage_id,
                node_type=node.node_type,
                source_lesson_ids_json=json.dumps(source_lesson_ids),
                source_sentence_ids_json=json.dumps(source_sentence_ids),
                source_hash=source_hash,
                script_version=1,
                status="READY",
                scenario_title=compiled["scenario_title"],
                scenario_context=compiled["scenario_context"],
                user_role=compiled["user_role"],
                ai_role=compiled["ai_role"],
                turns_json=json.dumps(compiled["turns"], ensure_ascii=False),
            )
            db.add(script_row)

        await db.flush()
        return script_row

    @classmethod
    def _validate_and_repair_script(
        cls,
        parsed: Optional[Dict[str, Any]],
        source_sentences: List[Dict[str, Any]],
        topics: List[str],
        node: JourneyNode,
    ) -> Dict[str, Any]:
        """Validate AI-generated turns & hints against source scope; repair/build grounded turns if invalid."""
        valid_by_id = {s["sentence_id"]: s for s in source_sentences}
        valid_ids = set(valid_by_id.keys())
        topics_str = ", ".join(topics[:4]) if topics else "Giao tiếp tiếng Nhật"

        if parsed and isinstance(parsed.get("turns"), list) and len(parsed["turns"]) > 0 and valid_ids:
            clean_turns = []
            for idx, t in enumerate(parsed["turns"], start=1):
                t_ids = [int(i) for i in (t.get("target_sentence_ids") or []) if str(i).isdigit() and int(i) in valid_ids]
                if not t_ids:
                    continue
                ref_sent = valid_by_id[t_ids[0]]
                hints = t.get("hints") or {}
                lvl3 = (hints.get("level_3_example_jp") or ref_sent["japanese_text"]).strip()
                lvl1 = (hints.get("level_1_situation") or f"Bạn đang ở bước: {ref_sent['topic_label']}. Hãy phản hồi tự nhiên theo tình huống.").strip()
                # Ensure Level 1 does NOT leak Level 3 full answer
                if _normalize_jp(lvl3) and _normalize_jp(lvl3) in _normalize_jp(lvl1):
                    lvl1 = f"Tình huống: {ref_sent['topic_label']}. Hãy đáp lại câu hỏi của BORU bằng ý của bạn."
                lvl2 = (hints.get("level_2_keywords") or _build_keyword_hint_dict(ref_sent)).strip()
                if not (t.get("ai_line_jp") or "").strip():
                    continue
                clean_turns.append(
                    {
                        "turn_index": len(clean_turns) + 1,
                        "goal": t.get("goal") or ref_sent["topic_label"],
                        "required_action": t.get("required_action") or f"Trả lời bằng tiếng Nhật (ý: {ref_sent['vietnamese_text']})",
                        "ai_line_jp": t["ai_line_jp"].strip(),
                        "ai_line_furigana": (t.get("ai_line_furigana") or t["ai_line_jp"]).strip(),
                        "ai_line_vi": (t.get("ai_line_vi") or "").strip(),
                        "target_sentence_ids": t_ids,
                        "accepted_expressions": t.get("accepted_expressions") or [ref_sent["japanese_text"]],
                        "hints": {
                            "level_1_situation": lvl1,
                            "level_2_keywords": lvl2,
                            "level_3_example_jp": lvl3,
                            "level_3_example_furigana": hints.get("level_3_example_furigana") or ref_sent["furigana_text"],
                            "level_3_example_vi": hints.get("level_3_example_vi") or ref_sent["vietnamese_text"],
                        },
                    }
                )
            if clean_turns:
                return {
                    "scenario_title": parsed.get("scenario_title") or f"Hội thoại: {topics_str}",
                    "scenario_context": parsed.get("scenario_context") or f"Cuộc trò chuyện thực tế cùng BORU về {topics_str}.",
                    "user_role": parsed.get("user_role") or "Du học sinh tại Nhật",
                    "ai_role": parsed.get("ai_role") or "BORU (Người bạn Nhật Bản)",
                    "turns": clean_turns,
                }

        # Deterministic grounded compilation from actual source_sentences grouped by topic
        grouped: List[Tuple[str, List[Dict[str, Any]]]] = []
        for s in source_sentences:
            t_lbl = s.get("topic_label") or "Giao tiếp"
            if grouped and grouped[-1][0] == t_lbl:
                grouped[-1][1].append(s)
            else:
                grouped.append((t_lbl, [s]))

        turns: List[Dict[str, Any]] = []
        for idx, (t_lbl, group_sents) in enumerate(grouped, start=1):
            rep = next((s for s in group_sents if len(s["japanese_text"]) >= 5), group_sents[0])
            q_jp, q_furi, q_vi = _natural_question_for_target(rep["japanese_text"], rep["vietnamese_text"], variant=0)
            turns.append(
                {
                    "turn_index": idx,
                    "goal": t_lbl,
                    "required_action": f"Phản hồi tự nhiên về: {t_lbl}",
                    "ai_line_jp": q_jp,
                    "ai_line_furigana": q_furi,
                    "ai_line_vi": q_vi,
                    "target_sentence_ids": [s["sentence_id"] for s in group_sents],
                    "accepted_expressions": [s["japanese_text"] for s in group_sents],
                    "hints": {
                        "level_1_situation": f"BORU vừa nói về chủ đề 「{t_lbl}」. Hãy đáp lại tự nhiên theo ngữ cảnh này.",
                        "level_2_keywords": _build_keyword_hint_dict(rep),
                        "level_3_example_jp": rep["japanese_text"],
                        "level_3_example_furigana": rep["furigana_text"],
                        "level_3_example_vi": rep["vietnamese_text"],
                    },
                }
            )

        return {
            "scenario_title": f"Cuộc gặp gỡ cùng BORU ({topics_str})",
            "scenario_context": f"Bạn đang trò chuyện trực tiếp cùng BORU về {topics_str}.",
            "user_role": "Du học sinh tại Nhật",
            "ai_role": "BORU (Người bạn Nhật Bản)",
            "turns": turns,
        }

    @classmethod
    async def get_preview(cls, user_id: int, node_id: int, db: AsyncSession) -> Dict[str, Any]:
        # Load pre-compiled script (only compiles if missing; never regenerates on open)
        script = await cls.compile_node_script(node_id=node_id, db=db, force_regenerate=False)
        await db.commit()

        # Check existing active/paused session for this node
        active_res = await db.execute(
            select(AISpeakingSession)
            .options(selectinload(AISpeakingSession.review_sentences))
            .where(
                AISpeakingSession.user_id == user_id,
                AISpeakingSession.node_id == node_id,
                AISpeakingSession.status.in_(["IN_PROGRESS", "PAUSED"]),
            )
            .order_by(AISpeakingSession.updated_at.desc())
        )
        active = active_res.scalars().first()
        if active and active.total_targets > 0:
            topics = json.loads(active.topics_json or "[]")
            video_ids = json.loads(active.source_video_ids_json or "[]")
            return {
                "has_targets": True,
                "can_start": True,
                "has_active_session": True,
                "active_session_id": active.id,
                "active_status": active.status,
                "script_version": script.script_version,
                "scenario_title": script.scenario_title,
                "scenario_context": script.scenario_context,
                "user_role": script.user_role,
                "ai_role": script.ai_role,
                "total_turns": len(json.loads(script.turns_json or "[]")),
                "total_targets": active.total_targets,
                "mastered_count": active.mastered_count,
                "completed_videos_count": len(video_ids),
                "topics": topics,
                "greeting_jp": INTRO_GREETING_JP,
                "greeting_vi": INTRO_GREETING_VI,
                "empty_message_jp": None,
                "empty_message_vi": None,
            }

        snapshot = await cls.collect_eligible_targets(user_id=user_id, db=db, node_id=node_id)
        return {
            "has_targets": snapshot["has_targets"],
            "can_start": snapshot["has_targets"],
            "has_active_session": False,
            "active_session_id": None,
            "active_status": None,
            "script_version": script.script_version,
            "scenario_title": script.scenario_title,
            "scenario_context": script.scenario_context,
            "user_role": script.user_role,
            "ai_role": script.ai_role,
            "total_turns": len(json.loads(script.turns_json or "[]")),
            "total_targets": snapshot["total_targets"],
            "mastered_count": 0,
            "completed_videos_count": snapshot["completed_videos_count"],
            "topics": snapshot["topics"],
            "greeting_jp": INTRO_GREETING_JP,
            "greeting_vi": INTRO_GREETING_VI,
            "empty_message_jp": snapshot["empty_message_jp"],
            "empty_message_vi": snapshot["empty_message_vi"],
        }

    @classmethod
    async def start_or_resume_session(
        cls,
        user_id: int,
        node_id: int,
        db: AsyncSession,
        companion_id: Optional[str] = None,
        user_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        # 1. Resume existing IN_PROGRESS or PAUSED session
        existing_res = await db.execute(
            select(AISpeakingSession)
            .options(selectinload(AISpeakingSession.review_sentences))
            .where(
                AISpeakingSession.user_id == user_id,
                AISpeakingSession.node_id == node_id,
                AISpeakingSession.status.in_(["IN_PROGRESS", "PAUSED"]),
            )
            .order_by(AISpeakingSession.updated_at.desc())
        )
        existing = existing_res.scalars().first()
        script = await cls.compile_node_script(node_id=node_id, db=db, force_regenerate=False)
        script_turns_probe = json.loads(script.turns_json or "[]")
        is_final_review_script = bool(script_turns_probe and script_turns_probe[0].get("step_id"))
        if existing and existing.review_sentences:
            hist = json.loads(existing.conversation_history_json or "[]")
            meta = _extract_boss_meta(hist)
            new_roles = _resolve_boss_roles(companion_id, user_name) if companion_id else None
            old_comp = meta.get("companion_id")
            if is_final_review_script and new_roles and old_comp and old_comp != new_roles["AI1_ID"]:
                # User switched companion (e.g. Mika <-> Amai): abandon stale session and start fresh with new AI1/AI2 order
                existing.status = "ABANDONED"
                await db.flush()
            else:
                existing.status = "IN_PROGRESS"
                if companion_id or user_name:
                    if new_roles:
                        meta["companion_id"] = new_roles["AI1_ID"]
                    if user_name:
                        meta["user_name"] = user_name
                    _set_boss_meta(hist, meta)
                    existing.conversation_history_json = json.dumps(hist, ensure_ascii=False)
                await db.commit()
                refreshed_existing = await cls._load_session(existing.id, user_id, db)
                wallet = await cls.get_or_reset_hint_wallet(user_id=user_id, db=db, node_id=node_id)
                await db.commit()
                return cls._serialize_session(refreshed_existing, resumed=True, script=script, hint_wallet=wallet)

        # 2. Collect fresh snapshot from completed Video Lessons scoped to this node
        snapshot = await cls.collect_eligible_targets(user_id=user_id, db=db, node_id=node_id)
        if not snapshot["has_targets"]:
            raise HTTPException(
                status_code=400,
                detail=f"{EMPTY_STATE_JP} ({EMPTY_STATE_VI})",
            )

        # Resolve user name from DB if not provided
        resolved_user_name = (user_name or "").strip()
        if not resolved_user_name:
            u_res = await db.execute(select(User).where(User.id == user_id))
            u_obj = u_res.scalars().first()
            if u_obj:
                resolved_user_name = (getattr(u_obj, "nickname", None) or getattr(u_obj, "username", None) or "").strip()

        targets = snapshot["targets"]
        topics = snapshot["topics"]
        script_turns = json.loads(script.turns_json or "[]")
        roles = _resolve_boss_roles(companion_id, resolved_user_name)
        first_turn = _render_boss_value(script_turns[0], roles) if script_turns else {}
        scenario_title = script.scenario_title
        scenario_context = script.scenario_context
        opening_jp = first_turn.get("ai_line_jp") or "こんにちは！お元気ですか？"
        opening_furigana = first_turn.get("ai_line_furigana") or opening_jp
        opening_vi = first_turn.get("ai_line_vi") or "Xin chào! Bạn khỏe không?"

        history: List[Dict[str, Any]] = [
            {
                "role": "meta",
                "companion_id": roles["AI1_ID"],
                "user_name": resolved_user_name,
                "branch": "A",
            },
            {
                "role": "ai",
                "speaker": first_turn.get("ai_speaker", "ai1"),
                "speaker_name": roles["AI1_VI"],
                "japanese": opening_jp,
                "furigana": opening_furigana,
                "vietnamese": opening_vi,
                "turn_index": 0,
            },
        ]

        session = AISpeakingSession(
            user_id=user_id,
            node_id=node_id,
            status="IN_PROGRESS",
            scenario_title=scenario_title,
            scenario_context=scenario_context,
            script_id=script.id,
            script_version=script.script_version,
            current_turn_index=0,
            topics_json=json.dumps(topics, ensure_ascii=False),
            source_video_ids_json=json.dumps(snapshot["source_video_ids"]),
            total_targets=len(targets),
            mastered_count=0,
            turns_count=0,
            is_completed=False,
            xp_earned=0,
            stars_earned=0,
            conversation_history_json=json.dumps(history, ensure_ascii=False),
        )
        db.add(session)
        await db.flush()

        for idx, t in enumerate(targets):
            db.add(
                AISpeakingReviewSentence(
                    session_id=session.id,
                    user_id=user_id,
                    sentence_id=t["sentence_id"],
                    video_lesson_id=t["video_lesson_id"],
                    node_id=t["node_id"],
                    order_index=idx,
                    japanese_text=t["japanese_text"],
                    furigana_text=t["furigana_text"],
                    romaji_text=t["romaji_text"],
                    vietnamese_text=t["vietnamese_text"],
                    grammar_tip=t["grammar_tip"],
                    topic_label=t["topic_label"],
                    status="PROMPTED" if idx == 0 else "PENDING",
                )
            )

        await db.commit()
        refreshed = await cls._load_session(session.id, user_id, db)
        wallet = await cls.get_or_reset_hint_wallet(user_id=user_id, db=db, node_id=node_id)
        await db.commit()
        return cls._serialize_session(refreshed, resumed=False, script=script, hint_wallet=wallet)

    @classmethod
    async def process_turn(
        cls,
        session_id: int,
        user_id: int,
        user_transcript: str,
        asr_confidence: Optional[float],
        db: AsyncSession,
    ) -> Dict[str, Any]:
        session = await cls._load_session(session_id, user_id, db)
        if session.status == "COMPLETED":
            return cls._serialize_session(session, resumed=False)
        if session.status == "ABANDONED":
            raise HTTPException(status_code=400, detail="Phiên luyện nói này đã bị hủy.")

        session.status = "IN_PROGRESS"
        next_turn_idx = (session.turns_count or 0) + 1
        transcript_clean = (user_transcript or "").strip()

        history: List[Dict[str, Any]] = json.loads(session.conversation_history_json or "[]")
        remaining_sentences = [
            s for s in session.review_sentences if s.status != "MASTERED"
        ]

        # Load pre-compiled script and lock onto current turn
        script = (
            await db.execute(select(NodeConversationScript).where(NodeConversationScript.node_id == session.node_id))
        ).scalars().first()
        script_turns = json.loads(script.turns_json or "[]") if script else []
        curr_idx = session.current_turn_index or 0
        raw_curr_turn = script_turns[curr_idx] if 0 <= curr_idx < len(script_turns) else None
        is_final_review = bool(raw_curr_turn and raw_curr_turn.get("step_id"))
        meta = _extract_boss_meta(history)
        roles = _resolve_boss_roles(meta.get("companion_id"), meta.get("user_name"))
        curr_script_turn = _render_boss_value(raw_curr_turn, roles) if (raw_curr_turn and is_final_review) else raw_curr_turn
        actual_ai_message = next(
            (h.get("japanese") for h in reversed(history) if h.get("role") == "ai" and h.get("japanese")),
            "",
        ) or (curr_script_turn.get("ai_line_jp") if curr_script_turn else "")

        evaluation_outcome = "NEEDS_RETRY"
        criteria_scores: Optional[Dict[str, int]] = None
        suggestion: Optional[str] = None
        can_skip_turn = False
        reply_dialogue_sequence: List[Dict[str, Any]] = []
        reply_speaker: Optional[str] = None
        reply_speaker_name: Optional[str] = None

        # 1. ASR Confidence / Empty Speech Check -> NO_AUDIO (never penalize as wrong)
        if not transcript_clean or (asr_confidence is not None and asr_confidence < 0.35):
            evaluation_outcome = "NO_AUDIO"
            eval_status = "ASR_ERROR"
            feedback_short = "Chưa nhận diện được giọng nói rõ ràng. Bạn hãy bấm mic và nói lại nhé!"
            ai_reply_jp = curr_script_turn["ai_line_jp"] if curr_script_turn else "すみません、よく聞こえませんでした。もう一度言ってみてください！"
            ai_reply_furi = curr_script_turn["ai_line_furigana"] if curr_script_turn else "すみません、よく きこえませんでした。"
            ai_reply_vi = curr_script_turn["ai_line_vi"] if curr_script_turn else "Xin lỗi, mình nghe chưa rõ lắm. Bạn thử nói lại nhé!"
            matched_ids: List[int] = []
            boru_state = "ERROR"
        elif _is_likely_vietnamese_only(transcript_clean):
            evaluation_outcome = "NEEDS_RETRY"
            eval_status = "IRRELEVANT"
            feedback_short = "Hãy thử trả lời bằng tiếng Nhật nhé! Nếu bí từ, bạn có thể bấm nút Gợi ý."
            ai_reply_jp = curr_script_turn["ai_line_jp"] if curr_script_turn else "日本語で話してみましょう！"
            ai_reply_furi = curr_script_turn["ai_line_furigana"] if curr_script_turn else "にほんごで はなしてみましょう！"
            ai_reply_vi = curr_script_turn["ai_line_vi"] if curr_script_turn else "Hãy thử nói bằng tiếng Nhật nhé!"
            matched_ids = []
            boru_state = "ENCOURAGING"
        else:
            # 2. Evaluate semantically against actual AI message & current turn intent
            ai_eval = await cls._evaluate_and_reply(
                session=session,
                history=history,
                remaining_sentences=remaining_sentences,
                user_transcript=transcript_clean,
                curr_script_turn=curr_script_turn,
                actual_ai_message=actual_ai_message,
            )
            evaluation_outcome = ai_eval["evaluation_outcome"]
            eval_status = ai_eval["evaluation_status"]
            matched_ids = ai_eval["matched_sentence_ids"]
            feedback_short = ai_eval["feedback_short"]
            criteria_scores = ai_eval.get("criteria_scores")
            suggestion = ai_eval.get("suggestion")

            is_passed = evaluation_outcome in ("PASS", "PASS_WITH_SUGGESTION")
            if is_passed:
                # Authoritatively mark all target sentences of the completed turn as MASTERED
                turn_target_ids = set(curr_script_turn.get("target_sentence_ids") or []) if curr_script_turn else set()
                all_master_ids = set(matched_ids) | turn_target_ids
                now = datetime.utcnow()
                for sent in session.review_sentences:
                    if sent.sentence_id in all_master_ids and sent.status != "MASTERED":
                        sent.status = "MASTERED"
                        sent.mastered_at = now
                        sent.mastered_utterance = transcript_clean
                matched_ids = sorted(all_master_ids) if all_master_ids else matched_ids

                # Advance turn index (with Final Review conditional skips & branching)
                if script_turns and is_final_review:
                    step_id = (curr_script_turn or {}).get("step_id")
                    next_idx = curr_idx + 1
                    extra_prefix_seq: List[Dict[str, Any]] = []

                    if step_id == "2_intro_name":
                        # Extract spoken name cleanly
                        extracted = _extract_spoken_name(transcript_clean)
                        if extracted and (roles.get("USER_NAME_SAN_WA", "") == "" or roles.get("USER_NAME_JP") == "〇〇"):
                            meta["user_name"] = extracted
                            _set_boss_meta(history, meta)
                            roles = _resolve_boss_roles(meta.get("companion_id"), extracted)
                        if "よろしく" in _canonicalize_jp_for_eval(transcript_clean):
                            next_idx = 3  # Skip 2_yoroshiku
                    elif step_id == "3_hometown_answer":
                        canon_utt = _canonicalize_jp_for_eval(transcript_clean)
                        asked_back = any(
                            q in transcript_clean or _canonicalize_jp_for_eval(q) in canon_utt
                            for q in ("どこの出身", "どこから", "出身は", "お国は", "どちらから", "そちらは")
                        ) or bool(re.search(r"(?:さん|ちゃん|くん|あなた|きみ|君)は[？?\s。]*$", transcript_clean))
                        if asked_back:
                            next_idx = 5  # Skip 3_hometown_ask_back
                            extra_prefix_seq.append(
                                {
                                    "speaker": "ai2",
                                    "speaker_name": roles["AI2_VI"],
                                    "japanese": "そうですか！",
                                    "furigana": "そうですか！",
                                    "vietnamese": "Vậy à!",
                                    "animation": "say",
                                }
                            )
                    elif step_id == "6_invitation":
                        canon_utt = _canonicalize_jp_for_eval(transcript_clean)
                        refuse_cues = (
                            "ごめん", "すみません", "ちょっと", "むり", "ようじ", "よてい", "つごう",
                            "あいにく", "ぶかつ", "アルバイト", "バイト", "ばいと", "しごと", "ざんぎょう",
                            "またこんど", "かえれない", "かえれません", "いけない", "いけません", "だめ",
                        )
                        if any(_canonicalize_jp_for_eval(c) in canon_utt for c in refuse_cues):
                            meta["branch"] = "B"
                            _set_boss_meta(history, meta)
                            next_idx = 9  # 6_refuse_followup
                        else:
                            meta["branch"] = "A"
                            _set_boss_meta(history, meta)
                            next_idx = 10  # 6_goodbye
                    elif step_id == "6_refuse_followup":
                        next_idx = 10  # 6_goodbye

                    if next_idx < len(script_turns):
                        session.current_turn_index = next_idx
                        next_t = _render_boss_value(script_turns[next_idx], roles)
                        if next_t.get("step_id") == "6_goodbye" and meta.get("branch") == "B":
                            seq = next_t.get("dialogue_sequence_branch_b") or next_t.get("dialogue_sequence") or []
                        else:
                            seq = next_t.get("dialogue_sequence") or []
                        reply_dialogue_sequence = [*extra_prefix_seq, *seq]
                        last_ai_item = next(
                            (x for x in reversed(reply_dialogue_sequence) if x.get("speaker") in ("ai1", "ai2") and x.get("japanese")),
                            None,
                        )
                        ai_reply_jp = (last_ai_item or {}).get("japanese") or next_t.get("ai_line_jp", "")
                        ai_reply_furi = (last_ai_item or {}).get("furigana") or next_t.get("ai_line_furigana", ai_reply_jp)
                        ai_reply_vi = (last_ai_item or {}).get("vietnamese") or next_t.get("ai_line_vi", "")
                        reply_speaker = (last_ai_item or {}).get("speaker") or next_t.get("ai_speaker", "ai1")
                        reply_speaker_name = (last_ai_item or {}).get("speaker_name") or roles["AI1_VI"]
                    else:
                        # Completed 6_goodbye!
                        session.current_turn_index = len(script_turns)
                        for sent in session.review_sentences:
                            if sent.status != "MASTERED":
                                sent.status = "MASTERED"
                                sent.mastered_at = now
                                sent.mastered_utterance = transcript_clean
                        reply_dialogue_sequence = [
                            {
                                "speaker": "ai2",
                                "speaker_name": roles["AI2_VI"],
                                "japanese": "さようなら！",
                                "furigana": "さようなら！",
                                "vietnamese": "Tạm biệt!",
                                "animation": "hello2hand",
                            }
                        ]
                        ai_reply_jp = "さようなら！"
                        ai_reply_furi = "さようなら！"
                        ai_reply_vi = "Tạm biệt!"
                        reply_speaker = "ai2"
                        reply_speaker_name = roles["AI2_VI"]
                elif script_turns:
                    next_idx = curr_idx + 1
                    if next_idx < len(script_turns):
                        session.current_turn_index = next_idx
                        next_t = script_turns[next_idx]
                        # Always synchronize AI message & translation with the new turn
                        ai_reply_jp = next_t["ai_line_jp"]
                        ai_reply_furi = next_t["ai_line_furigana"]
                        ai_reply_vi = next_t["ai_line_vi"]
                        canon_utt = _canonicalize_jp_for_eval(transcript_clean)
                        if (curr_script_turn or {}).get("communication_intent") == "invitation_to_go_home" and any(
                            _canonicalize_jp_for_eval(c) in canon_utt
                            for c in (
                                "ごめん", "すみません", "ちょっと", "むり", "ようじ", "よてい", "つごう",
                                "あいにく", "ぶかつ", "アルバイト", "バイト", "ばいと", "しごと", "ざんぎょう",
                                "またこんど", "かえれない", "かえれません", "いけない", "いけません", "さきに", "だめ",
                            )
                        ):
                            ai_reply_jp = "そうなんですね、わかりました！あ、ちょうど田中さんが来ましたよ。挨拶しましょう！"
                            ai_reply_furi = "そうなんですね、わかりました！あ、ちょうど たなかさんが きましたよ。あいさつしましょう！"
                            ai_reply_vi = "À vậy à, mình hiểu rồi! Ồ, vừa hay bạn Tanaka tới kìa. Chào hỏi bạn ấy nhé!"
                        if (curr_script_turn or {}).get("communication_intent") in ("introduce_name", "self_introduction_name") and "アオイさん" in ai_reply_jp:
                            extracted_name = _extract_spoken_name(transcript_clean)
                            if extracted_name:
                                vi_disp, jp_disp = _format_user_name_for_jp_vi(extracted_name)
                                ai_reply_jp = ai_reply_jp.replace("アオイさん", f"{jp_disp}さん")
                                ai_reply_furi = ai_reply_furi.replace("アオイさん", f"{jp_disp}さん")
                                ai_reply_vi = ai_reply_vi.replace("Aoi", vi_disp)
                    else:
                        # Completed the final turn of the script -> mark any remaining targets mastered
                        for sent in session.review_sentences:
                            if sent.status != "MASTERED":
                                sent.status = "MASTERED"
                                sent.mastered_at = now
                                sent.mastered_utterance = transcript_clean
                        ai_reply_jp = "すごいですね！今日の会話は全部クリアしましたよ！"
                        ai_reply_furi = "すごいですね！きょうの かいわは ぜんぶ クリアしましたよ！"
                        ai_reply_vi = "Tuyệt vời! Bạn đã hoàn thành toàn bộ cuộc trò chuyện hôm nay rồi!"
                else:
                    ai_reply_jp = ai_eval["ai_reply_jp"]
                    ai_reply_furi = ai_eval["ai_reply_furigana"]
                    ai_reply_vi = ai_eval["ai_reply_vi"]

                # Mark next pending target as PROMPTED
                for sent in session.review_sentences:
                    if sent.status == "PENDING":
                        sent.status = "PROMPTED"
                        break

                boru_state = "SUCCESS"
            else:
                # NEEDS_RETRY: lock exact same turn context & question (never jump turns)
                turn_target_ids = set(curr_script_turn.get("target_sentence_ids") or []) if curr_script_turn else set()
                retry_target = next(
                    (s for s in remaining_sentences if s.sentence_id in turn_target_ids),
                    remaining_sentences[0] if remaining_sentences else None,
                )
                if retry_target:
                    retry_target.attempts_count = (retry_target.attempts_count or 0) + 1
                    can_skip_turn = retry_target.attempts_count >= 3

                ai_reply_jp = curr_script_turn["ai_line_jp"] if curr_script_turn else ai_eval["ai_reply_jp"]
                ai_reply_furi = curr_script_turn["ai_line_furigana"] if curr_script_turn else ai_eval["ai_reply_furigana"]
                ai_reply_vi = curr_script_turn["ai_line_vi"] if curr_script_turn else ai_eval["ai_reply_vi"]
                if is_final_review and curr_script_turn:
                    retry_spk = curr_script_turn.get("ai_speaker", "ai1")
                    retry_spk_name = roles["AI2_VI"] if retry_spk == "ai2" else roles["AI1_VI"]
                    reply_speaker = retry_spk
                    reply_speaker_name = retry_spk_name
                    reply_dialogue_sequence = [
                        {
                            "speaker": retry_spk,
                            "speaker_name": retry_spk_name,
                            "japanese": ai_reply_jp,
                            "furigana": ai_reply_furi,
                            "vietnamese": ai_reply_vi,
                            "animation": "say",
                        }
                    ]
                boru_state = "ENCOURAGING"

        if evaluation_outcome in ("NO_AUDIO", "NEEDS_RETRY") and is_final_review and curr_script_turn and not reply_dialogue_sequence:
            retry_spk = curr_script_turn.get("ai_speaker", "ai1")
            retry_spk_name = roles["AI2_VI"] if retry_spk == "ai2" else roles["AI1_VI"]
            reply_speaker = retry_spk
            reply_speaker_name = retry_spk_name
            reply_dialogue_sequence = [
                {
                    "speaker": retry_spk,
                    "speaker_name": retry_spk_name,
                    "japanese": ai_reply_jp,
                    "furigana": ai_reply_furi,
                    "vietnamese": ai_reply_vi,
                    "animation": "say",
                }
            ]

        # Recompute mastered_count authoritatively
        mastered_count = sum(1 for s in session.review_sentences if s.status == "MASTERED")
        session.mastered_count = mastered_count
        session.turns_count = next_turn_idx

        ref_examples = (curr_script_turn or {}).get("reference_answers") or (curr_script_turn or {}).get("accepted_expressions") or []
        native_upgrade = suggestion or (ref_examples[0].replace("〇〇", roles.get("USER_NAME_JP", "")) if ref_examples else None)

        history.append(
            {
                "role": "user",
                "japanese": transcript_clean,
                "goal": (curr_script_turn or {}).get("goal", ""),
                "evaluation_outcome": evaluation_outcome,
                "evaluation_status": eval_status,
                "criteria_scores": criteria_scores or {},
                "matched_sentence_ids": matched_ids,
                "feedback_short": feedback_short,
                "native_upgrade": native_upgrade,
                "turn_index": next_turn_idx,
            }
        )
        history.append(
            {
                "role": "ai",
                "speaker": reply_speaker or (curr_script_turn or {}).get("ai_speaker", "ai1"),
                "speaker_name": reply_speaker_name or roles.get("AI1_VI", "BORU"),
                "japanese": ai_reply_jp,
                "furigana": ai_reply_furi,
                "vietnamese": ai_reply_vi,
                "turn_index": next_turn_idx,
            }
        )
        session.conversation_history_json = json.dumps(history, ensure_ascii=False)

        db.add(
            AISpeakingAttempt(
                session_id=session.id,
                turn_index=next_turn_idx,
                user_transcript=transcript_clean,
                asr_confidence=asr_confidence,
                evaluation_status=eval_status,
                matched_sentence_ids_json=json.dumps(matched_ids),
                feedback_short=feedback_short,
                ai_reply_jp=ai_reply_jp,
                ai_reply_furigana=ai_reply_furi,
                ai_reply_vi=ai_reply_vi,
            )
        )

        # Auto-complete when all script turns are finished AND all snapshot sentences are MASTERED
        new_curr_idx = session.current_turn_index or 0
        all_script_turns_done = (not script_turns) or (
            evaluation_outcome in ("PASS", "PASS_WITH_SUGGESTION", "RESCUED")
            and (new_curr_idx >= len(script_turns) or (curr_idx + 1) >= len(script_turns))
        )
        completion_reward = None
        if all_script_turns_done and mastered_count >= session.total_targets and session.total_targets > 0:
            completion_reward = await cls._finalize_session_completion(session, db)
            boru_state = "SUCCESS"

        await db.commit()
        refreshed = await cls._load_session(session.id, user_id, db)
        wallet = await cls.get_or_reset_hint_wallet(user_id=user_id, db=db, node_id=session.node_id)
        await db.commit()
        payload = cls._serialize_session(refreshed, resumed=False, script=script, hint_wallet=wallet)
        payload["latest_turn"] = {
            "turn_index": next_turn_idx,
            "evaluation_outcome": evaluation_outcome,
            "evaluation_status": eval_status,
            "criteria_scores": criteria_scores,
            "suggestion": suggestion,
            "native_upgrade": native_upgrade,
            "can_skip_turn": can_skip_turn,
            "rescue_sample_jp": native_upgrade,
            "rescue_sample_furi": ((curr_script_turn or {}).get("hints") or {}).get("level_3_example_furigana"),
            "rescue_sample_vi": ((curr_script_turn or {}).get("hints") or {}).get("level_3_example_vi"),
            "matched_sentence_ids": matched_ids,
            "feedback_short": feedback_short,
            "ai_reply_jp": ai_reply_jp,
            "ai_reply_furigana": ai_reply_furi,
            "ai_reply_vi": ai_reply_vi,
            "speaker": reply_speaker or (curr_script_turn or {}).get("ai_speaker", "ai1"),
            "speaker_name": reply_speaker_name or roles.get("AI1_VI", "BORU"),
            "dialogue_sequence": reply_dialogue_sequence,
            "boru_state": boru_state,
        }
        if completion_reward:
            payload["completion_reward"] = completion_reward
        return payload

    @classmethod
    async def skip_turn(
        cls,
        session_id: int,
        user_id: int,
        shadowed_transcript: Optional[str],
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """Smart Rescue: allow learner to advance past a stuck turn by reading the sample or skipping with slight score penalty."""
        session = await cls._load_session(session_id, user_id, db)
        if session.status == "COMPLETED":
            return cls._serialize_session(session, resumed=False)

        script = (
            await db.execute(select(NodeConversationScript).where(NodeConversationScript.node_id == session.node_id))
        ).scalars().first()
        script_turns = json.loads(script.turns_json or "[]") if script else []
        curr_idx = session.current_turn_index or 0
        raw_curr_turn = script_turns[curr_idx] if 0 <= curr_idx < len(script_turns) else None
        history: List[Dict[str, Any]] = json.loads(session.conversation_history_json or "[]")
        meta = _extract_boss_meta(history)
        roles = _resolve_boss_roles(meta.get("companion_id"), meta.get("user_name"))
        is_final_review = bool(raw_curr_turn and raw_curr_turn.get("step_id"))
        curr_script_turn = _render_boss_value(raw_curr_turn, roles) if (raw_curr_turn and is_final_review) else raw_curr_turn

        ref_examples = (curr_script_turn or {}).get("reference_answers") or (curr_script_turn or {}).get("accepted_expressions") or ["はい。"]
        sample_jp = ref_examples[0].replace("〇〇", "リン")
        spoken = (shadowed_transcript or "").strip() or f"[Trợ giúp qua lượt] {sample_jp}"

        # Mark current turn targets as SKIPPED (never MASTERED when user skipped!)
        turn_target_ids = set((curr_script_turn or {}).get("target_sentence_ids") or [])
        now = datetime.utcnow()
        for sent in session.review_sentences:
            if sent.sentence_id in turn_target_ids and sent.status != "MASTERED":
                sent.status = "SKIPPED"
                sent.mastered_utterance = spoken

        next_turn_idx = (session.turns_count or 0) + 1
        reply_dialogue_sequence: List[Dict[str, Any]] = []
        reply_speaker = "ai1"
        reply_speaker_name = roles.get("AI1_VI", "Mika")

        next_idx = curr_idx + 1
        if is_final_review and (curr_script_turn or {}).get("step_id") == "6_invitation":
            next_idx = 10  # Branch A goodbye

        if script_turns and next_idx < len(script_turns):
            session.current_turn_index = next_idx
            next_t = _render_boss_value(script_turns[next_idx], roles) if is_final_review else script_turns[next_idx]
            if is_final_review:
                reply_dialogue_sequence = next_t.get("dialogue_sequence") or []
                last_ai_item = next(
                    (x for x in reversed(reply_dialogue_sequence) if x.get("speaker") in ("ai1", "ai2") and x.get("japanese")),
                    None,
                )
                ai_reply_jp = (last_ai_item or {}).get("japanese") or next_t.get("ai_line_jp", "")
                ai_reply_furi = (last_ai_item or {}).get("furigana") or next_t.get("ai_line_furigana", ai_reply_jp)
                ai_reply_vi = (last_ai_item or {}).get("vietnamese") or next_t.get("ai_line_vi", "")
                reply_speaker = (last_ai_item or {}).get("speaker") or next_t.get("ai_speaker", "ai1")
                reply_speaker_name = (last_ai_item or {}).get("speaker_name") or roles["AI1_VI"]
            else:
                ai_reply_jp = next_t.get("ai_line_jp", "")
                ai_reply_furi = next_t.get("ai_line_furigana", ai_reply_jp)
                ai_reply_vi = next_t.get("ai_line_vi", "")
        else:
            session.current_turn_index = len(script_turns)
            for sent in session.review_sentences:
                if sent.status != "MASTERED":
                    sent.status = "MASTERED"
                    sent.mastered_at = now
                    sent.mastered_utterance = spoken
            ai_reply_jp = "さようなら！" if is_final_review else "すごいですね！今日の会話は全部クリアしましたよ！"
            ai_reply_furi = "さようなら！" if is_final_review else "すごいですね！きょうの かいわは ぜんぶ クリアしましたよ！"
            ai_reply_vi = "Tạm biệt!" if is_final_review else "Tuyệt vời! Bạn đã hoàn thành cuộc trò chuyện hôm nay rồi!"

        for sent in session.review_sentences:
            if sent.status == "PENDING":
                sent.status = "PROMPTED"
                break

        mastered_count = sum(1 for s in session.review_sentences if s.status == "MASTERED")
        session.mastered_count = mastered_count
        session.turns_count = next_turn_idx
        rescue_scores = {"context_relevance": 0, "semantic_correctness": 0, "japanese_correctness": 0, "naturalness": 0}
        feedback_short = "Đã bỏ qua lượt này (không tính điểm lượt bỏ qua). Bạn nhớ xem lại mẫu câu ở bảng tổng kết nhé!"

        history.append(
            {
                "role": "user",
                "japanese": spoken,
                "goal": (curr_script_turn or {}).get("goal", ""),
                "evaluation_outcome": "SKIPPED",
                "evaluation_status": "SKIPPED",
                "is_skipped": True,
                "criteria_scores": rescue_scores,
                "matched_sentence_ids": sorted(turn_target_ids),
                "feedback_short": feedback_short,
                "native_upgrade": sample_jp,
                "turn_index": next_turn_idx,
            }
        )
        history.append(
            {
                "role": "ai",
                "speaker": reply_speaker,
                "speaker_name": reply_speaker_name,
                "japanese": ai_reply_jp,
                "furigana": ai_reply_furi,
                "vietnamese": ai_reply_vi,
                "turn_index": next_turn_idx,
            }
        )
        session.conversation_history_json = json.dumps(history, ensure_ascii=False)

        completion_reward = None
        if (session.current_turn_index or 0) >= len(script_turns) and mastered_count >= session.total_targets and session.total_targets > 0:
            completion_reward = await cls._finalize_session_completion(session, db)

        await db.commit()
        refreshed = await cls._load_session(session.id, user_id, db)
        wallet = await cls.get_or_reset_hint_wallet(user_id=user_id, db=db, node_id=session.node_id)
        await db.commit()
        payload = cls._serialize_session(refreshed, resumed=False, script=script, hint_wallet=wallet)
        payload["latest_turn"] = {
            "turn_index": next_turn_idx,
            "evaluation_outcome": "SKIPPED",
            "evaluation_status": "SKIPPED",
            "is_skipped": True,
            "criteria_scores": rescue_scores,
            "suggestion": sample_jp,
            "native_upgrade": sample_jp,
            "can_skip_turn": False,
            "matched_sentence_ids": sorted(turn_target_ids),
            "feedback_short": feedback_short,
            "ai_reply_jp": ai_reply_jp,
            "ai_reply_furigana": ai_reply_furi,
            "ai_reply_vi": ai_reply_vi,
            "speaker": reply_speaker,
            "speaker_name": reply_speaker_name,
            "dialogue_sequence": reply_dialogue_sequence,
            "boru_state": "IDLE",
        }
        if completion_reward:
            payload["completion_reward"] = completion_reward
        return payload

    @classmethod
    async def get_or_reset_hint_wallet(
        cls,
        user_id: int,
        db: AsyncSession,
        node_id: Optional[int] = None,
    ) -> UserHintWallet:
        today_str = datetime.now().strftime("%Y-%m-%d")
        wallet = (
            await db.execute(select(UserHintWallet).where(UserHintWallet.user_id == user_id))
        ).scalars().first()
        if not wallet:
            per_map = {str(node_id): 3} if node_id is not None else {}
            wallet = UserHintWallet(
                user_id=user_id,
                daily_free_remaining=3,
                last_reset_date=today_str,
                purchased_hints=0,
                per_node_free_json=json.dumps(per_map),
            )
            db.add(wallet)
            await db.flush()
        else:
            try:
                per_map = json.loads(wallet.per_node_free_json or "{}")
                if not isinstance(per_map, dict):
                    per_map = {}
            except Exception:
                per_map = {}
            if wallet.last_reset_date != today_str:
                wallet.daily_free_remaining = 3
                wallet.last_reset_date = today_str
            if node_id is not None:
                nkey = str(node_id)
                if nkey not in per_map:
                    per_map[nkey] = 3
                    wallet.per_node_free_json = json.dumps(per_map)
                else:
                    # Strictly clamp per-node free hints to 0..3 (never exceed 3 free per node)
                    clamped = min(3, max(0, int(per_map[nkey])))
                    if clamped != per_map[nkey]:
                        per_map[nkey] = clamped
                        wallet.per_node_free_json = json.dumps(per_map)
                wallet.daily_free_remaining = int(per_map[nkey])
                await db.flush()
        return wallet

    @staticmethod
    def serialize_hint_wallet(wallet: Optional[UserHintWallet], node_id: Optional[int] = None) -> Dict[str, int]:
        if not wallet:
            return {"daily_free_remaining": 3, "purchased_hints": 0, "total_remaining": 3}
        free_rem = min(3, max(0, int(wallet.daily_free_remaining or 0)))
        if node_id is not None:
            try:
                per_map = json.loads(wallet.per_node_free_json or "{}")
                if isinstance(per_map, dict) and str(node_id) in per_map:
                    free_rem = min(3, max(0, int(per_map[str(node_id)])))
            except Exception:
                pass
        purch = max(0, int(wallet.purchased_hints or 0))
        return {
            "daily_free_remaining": free_rem,
            "purchased_hints": purch,
            "total_remaining": free_rem + purch,
        }

    @classmethod
    async def get_hint(
        cls,
        session_id: int,
        user_id: int,
        level: int,
        target_sentence_id: Optional[int],
        db: AsyncSession,
        last_user_transcript: Optional[str] = None,
    ) -> Dict[str, Any]:
        if level not in (1, 2, 3):
            raise HTTPException(status_code=400, detail="Cấp độ gợi ý phải từ 1 đến 3.")

        session = await cls._load_session(session_id, user_id, db)
        remaining = [s for s in session.review_sentences if s.status != "MASTERED"]
        if not remaining:
            raise HTTPException(status_code=400, detail="Tất cả câu mục tiêu đã được hoàn thành!")

        script = (
            await db.execute(select(NodeConversationScript).where(NodeConversationScript.node_id == session.node_id))
        ).scalars().first()
        script_turns = json.loads(script.turns_json or "[]") if script else []
        curr_idx = session.current_turn_index or 0
        raw_turn_obj = script_turns[curr_idx] if 0 <= curr_idx < len(script_turns) else None
        hist = json.loads(session.conversation_history_json or "[]")
        meta = _extract_boss_meta(hist)
        roles = _resolve_boss_roles(meta.get("companion_id"), meta.get("user_name"))
        if raw_turn_obj and raw_turn_obj.get("step_id"):
            turn_obj = _render_boss_value(raw_turn_obj, roles)
        else:
            turn_obj = raw_turn_obj
        turn_hints = (turn_obj.get("hints") or {}) if turn_obj else {}
        turn_target_ids = (turn_obj.get("target_sentence_ids") or []) if turn_obj else []

        target = None
        if turn_target_ids:
            target = next((s for s in session.review_sentences if s.sentence_id == turn_target_ids[0]), None)
        if target is None and target_sentence_id is not None:
            target = next((s for s in remaining if s.sentence_id == target_sentence_id), None)
        if target is None:
            target = next((s for s in remaining if s.status == "PROMPTED"), remaining[0])

        # Track hint usage per turn when script_turns exist (so every distinct turn costs 1 hint,
        # while reopening on the same turn is free), falling back to target-level tracking if no script.
        hint_levels_by_turn = meta.get("hint_levels_by_turn")
        if not isinstance(hint_levels_by_turn, dict):
            hint_levels_by_turn = {}
        turn_hint_key = f"turn_{curr_idx}" if script_turns else f"target_{target.sentence_id}"
        prev_level = int(hint_levels_by_turn.get(turn_hint_key, 0 if script_turns else (target.max_hint_level_used or 0)))
        max_allowed = min(3, prev_level + 1)
        effective_level = min(level, max_allowed)

        wallet = await cls.get_or_reset_hint_wallet(user_id=user_id, db=db, node_id=session.node_id)
        try:
            per_map = json.loads(wallet.per_node_free_json or "{}")
            if not isinstance(per_map, dict):
                per_map = {}
        except Exception:
            per_map = {}
        nkey = str(session.node_id)
        node_free = min(3, max(0, int(per_map.get(nkey, wallet.daily_free_remaining or 0))))

        # Only consume 1 hint quota when unlocking a NEW turn/level (never on re-open!)
        if effective_level > prev_level:
            if node_free > 0:
                node_free -= 1
                per_map[nkey] = node_free
                wallet.per_node_free_json = json.dumps(per_map)
                wallet.daily_free_remaining = node_free
            elif (wallet.purchased_hints or 0) > 0:
                wallet.purchased_hints -= 1
            else:
                await db.commit()
                raise HTTPException(
                    status_code=402,
                    detail={
                        "code": "HINT_QUOTA_EXHAUSTED",
                        "message": "Mỗi ải chỉ có tối đa 3 lượt gợi ý miễn phí. Bạn hãy mua thêm lượt gợi ý (25 XP) để tiếp tục mở gợi ý nhé!",
                        "price_xp": 25,
                        "wallet": cls.serialize_hint_wallet(wallet, node_id=session.node_id),
                    },
                )
            hint_levels_by_turn[turn_hint_key] = effective_level
            meta["hint_levels_by_turn"] = hint_levels_by_turn
            _set_boss_meta(hist, meta)
            session.conversation_history_json = json.dumps(hist, ensure_ascii=False)
            target.max_hint_level_used = max(target.max_hint_level_used or 0, effective_level)

        suggestions = cls._build_practical_suggestions(turn_obj=turn_obj, target=target, roles=roles)
        first_sug = suggestions[0] if suggestions else {}

        # Resolve Vietnamese meaning of the AI character's current Japanese line (revealed only inside Hint!)
        last_ai_entry = next(
            (h for h in reversed(hist) if isinstance(h, dict) and h.get("role") == "ai" and h.get("japanese")),
            None,
        )
        seq_items = (turn_obj or {}).get("dialogue_sequence") or []
        ai_seq_lines_jp = [x.get("japanese") for x in seq_items if x.get("speaker") in ("ai1", "ai2") and x.get("japanese")]
        ai_seq_lines_vi = [
            f"{x.get('speaker_name')}: {x.get('vietnamese')}" if len(seq_items) > 1 and x.get("speaker_name") else x.get("vietnamese")
            for x in seq_items
            if x.get("speaker") in ("ai1", "ai2") and x.get("vietnamese")
        ]
        ai_line_jp = (
            " ".join(ai_seq_lines_jp)
            if ai_seq_lines_jp
            else ((last_ai_entry or {}).get("japanese") or (turn_obj or {}).get("ai_line_jp") or "")
        )
        ai_line_vi = (
            "\n".join(ai_seq_lines_vi)
            if ai_seq_lines_vi
            else ((last_ai_entry or {}).get("vietnamese") or (turn_obj or {}).get("ai_line_vi") or "")
        )

        hint_title = "Dịch nghĩa & Gợi ý trả lời"
        hint_text = ai_line_vi or "Chọn 1 cách diễn đạt phù hợp bên dưới để nói:"
        example_jp = first_sug.get("japanese") or target.japanese_text
        example_furi = first_sug.get("furigana") or target.furigana_text
        example_romaji = target.romaji_text
        example_vi = first_sug.get("vietnamese") or target.vietnamese_text
        if effective_level == 3:
            target.last_revealed_level3_at_turn = session.turns_count or 0

        await db.commit()
        return {
            "session_id": session.id,
            "target_sentence_id": target.sentence_id,
            "level": effective_level,
            "max_unlocked_level": effective_level,
            "has_next_level": effective_level < 3,
            "hint_title": hint_title,
            "hint_text": hint_text,
            "ai_line_jp": ai_line_jp,
            "ai_line_vi": ai_line_vi,
            "suggestions": suggestions,
            "example_jp": example_jp,
            "example_furigana": example_furi,
            "example_romaji": example_romaji,
            "example_vi": example_vi,
            "grammar_tip": None,
            "wallet": cls.serialize_hint_wallet(wallet, node_id=session.node_id),
        }

    @staticmethod
    def _build_practical_suggestions(
        turn_obj: Optional[Dict[str, Any]],
        target: Optional[AISpeakingReviewSentence],
        roles: Dict[str, str],
    ) -> List[Dict[str, str]]:
        intent = (turn_obj or {}).get("communication_intent") or (turn_obj or {}).get("intent") or ""
        if not intent and turn_obj:
            intent = _infer_intent_from_ai_message(turn_obj.get("ai_line_jp", ""), default_intent="")

        raw_jp_name = roles.get("USER_NAME_JP") or "〇〇"
        raw_vi_name = roles.get("USER_NAME_VI") or "mình"
        name_jp = "リン" if raw_jp_name == "〇〇" else raw_jp_name
        name_vi = "Linh (hoặc tên bạn)" if raw_jp_name == "〇〇" else raw_vi_name
        partner_jp = roles.get("AI2_JP") or roles.get("AI1_JP") or "ミカ"
        partner_furi = roles.get("AI2_FURI") or roles.get("AI1_FURI") or "みか"
        partner_vi = roles.get("AI2_VI") or roles.get("AI1_VI") or "Mika"

        by_intent: Dict[str, List[Dict[str, str]]] = {
            "greeting": [
                {
                    "tag": "Tự nhiên",
                    "japanese": "こんにちは！いい天気ですね。",
                    "furigana": "こんにちは！いい てんきですね。",
                    "vietnamese": "Chào bạn! Hôm nay trời đẹp nhỉ.",
                },
                {
                    "tag": "Ngắn gọn",
                    "japanese": "こんにちは！元気ですか？",
                    "furigana": "こんにちは！げんきですか？",
                    "vietnamese": "Xin chào! Cậu khỏe không?",
                },
                {
                    "tag": "Mở rộng N4",
                    "japanese": "こんにちは！本当に暖かいですね。",
                    "furigana": "こんにちは！ほんとうに あたたかいですね。",
                    "vietnamese": "Chào cậu! Hôm nay ấm áp thật đấy.",
                },
            ],
            "self_introduction_name": [
                {
                    "tag": "Chuẩn mực",
                    "japanese": f"はじめまして。{name_jp}です。よろしくお願いします。",
                    "furigana": f"はじめまして。{name_jp}です。よろしく おねがいします。",
                    "vietnamese": f"Rất vui được gặp bạn. Mình là {name_vi}. Mong được giúp đỡ.",
                },
                {
                    "tag": "Thân thiện",
                    "japanese": f"{name_jp}といいます。よろしくね！",
                    "furigana": f"{name_jp}と いいます。よろしくね！",
                    "vietnamese": f"Mình tên là {name_vi}. Rất vui làm quen nhé!",
                },
                {
                    "tag": "Lịch sự N4–N3",
                    "japanese": f"私は{name_jp}と申します。",
                    "furigana": f"わたしは {name_jp}と もうします。",
                    "vietnamese": f"Tôi tên là {name_vi}.",
                },
            ],
            "yoroshiku_response": [
                {
                    "tag": "Tự nhiên nhất",
                    "japanese": "こちらこそ、よろしくお願いします！",
                    "furigana": "こちらこそ、よろしく おねがいします！",
                    "vietnamese": "Chính mình mới mong được bạn giúp đỡ!",
                },
                {
                    "tag": "Cơ bản",
                    "japanese": "よろしくお願いします。",
                    "furigana": "よろしく おねがいします。",
                    "vietnamese": "Rất mong được bạn giúp đỡ.",
                },
            ],
            "origin_inquiry": [
                {
                    "tag": "Phổ biến",
                    "japanese": "ベトナムから来ました。",
                    "furigana": "ベトナムから きました。",
                    "vietnamese": "Mình đến từ Việt Nam.",
                },
                {
                    "tag": "Tự nhiên",
                    "japanese": "ベトナムのハノイ出身です。",
                    "furigana": "ベトナムの ハノイ しゅっしんです。",
                    "vietnamese": "Quê mình ở Hà Nội, Việt Nam.",
                },
                {
                    "tag": "Hỏi ngược lại",
                    "japanese": f"ベトナム出身です。{partner_jp}さんは？",
                    "furigana": f"ベトナム しゅっしんです。{partner_furi}さんは？",
                    "vietnamese": f"Mình đến từ Việt Nam. Còn {partner_vi} thì sao?",
                },
            ],
            "ask_hometown_back": [
                {
                    "tag": "Chuẩn mực",
                    "japanese": f"{partner_jp}さんはどこの出身ですか？",
                    "furigana": f"{partner_furi}さんは どこの しゅっしんですか？",
                    "vietnamese": f"{partner_vi} đến từ đâu vậy?",
                },
                {
                    "tag": "Quen thuộc",
                    "japanese": f"{partner_jp}さんはどこから来ましたか？",
                    "furigana": f"{partner_furi}さんは どこから きましたか？",
                    "vietnamese": f"{partner_vi} từ đâu đến thế?",
                },
            ],
            "hometown_reaction": [
                {
                    "tag": "Tự nhiên",
                    "japanese": "そうなんですね！日本のどこですか？",
                    "furigana": "そうなんですね！にほんの どこですか？",
                    "vietnamese": "Ra vậy! Bạn ở vùng nào của Nhật thế?",
                },
                {
                    "tag": "Ngắn gọn",
                    "japanese": "へえ、いいですね！",
                    "furigana": "へえ、いいですね！",
                    "vietnamese": "Ồ, thích thật đấy!",
                },
            ],
            "invitation_to_go_home": [
                {
                    "tag": "Đồng ý",
                    "japanese": "いいですね！一緒に帰りましょう！",
                    "furigana": "いいですね！いっしょに かえりましょう！",
                    "vietnamese": "Hay đấy! Chúng mình cùng về thôi!",
                },
                {
                    "tag": "Thân mật",
                    "japanese": "うん、いいよ！行こう！",
                    "furigana": "うん、いいよ！いこう！",
                    "vietnamese": "Ừ, được chứ! Đi thôi nào!",
                },
                {
                    "tag": "Từ chối khéo",
                    "japanese": "すみません、今日はちょっと用事があって…",
                    "furigana": "すみません、きょうは ちょっと ようじが あって…",
                    "vietnamese": "Xin lỗi nhé, hôm nay mình có chút việc bận mất rồi…",
                },
            ],
            "accept_next_time": [
                {
                    "tag": "Hào hứng",
                    "japanese": "はい、ぜひ！また今度ね！",
                    "furigana": "はい、ぜひ！また こんどね！",
                    "vietnamese": "Vâng, nhất định rồi! Hẹn lần sau nhé!",
                },
                {
                    "tag": "Lịch sự",
                    "japanese": "はい、よろしくお願いします！",
                    "furigana": "はい、よろしく おねがいします！",
                    "vietnamese": "Vâng, hẹn cậu lần tới nhé!",
                },
            ],
            "meet_new_friend": [
                {
                    "tag": "Đầy đủ",
                    "japanese": f"はじめまして。{name_jp}です。よろしくお願いします。",
                    "furigana": f"はじめまして。{name_jp}です。よろしく おねがいします。",
                    "vietnamese": f"Rất vui được gặp bạn. Mình là {name_vi}. Mong được giúp đỡ.",
                },
                {
                    "tag": "Thân thiện",
                    "japanese": f"こんにちは！{name_jp}といいます。よろしくね！",
                    "furigana": f"こんにちは！{name_jp}と いいます。よろしくね！",
                    "vietnamese": f"Chào cậu! Mình tên là {name_vi}. Rất vui làm quen!",
                },
            ],
            "gratitude_for_gift": [
                {
                    "tag": "Tự nhiên",
                    "japanese": "わあ、ありがとうございます！嬉しいです。",
                    "furigana": "わあ、ありがとうございます！うれしいです。",
                    "vietnamese": "Oa, cảm ơn bạn nhiều! Mình vui lắm.",
                },
                {
                    "tag": "Đời thường",
                    "japanese": "ありがとう！いただきます！",
                    "furigana": "ありがとう！いただきます！",
                    "vietnamese": "Cảm ơn nhé! Mình xin phép nhận nha!",
                },
            ],
            "apology_incident": [
                {
                    "tag": "Tự nhiên nhất",
                    "japanese": "あっ、ごめんなさい！大丈夫ですか？",
                    "furigana": "あっ、ごめんなさい！だいじょうぶですか？",
                    "vietnamese": "Á, mình xin lỗi! Cậu có sao không?",
                },
                {
                    "tag": "Lịch sự",
                    "japanese": "すみません！痛いですか？",
                    "furigana": "すみません！いたいですか？",
                    "vietnamese": "Xin lỗi bạn! Có đau lắm không?",
                },
            ],
            "farewell": [
                {
                    "tag": "Tự nhiên",
                    "japanese": "じゃあ、また明日！気をつけてね！",
                    "furigana": "じゃあ、また あした！きをつけてね！",
                    "vietnamese": "Vậy hẹn ngày mai nhé! Về cẩn thận nha!",
                },
                {
                    "tag": "Thân mật",
                    "japanese": "またね！バイバイ！",
                    "furigana": "またね！バイバイ！",
                    "vietnamese": "Hẹn gặp lại nha! Tạm biệt!",
                },
                {
                    "tag": "Lịch sự",
                    "japanese": "さようなら！また明日。",
                    "furigana": "さようなら！また あした。",
                    "vietnamese": "Tạm biệt! Hẹn gặp ngày mai.",
                },
            ],
            "party_size": [
                {
                    "tag": "Đi 1 mình",
                    "japanese": "一人です。",
                    "furigana": "ひとりです。",
                    "vietnamese": "Tôi đi một người ạ.",
                },
                {
                    "tag": "Đi 2 người",
                    "japanese": "二人お願いします。",
                    "furigana": "ふたり おねがいします。",
                    "vietnamese": "Cho tôi bàn hai người nhé.",
                },
            ],
            "seat_choice": [
                {
                    "tag": "Quầy bar",
                    "japanese": "カウンター席でお願いします。",
                    "furigana": "カウンターせきで おねがいします。",
                    "vietnamese": "Cho tôi ngồi ở ghế quầy bar nhé.",
                },
                {
                    "tag": "Ngồi bàn",
                    "japanese": "テーブル席がいいです。",
                    "furigana": "テーブルせきが いいです。",
                    "vietnamese": "Tôi muốn ngồi bàn ạ.",
                },
            ],
            "order_food": [
                {
                    "tag": "Phổ biến",
                    "japanese": "ラーメンを一つお願いします。",
                    "furigana": "ラーメンを ひとつ おねがいします。",
                    "vietnamese": "Cho tôi một bát mì Ramen ạ.",
                },
                {
                    "tag": "Gọi theo menu",
                    "japanese": "味噌ラーメンをください。",
                    "furigana": "みそラーメンを ください。",
                    "vietnamese": "Cho tôi một phần Miso Ramen nhé.",
                },
            ],
            "drink_offer": [
                {
                    "tag": "Gọi nước lọc",
                    "japanese": "お水をお願いします。",
                    "furigana": "おみずを おねがいします。",
                    "vietnamese": "Cho tôi xin một cốc nước lọc nhé.",
                },
                {
                    "tag": "Từ chối khéo",
                    "japanese": "いいえ、大丈夫です。",
                    "furigana": "いいえ、だいじょうぶです。",
                    "vietnamese": "Không cần đâu ạ, tôi đủ rồi.",
                },
            ],
            "checkout_thanks": [
                {
                    "tag": "Chuẩn Nhật",
                    "japanese": "ごちそうさまでした！ありがとうございます。",
                    "furigana": "ごちそうさまでした！ありがとうございます。",
                    "vietnamese": "Cảm ơn vì bữa ăn rất ngon! Xin cảm ơn ạ.",
                },
                {
                    "tag": "Thanh toán thẻ",
                    "japanese": "カードでお願いします。ごちそうさまでした！",
                    "furigana": "カードで おねがいします。ごちそうさまでした！",
                    "vietnamese": "Cho tôi thanh toán bằng thẻ nhé. Cảm ơn vì bữa ăn!",
                },
            ],
        }

        if intent in by_intent:
            return by_intent[intent]

        turn_hints = (turn_obj or {}).get("hints") or {}
        target_jp = getattr(target, "japanese_text", None) or "はい、そうです。"
        target_furi = getattr(target, "furigana_text", None)
        target_vi = getattr(target, "vietnamese_text", None) or "Vâng, đúng vậy ạ."
        ex_jp = (turn_obj or {}).get("hint_answer") or turn_hints.get("level_3_example_jp") or target_jp
        ex_furi = turn_hints.get("level_3_example_furigana") or target_furi or ex_jp
        ex_vi = turn_hints.get("level_3_example_vi") or target_vi
        results = [
            {
                "tag": "Gợi ý",
                "japanese": ex_jp,
                "furigana": ex_furi,
                "vietnamese": ex_vi,
            }
        ]
        for extra in ((turn_obj or {}).get("accepted_expressions") or [])[:2]:
            if _normalize_jp(extra) != _normalize_jp(ex_jp):
                results.append({"tag": "Cách nói khác", "japanese": extra, "furigana": extra, "vietnamese": ex_vi})
        return results[:3]

    @classmethod
    async def pause_session(cls, session_id: int, user_id: int, db: AsyncSession) -> Dict[str, Any]:
        session = await cls._load_session(session_id, user_id, db)
        if session.status != "COMPLETED":
            session.status = "PAUSED"
            await db.commit()
        return {"session_id": session.id, "status": session.status, "mastered_count": session.mastered_count}

    @classmethod
    async def abandon_session(cls, session_id: int, user_id: int, db: AsyncSession) -> Dict[str, Any]:
        session = await cls._load_session(session_id, user_id, db)
        if session.status == "COMPLETED":
            raise HTTPException(status_code=400, detail="Không thể hủy phiên đã hoàn thành.")
        session.status = "ABANDONED"
        await db.commit()
        return {"session_id": session.id, "status": session.status}

    @classmethod
    async def complete_session(cls, session_id: int, user_id: int, db: AsyncSession) -> Dict[str, Any]:
        session = await cls._load_session(session_id, user_id, db)
        if session.status == "COMPLETED":
            return {
                "session_id": session.id,
                "status": "COMPLETED",
                "xp_earned": session.xp_earned,
                "stars_earned": session.stars_earned,
                "already_completed": True,
                "feedback_summary": session.feedback_summary,
            }

        remaining = [s for s in session.review_sentences if s.status != "MASTERED"]
        if remaining:
            raise HTTPException(
                status_code=400,
                detail=f"Bạn vẫn còn {len(remaining)} câu mục tiêu chưa hoàn thành trong hội thoại.",
            )

        reward = await cls._finalize_session_completion(session, db)
        await db.commit()
        return {
            "session_id": session.id,
            "status": "COMPLETED",
            "already_completed": False,
            **reward,
        }

    @classmethod
    async def _finalize_session_completion(
        cls,
        session: AISpeakingSession,
        db: AsyncSession,
    ) -> Dict[str, Any]:
        """Idempotent completion & XP/Star awarding."""
        if session.status == "COMPLETED":
            return {
                "xp_earned": session.xp_earned,
                "stars_earned": session.stars_earned,
                "feedback_summary": session.feedback_summary,
            }

        try:
            history = json.loads(getattr(session, "conversation_history_json", None) or "[]")
        except Exception:
            history = []

        user_turns = [h for h in history if isinstance(h, dict) and h.get("role") == "user"]
        advancing_turns = [
            h
            for h in user_turns
            if h.get("evaluation_outcome") in ("PASS", "PASS_WITH_SUGGESTION", "SKIPPED", "RESCUED")
            or h.get("is_skipped")
        ]
        failed_retries = sum(1 for h in user_turns if h.get("evaluation_outcome") == "NEEDS_RETRY")
        skipped_count = 0
        total_adv = len(advancing_turns)

        if advancing_turns:
            turn_scores: List[float] = []
            for h in advancing_turns:
                if h.get("evaluation_outcome") in ("SKIPPED", "RESCUED") or h.get("is_skipped"):
                    skipped_count += 1
                    turn_scores.append(0.0)
                else:
                    cs = h.get("criteria_scores") or {}
                    rel = float(cs.get("context_relevance", 85))
                    gram = float(cs.get("japanese_correctness", 85))
                    nat = float(cs.get("naturalness", 85))
                    turn_scores.append((rel * 0.40 + gram * 0.25 + nat * 0.10) / 0.75)
            retry_penalty = min(15.0, failed_retries * 2.5)
            overall_score = int(round((sum(turn_scores) / total_adv) - retry_penalty))
        elif user_turns:
            rel_scores = [float(h.get("criteria_scores", {}).get("context_relevance", 85)) for h in user_turns]
            gram_scores = [float(h.get("criteria_scores", {}).get("japanese_correctness", 85)) for h in user_turns]
            nat_scores = [float(h.get("criteria_scores", {}).get("naturalness", 85)) for h in user_turns]
            avg_rel = sum(rel_scores) / len(rel_scores)
            avg_gram = sum(gram_scores) / len(gram_scores)
            avg_cont = sum(nat_scores) / len(nat_scores)
            overall_score = int(round((avg_rel * 0.40 + avg_gram * 0.25 + avg_cont * 0.10) / 0.75))
        else:
            overall_score = 85

        overall_score = max(0, min(100, overall_score))
        if overall_score >= 85:
            stars_earned = 3
        elif overall_score >= 65:
            stars_earned = 2
        elif overall_score >= 45:
            stars_earned = 1
        else:
            stars_earned = 0

        # Penalize/cap stars strictly when learner skips turns instead of speaking
        if total_adv > 0 and skipped_count > 0:
            skip_ratio = skipped_count / total_adv
            if skip_ratio > 0.5:
                stars_earned = 0
            elif skipped_count >= 2 or skip_ratio > 0.2:
                stars_earned = min(stars_earned, 1)
            else:
                stars_earned = min(stars_earned, 2)

        # Detect Chapter Final Boss node for higher P1 reward tier (100/75/45/10 XP)
        node_for_tier = (
            await db.execute(select(JourneyNode).where(JourneyNode.id == session.node_id))
        ).scalars().first()
        is_boss_node = bool(
            node_for_tier and str(node_for_tier.node_type or "").upper() in ("BOSS", "CHAPTER_BOSS", "FINAL_BOSS", "FINAL_REVIEW")
        )

        if is_boss_node:
            if stars_earned == 3:
                base_xp_earned = 100
            elif stars_earned == 2:
                base_xp_earned = 75
            elif stars_earned == 1:
                base_xp_earned = 45
            else:
                base_xp_earned = 10
        else:
            if stars_earned == 3:
                base_xp_earned = 50
            elif stars_earned == 2:
                base_xp_earned = 35
            elif stars_earned == 1:
                base_xp_earned = 20
            else:
                base_xp_earned = 5

        prev_prog_res = await db.execute(
            select(UserNodeProgress).where(
                UserNodeProgress.user_id == session.user_id,
                UserNodeProgress.node_id == session.node_id,
            )
        )
        prev_prog = prev_prog_res.scalars().first()
        is_first_completion = not (prev_prog and prev_prog.is_completed)
        prev_stars = int(prev_prog.stars_earned or 0) if prev_prog else 0
        delta_stars = max(0, stars_earned - prev_stars) if not is_first_completion else stars_earned
        xp_type_label = "ai_speaking"
        if is_first_completion:
            xp_earned = base_xp_earned
            tx_id = f"ai_speaking_session_{session.id}"
        else:
            # P1 Replay XP: +12 XP only when >= 1 star, capped at 2 replays/day via XPLedger
            xp_type_label = "ai_speaking_replay"
            if stars_earned >= 1:
                from app.models.models import XPLedger
                today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
                today_replays = (
                    await db.execute(
                        select(XPLedger).where(
                            XPLedger.user_id == session.user_id,
                            XPLedger.xp_type == "ai_speaking_replay",
                            XPLedger.created_at >= today_start,
                        )
                    )
                ).scalars().all()
                xp_earned = 12 if len(today_replays) < 2 else 0
            else:
                xp_earned = 0
            today_str = datetime.utcnow().strftime("%Y-%m-%d")
            tx_id = f"ai_speaking_replay_{session.user_id}_{session.id}_{today_str}"

        session.status = "COMPLETED"
        session.is_completed = True
        session.stars_earned = stars_earned
        session.completed_at = datetime.utcnow()
        if total_adv > 0 and skipped_count > 0:
            session.feedback_summary = (
                f"Bạn đã bỏ qua {skipped_count}/{total_adv} lượt nói (đạt {overall_score}% • {stars_earned} sao). Hãy tự nói đầy đủ các lượt để đạt 3 sao nhé!"
            )
        else:
            session.feedback_summary = (
                f"Hoàn thành xuất sắc cuộc hội thoại ({overall_score}% độ tự nhiên & phù hợp ngữ cảnh)!"
            )

        # Idempotent atomic XP award + authoritative level update
        from app.services.gamification_service import GamificationService
        user_res = await db.execute(select(User).where(User.id == session.user_id))
        user = user_res.scalars().first()
        actual_xp_awarded = 0
        if user:
            if xp_earned > 0:
                actual_xp_awarded, _ = await GamificationService.award_xp_atomic(
                    user=user,
                    amount=xp_earned,
                    xp_type=xp_type_label,
                    activity_id=f"ai_speaking_{session.id}",
                    transaction_id=tx_id,
                    db=db,
                    node_id=session.node_id,
                )
            user.total_stars = (user.total_stars or 0) + delta_stars
            # P1 Streak Unification: AI Speaking >= 1 star maintains/increments daily streak
            if stars_earned >= 1:
                from app.services.quest_service import QuestService
                await QuestService.evaluate_video_streak_atomic(
                    user=user,
                    is_first_completion=True,
                    db=db,
                )
            if is_first_completion:
                from app.services.quest_service import QuestService
                await QuestService.record_quest_event(
                    user=user,
                    quest_key="complete_ai_speaking",
                    ref_id=f"node_{session.node_id}",
                    increment=1,
                    db=db,
                )
            if stars_earned >= 2:
                from app.services.mission_service import MissionService
                await MissionService.emit_event(
                    user=user,
                    event_type="PRONUNCIATION_SCORED",
                    ref_id=f"ai_pron_{session.node_id}",
                    db=db,
                    payload={"score": float(overall_score), "node_id": session.node_id},
                )
        xp_earned = actual_xp_awarded
        session.xp_earned = xp_earned

        # Update UserNodeProgress for this AI Speaking node
        if not prev_prog:
            db.add(
                UserNodeProgress(
                    user_id=session.user_id,
                    node_id=session.node_id,
                    is_unlocked=True,
                    is_completed=True,
                    stars_earned=stars_earned,
                    high_score=float(overall_score),
                )
            )
        else:
            prev_prog.is_unlocked = True
            prev_prog.is_completed = True
            prev_prog.stars_earned = max(prev_prog.stars_earned or 0, stars_earned)
            prev_prog.high_score = max(prev_prog.high_score or 0.0, float(overall_score))

        # Unlock next node in sequence or first node of next chapter/stage
        unlocked_next_stage = None
        curr_node_res = await db.execute(select(JourneyNode).where(JourneyNode.id == session.node_id))
        curr_node = curr_node_res.scalars().first()
        if curr_node:
            next_node_res = await db.execute(
                select(JourneyNode)
                .where(
                    JourneyNode.stage_id == curr_node.stage_id,
                    JourneyNode.order_index > curr_node.order_index,
                )
                .order_by(JourneyNode.order_index.asc())
            )
            next_node = next_node_res.scalars().first()
            if not next_node:
                curr_stage_res = await db.execute(select(Stage).where(Stage.id == curr_node.stage_id))
                curr_stage = curr_stage_res.scalars().first()
                if curr_stage:
                    next_stage_res = await db.execute(
                        select(Stage)
                        .where(Stage.order_index > curr_stage.order_index)
                        .order_by(Stage.order_index.asc())
                    )
                    next_stage = next_stage_res.scalars().first()
                    if next_stage:
                        first_next_node_res = await db.execute(
                            select(JourneyNode)
                            .where(JourneyNode.stage_id == next_stage.id)
                            .order_by(JourneyNode.order_index.asc())
                        )
                        next_node = first_next_node_res.scalars().first()
                        unlocked_next_stage = {
                            "stage_id": next_stage.id,
                            "stage_number": next_stage.order_index,
                            "stage_title": next_stage.title,
                            "first_node_id": next_node.id if next_node else None,
                        }

            if next_node:
                next_prog_res = await db.execute(
                    select(UserNodeProgress).where(
                        UserNodeProgress.user_id == session.user_id,
                        UserNodeProgress.node_id == next_node.id,
                    )
                )
                next_prog = next_prog_res.scalars().first()
                if not next_prog:
                    db.add(
                        UserNodeProgress(
                            user_id=session.user_id,
                            node_id=next_node.id,
                            is_unlocked=True,
                        )
                    )
                else:
                    next_prog.is_unlocked = True

        return {
            "xp_earned": xp_earned,
            "stars_earned": stars_earned,
            "delta_stars": delta_stars,
            "overall_score": overall_score,
            "is_first_completion": is_first_completion,
            "feedback_summary": session.feedback_summary,
            "unlocked_next_stage": unlocked_next_stage,
        }

    @classmethod
    async def _load_session(
        cls,
        session_id: int,
        user_id: int,
        db: AsyncSession,
    ) -> AISpeakingSession:
        res = await db.execute(
            select(AISpeakingSession)
            .options(selectinload(AISpeakingSession.review_sentences))
            .where(
                AISpeakingSession.id == session_id,
                AISpeakingSession.user_id == user_id,
            )
        )
        session = res.scalars().first()
        if not session:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên AI Speaking.")
        return session

    @staticmethod
    def _serialize_session(
        session: AISpeakingSession,
        resumed: bool = False,
        script: Optional[NodeConversationScript] = None,
        hint_wallet: Optional[UserHintWallet] = None,
    ) -> Dict[str, Any]:
        topics = json.loads(session.topics_json or "[]")
        video_ids = json.loads(session.source_video_ids_json or "[]")
        raw_history = json.loads(session.conversation_history_json or "[]")
        meta = _extract_boss_meta(raw_history)
        history = [h for h in raw_history if isinstance(h, dict) and h.get("role") != "meta"]
        script_turns = json.loads(script.turns_json or "[]") if script else []
        curr_idx = session.current_turn_index or 0
        raw_curr_turn = script_turns[curr_idx] if 0 <= curr_idx < len(script_turns) else None
        is_final_review = bool(script_turns and script_turns[0].get("step_id"))
        roles = _resolve_boss_roles(meta.get("companion_id"), meta.get("user_name"))
        curr_turn = _render_boss_value(raw_curr_turn, roles) if (raw_curr_turn and is_final_review) else raw_curr_turn
        sentences = [
            {
                "sentence_id": s.sentence_id,
                "video_lesson_id": s.video_lesson_id,
                "node_id": s.node_id,
                "order_index": s.order_index,
                "japanese_text": s.japanese_text,
                "furigana_text": s.furigana_text,
                "romaji_text": s.romaji_text,
                "vietnamese_text": s.vietnamese_text,
                "grammar_tip": s.grammar_tip,
                "topic_label": s.topic_label,
                "status": s.status,
                "attempts_count": s.attempts_count,
                "max_hint_level_used": s.max_hint_level_used,
            }
            for s in session.review_sentences
        ]
        return {
            "session_id": session.id,
            "node_id": session.node_id,
            "status": session.status,
            "resumed": resumed,
            "script_version": session.script_version or (script.script_version if script else 1),
            "scenario_title": session.scenario_title,
            "scenario_context": session.scenario_context,
            "user_role": script.user_role if script else "Du học sinh tại Nhật",
            "ai_role": script.ai_role if script else "BORU (Người bạn Nhật Bản)",
            "current_turn_index": curr_idx,
            "total_turns": len(script_turns),
            "is_final_review": is_final_review,
            "ai1_id": roles["AI1_ID"] if is_final_review else None,
            "ai2_id": roles["AI2_ID"] if is_final_review else None,
            "ai1_name": roles["AI1_VI"] if is_final_review else None,
            "ai2_name": roles["AI2_VI"] if is_final_review else None,
            "current_turn": (
                {
                    "turn_index": curr_turn.get("turn_index", curr_idx + 1),
                    "step_id": curr_turn.get("step_id"),
                    "stage_number": curr_turn.get("stage_number"),
                    "total_stages": curr_turn.get("total_stages"),
                    "stage_label": curr_turn.get("stage_label"),
                    "ai2_visible": curr_turn.get("ai2_visible", False),
                    "ai_speaker": curr_turn.get("ai_speaker", "ai1"),
                    "event_text": curr_turn.get("event_text"),
                    "prompt_text": curr_turn.get("prompt_text"),
                    "dialogue_sequence": (
                        curr_turn.get("dialogue_sequence_branch_b")
                        if (curr_turn.get("step_id") == "6_goodbye" and meta.get("branch") == "B")
                        else curr_turn.get("dialogue_sequence", [])
                    ),
                    "scene_id": curr_turn.get("scene_id"),
                    "camera_position": curr_turn.get("camera_position", "medium"),
                    "character_assets": curr_turn.get("character_assets", ["boru"]),
                    "object_assets": curr_turn.get("object_assets", []),
                    "animation_triggers": curr_turn.get("animation_triggers", []),
                    "goal": curr_turn.get("goal", ""),
                    "required_action": curr_turn.get("required_action", ""),
                    "ai_line_jp": curr_turn.get("ai_line_jp", ""),
                    "ai_line_furigana": curr_turn.get("ai_line_furigana", ""),
                    "ai_line_vi": curr_turn.get("ai_line_vi", ""),
                    "accepted_expressions": curr_turn.get("accepted_expressions", []),
                }
                if curr_turn
                else None
            ),
            "hint_wallet": AISpeakingService.serialize_hint_wallet(hint_wallet, node_id=session.node_id),
            "topics": topics,
            "source_video_ids": video_ids,
            "total_targets": session.total_targets,
            "mastered_count": session.mastered_count,
            "turns_count": session.turns_count,
            "is_completed": session.is_completed,
            "xp_earned": session.xp_earned,
            "stars_earned": session.stars_earned,
            "feedback_summary": session.feedback_summary,
            "history": history,
            "targets": sentences,
        }

    @classmethod
    async def _generate_opening_scenario(
        cls,
        topics: List[str],
        targets: List[Dict[str, Any]],
    ) -> Tuple[str, str, str, str, str]:
        topics_str = ", ".join(topics[:4]) if topics else "Giao tiếp tiếng Nhật"
        first_target = targets[0] if targets else {}
        first_jp = first_target.get("japanese_text", "こんにちは")
        first_vi = first_target.get("vietnamese_text", "")

        prompt = (
            "CONVERSATION STYLE:\n"
            "You are BORU, a friendly Japanese conversation partner.\n"
            "Ask only one short main question (3-12 Japanese words). Never sound like a teacher or exam.\n"
            "Never list learning objectives or give long instructions.\n"
            f"Topics: {topics_str}. First natural context cue: {first_jp}\n"
            "Return ONLY valid JSON: "
            '{"scenario_title":"...","scenario_context":"...","opening_jp":"...","opening_furigana":"...","opening_vi":"..."}'
        )
        parsed = await cls._call_ai_json(prompt)
        if parsed and parsed.get("opening_jp"):
            return (
                parsed.get("scenario_title") or f"Hội thoại: {topics_str}",
                parsed.get("scenario_context") or "Cuộc trò chuyện thực tế cùng người bạn Nhật Bản BORU.",
                parsed["opening_jp"],
                parsed.get("opening_furigana") or parsed["opening_jp"],
                parsed.get("opening_vi") or "Xin chào! Rất vui được nói chuyện với bạn!",
            )

        q_jp, q_furi, q_vi = _natural_question_for_target(first_jp, first_vi, variant=0)
        return (
            f"Trò chuyện cùng BORU ({topics_str})",
            "Bạn và BORU đang trò chuyện tự nhiên bằng tiếng Nhật.",
            q_jp,
            q_furi,
            q_vi,
        )

    @classmethod
    async def _evaluate_and_reply(
        cls,
        session: AISpeakingSession,
        history: List[Dict[str, Any]],
        remaining_sentences: List[AISpeakingReviewSentence],
        user_transcript: str,
        curr_script_turn: Optional[Dict[str, Any]] = None,
        actual_ai_message: str = "",
    ) -> Dict[str, Any]:
        last_ai_msg = (actual_ai_message or "").strip() or (
            curr_script_turn.get("ai_line_jp", "") if curr_script_turn else ""
        )
        turn_intent = (curr_script_turn or {}).get("communication_intent") or "greeting"
        # If AI rephrased or generated a dynamic line, evaluate against the actual spoken line's intent
        if curr_script_turn and last_ai_msg and _normalize_jp(last_ai_msg) != _normalize_jp(curr_script_turn.get("ai_line_jp", "")):
            active_intent = _infer_intent_from_ai_message(last_ai_msg, default_intent=turn_intent)
        else:
            active_intent = _infer_intent_from_ai_message(last_ai_msg, default_intent=turn_intent) if not curr_script_turn else turn_intent

        expected_meaning = (curr_script_turn or {}).get("expected_meaning") or "Phản hồi tự nhiên đúng ngữ cảnh câu hỏi của BORU"
        accepted_expressions = (curr_script_turn or {}).get("accepted_expressions") or []
        reference_answers = (curr_script_turn or {}).get("reference_answers") or accepted_expressions[:1]
        required_info = (curr_script_turn or {}).get("required_information") or []
        optional_info = (curr_script_turn or {}).get("optional_information") or []
        turn_target_ids = (curr_script_turn or {}).get("target_sentence_ids") or []

        # Fast-path (<5ms): if the learner's utterance clearly satisfies the active intent
        # or accepted expressions, return immediately without blocking on external LLM latency.
        fast_eval = cls._evaluate_targets_fallback(
            remaining_sentences=remaining_sentences,
            user_transcript=user_transcript,
            curr_script_turn=curr_script_turn,
            active_intent=active_intent,
            actual_ai_message=last_ai_msg,
        )
        if fast_eval["evaluation_outcome"] in ("PASS", "PASS_WITH_SUGGESTION"):
            return fast_eval

        recent_history = history[-4:] if len(history) > 4 else history

        system_prompt = (
            "You are BORU's Japanese Conversation Evaluator.\n"
            "Evaluate ONLY what the learner just said against `actual_ai_message` and `communication_intent`.\n"
            "Accept any natural Japanese equivalent; do not penalize minor particle slips if intent is clear.\n"
            "STRICT RULES for `feedback_short`:\n"
            "- Write 1-2 short, clear Vietnamese sentences.\n"
            "- If good, confirm what was good. If off-topic or wrong context, respond gently like: \"Câu nói của bạn chưa hợp ngữ cảnh, hãy nhớ lại những bài học trước nhé!\"\n"
            "- NEVER suggest a next reply, NEVER write sample Japanese sentences to read, NEVER suggest vocabulary or grammar structures, and NEVER reveal hints.\n\n"
            "Evaluate 4 criteria (0-100): context_relevance, semantic_correctness, japanese_correctness, naturalness.\n"
            "Classify `evaluation_outcome`: PASS | PASS_WITH_SUGGESTION | NEEDS_RETRY.\n"
            "Return ONLY valid JSON:\n"
            "{\n"
            '  "evaluation_outcome": "PASS|PASS_WITH_SUGGESTION|NEEDS_RETRY",\n'
            '  "criteria_scores": {"context_relevance": 95, "semantic_correctness": 95, "japanese_correctness": 90, "naturalness": 90},\n'
            '  "feedback_short": "1-2 câu ngắn bằng tiếng Việt",\n'
            '  "suggestion": null\n'
            "}"
        )
        user_prompt = (
            f"BORU vừa nói (`actual_ai_message`): \"{last_ai_msg}\"\n"
            f"Ý định giao tiếp (`communication_intent`): {active_intent}\n"
            f"Ý nghĩa mong đợi (`expected_meaning`): {expected_meaning}\n"
            f"Thông tin bắt buộc: {json.dumps(required_info, ensure_ascii=False)}\n"
            f"Thông tin tùy chọn (không bắt buộc): {json.dumps(optional_info, ensure_ascii=False)}\n"
            f"Các câu tham khảo hợp lệ: {json.dumps(accepted_expressions or reference_answers, ensure_ascii=False)}\n"
            f"Lịch sử gần đây: {json.dumps(recent_history, ensure_ascii=False)}\n"
            f"Người học vừa nói: \"{user_transcript}\""
        )

        parsed = await cls._call_ai_json(f"{system_prompt}\n\n{user_prompt}")
        if parsed and parsed.get("evaluation_outcome"):
            outcome = str(parsed.get("evaluation_outcome")).upper()
            if outcome not in ("PASS", "PASS_WITH_SUGGESTION", "NEEDS_RETRY"):
                outcome = "NEEDS_RETRY"
            is_pass = outcome in ("PASS", "PASS_WITH_SUGGESTION")
            return {
                "evaluation_outcome": outcome,
                "evaluation_status": "CORRECT" if is_pass else "INCORRECT",
                "matched_sentence_ids": turn_target_ids if is_pass else [],
                "criteria_scores": parsed.get("criteria_scores") or {
                    "context_relevance": 95 if is_pass else 35,
                    "semantic_correctness": 95 if is_pass else 30,
                    "japanese_correctness": 90 if is_pass else 50,
                    "naturalness": 90 if is_pass else 40,
                },
                "feedback_short": parsed.get("feedback_short") or (
                    "Tuyệt vời! Bạn đã trả lời đúng ngữ cảnh." if is_pass else "Thử trả lời sát với câu hỏi của BORU hơn nhé!"
                ),
                "suggestion": parsed.get("suggestion"),
                "ai_reply_jp": last_ai_msg,
                "ai_reply_furigana": (curr_script_turn or {}).get("ai_line_furigana") or last_ai_msg,
                "ai_reply_vi": (curr_script_turn or {}).get("ai_line_vi") or "",
            }

        return fast_eval

    @classmethod
    def _evaluate_targets_fallback(
        cls,
        remaining_sentences: List[AISpeakingReviewSentence],
        user_transcript: str,
        curr_script_turn: Optional[Dict[str, Any]] = None,
        active_intent: str = "greeting",
        actual_ai_message: str = "",
    ) -> Dict[str, Any]:
        """Context-locked semantic evaluator (N5 -> N3 + Kanji/Hiragana ASR equivalence, zero false-positive copulas)."""
        norm_user = _normalize_jp(user_transcript)
        canon_user = _canonicalize_jp_for_eval(user_transcript)
        accepted = (curr_script_turn or {}).get("accepted_expressions") or []
        turn_target_ids = (curr_script_turn or {}).get("target_sentence_ids") or []
        turn_jp = actual_ai_message or (curr_script_turn or {}).get("ai_line_jp") or ""
        turn_furi = (curr_script_turn or {}).get("ai_line_furigana") or turn_jp
        turn_vi = (curr_script_turn or {}).get("ai_line_vi") or ""

        # 0. Guard against incomplete origin answers (e.g. "から来ました", "来ました", "出身です")
        if active_intent == "origin_inquiry":
            bare_origin_fragments = {
                "からきました", "きました", "しゅっしんです", "からまいりました", "まいりました",
            }
            if canon_user in bare_origin_fragments or norm_user in {"から来ました", "来ました", "出身です"}:
                return {
                    "evaluation_outcome": "NEEDS_RETRY",
                    "evaluation_status": "NEEDS_RETRY",
                    "matched_sentence_ids": [],
                    "criteria_scores": {"context_relevance": 70, "semantic_correctness": 40, "japanese_correctness": 85, "naturalness": 60},
                    "feedback_short": "Cấu trúc câu của bạn đúng, nhưng câu trả lời chưa đầy đủ vì còn thiếu địa điểm (đất nước hoặc thành phố) bạn xuất phát.",
                    "suggestion": None,
                    "ai_reply_jp": turn_jp,
                    "ai_reply_furigana": turn_furi,
                    "ai_reply_vi": turn_vi,
                }

        # 1. Exact/substring match against accepted expressions (excluding bare generic tokens that cause false positives)
        unsafe_generic_tokens = {"です", "はい", "出身です", "から来ました"}
        for expr in accepted:
            if expr.strip() in unsafe_generic_tokens:
                continue
            canon_expr = _canonicalize_jp_for_eval(expr)
            norm_expr = _normalize_jp(expr)
            if (norm_expr and len(norm_expr) >= 3 and norm_expr in norm_user) or (
                canon_expr and len(canon_expr) >= 3 and canon_expr in canon_user
            ):
                return {
                    "evaluation_outcome": "PASS",
                    "evaluation_status": "CORRECT",
                    "matched_sentence_ids": turn_target_ids or [s.sentence_id for s in remaining_sentences[:1]],
                    "criteria_scores": {"context_relevance": 98, "semantic_correctness": 98, "japanese_correctness": 95, "naturalness": 95},
                    "feedback_short": "Tuyệt vời! Bạn phản hồi rất tự nhiên và đúng ngữ cảnh.",
                    "suggestion": None,
                    "ai_reply_jp": turn_jp,
                    "ai_reply_furigana": turn_furi,
                    "ai_reply_vi": turn_vi,
                }

        # 2. Semantic intent matchers (N5 -> N3 natural expressions + Kanji/Hiragana ASR tolerance)
        intent_patterns: Dict[str, List[str]] = {
            "greeting": [
                "こんにちは", "おはよう", "こんばんは", "やあ", "いいてんき", "げんき",
                "あたたか", "きもちいい", "はれて",
            ],
            "self_introduction_name": [
                "ともうします", "といいます", "なまえは", "わたしは", "ぼくは", "おれは",
            ],
            "yoroshiku_response": ["よろしく", "おねがいします", "こちらこそ"],
            "origin_inquiry": ["からきました", "からまいりました", "しゅっしん", "うまれ"],
            "ask_hometown_back": ["どこのしゅっしん", "どこから", "しゅっしんは", "おくには", "どちらから", "そちらは"],
            "hometown_reaction": ["そうですか", "そうなんですね", "へえ", "いいですね", "すごい", "すてき", "にほん"],
            "invitation_to_go_home": [
                "いいよ", "いこう", "かえろう", "もちろん", "いいです", "いきましょう", "かえりましょう",
                "ごいっしょ", "いっしょに", "ぜひ",
                "ごめん", "すみません", "ちょっと", "むり", "ようじ", "よてい", "つごう", "あいにく",
                "ぶかつ", "あるばいと", "ばいと", "しごと", "ざんぎょう", "またこんど",
                "かえれない", "かえれません", "いけない", "いけません", "さきに", "だめ",
            ],
            "accept_next_time": ["ぜひ", "おねがいします", "またこんど", "いいですよ", "いきましょう", "かえりましょう"],
            "meet_new_friend": ["はじめまして", "よろしく", "おねがいします", "いたします"],
            "gratitude_for_gift": ["ありがとう", "どうも", "うれしい", "いただきます", "たすかります", "おそれいり"],
            "farewell": ["さようなら", "またあした", "またね", "ばいばい", "きをつけて", "おさきに", "じゃあね"],
            "apology_or_comfort": ["ごめんなさい", "すみません", "だいじょうぶ", "ごめん", "もうしわけ"],
            "apology_incident": ["ごめんなさい", "すみません", "ごめんね", "ごめん", "もうしわけ", "だいじょうぶですか"],
            # Chapter 2 Ramen / Cafe intents
            "party_size": ["ひとり", "ふたり", "さんにん", "よにん", "めい"],
            "seat_choice": ["かうんた", "てーぶる", "どちらでも", "せき"],
            "order_food": ["らーめん", "ひとつ", "ふたつ", "おねがいします", "ください", "これ", "らて"],
            "drink_offer": ["おみず", "みず", "おちゃ", "だいじょうぶ", "けっこうです", "いりません", "ください", "おねがい"],
            "checkout_thanks": ["ごちそうさま", "ありがとう", "おいしかった", "かーど", "げんきん"],
        }

        known_places = (
            "ベトナム", "べとなむ", "日本", "にほん", "ハノイ", "はのい", "ホーチミン", "ほーちみん",
            "ダナン", "だなん", "フエ", "ふえ", "ハイフォン", "はいふぉん", "カントー", "ニャチャン",
            "ダラット", "東京", "とうきょう", "大阪", "おおさか", "京都", "きょうと", "福岡", "名古屋", "北海道",
        )

        cues = intent_patterns.get(active_intent, [])
        matched_semantic = False

        if active_intent == "greeting":
            # Handle Whisper transcribing こんにちは as Kanji 今日は!
            if any(c in canon_user for c in cues) or norm_user in ("今日は", "今日はいいてんきですね", "今日はいい天気ですね") or user_transcript.strip().startswith("今日は"):
                matched_semantic = True
        elif active_intent == "self_introduction_name":
            extracted = _extract_spoken_name(user_transcript)
            if extracted:
                if any(c in canon_user for c in cues) or any(end in canon_user for end in ("です", "だよ")):
                    matched_semantic = True
        elif active_intent == "origin_inquiry":
            if any(c in canon_user for c in cues):
                matched_semantic = True
            elif any(p in user_transcript or p in canon_user for p in known_places) and (
                "です" in canon_user or "じん" in canon_user or "人" in user_transcript
            ):
                matched_semantic = True
            elif re.search(r"^[\u30A0-\u30FFー]{2,12}(?:です|人です)$", re.sub(r"[。、！？!?\s]", "", user_transcript)):
                matched_semantic = True
        elif active_intent == "ask_hometown_back":
            if any(c in canon_user for c in cues) or bool(
                re.search(r"(?:さん|ちゃん|くん|あなた|きみ|君)は[？?\s。]*$", user_transcript.strip())
            ):
                matched_semantic = True
        elif active_intent == "invitation_to_go_home":
            if any(c in canon_user for c in cues):
                matched_semantic = True
            elif canon_user in ("はい", "うん", "ええ", "いいえ", "ううん"):
                matched_semantic = True
        elif active_intent == "accept_next_time":
            if any(c in canon_user for c in cues) or canon_user in ("はい", "うん", "ええ", "いいよ"):
                matched_semantic = True
        elif active_intent == "meet_new_friend":
            if any(c in canon_user for c in cues):
                matched_semantic = True
            elif "こんにちは" in canon_user and _extract_spoken_name(user_transcript):
                matched_semantic = True
        else:
            if any(c in canon_user for c in cues):
                matched_semantic = True

        if matched_semantic:
            return {
                "evaluation_outcome": "PASS",
                "evaluation_status": "CORRECT",
                "matched_sentence_ids": turn_target_ids or [s.sentence_id for s in remaining_sentences[:1]],
                "criteria_scores": {"context_relevance": 95, "semantic_correctness": 95, "japanese_correctness": 92, "naturalness": 92},
                "feedback_short": "Chính xác! Cách diễn đạt của bạn rất tự nhiên và đúng ý định giao tiếp.",
                "suggestion": None,
                "ai_reply_jp": turn_jp,
                "ai_reply_furigana": turn_furi,
                "ai_reply_vi": turn_vi,
            }

        # 3. Partial credit (PASS_WITH_SUGGESTION) if user gives core place keyword alone without verb/copula
        if active_intent == "origin_inquiry" and any(p in user_transcript or p in canon_user for p in known_places):
            return {
                "evaluation_outcome": "PASS_WITH_SUGGESTION",
                "evaluation_status": "CORRECT",
                "matched_sentence_ids": turn_target_ids or [s.sentence_id for s in remaining_sentences[:1]],
                "criteria_scores": {"context_relevance": 90, "semantic_correctness": 85, "japanese_correctness": 78, "naturalness": 80},
                "feedback_short": "Bạn đã nêu đúng địa điểm rồi! Ở các lượt sau hãy ghép thêm đuôi câu hoàn chỉnh hơn nhé.",
                "suggestion": "ベトナムから来ました。",
                "ai_reply_jp": turn_jp,
                "ai_reply_furigana": turn_furi,
                "ai_reply_vi": turn_vi,
            }

        # 4. Off-topic / wrong intent -> NEEDS_RETRY on the exact same turn
        retry_hints = {
            "greeting": "Câu nói chưa phải lời chào hoặc phản hồi thời tiết phù hợp. Bạn thử chào lại nhé!",
            "self_introduction_name": "Câu trả lời chưa nêu tên của bạn. Bạn thử giới thiệu tên mình nhé!",
            "origin_inquiry": "Câu trả lời chưa nêu đất nước hoặc thành phố bạn đến. Bạn thử nói lại nhé!",
            "ask_hometown_back": "Hãy đặt câu hỏi ngược lại xem bạn ấy đến từ đâu nhé!",
            "invitation_to_go_home": "Câu trả lời chưa thể hiện đồng ý hay từ chối lời rủ cùng về. Bạn thử trả lời lại nhé!",
            "meet_new_friend": "Câu nói chưa phải lời chào làm quen bạn mới. Bạn thử lại nhé!",
            "gratitude_for_gift": "Câu nói chưa thể hiện lời cảm ơn khi nhận quà. Bạn thử nói lại nhé!",
            "apology_incident": "Hãy nói lời xin lỗi khi vô tình giẫm phải chân bạn ấy nhé!",
            "farewell": "Hãy nói lời chào tạm biệt trước khi kết thúc cuộc trò chuyện nhé!",
        }
        return {
            "evaluation_outcome": "NEEDS_RETRY",
            "evaluation_status": "INCORRECT",
            "matched_sentence_ids": [],
            "criteria_scores": {"context_relevance": 30, "semantic_correctness": 25, "japanese_correctness": 60, "naturalness": 45},
            "feedback_short": retry_hints.get(active_intent, "Câu trả lời chưa khớp với tình huống hiện tại. Bạn thử nói lại nhé!"),
            "suggestion": None,
            "ai_reply_jp": turn_jp,
            "ai_reply_furigana": turn_furi,
            "ai_reply_vi": turn_vi,
        }

    @classmethod
    async def _call_ai_json(cls, prompt: str) -> Optional[Dict[str, Any]]:
        # 1. Try local AI Server (Port 8001) with tight 2.0s timeout
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.post(
                    LOCAL_AI_URL,
                    json={"message": prompt, "mode": "json"},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw = data.get("reply") or data.get("response") or data.get("text") or ""
                    if isinstance(raw, dict):
                        return raw
                    cleaned = _strip_think_tags(str(raw))
                    match = re.search(r"\{[\s\S]*\}", cleaned)
                    if match:
                        return json.loads(match.group(0))
        except Exception as exc:
            logger.debug(f"Local AI server fallback triggered: {exc}")

        # 2. Try Gemini non-blocking with 3.5s timeout if configured
        if getattr(settings, "GEMINI_API_KEY", None):
            try:
                import asyncio
                from google import genai
                client = genai.Client(api_key=settings.GEMINI_API_KEY)
                response = await asyncio.wait_for(
                    asyncio.to_thread(
                        client.models.generate_content,
                        model=getattr(settings, "GEMINI_MODEL", "gemini-2.5-flash"),
                        contents=prompt,
                        config={"response_mime_type": "application/json"},
                    ),
                    timeout=3.5,
                )
                if response.text:
                    return json.loads(_strip_think_tags(response.text))
            except Exception as exc:
                logger.debug(f"Gemini fallback triggered: {exc}")

        return None
