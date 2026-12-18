import os
import sys
import time
import logging
import importlib.util
from typing import Dict, Any, Optional
from app.config import settings

logger = logging.getLogger("ai_server.stt")

# Tái sử dụng file speech_recognizer.py từ backend qua importlib để tránh xung đột namespace 'app'
_curr = os.path.abspath(__file__)
while os.path.basename(_curr) != "ai_server" and os.path.dirname(_curr) != _curr:
    _curr = os.path.dirname(_curr)
project_root = os.path.dirname(_curr)

backend_recognizer_path = os.path.abspath(
    os.path.join(project_root, "backend", "app", "services", "pronunciation", "speech_recognizer.py")
)

SpeechRecognizer = None
SpeechRecognitionResult = None

if os.path.exists(backend_recognizer_path):
    try:
        spec = importlib.util.spec_from_file_location("backend_speech_recognizer", backend_recognizer_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        SpeechRecognizer = getattr(mod, "SpeechRecognizer", None)
        SpeechRecognitionResult = getattr(mod, "SpeechRecognitionResult", None)
        logger.info("[STT] Đã liên kết thành công SpeechRecognizer từ backend.")
    except Exception as e:
        logger.error(f"[STT] Lỗi nạp SpeechRecognizer từ {backend_recognizer_path}: {e}")
else:
    logger.warning(f"[STT] Không tìm thấy file {backend_recognizer_path}")

class STTService:
    _recognizer: Optional[Any] = None

    @classmethod
    def get_recognizer(cls):
        """
        Khởi tạo Lazy loading: Chỉ nạp model Whisper vào RAM khi có request âm thanh đầu tiên.
        Tái sử dụng singleton SpeechRecognizer của backend.
        """
        if cls._recognizer is None:
            if SpeechRecognizer is None:
                raise RuntimeError("SpeechRecognizer module không khả dụng từ backend.")
            logger.info(f"[STT] Đang nạp faster-whisper (size={settings.WHISPER_MODEL_SIZE}, device={settings.WHISPER_DEVICE}, compute={settings.WHISPER_COMPUTE_TYPE})...")
            cls._recognizer = SpeechRecognizer.get_instance(model_size=settings.WHISPER_MODEL_SIZE)
            logger.info("[STT] faster-whisper đã sẵn sàng trong bộ nhớ.")
        return cls._recognizer

    @classmethod
    def transcribe_file(cls, audio_path: str, language: str = "auto") -> Dict[str, Any]:
        """
        Nhận diện nhanh cả Tiếng Việt lẫn Tiếng Nhật (< 1s, greedy beam_size=1) cho Trợ lý AI.
        """
        t0 = time.time()
        try:
            recognizer = cls.get_recognizer()
            lang_arg = None if (not language or language in ("auto", "vi-ja")) else language
            result = recognizer.transcribe(
                audio_path,
                initial_prompt="Xin chào Amai, Mika. こんにちは、ありがとう、日本語で何と言いますか？",
                need_word_timestamps=False,
                fast_mode=True,
                language=lang_arg,
            )
            duration = round(time.time() - t0, 3)

            return {
                "status": "success",
                "text": result.recognized_text,
                "clean_text": result.clean_text,
                "confidence": result.confidence,
                "language": result.language,
                "audio_duration_sec": result.duration_sec,
                "processing_time": duration,
                "words": [w.model_dump() if hasattr(w, "model_dump") else w.dict() for w in result.words]
            }
        except Exception as e:
            duration = round(time.time() - t0, 3)
            logger.error(f"[STT] Lỗi nhận diện âm thanh: {e}")
            return {
                "status": "error",
                "error": f"Lỗi xử lý âm thanh: {str(e)}",
                "text": "",
                "clean_text": "",
                "confidence": 0.0,
                "language": language,
                "audio_duration_sec": 0.0,
                "processing_time": duration,
                "words": []
            }
