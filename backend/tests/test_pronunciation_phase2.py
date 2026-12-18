import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.ai_speaking_service import AISpeakingService
from app.services.pronunciation.audio_preprocessor import AudioQualityMetrics
from app.services.pronunciation.pronunciation_scorer import ScorerResult
from app.services.pronunciation.result_normalizer import PronunciationResultNormalizer
from app.services.pronunciation.speech_recognizer import SpeechRecognitionResult
from app.services.pronunciation.text_audio_aligner import TextAudioAligner


class TestPhase2PronunciationAndAISpeaking(unittest.TestCase):
    def test_missing_initial_word_detected_in_alignment(self):
        asr = SpeechRecognitionResult(
            recognized_text="から来ましたか",
            clean_text="から来ましたか",
            confidence=0.95,
            words=[],
            language="ja",
            duration_sec=1.8,
        )
        scorer = ScorerResult(
            ipa_transcript="",
            words=[],
            overall_score=0.0,
            accuracy_score=0.0,
            fluency_score=0.0,
            completeness_score=0.0,
            prosodic_score=0.0,
            raw_total_score=0.0,
            processing_time=0.0,
        )
        aligned = TextAudioAligner.align(
            reference_text="どこから来ましたか？",
            asr_result=asr,
            scorer_result=scorer,
        )
        statuses = {w.word: w.status for w in aligned.aligned_words}
        self.assertIn(statuses.get("どこ"), ("missing", "error"))
        self.assertLess(aligned.completeness_ratio, 1.0)

    def test_incomplete_origin_rejected(self):
        turn = {
            "ai_line_jp": "どこから来ましたか？",
            "communication_intent": "origin_inquiry",
            "accepted_expressions": ["ベトナムから来ました。"],
        }
        res_missing_place = AISpeakingService._evaluate_targets_fallback(
            remaining_sentences=[],
            user_transcript="から来ました。",
            curr_script_turn=turn,
            active_intent="origin_inquiry",
            actual_ai_message="どこから来ましたか？",
        )
        self.assertEqual(res_missing_place["evaluation_outcome"], "NEEDS_RETRY")
        self.assertIn("thiếu địa điểm", res_missing_place["feedback_short"])

        res_bare_verb = AISpeakingService._evaluate_targets_fallback(
            remaining_sentences=[],
            user_transcript="来ました。",
            curr_script_turn=turn,
            active_intent="origin_inquiry",
            actual_ai_message="どこから来ましたか？",
        )
        self.assertEqual(res_bare_verb["evaluation_outcome"], "NEEDS_RETRY")

        res_complete = AISpeakingService._evaluate_targets_fallback(
            remaining_sentences=[],
            user_transcript="ベトナムから来ました。",
            curr_script_turn=turn,
            active_intent="origin_inquiry",
            actual_ai_message="どこから来ましたか？",
        )
        self.assertEqual(res_complete["evaluation_outcome"], "PASS")

        for alt in ("ベトナム出身です。", "日本から来ました。"):
            res_alt = AISpeakingService._evaluate_targets_fallback(
                remaining_sentences=[],
                user_transcript=alt,
                curr_script_turn=turn,
                active_intent="origin_inquiry",
                actual_ai_message="どこから来ましたか？",
            )
            self.assertEqual(res_alt["evaluation_outcome"], "PASS", msg=f"Failed for {alt}")

    def test_invitation_polite_refusal_accepted(self):
        turn = {
            "ai_line_jp": "よかったら一緒に帰らない？",
            "communication_intent": "invitation_to_go_home",
            "accepted_expressions": ["うん、いいよ！"],
        }
        res_refuse = AISpeakingService._evaluate_targets_fallback(
            remaining_sentences=[],
            user_transcript="ごめん、今日はちょっと無理です。",
            curr_script_turn=turn,
            active_intent="invitation_to_go_home",
            actual_ai_message="よかったら一緒に帰らない？",
        )
        self.assertEqual(res_refuse["evaluation_outcome"], "PASS")

    def test_normalizer_does_not_force_100_when_pronunciation_low(self):
        asr = SpeechRecognitionResult(
            recognized_text="こんにちは",
            clean_text="こんにちは",
            confidence=0.98,
            words=[],
            language="ja",
            duration_sec=1.2,
        )
        scorer = ScorerResult(
            ipa_transcript="konnitɕiwa",
            words=[],
            overall_score=72.0,
            accuracy_score=72.0,
            fluency_score=80.0,
            completeness_score=100.0,
            prosodic_score=75.0,
            raw_total_score=72.0,
            processing_time=0.1,
        )
        aligned = TextAudioAligner.align(
            reference_text="こんにちは",
            asr_result=asr,
            scorer_result=scorer,
        )
        metrics = AudioQualityMetrics(
            duration_sec=1.2,
            rms_dbfs=-20.0,
            snr_db=25.0,
            clipping_ratio=0.0,
            leading_silence_sec=0.05,
            trailing_silence_sec=0.05,
            max_pause_sec=0.0,
            is_valid=True,
            sample_rate=16000,
            channels=1,
        )
        norm = PronunciationResultNormalizer.normalize(
            reference_text="こんにちは",
            metrics=metrics,
            asr_result=asr,
            scorer_result=scorer,
            alignment_result=aligned,
        )
        self.assertLess(norm.overallScore, 100)


if __name__ == "__main__":
    unittest.main()
