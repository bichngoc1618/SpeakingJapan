import os
import io
import time
import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Union, Dict, Any, Optional
from .audio_preprocessor import AudioPreprocessor, AudioQualityException
from .speech_recognizer import SpeechRecognizer, SpeechRecognitionResult
from .pronunciation_scorer import PronunciationScorer
from .text_audio_aligner import TextAudioAligner
from .phonetic_analyzer import JapanesePhoneticAnalyzer, PhoneticAnalysisPackage
from .result_normalizer import PronunciationResultNormalizer, FinalPronunciationAssessment

class PronunciationEngine:
    """
    BORU Japanese Pronunciation Assessment Engine
    - 100% Free, Local, Open-Source. Zero Cloud/Paid API Dependency.
    - Architecture:
        AudioPreprocessor -> SpeechRecognizer (faster-whisper) -> PronunciationScorer (Pronunciada ZIPA)
        -> TextAudioAligner (SudachiPy) -> PronunciationResultNormalizer
    """

    @classmethod
    def assess(
        cls,
        audio_input: Union[str, bytes, io.BytesIO],
        reference_text: str,
        language: str = "ja-JP",
        strictness: float = 0.5
    ) -> Dict[str, Any]:
        """
        Assess user's Japanese pronunciation (Synchronous, ultra-fast, zero deadlock).
        Input:
            audio_input: file path, raw bytes, or BytesIO
            reference_text: target Japanese sentence
            language: language code ("ja" or "ja-JP")
            strictness: scoring strictness (0.0 to 1.0, default 0.5)
        Output:
            Standard JSON response matching Master Prompt specifications.
        """
        if not reference_text or not reference_text.strip():
            return {
                "status": "error",
                "message": "referenceText không được để trống",
                "referenceText": "",
                "recognizedText": "",
                "overallScore": 0,
                "accuracyScore": 0,
                "fluencyScore": 0,
                "completenessScore": 0,
                "words": [],
                "confidence": 0.0,
                "warnings": ["Câu chuẩn (referenceText) để trống."]
            }

        print(f"[PRONUNCIATION] Expected text: '{reference_text}'")
        # Step 1: Audio Preprocessing & Quality Validation
        try:
            pcm_array, wav_path, metrics = AudioPreprocessor.process_audio(audio_input)
        except AudioQualityException as aqe:
            return {
                "status": "error",
                "error_code": aqe.code,
                "need_rerecord": True,
                "message": aqe.message,
                "referenceText": reference_text,
                "recognizedText": "",
                "overallScore": 0,
                "accuracyScore": 0,
                "fluencyScore": 0,
                "completenessScore": 0,
                "rhythmScore": 0,
                "pitchScore": None,
                "words": [],
                "confidence": 0.0,
                "warnings": [aqe.message],
                "ai_advice": f"Chất lượng âm thanh chưa đạt: {aqe.message}. Vui lòng thử bấm nút ghi âm lại nhé!",
                "strengths": [],
                "improvements": ["Ghi âm lại với micro gần hơn và nói to rõ."]
            }

        try:
            t_start = time.perf_counter()
            asr_prompt = None
            recognizer = SpeechRecognizer.get_instance(model_size="base")

            # Run Whisper ASR & Pronunciada ONNX in parallel so total time is max(ASR, Scorer) instead of sum
            with ThreadPoolExecutor(max_workers=2) as pool:
                asr_future = pool.submit(
                    recognizer.transcribe,
                    wav_path,
                    asr_prompt,
                    False,
                )
                scorer_future = pool.submit(
                    PronunciationScorer.score,
                    wav_path,
                    reference_text,
                    strictness,
                )
                asr_result = asr_future.result()
                scorer_result = scorer_future.result()

            # Step 4: Text-Audio Alignment via SudachiPy
            alignment_result = TextAudioAligner.align(
                reference_text,
                asr_result,
                scorer_result
            )

            # Step 5: Advanced Japanese Phonetic Analysis (Mora, Duration, Pitch Accent, Rhythm)
            syllables_list = [s for w in (scorer_result.words or []) for s in (w.syllables or [])]
            phones_list = [p for w in (scorer_result.words or []) for p in (w.phones or [])]
            phonetic_analysis = JapanesePhoneticAnalyzer.analyze(
                wav_path=wav_path,
                reference_text=reference_text,
                syllables_aligned=syllables_list,
                phones_aligned=phones_list,
                total_audio_duration_sec=metrics.duration_sec,
                max_pause_sec=metrics.max_pause_sec
            )

            # Step 6: Score Normalization and Feedback Synthesis
            final_assessment = PronunciationResultNormalizer.normalize(
                reference_text=reference_text,
                metrics=metrics,
                asr_result=asr_result,
                scorer_result=scorer_result,
                alignment_result=alignment_result,
                phonetic_analysis=phonetic_analysis
            )

            elapsed_ms = (time.perf_counter() - t_start) * 1000
            print(f"[PRONUNCIATION] Recognized text: '{asr_result.recognized_text}', Normalized: '{asr_result.clean_text}', Total={elapsed_ms:.0f}ms")
            print(f"[PRONUNCIATION] Scores -> Phoneme: {final_assessment.accuracyScore}, Fluency: {final_assessment.fluencyScore}, Accuracy: {final_assessment.accuracyScore}, Overall: {final_assessment.overallScore}")

            return final_assessment.model_dump()

        finally:
            # Clean up temporary WAV if created
            if os.path.exists(wav_path) and "boru_preproc_" in wav_path:
                try:
                    os.remove(wav_path)
                except Exception:
                    pass

    @classmethod
    def assess_fast(
        cls,
        audio_input: Union[str, bytes, io.BytesIO],
        reference_text: str,
        strictness: float = 0.5,
    ) -> tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        """
        Stage 1 (Fast Result, ~0.6s-1.0s):
        - Decodes audio, trims silence & validates active speech quality ONCE.
        - Runs Pronunciada (ZIPA ONNX) acoustic word-level phoneme scorer IMMEDIATELY (~0.55s).
        - Returns REAL word-level statuses (correct/warning/error) & acoustic score so UI updates
          percentage and red-underlined words almost instantaneously!
        - Defers Whisper ASR cross-check + Parselmouth phonetic analysis to Stage 2 background job.
        """
        if not reference_text or not reference_text.strip():
            return ({
                "status": "error",
                "need_rerecord": True,
                "referenceText": "",
                "recognizedText": "",
                "overallScore": 0,
                "words": [],
                "ai_advice": "Câu mẫu trống.",
            }, None)

        t0 = time.perf_counter()
        try:
            _, wav_path, metrics = AudioPreprocessor.process_audio(audio_input)
        except AudioQualityException as aqe:
            return ({
                "status": "error",
                "error_code": aqe.code,
                "need_rerecord": True,
                "referenceText": reference_text,
                "recognizedText": "",
                "overallScore": 0,
                "words": [],
                "confidence": 0.0,
                "ai_advice": f"Chất lượng âm thanh chưa đạt: {aqe.message}",
            }, None)

        try:
            # Run acoustic phoneme scorer FIRST (~0.55s) instead of blocking 3.5-7s on Whisper
            scorer_result = PronunciationScorer.score(wav_path, reference_text, strictness)

            # Align reference Sudachi tokens against Pronunciada scored words cleanly
            tok = TextAudioAligner.get_tokenizer()
            from .text_audio_aligner import katakana_to_hiragana, kana_to_romaji
            scored_list = list(scorer_result.words or [])
            used_idx = set()
            fast_words = []
            matched_count = 0
            acoustic_scores = []

            ref_tokens = []
            for m in tok.tokenize(reference_text):
                surface = m.surface().strip()
                if not surface or surface in "。、！？!?「」『』【】（）() \t\n":
                    continue
                reading = m.reading_form()
                ref_tokens.append((surface, katakana_to_hiragana(reading), kana_to_romaji(reading)))

            if not ref_tokens:
                ref_tokens = [(reference_text.strip(), reference_text.strip(), reference_text.strip())]

            for surface, furigana, romaji in ref_tokens:
                sw = None
                for idx_s, cand in enumerate(scored_list):
                    if idx_s in used_idx:
                        continue
                    if cand.word == surface or cand.word == furigana:
                        used_idx.add(idx_s)
                        sw = cand
                        break
                if sw is None:
                    for idx_s, cand in enumerate(scored_list):
                        if idx_s in used_idx:
                            continue
                        if len(surface) >= 2 and (surface in cand.word or cand.word in surface):
                            used_idx.add(idx_s)
                            sw = cand
                            break

                if sw is not None:
                    w_score = int(round(sw.score))
                    acoustic_scores.append(float(sw.score))
                    is_omitted = bool(sw.omitted)
                    if is_omitted or w_score < 45:
                        w_status = "error"
                        err_reason = "Bỏ sót hoặc phát âm chưa khớp từ này." if is_omitted else "Phát âm chưa thật rõ, hãy nghe mẫu và đọc chậm lại."
                    elif w_score < 80:
                        w_status = "warning"
                        matched_count += 1
                        err_reason = "Phát âm khá ổn, có thể nhấn rõ hơn một chút."
                    else:
                        w_status = "correct"
                        matched_count += 1
                        err_reason = None
                    fast_words.append({
                        "word": surface,
                        "reading_kana": furigana,
                        "expected_reading": romaji,
                        "status": w_status,
                        "score": w_score,
                        "omitted": is_omitted,
                        "error_reason": err_reason,
                    })
                else:
                    fast_words.append({
                        "word": surface,
                        "reading_kana": furigana,
                        "expected_reading": romaji,
                        "status": "unconfident",
                        "score": None,
                        "omitted": False,
                        "error_reason": None,
                    })

            word_mean = (sum(acoustic_scores) / len(acoustic_scores)) if acoustic_scores else scorer_result.accuracy_score
            acc_fast = scorer_result.accuracy_score * 0.45 + word_mean * 0.55
            flu_fast = scorer_result.fluency_score
            evaluated_count = len(acoustic_scores)
            # Chỉ tính completeness trên các từ Pronunciada thực sự khớp token (không phạt token 'unconfident' do khác cách tách từ Sudachi)
            if evaluated_count > 0:
                comp_fast = (matched_count / evaluated_count) * 100.0
            else:
                comp_fast = scorer_result.completeness_score if hasattr(scorer_result, "completeness_score") else scorer_result.accuracy_score
            if comp_fast < 50 and evaluated_count >= 2:
                preliminary_score = int(round(min(comp_fast, acc_fast)))
            elif acc_fast < 40:
                preliminary_score = int(round(acc_fast))
            else:
                preliminary_score = int(round(acc_fast * 0.60 + flu_fast * 0.20 + comp_fast * 0.20))
            preliminary_score = max(0, min(100, preliminary_score))

            stage1_ms = (time.perf_counter() - t0) * 1000
            print(f"[PRONUNCIATION FAST] Stage 1 completed in {stage1_ms:.0f}ms -> score={preliminary_score}%, words={len(fast_words)}")

            fast_payload = {
                "status": "success",
                "stage": "fast",
                "is_detail_ready": False,
                "referenceText": reference_text,
                "recognizedText": "",
                "overallScore": preliminary_score,
                "confidence": 0.85,
                "words": fast_words,
                "ai_advice": "Đang hoàn thiện phân tích chi tiết...",
            }
            ctx = {
                "wav_path": wav_path,
                "reference_text": reference_text,
                "strictness": strictness,
                "metrics": metrics,
                "scorer_result": scorer_result,
            }
            return (fast_payload, ctx)
        except Exception:
            if os.path.exists(wav_path) and "boru_preproc_" in wav_path:
                try:
                    os.remove(wav_path)
                except Exception:
                    pass
            raise

    @classmethod
    def assess_detail_from_context(cls, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """
        Stage 2 (Detailed Assessment):
        Reuses wav_path & scorer_result from Stage 1 (zero duplicate decode or Pronunciada run!).
        Runs Whisper ASR & PhoneticAnalyzer in parallel, then synthesizes final assessment.
        """
        wav_path = ctx["wav_path"]
        reference_text = ctx["reference_text"]
        strictness = ctx.get("strictness", 0.5)
        metrics = ctx["metrics"]
        scorer_result = ctx.get("scorer_result")
        try:
            t0 = time.perf_counter()
            if scorer_result is None:
                scorer_result = PronunciationScorer.score(wav_path, reference_text, strictness)

            syllables_list = [s for w in (scorer_result.words or []) for s in (w.syllables or [])]
            phones_list = [p for w in (scorer_result.words or []) for p in (w.phones or [])]

            recognizer = SpeechRecognizer.get_instance(model_size="base")
            asr_prompt = None

            with ThreadPoolExecutor(max_workers=2) as pool:
                asr_future = pool.submit(recognizer.transcribe, wav_path, asr_prompt, False, True)
                pa_future = pool.submit(
                    JapanesePhoneticAnalyzer.analyze,
                    wav_path,
                    reference_text,
                    syllables_list,
                    phones_list,
                    metrics.duration_sec,
                    metrics.max_pause_sec,
                )
                asr_result = asr_future.result()
                phonetic_analysis = pa_future.result()

            alignment_result = TextAudioAligner.align(reference_text, asr_result, scorer_result)
            final_assessment = PronunciationResultNormalizer.normalize(
                reference_text=reference_text,
                metrics=metrics,
                asr_result=asr_result,
                scorer_result=scorer_result,
                alignment_result=alignment_result,
                phonetic_analysis=phonetic_analysis,
            )
            print(f"[PRONUNCIATION DETAIL] Stage 2 completed in {(time.perf_counter()-t0)*1000:.0f}ms -> overall={final_assessment.overallScore}%, asr={asr_result.recognized_text!r}")
            return final_assessment.model_dump()
        finally:
            if os.path.exists(wav_path) and "boru_preproc_" in wav_path:
                try:
                    os.remove(wav_path)
                except Exception:
                    pass
