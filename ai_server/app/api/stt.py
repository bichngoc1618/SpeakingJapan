import asyncio
import os
import uuid
import shutil
import logging
from typing import Optional, Dict, Any
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from app.config import settings
from app.services.stt_service import STTService

logger = logging.getLogger("ai_server.api.stt")
router = APIRouter(prefix="/api/assistant", tags=["Assistant STT"])

# Đảm bảo thư mục lưu file tạm âm thanh tồn tại
TEMP_AUDIO_DIR = os.path.join(settings._data_dir, "temp_audio")
os.makedirs(TEMP_AUDIO_DIR, exist_ok=True)

@router.post("/transcribe")
async def transcribe_audio(
    file: Optional[UploadFile] = File(None, description="File âm thanh từ thiết bị (WAV, M4A, MP3, CAF, v.v.)"),
    audio_file: Optional[UploadFile] = File(None, description="Tên trường thay thế tương thích"),
    language: Optional[str] = Form("ja", description="Ngôn ngữ mục tiêu nhận diện (mặc định 'ja' - tiếng Nhật)"),
    mode: Optional[str] = Form("conversation", description="Chế độ STT: 'conversation' | 'wake_word'"),
    wake_word: Optional[str] = Form(None, description="Từ khóa đang lắng nghe khi mode='wake_word'"),
) -> Dict[str, Any]:
    """
    Endpoint nhận file ghi âm từ điện thoại iPhone (Expo Go) và chuyển thành văn bản:
    - Chấp nhận cả 'file' và 'audio_file' trong multipart request.
    - Sử dụng faster-whisper cục bộ (CPU INT8), không gọi cloud API.
    - Tự động nhận diện từ, độ tin cậy confidence và phân tích thời gian phát âm.
    """
    target_file = file or audio_file
    if not target_file or not target_file.filename:
        raise HTTPException(status_code=400, detail="Vui lòng cung cấp file âm thanh hợp lệ.")

    # Tạo file tạm
    ext = os.path.splitext(target_file.filename)[1] or ".wav"
    temp_filename = f"rec_{uuid.uuid4().hex[:12]}{ext}"
    temp_filepath = os.path.join(TEMP_AUDIO_DIR, temp_filename)

    try:
        # Ghi nội dung file upload vào đĩa tạm
        with open(temp_filepath, "wb") as buffer:
            shutil.copyfileobj(target_file.file, buffer)

        file_size = os.path.getsize(temp_filepath)
        if file_size == 0:
            raise HTTPException(status_code=400, detail="File âm thanh rỗng (0 bytes).")

        logger.info(f"[STT] Đang xử lý file âm thanh: {target_file.filename} ({file_size} bytes, mode={mode})...")

        def _run_sync_stt() -> Dict[str, Any]:
            if (mode or "").lower() == "wake_word":
                recognizer = STTService.get_recognizer()
                rms_dbfs = -60.0
                peak_dbfs = -60.0
                dur_sec = 0.0
                try:
                    import av
                    import numpy as np
                    container = av.open(temp_filepath)
                    samples = []
                    for frame in container.decode(audio=0):
                        arr = frame.to_ndarray()
                        if arr.ndim > 1:
                            arr = arr.mean(axis=0)
                        samples.append(arr.astype(np.float32))
                    sr = container.streams.audio[0].rate or 16000
                    container.close()
                    if samples:
                        pcm = np.concatenate(samples)
                        if np.max(np.abs(pcm)) > 1.5:
                            pcm = pcm / 32768.0
                        dur_sec = len(pcm) / float(sr)
                        rms = float(np.sqrt(np.mean(pcm ** 2))) if len(pcm) > 0 else 0.0
                        peak = float(np.max(np.abs(pcm))) if len(pcm) > 0 else 0.0
                        rms_dbfs = 20.0 * float(np.log10(max(rms, 1e-7)))
                        peak_dbfs = 20.0 * float(np.log10(max(peak, 1e-7)))
                except Exception as dec_err:
                    logger.warning(f"[STT WAKE_WORD] Audio decode stats fallback: {dec_err}")

                logger.info(
                    f"[STT WAKE_WORD AUDIO] dur={dur_sec:.2f}s rms={rms_dbfs:.1f}dBFS peak={peak_dbfs:.1f}dBFS size={file_size}B"
                )
                if rms_dbfs < -39.0 or peak_dbfs < -22.0:
                    return {
                        "status": "success",
                        "text": "",
                        "reason": "silence_rms_gate",
                        "rms_dbfs": round(rms_dbfs, 1),
                        "mode": "wake_word",
                    }

                segments, info = recognizer.model.transcribe(
                    temp_filepath,
                    language=None,
                    vad_filter=False,
                    beam_size=2,
                    temperature=0.0,
                    max_new_tokens=24,
                    no_speech_threshold=0.55,
                    condition_on_previous_text=False,
                )
                seg_list = [s for s in segments if getattr(s, "no_speech_prob", 0.0) < 0.7]
                text = "".join(s.text for s in seg_list).strip()
                detected_lang = getattr(info, "language", None)
                if (detected_lang not in ("ja", "vi") or not text) and rms_dbfs >= -36.0:
                    segments_ja, _ = recognizer.model.transcribe(
                        temp_filepath,
                        language="ja",
                        vad_filter=False,
                        beam_size=2,
                        temperature=0.0,
                        max_new_tokens=24,
                        condition_on_previous_text=False,
                    )
                    text_ja = "".join(s.text for s in segments_ja).strip()
                    if text_ja:
                        text = text_ja
                        detected_lang = "ja"

                logger.info(f"[STT WAKE_WORD] lang={detected_lang} text={text!r}")
                return {
                    "status": "success",
                    "text": text,
                    "language": detected_lang,
                    "rms_dbfs": round(rms_dbfs, 1),
                    "mode": "wake_word",
                }

            recognizer = STTService.get_recognizer()
            if (mode or "").lower() == "conversation":
                segments, info = recognizer.model.transcribe(
                    temp_filepath,
                    language=None,
                    vad_filter=True,
                    vad_parameters={"min_speech_duration_ms": 150, "threshold": 0.4, "speech_pad_ms": 300},
                    beam_size=3,
                    temperature=0.0,
                    condition_on_previous_text=False,
                )
                seg_list = [s for s in segments if getattr(s, "no_speech_prob", 0.0) < 0.75]
                text = "".join(s.text for s in seg_list).strip()
                logger.info(f"[STT CONVERSATION] lang={getattr(info, 'language', None)} text={text!r}")
                return {
                    "status": "success",
                    "text": text,
                    "language": getattr(info, "language", None),
                    "mode": "conversation",
                }

            result = STTService.transcribe_file(temp_filepath, language=language or "ja")
            if result.get("status") == "error":
                logger.warning(f"[STT] Xử lý âm thanh thất bại: {result.get('error')}")
            return result

        return await asyncio.to_thread(_run_sync_stt)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[STT] Lỗi không mong muốn trong transcribe_audio: {e}")
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý file âm thanh: {str(e)}")
    finally:
        # Dọn dẹp file tạm sau khi nhận diện xong
        if os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except Exception as del_err:
                logger.warning(f"[STT] Không thể xóa file tạm {temp_filepath}: {del_err}")


