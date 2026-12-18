import logging
from typing import Dict, Any, List, Optional
from collections import defaultdict
from datetime import datetime

logger = logging.getLogger(__name__)

class AdaptivePracticeManager:
    """
    Theo dõi tiến bộ và ghi nhận các lỗi phát âm thường gặp của người học (Adaptive Practice).
    - Phân loại lỗi theo nhóm: LONG_VOWEL, SOKUON, HATSUON, PITCH_ACCENT, CONSONANT_ERROR, etc.
    - Cung cấp danh sách các bài luyện tập / cặp từ đối lập tương ứng để người học củng cố điểm yếu.
    - Đánh giá riêng từng từ bị lỗi mà không bắt người học phải nói lại cả câu.
    """

    # In-memory storage cho tiến độ luyện tập lỗi (hoặc đồng bộ vào DB khi có session)
    # user_id -> error_type -> count
    _user_error_stats: Dict[int, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    # user_id -> list of records
    _user_word_history: Dict[int, List[Dict[str, Any]]] = defaultdict(list)

    # Bộ từ vựng luyện tập thích ứng theo từng loại lỗi (Minimal pairs & Drills)
    RECOMMENDED_DRILLS: Dict[str, List[Dict[str, str]]] = {
        "LONG_VOWEL": [
            {"word": "おばあさん", "reading": "obaasan", "meaning": "bà cụ", "pair": "おばさん (cô/dì)"},
            {"word": "おじいさん", "reading": "ojiisan", "meaning": "ông cụ", "pair": "おじさん (chú/bác)"},
            {"word": "びよういん", "reading": "biyouin", "meaning": "thẩm mỹ viện", "pair": "びょういん (bệnh viện)"},
            {"word": "とうきょう", "reading": "toukyou", "meaning": "Tokyo", "pair": "2 trường âm: と・う & きょ・う"}
        ],
        "SOKUON": [
            {"word": "きって", "reading": "kitte", "meaning": "con tem", "pair": "きて (hãy đến)"},
            {"word": "がっこう", "reading": "gakkou", "meaning": "trường học", "pair": "ngắt 1 nhịp ở âm っ"},
            {"word": "ざっし", "reading": "zasshi", "meaning": "tạp chí", "pair": "ngắt 1 nhịp ở âm っ"},
            {"word": "ちょっと", "reading": "chotto", "meaning": "một chút", "pair": "ngắt 1 nhịp ở âm っ"}
        ],
        "HATSUON": [
            {"word": "せんせい", "reading": "sensei", "meaning": "giáo viên", "pair": "âm ん đứng trước s -> ngân khoang mũi"},
            {"word": "ほん", "reading": "hon", "meaning": "sách", "pair": "âm ん cuối từ -> giữ độ vang 1 mora"},
            {"word": "しんぶん", "reading": "shinbun", "meaning": "báo chí", "pair": "âm ん đứng trước b -> mím môi như âm /m/"}
        ],
        "PITCH_ACCENT": [
            {"word": "はし", "reading": "hashi (H-L)", "meaning": "đũa (Atamadaka)", "pair": "はし (L-H: cây cầu)"},
            {"word": "あめ", "reading": "ame (H-L)", "meaning": "cơn mưa (Atamadaka)", "pair": "あめ (L-H: kẹo ngọt)"},
            {"word": "にほんご", "reading": "nihongo (L-H-H-H)", "meaning": "tiếng Nhật (Heiban)", "pair": "đọc cao đều không hạ giọng"}
        ],
        "CONSONANT_ERROR": [
            {"word": "つき", "reading": "tsuki", "meaning": "mặt trăng", "pair": "âm /ts/ bật hơi nhẹ qua khe răng"},
            {"word": "ふね", "reading": "fune", "meaning": "con thuyền", "pair": "âm /ɸ/ thổi hơi giữa hai môi"},
            {"word": "さくら", "reading": "sakura", "meaning": "hoa anh đào", "pair": "âm /ɾ/ gõ nhẹ đầu lưỡi"}
        ]
    }

    @classmethod
    def record_errors(cls, user_id: int, error_items: List[Any]):
        """
        Ghi nhận danh sách lỗi vào hồ sơ người học
        """
        for item in error_items:
            err_type = getattr(item, "errorType", "") or item.get("errorType", "")
            if err_type:
                cls._user_error_stats[user_id][err_type] += 1

    @classmethod
    def record_word_practice(
        cls,
        user_id: int,
        word: str,
        score: int,
        status: str,
        error_type: Optional[str] = None
    ):
        """
        Ghi nhận kết quả một lần luyện riêng từ
        """
        cls._user_word_history[user_id].append({
            "word": word,
            "score": score,
            "status": status,
            "error_type": error_type,
            "timestamp": datetime.utcnow().isoformat()
        })

        # Nếu luyện lại đạt điểm cao (>=80), giảm số đếm lỗi của loại lỗi này để ghi nhận tiến bộ
        if score >= 80 and error_type and cls._user_error_stats[user_id][error_type] > 0:
            cls._user_error_stats[user_id][error_type] -= 1

    @classmethod
    def get_user_weak_points(cls, user_id: int) -> Dict[str, Any]:
        """
        Lấy danh sách các điểm yếu phát âm cần cải thiện nhất và bài luyện gợi ý
        """
        stats = cls._user_error_stats[user_id]
        sorted_errors = sorted(stats.items(), key=lambda x: x[1], reverse=True)

        top_weaknesses = []
        recommended_drills = []

        for err_type, count in sorted_errors:
            if count > 0:
                top_weaknesses.append({"errorType": err_type, "frequency": count})
                drills = cls.RECOMMENDED_DRILLS.get(err_type, [])
                for d in drills:
                    if d not in recommended_drills:
                        recommended_drills.append(d)

        # Nếu chưa có lỗi nào nhiều, mặc định gợi ý trường âm và âm ngắt
        if not recommended_drills:
            recommended_drills = cls.RECOMMENDED_DRILLS["LONG_VOWEL"][:2] + cls.RECOMMENDED_DRILLS["SOKUON"][:2]

        return {
            "user_id": user_id,
            "topWeaknesses": top_weaknesses[:3],
            "recommendedDrills": recommended_drills[:5],
            "totalWordsPracticed": len(cls._user_word_history[user_id])
        }
