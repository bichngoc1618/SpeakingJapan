from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from .audio_preprocessor import AudioQualityMetrics
from .speech_recognizer import SpeechRecognitionResult
from .pronunciation_scorer import ScorerResult
from .text_audio_aligner import AlignmentResult
from .phonetic_analyzer import PhoneticAnalysisPackage
from .feedback_classifier import FeedbackClassifier, SmartFeedbackPackage, SmartFeedbackItem
from .llm_feedback_interpreter import LLMFeedbackInterpreter

class WordAssessment(BaseModel):
    word: str
    status: str  # "correct" (green >=80) | "warning" (amber 50-79) | "error" (red <50 high conf) | "unconfident" (gray uncertain)
    score: Optional[int] = None   # 0 to 100, None if insufficient acoustic evidence
    expected_reading: str
    reading_kana: Optional[str] = None
    start: Optional[float] = None
    end: Optional[float] = None
    omitted: bool = False
    confidence: float = 1.0  # Word confidence
    error_reason: Optional[str] = None
    recognized_text: Optional[str] = None
    phones: List[Dict[str, Any]] = []

class ComponentScores(BaseModel):
    accuracy: int
    rhythm: int
    pitch: Optional[int] = None
    fluency: int
    completeness: int
    pitchAvailable: bool = True
    activeWeights: Dict[str, float] = {}

class FinalPronunciationAssessment(BaseModel):
    status: str = "success"
    referenceText: str
    recognizedText: str
    overallScore: int
    accuracyScore: int
    fluencyScore: int
    completenessScore: int
    rhythmScore: int = 80
    pitchScore: Optional[int] = None
    componentScores: Optional[ComponentScores] = None
    words: List[WordAssessment]
    confidence: float
    warnings: List[str]
    ai_advice: str
    strengths: List[str] = []
    improvements: List[str] = []
    smartFeedback: Optional[SmartFeedbackPackage] = None
    phoneticAnalysis: Optional[PhoneticAnalysisPackage] = None

