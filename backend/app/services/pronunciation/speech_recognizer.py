import os
import threading
import time
import math
import numpy as np
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from faster_whisper import WhisperModel

class RecognizedWord(BaseModel):
    word: str
    start: float
    end: float
    probability: float

class SpeechRecognitionResult(BaseModel):
    recognized_text: str
    clean_text: str
    confidence: float
    language: str
    duration_sec: float
    words: List[RecognizedWord] = []

class SpeechRecognizer:
    """
    SpeechRecognizer based on faster-whisper (CTranslate2).
    - Runs 100% locally on CPU (int8) or GPU (float16).
    - Extracts recognized Japanese text, token/word-level confidence, and timestamps.
    """
    _instances: Dict[str, "SpeechRecognizer"] = {}
    _init_lock = threading.Lock()
    _infer_semaphore = threading.Semaphore(2)
    _model: Optional[WhisperModel] = None

    def __init__(self, model_size: str = "small", device: Optional[str] = None):
        self.model_size = model_size
        
        # Default to CPU int8 for ultra-fast, zero-dependency, crash-free execution
        if device == "cuda":
            try:
                import ctranslate2
                if ctranslate2.get_cuda_device_count() > 0:
                    self.device = "cuda"
                    self.model = WhisperModel(self.model_size, device="cuda", compute_type="float16")
                    print(f"[BORU ASR] faster-whisper ({self.model_size}) initialized on CUDA.")
                    return
            except Exception as cuda_err:
                print(f"[BORU ASR] CUDA failed ({cuda_err}), falling back to CPU.")

        self.device = "cpu"
        threads = min(8, os.cpu_count() or 4)
        try:
            self.model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
                cpu_threads=threads,
                local_files_only=True,
            )
        except Exception:
            self.model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
                cpu_threads=threads,
            )
        print(f"[BORU ASR] faster-whisper ({self.model_size}) ready on CPU (int8, threads={threads}).")

    @classmethod
    def get_instance(cls, model_size: str = "small") -> "SpeechRecognizer":
        if model_size not in cls._instances:
            with cls._init_lock:
                if model_size not in cls._instances:
                    cls._instances[model_size] = cls(model_size=model_size)
        return cls._instances[model_size]

    def transcribe(
        self,
        audio_path_or_pcm: Any,
        initial_prompt: Optional[str] = None,
        need_word_timestamps: bool = True,
        fast_mode: bool = False,
        language: Optional[str] = "ja",
    ) -> SpeechRecognitionResult:
        """
        Transcribe Japanese audio.
        Supports file path (WAV) or numpy float32 array.
        Set fast_mode=True for greedy decoding (beam_size=1) in shadowing Stage 2.
        """
        t0 = time.time()
        print(f"[WHISPER] Audio received: {audio_path_or_pcm}")
        # Only pass initial_prompt when caller explicitly supplies domain context; avoid generic phrases that Whisper echoes back
        effective_prompt = (initial_prompt or "").strip() or None
        # Khi language=None (song ngữ Việt/Nhật ở Trợ lý AI), dùng beam=2 để tăng độ chính xác rõ rệt mà vẫn nhanh
        beam = (2 if language is None else 1) if fast_mode else (5 if not need_word_timestamps else 4)
        max_tokens = 64 if fast_mode else 96
        vad_params = dict(
            threshold=0.35,
            min_speech_duration_ms=150,
            min_silence_duration_ms=500,
            speech_pad_ms=300,
        )

        def _invoke_whisper(use_vad: bool):
            kwargs: Dict[str, Any] = dict(
                language=language,
                task="transcribe",
                initial_prompt=effective_prompt,
                beam_size=beam,
                best_of=beam,
                temperature=0.0,
                condition_on_previous_text=False,
                word_timestamps=need_word_timestamps,
                without_timestamps=not need_word_timestamps,
                max_new_tokens=max_tokens,
                vad_filter=use_vad,
                vad_parameters=vad_params,
                no_speech_threshold=0.72,
                log_prob_threshold=-1.8,
                compression_ratio_threshold=2.2,
            )
            if need_word_timestamps:
                kwargs["hallucination_silence_threshold"] = 0.8
            seg_gen, inf = self.model.transcribe(audio_path_or_pcm, **kwargs)
            return list(seg_gen), inf

        with self._infer_semaphore:
            segments_list, info = _invoke_whisper(use_vad=True)
            # If Silero VAD filtered everything out on a quiet/short utterance, retry once without VAD
            if not segments_list:
                print("[WHISPER] VAD returned 0 segments, retrying without VAD filter...")
                segments_list, info = _invoke_whisper(use_vad=False)

        # Common Whisper Japanese hallucinations emitted on silence/background hum
        HALLUCINATION_PHRASES = {
            "ご視聴ありがとうございました",
            "ご視聴いただきありがとうございました",
            "チャンネル登録よろしくお願いします",
            "字幕は自動生成されています",
            "おやすみなさい",
            "字幕",
            "ご覧いただきありがとうございました",
        }

        recognized_parts = []
        words_list: List[RecognizedWord] = []
        total_prob = 0.0
        word_count = 0
        segment_count = 0

        for segment in segments_list:
            no_speech_prob = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
            avg_logprob = float(getattr(segment, "avg_logprob", 0.0) or 0.0)
            seg_text = (segment.text or "").strip()
            clean_seg = seg_text.replace("。", "").replace("、", "").replace("！", "").replace(" ", "")

            # Drop low-confidence / non-speech / hallucinated segments
            if no_speech_prob > 0.78 or avg_logprob < -2.2 or (no_speech_prob > 0.5 and avg_logprob < -1.45):
                print(f"[WHISPER] Dropped non-speech segment '{seg_text}' (no_speech={no_speech_prob:.2f}, logprob={avg_logprob:.2f})")
                continue
            if clean_seg in HALLUCINATION_PHRASES or (no_speech_prob > 0.55 and len(clean_seg) <= 1):
                print(f"[WHISPER] Dropped hallucination segment '{seg_text}' (no_speech={no_speech_prob:.2f})")
                continue

            segment_count += 1
            recognized_parts.append(seg_text)
            if segment.words:
                for w in segment.words:
                    clean_w = w.word.strip()
                    if clean_w:
                        words_list.append(RecognizedWord(
                            word=clean_w,
                            start=round(w.start, 2),
                            end=round(w.end, 2),
                            probability=round(w.probability, 3)
                        ))
                        total_prob += w.probability
                        word_count += 1

        full_recognized_text = "".join(recognized_parts).strip()
        # Clean standard Japanese punctuation for comparison
        clean_text = full_recognized_text.replace(" ", "").replace("、", "").replace("。", "").replace("！", "").replace("？", "")

        if word_count > 0:
            avg_word_prob = total_prob / word_count
        else:
            avg_word_prob = float(info.language_probability)

        confidence = round(float(info.language_probability * 0.4 + avg_word_prob * 0.6), 3)
        elapsed = time.time() - t0

        print(f"[WHISPER] Decoded duration: {info.duration:.2f}s, Language: {info.language}")
        print(f"[WHISPER] VAD result: {segment_count} segment(s) detected")
        print(f"[WHISPER] Transcribed text: '{full_recognized_text}', Confidence: {confidence:.3f}, Processing time: {elapsed:.2f}s")

        return SpeechRecognitionResult(
            recognized_text=full_recognized_text,
            clean_text=clean_text,
            confidence=confidence,
            language=info.language,
            duration_sec=round(float(info.duration), 2),
            words=words_list
        )
