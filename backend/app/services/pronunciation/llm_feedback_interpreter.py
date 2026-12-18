import os
import json
import logging
from typing import Dict, Any, Optional
from app.core.config import settings
from .feedback_classifier import SmartFeedbackPackage, SmartFeedbackItem

logger = logging.getLogger(__name__)

class LLMFeedbackInterpreter:
    """
    LLM-Powered Pedagogical Feedback Interpreter for BORU.
    - Nguyên tắc: Không đưa audio cho LLM tự chấm.
    - LLM chỉ nhận dữ liệu phân tích âm học đã chuẩn hóa để sinh diễn giải tự nhiên, sư phạm, giàu tính khích lệ bằng tiếng Việt.
    - Có cơ chế Fallback Offline 100% sử dụng bộ mẫu sư phạm chuyên sâu của FeedbackClassifier khi không có mạng hoặc không có API key.
    """

    @classmethod
    def interpret(
        cls,
        reference_text: str,
        overall_score: int,
        component_scores: Dict[str, Any],
        feedback_package: SmartFeedbackPackage,
        phonetic_summary: Optional[Dict[str, Any]] = None
    ) -> SmartFeedbackPackage:
        """
        Enrich feedback package using Gemini if available, otherwise return deterministic feedback_package.
        """
        api_key = getattr(settings, "GEMINI_API_KEY", "")
        if not api_key:
            logger.info("[LLM Interpreter] GEMINI_API_KEY is not set. Using offline pedagogical templates.")
            return feedback_package

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)

            # Chuẩn bị dữ liệu đầu vào đã chuẩn hóa (chỉ text & số liệu âm học đo được)
            input_facts = {
                "reference_text": reference_text,
                "overall_score": overall_score,
                "scores": component_scores,
                "detected_issues": [
                    {
                        "errorType": it.errorType,
                        "category": it.category,
                        "targetText": it.targetText,
                        "affectedUnit": it.affectedUnit,
                        "severity": it.severity,
                        "confidence": it.confidence,
                        "raw_explanation": it.explanation
                    }
                    for it in feedback_package.items
                ],
                "strengths": feedback_package.strengths,
                "acoustic_details": phonetic_summary or {}
            }

            system_instruction = (
                "Bạn là Sensei chuyên gia giảng dạy phát âm tiếng Nhật sư phạm cho người Việt của ứng dụng BORU. "
                "Bạn nhận được DỮ LIỆU PHÂN TÍCH ÂM HỌC THỰC TẾ từ các công cụ âm học (Praat, Faster-Whisper, Pronunciada, Open JTalk). "
                "Nhiệm vụ của bạn là diễn giải các số liệu này thành lời khuyên sư phạm dễ hiểu, tự nhiên, truyền cảm hứng bằng tiếng Việt. "
                "TUYỆT ĐỐI TUÂN THỦ: "
                "1. Không tự bịa thêm lỗi mà hệ thống âm học không phát hiện. "
                "2. Giữ nguyên độ nghiêm trọng (severity) và confidence của từng lỗi. "
                "3. Trả về đúng định dạng JSON được chỉ định, không thêm markdown fence."
            )

            prompt = f"""
Dưới đây là kết quả phân tích âm học của người học:
{json.dumps(input_facts, ensure_ascii=False, indent=2)}

Hãy xuất ra JSON theo đúng cấu trúc sau:
{{
  "summary_vietnamese": "Lời tổng kết và khích lệ ngắn gọn (1-2 câu) bằng tiếng Việt",
  "strengths": ["Điểm phát âm tốt 1", "Điểm phát âm tốt 2"],
  "improvements": ["Điểm cần cải thiện 1", "Điểm cần cải thiện 2"],
  "refined_items": [
    {{
      "errorType": "Mã lỗi gốc",
      "category": "category gốc",
      "targetText": "từ chứa lỗi",
      "affectedUnit": "ký tự/âm vị bị lỗi",
      "severity": "high/moderate/low",
      "confidence": 0.9,
      "explanation": "Lời giải thích lỗi ngắn gọn, dễ hiểu",
      "recommendation": "Hướng dẫn khẩu hình/nhịp điệu để khắc phục",
      "practiceSuggestion": "Gợi ý cách luyện tập cụ thể"
    }}
  ]
}}
"""

            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.3,
                    response_mime_type="application/json"
                )
            )

            if response and response.text:
                res_data = json.loads(response.text.strip())

                # Cập nhật feedback_package với lời diễn giải sư phạm mượt mà từ LLM
                refined_items = []
                for item_dict in res_data.get("refined_items", []):
                    refined_items.append(SmartFeedbackItem(
                        errorType=item_dict.get("errorType", "GENERAL_ERROR"),
                        category=item_dict.get("category", "phoneme"),
                        targetText=item_dict.get("targetText", reference_text),
                        affectedUnit=item_dict.get("affectedUnit", ""),
                        severity=item_dict.get("severity", "moderate"),
                        confidence=float(item_dict.get("confidence", 0.8)),
                        explanation=item_dict.get("explanation", ""),
                        recommendation=item_dict.get("recommendation", ""),
                        practiceSuggestion=item_dict.get("practiceSuggestion", "")
                    ))

                return SmartFeedbackPackage(
                    items=refined_items if refined_items else feedback_package.items,
                    strengths=res_data.get("strengths") or feedback_package.strengths,
                    improvements=res_data.get("improvements") or feedback_package.improvements,
                    summary_vietnamese=res_data.get("summary_vietnamese") or feedback_package.summary_vietnamese
                )

        except Exception as e:
            logger.warning(f"[LLM Interpreter] LLM interpretation encountered exception: {e}. Falling back to deterministic feedback package.")

        return feedback_package