class PronunciationResultNormalizer:
    """
    Normalizes acoustic metrics, phoneme probabilities, and alignment statistics
    into pedagogical scores (0-100) and actionable Vietnamese advice.
    Tuân thủ quy tắc Prompt Giai đoạn 3:
    1. Trọng số cơ bản: Accuracy 60%, Rhythm 10%, Pitch 5%, Fluency 15%, Completeness 10%.
    2. Dynamic normalization: Loại bỏ chỉ số unavailable (như Pitch không có F0) và chuẩn hóa lại tổng trọng số = 100%.
    3. Không gán điểm thiếu dữ liệu bằng 0.
    4. Gating màu sắc theo confidence: score < 50 nhưng confidence < 0.65 -> status 'unconfident' (xám), KHÔNG dùng đỏ.
    """

    CONFIDENCE_THRESHOLD = 0.65

    @classmethod
    def calculate_rhythm_score(
        cls,
        metrics: AudioQualityMetrics,
        phonetic_analysis: Optional[PhoneticAnalysisPackage]
    ) -> int:
        """
        Tính điểm nhịp điệu (Rhythm):
        - Không phạt người nói chậm nếu nhịp đều (nPVI tốt).
        - Đánh giá tính đẳng thời mora và độ trơn tru.
        """
        if not phonetic_analysis or not phonetic_analysis.rhythm:
            # Fallback nếu không có dữ liệu rhythm
            if metrics.max_pause_sec > 2.0:
                return 65
            elif metrics.max_pause_sec > 1.2:
                return 75
            return 85

        rhy = phonetic_analysis.rhythm
        base_score = 90

        # Đánh giá theo nPVI (chỉ số biến thiên thời lượng mora)
        if rhy.nPVI <= 50.0:
            base_score += 8  # Rất đều
        elif rhy.nPVI <= 65.0:
            base_score += 2  # Bình thường
        else:
            base_score -= 15  # Thiếu ổn định

        # Đánh giá theo tốc độ nói (mora/sec)
        # Tốc độ lý tưởng: 3.5 -> 7.5 mora/s
        if rhy.speakingRateMoraPerSec > 8.0:
            # Nói quá nhanh làm nuốt âm
            base_score -= 15
        elif rhy.speakingRateMoraPerSec < 2.5:
            # Nói chậm: Chỉ trừ nhẹ nếu kèm theo ngắt ngứ nhiều
            if metrics.max_pause_sec > 1.5:
                base_score -= 10
            else:
                base_score -= 3  # Người mới học nói chậm nhưng đều là điểm cộng!

        # Phạt ngắt câu quá dài
        if metrics.max_pause_sec > 2.0:
            base_score -= 15
        elif metrics.max_pause_sec > 1.2:
            base_score -= 8

        return max(30, min(100, int(round(base_score))))

    @classmethod
    def calculate_pitch_score(
        cls,
        phonetic_analysis: Optional[PhoneticAnalysisPackage]
    ) -> Optional[int]:
        """
        Tính điểm cao độ (Pitch Accent):
        - Trả về None nếu Pitch không khả dụng (ví dụ: unvoiced, audio quá ngắn).
        """
        if not phonetic_analysis or not phonetic_analysis.pitchAccent or not phonetic_analysis.pitchAccent.available:
            return None

        pa = phonetic_analysis.pitchAccent
        if pa.score is not None:
            return max(35, min(100, int(round(pa.score))))

        score = 92
        trend = getattr(pa, "contourTrend", "") or getattr(pa, "observedPattern", "")
        if not pa.issues:
            if trend in ["rising_question", "falling_declarative"]:
                score = 98
            else:
                score = 92
        else:
            # Có cảnh báo cao độ
            for issue in pa.issues:
                if "quá phẳng" in issue:
                    score -= 18
                elif "chưa rõ độ hạ giọng" in issue:
                    score -= 12
                else:
                    score -= 8

        return max(35, min(100, int(round(score))))

    @classmethod
    def normalize(
        cls,
        reference_text: str,
        metrics: AudioQualityMetrics,
        asr_result: SpeechRecognitionResult,
        scorer_result: ScorerResult,
        alignment_result: AlignmentResult,
        phonetic_analysis: Optional[PhoneticAnalysisPackage] = None
    ) -> FinalPronunciationAssessment:
        # 1. Component scores (3 non-overlapping axes summing to 100%: Accuracy 60%, Fluency 20%, Completeness 20%)
        raw_acc_score = float(scorer_result.accuracy_score)
        acoustic_word_scores = [
            float(aw.score)
            for aw in alignment_result.aligned_words
            if getattr(aw, "has_acoustic_evidence", False) and aw.score is not None
        ]
        if acoustic_word_scores:
            word_mean_score = sum(acoustic_word_scores) / len(acoustic_word_scores)
            accuracy_score = int(round(raw_acc_score * 0.45 + word_mean_score * 0.55))
        else:
            accuracy_score = int(round(raw_acc_score))
        asr_sim = getattr(alignment_result, "asr_phonetic_similarity", 1.0)
        asr_conf = max(0.0, min(1.0, asr_result.confidence))

        # Gate unreliable / unintelligible audio honestly only when BOTH ASR and acoustic word scores fail
        avg_w_check = (sum(acoustic_word_scores) / len(acoustic_word_scores)) if acoustic_word_scores else 0.0
        if ((not asr_result.clean_text and asr_sim < 0.15) or (asr_conf < 0.30 and asr_sim < 0.20)) and avg_w_check < 35.0:
            return FinalPronunciationAssessment(
                status="low_confidence",
                referenceText=reference_text,
                recognizedText=asr_result.recognized_text or "",
                overallScore=0,
                accuracyScore=0,
                fluencyScore=0,
                completenessScore=0,
                rhythmScore=0,
                pitchScore=None,
                componentScores=None,
                words=[],
                confidence=round(asr_conf, 2),
                warnings=["Âm thanh chưa đủ rõ hoặc không khớp tiếng Nhật để chấm điểm chính xác."],
                ai_advice="Âm thanh chưa đủ rõ để đánh giá chính xác. Hãy nói to, rõ câu mẫu và tránh tạp âm rồi thử lại nhé!",
                strengths=[],
                improvements=["Giữ micro gần miệng hơn và đọc trọn vẹn câu mẫu tiếng Nhật."],
                smartFeedback=None,
                phoneticAnalysis=phonetic_analysis,
            )

        # Prevent forced-alignment inflation when user spoke wrong/unrelated words
        if asr_sim < 0.55 and asr_conf >= 0.45:
            asr_cap = int(round(asr_sim * 100.0 + 18.0))
            accuracy_score = min(accuracy_score, asr_cap)

        # Combine fluency + rhythm into one non-overlapping Fluency score (no double-counting pauses)
        raw_fluency = int(round(scorer_result.fluency_score))
        rhythm_score = cls.calculate_rhythm_score(metrics, phonetic_analysis)
        fluency_score = int(round(raw_fluency * 0.60 + rhythm_score * 0.40))
        completeness_score = int(round(alignment_result.completeness_ratio * 100.0))

        # Pitch is informational only (never penalize foreign/regional accents for Tokyo pitch)
        pitch_score = cls.calculate_pitch_score(phonetic_analysis)
        pitch_available = pitch_score is not None

        # 2. Fixed 100% Weighting: Accuracy 60% + Fluency 20% + Completeness 20% = 100%
        normalized_weights: Dict[str, float] = {
            "accuracy": 0.60,
            "fluency": 0.20,
            "completeness": 0.20,
        }

        # 3. Overall Score
        if completeness_score < 50:
            overall_score = min(completeness_score, accuracy_score)
        elif accuracy_score < 40:
            overall_score = accuracy_score
        else:
            overall_score = int(round(
                accuracy_score * 0.60 + fluency_score * 0.20 + completeness_score * 0.20
            ))
            if completeness_score < 70:
                overall_score = min(overall_score, completeness_score + 10)

        # Chỉ cho 100% khi toàn bộ từ đúng, đầy đủ 100% VÀ điểm phát âm/trôi chảy thực sự đạt ngưỡng cao
        all_words_correct = bool(alignment_result.aligned_words) and all(
            aw.status == "correct" for aw in alignment_result.aligned_words
        )
        if all_words_correct and completeness_score >= 100 and accuracy_score >= 90 and fluency_score >= 85:
            overall_score = 100

        overall_score = max(0, min(100, overall_score))
        accuracy_score = max(0, min(100, accuracy_score))
        fluency_score = max(0, min(100, fluency_score))
        completeness_score = max(0, min(100, completeness_score))
        rhythm_score = max(0, min(100, rhythm_score))
        if pitch_score is not None:
            pitch_score = max(0, min(100, pitch_score))

        # 4. Format Words Output & Word Confidence Gating
        words_output: List[WordAssessment] = []
        asr_conf = max(0.4, min(1.0, asr_result.confidence))

        for aw in alignment_result.aligned_words:
            phone_items = []
            for p in aw.phones:
                phone_items.append({
                    "phone": p.phone,
                    "ipa": p.ipa,
                    "score": int(round(p.score)),
                    "status": p.status,
                    "length_expected": p.length_expected
                })

            if not getattr(aw, "has_acoustic_evidence", True) or aw.score is None:
                w_score = None
                word_conf = round(min(0.60, max(0.35, asr_conf * 0.65)), 2)
                final_status = "error" if (aw.omitted and asr_conf >= cls.CONFIDENCE_THRESHOLD) else "unconfident"
            else:
                w_score = int(round(aw.score))
                word_conf = round(min(1.0, max(0.5, asr_conf * (0.8 + 0.2 * (w_score / 100.0)))), 2)
                if w_score >= 80:
                    final_status = "correct"
                elif w_score >= 50:
                    final_status = "warning"
                else:
                    if word_conf >= cls.CONFIDENCE_THRESHOLD:
                        final_status = "error"
                    else:
                        final_status = "unconfident"

            words_output.append(WordAssessment(
                word=aw.word,
                status=final_status,
                score=w_score,
                expected_reading=aw.expected_reading,
                reading_kana=aw.reading_kana,
                start=aw.start,
                end=aw.end,
                omitted=aw.omitted,
                confidence=word_conf,
                error_reason=getattr(aw, "error_reason", None),
                recognized_text=getattr(aw, "recognized_text", None),
                phones=phone_items
            ))

        # 5. Warnings aggregation
        all_warnings: List[str] = []
        all_warnings.extend(metrics.warnings)
        if alignment_result.missing_words:
            missing_str = ", ".join([f"「{w}」" for w in alignment_result.missing_words])
            all_warnings.append(f"Bạn đã bỏ sót từ: {missing_str}")
        if alignment_result.extra_words:
            extra_str = ", ".join([f"「{w}」" for w in alignment_result.extra_words[:3]])
            all_warnings.append(f"Phát hiện từ thừa không có trong câu mẫu: {extra_str}")

        # 6. Giai đoạn 3: Phân loại lỗi âm học chuẩn sư phạm (FeedbackClassifier)
        smart_feedback_raw = FeedbackClassifier.classify(
            reference_text=reference_text,
            metrics=metrics,
            alignment_result=alignment_result,
            phonetic_analysis=phonetic_analysis,
            asr_confidence=asr_conf
        )

        # 7. Diễn giải qua LLM (nếu có Gemini API key) hoặc Fallback Offline
        component_scores_dict = {
            "accuracy": accuracy_score,
            "rhythm": rhythm_score,
            "pitch": pitch_score,
            "fluency": fluency_score,
            "completeness": completeness_score,
            "overall": overall_score
        }

        phonetic_summary = {
            "speakingRate": phonetic_analysis.rhythm.speakingRateMoraPerSec if phonetic_analysis and phonetic_analysis.rhythm else None,
            "nPVI": phonetic_analysis.rhythm.nPVI if phonetic_analysis and phonetic_analysis.rhythm else None,
            "pitchAvailable": pitch_available,
            "pitchPattern": (getattr(phonetic_analysis.pitchAccent, "accentType", None) or getattr(phonetic_analysis.pitchAccent, "targetPattern", None) or getattr(phonetic_analysis.pitchAccent, "patternType", None)) if phonetic_analysis and phonetic_analysis.pitchAccent else None
        }

        # Use deterministic pedagogical feedback directly in hot path to avoid blocking LLM HTTP latency
        smart_feedback_interpreted = smart_feedback_raw

        component_scores_model = ComponentScores(
            accuracy=accuracy_score,
            rhythm=rhythm_score,
            pitch=pitch_score,
            fluency=fluency_score,
            completeness=completeness_score,
            pitchAvailable=pitch_available,
            activeWeights={k: round(v, 4) for k, v in normalized_weights.items()}
        )

        # Concise, honest feedback: max 1-2 highest-impact issues; no fabricated errors if good
        if overall_score >= 85 and not alignment_result.missing_words:
            concise_advice = "Phát âm rất tốt, rõ ràng và tự nhiên!"
            concise_improvements: List[str] = []
        else:
            concise_improvements = []
            if alignment_result.missing_words:
                missing_str = "、".join(alignment_result.missing_words[:2])
                concise_improvements.append(f"Bạn đọc thiếu hoặc chưa rõ từ 「{missing_str}」.")
            elif asr_sim < 0.65 and asr_result.recognized_text:
                concise_improvements.append(f"Nội dung nhận diện 「{asr_result.recognized_text}」 chưa khớp câu mẫu.")

            for imp in (smart_feedback_interpreted.improvements or []):
                if len(concise_improvements) >= 2:
                    break
                # Skip pitch accent pedantry so regional/foreign learners aren't confused
                if "cao độ" in imp.lower() or "pitch" in imp.lower() or "mora" in imp.lower():
                    continue
                if imp not in concise_improvements:
                    concise_improvements.append(imp)

            if not concise_improvements and overall_score < 85:
                if overall_score >= 65:
                    concise_improvements.append("Nghe lại câu mẫu và đọc dứt khoát hơn ở các âm cuối.")
                else:
                    concise_improvements.append("Hãy nghe chậm câu mẫu và đọc rõ từng từ theo nhịp.")

            concise_advice = (
                concise_improvements[0]
                if concise_improvements
                else "Khá tốt! Luyện thêm một lượt để đạt độ rõ tối đa."
            )

        return FinalPronunciationAssessment(
            status="success",
            referenceText=reference_text,
            recognizedText=asr_result.recognized_text,
            overallScore=overall_score,
            accuracyScore=accuracy_score,
            fluencyScore=fluency_score,
            completenessScore=completeness_score,
            rhythmScore=rhythm_score,
            pitchScore=pitch_score,
            componentScores=component_scores_model,
            words=words_output,
            confidence=asr_conf,
            warnings=all_warnings,
            ai_advice=concise_advice,
            strengths=smart_feedback_interpreted.strengths[:2] if overall_score >= 80 else [],
            improvements=concise_improvements[:2],
            smartFeedback=smart_feedback_interpreted,
            phoneticAnalysis=phonetic_analysis
        )