@router.post("/diagnose-audio")
async def diagnose_audio(
    file: Optional[UploadFile] = File(None),
    audio_file: Optional[UploadFile] = File(None),
) -> Dict[str, Any]:
    """
    Giai đoạn 1: Phân tích PCM thực tế từ file ghi âm trên iPhone (duration, sample_rate, channels, codec, RMS, Peak).
    """
    target_file = file or audio_file
    if not target_file or not target_file.filename:
        raise HTTPException(status_code=400, detail="Thiếu file âm thanh.")

    ext = os.path.splitext(target_file.filename)[1] or ".m4a"
    temp_filepath = os.path.join(TEMP_AUDIO_DIR, f"diag_{uuid.uuid4().hex[:10]}{ext}")
    try:
        with open(temp_filepath, "wb") as buffer:
            shutil.copyfileobj(target_file.file, buffer)
        file_size = os.path.getsize(temp_filepath)

        import av
        import numpy as np

        container = av.open(temp_filepath)
        stream = container.streams.audio[0]
        codec_name = stream.codec_context.name
        sample_rate = stream.rate or 16000
        channels = stream.channels or 1

        frames = []
        for frame in container.decode(audio=0):
            arr = frame.to_ndarray()
            if arr.ndim > 1:
                arr = arr.mean(axis=0)
            frames.append(arr.astype(np.float32))
        container.close()

        if not frames:
            return {"status": "error", "error": "Không giải mã được frame PCM nào.", "file_size_bytes": file_size}

        pcm = np.concatenate(frames)
        if np.max(np.abs(pcm)) > 1.5:
            pcm = pcm / 32768.0
        duration_sec = len(pcm) / float(sample_rate)
        rms = float(np.sqrt(np.mean(pcm ** 2)))
        peak = float(np.max(np.abs(pcm)))
        rms_dbfs = round(20.0 * float(np.log10(max(rms, 1e-7))), 1)
        peak_dbfs = round(20.0 * float(np.log10(max(peak, 1e-7))), 1)
        clipping_ratio = round(float(np.mean(np.abs(pcm) >= 0.99)) * 100.0, 3)

        return {
            "status": "success",
            "duration_sec": round(duration_sec, 2),
            "sample_rate": sample_rate,
            "channels": channels,
            "codec": codec_name,
            "file_size_bytes": file_size,
            "rms_dbfs": rms_dbfs,
            "peak_dbfs": peak_dbfs,
            "clipping_ratio": clipping_ratio,
            "is_speech_clear": rms_dbfs >= -38.0 and peak_dbfs >= -20.0,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi phân tích PCM: {e}")
    finally:
        if os.path.exists(temp_filepath):
            try:
                os.remove(temp_filepath)
            except Exception:
                pass
