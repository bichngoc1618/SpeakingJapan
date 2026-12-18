import os
import sys
import io
import math
import wave
import tempfile
import numpy as np
import av

try:
    import soundfile as sf
except ImportError:
    # Tự động tìm soundfile trong .venv nếu chạy ngoài môi trường ảo
    _venv_site = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), ".venv", "Lib", "site-packages")
    if os.path.exists(_venv_site) and _venv_site not in sys.path:
        sys.path.insert(0, _venv_site)
        try:
            import soundfile as sf
        except ImportError:
            sf = None
    else:
        sf = None
from typing import Tuple, Dict, Any, List, Optional, Union
from pydantic import BaseModel

class AudioQualityMetrics(BaseModel):
    duration_sec: float
    sample_rate: int = 16000
    channels: int = 1
    rms_dbfs: float
    clipping_ratio: float
    snr_db: float
    leading_silence_sec: float
    trailing_silence_sec: float
    max_pause_sec: float
    is_valid: bool
    warnings: List[str] = []

class AudioQualityException(Exception):
    def __init__(self, code: str, message: str, metrics: Optional[AudioQualityMetrics] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.metrics = metrics

class AudioPreprocessor:
    """
    AudioPreprocessor for Japanese Pronunciation Assessment.
    - Decodes multiple audio containers (WebM, WAV, MP4, M4A, OGG, MP3) using PyAV/soundfile.
    - Resamples to standard 16,000 Hz, Mono, 16-bit PCM WAV.
    - Checks signal energy (RMS dBFS), clipping, noise floor (SNR), and silence gaps.
    - Preserves meaningful Japanese pauses (Sokuon っ: 100-200ms closure interval).
    """

    TARGET_SAMPLE_RATE = 16000
    MIN_DURATION_SEC = 0.35
    MAX_DURATION_SEC = 45.0
    MIN_RMS_DBFS = -45.0  # Louder than -45 dBFS is required for reliable phonetic scoring
    SILENCE_THRESHOLD_DBFS = -40.0
    CLIPPING_THRESHOLD = 32600

    @classmethod
    def process_audio(
        cls,
        audio_input: Union[str, bytes, io.BytesIO],
        output_dir: Optional[str] = None
    ) -> Tuple[np.ndarray, str, AudioQualityMetrics]:
        """
        Normalize audio input to 16kHz Mono 16-bit PCM WAV and validate acoustic quality.
        Returns:
            pcm_array: np.ndarray (int16, shape [N])
            wav_path: absolute path to clean 16kHz WAV file
            metrics: AudioQualityMetrics
        """
        pcm_int16 = cls._decode_to_pcm(audio_input)
        duration_sec = len(pcm_int16) / float(cls.TARGET_SAMPLE_RATE)

        # 1. Check Duration
        if duration_sec < cls.MIN_DURATION_SEC:
            raise AudioQualityException(
                "AUDIO_TOO_SHORT",
                f"File âm thanh quá ngắn ({duration_sec:.2f}s). Vui lòng phát âm đầy đủ câu thoại (tối thiểu {cls.MIN_DURATION_SEC}s)."
            )
        if duration_sec > cls.MAX_DURATION_SEC:
            raise AudioQualityException(
                "AUDIO_TOO_LONG",
                f"File âm thanh vượt quá thời lượng cho phép ({duration_sec:.2f}s > {cls.MAX_DURATION_SEC}s)."
            )

        # 2. Acoustic Quality Analysis
        pcm_float = pcm_int16.astype(np.float32) / 32768.0
        rms = np.sqrt(np.mean(pcm_float ** 2))
        rms_dbfs = 20.0 * math.log10(max(rms, 1e-6))

        # Check clipping
        clipped_samples = np.sum(np.abs(pcm_int16) >= cls.CLIPPING_THRESHOLD)
        clipping_ratio = float(clipped_samples) / float(len(pcm_int16))

        # Frame-level energy for SNR and Silence
        frame_len = int(cls.TARGET_SAMPLE_RATE * 0.04)  # 40ms frame
        hop_len = int(cls.TARGET_SAMPLE_RATE * 0.02)    # 20ms hop
        num_frames = max(1, (len(pcm_float) - frame_len) // hop_len + 1)
        
        frame_energies = []
        for i in range(num_frames):
            frame = pcm_float[i * hop_len : i * hop_len + frame_len]
            f_rms = np.sqrt(np.mean(frame ** 2))
            f_dbfs = 20.0 * math.log10(max(f_rms, 1e-6))
            frame_energies.append(f_dbfs)

        frame_energies = np.array(frame_energies)
        # Noise floor estimated from bottom 15% energy frames
        sorted_energies = np.sort(frame_energies)
        noise_floor_dbfs = float(np.mean(sorted_energies[: max(1, int(len(sorted_energies) * 0.15))]))
        peak_speech_dbfs = float(np.percentile(frame_energies, 90))
        snr_db = max(0.0, peak_speech_dbfs - noise_floor_dbfs)

        print(f"[AUDIO VALIDATION] Duration: {duration_sec:.2f}s, RMS: {rms_dbfs:.1f} dBFS, SNR: {snr_db:.1f} dB, Clipping ratio: {clipping_ratio:.3%}")

        # Detect silence & pauses on adaptive threshold (handles handheld iOS mic gain with trailing silence)
        speech_thresh = max(-47.0, min(-38.0, noise_floor_dbfs + 7.5))
        is_speech = frame_energies > speech_thresh
        speech_indices = np.where(is_speech)[0]

        warnings: List[str] = []

        # Require at least ~0.16s of active speech frames (8 hops * 20ms)
        if len(speech_indices) < 8:
            if peak_speech_dbfs < -44.0 and rms_dbfs < -58.0:
                raise AudioQualityException(
                    "AUDIO_SILENT",
                    "Không ghi nhận được giọng nói trong file ghi âm (âm thanh hoàn toàn yên lặng).",
                    AudioQualityMetrics(
                        duration_sec=duration_sec,
                        rms_dbfs=rms_dbfs,
                        clipping_ratio=clipping_ratio,
                        snr_db=snr_db,
                        leading_silence_sec=duration_sec,
                        trailing_silence_sec=0.0,
                        max_pause_sec=duration_sec,
                        is_valid=False,
                        warnings=["Không có âm thanh giọng nói"]
                    )
                )
            else:
                raise AudioQualityException(
                    "AUDIO_TOO_QUIET",
                    f"Âm thanh quá nhỏ ({rms_dbfs:.1f} dBFS), hãy nói gần micro hơn.",
                    AudioQualityMetrics(
                        duration_sec=duration_sec,
                        rms_dbfs=rms_dbfs,
                        clipping_ratio=clipping_ratio,
                        snr_db=snr_db,
                        leading_silence_sec=duration_sec,
                        trailing_silence_sec=0.0,
                        max_pause_sec=duration_sec,
                        is_valid=False,
                        warnings=["Giọng nói quá nhỏ hoặc thì thầm"]
                    )
                )

        leading_silence_sec = float(speech_indices[0] * 0.02)
        trailing_silence_sec = float((len(frame_energies) - 1 - speech_indices[-1]) * 0.02)

        # Trim leading/trailing silence (keep 250ms margin so initial consonants and final particles aren't clipped)
        start_sample = max(0, int((leading_silence_sec - 0.25) * cls.TARGET_SAMPLE_RATE))
        end_sample = min(len(pcm_int16), int((duration_sec - trailing_silence_sec + 0.25) * cls.TARGET_SAMPLE_RATE))
        if end_sample - start_sample >= int(cls.MIN_DURATION_SEC * cls.TARGET_SAMPLE_RATE):
            pcm_trimmed = pcm_int16[start_sample:end_sample]
        else:
            pcm_trimmed = pcm_int16

        speech_float = pcm_trimmed.astype(np.float32) / 32768.0
        speech_rms_dbfs = 20.0 * math.log10(max(float(np.sqrt(np.mean(speech_float ** 2))), 1e-6))

        # Measure internal pauses within active region
        max_pause_frames = 0
        current_pause = 0
        for val in is_speech[speech_indices[0] : speech_indices[-1] + 1]:
            if not val:
                current_pause += 1
                if current_pause > max_pause_frames:
                    max_pause_frames = current_pause
            else:
                current_pause = 0
        max_pause_sec = float(max_pause_frames * 0.02)

        # 3. Quality Threshold Validations on active speech segment (not diluted by dead air)
        if speech_rms_dbfs < -46.0 and peak_speech_dbfs < -33.0:
            raise AudioQualityException(
                "AUDIO_TOO_QUIET",
                f"Âm thanh quá nhỏ ({speech_rms_dbfs:.1f} dBFS), hãy nói gần micro hơn."
            )
        elif speech_rms_dbfs < cls.MIN_RMS_DBFS:
            warnings.append("Âm lượng ghi âm hơi nhỏ, hãy nói to hơn để hệ thống phân tích chính xác nhất.")

        # Gentle gain normalization for quiet handheld phone recordings (improves Whisper Japanese ASR accuracy)
        if speech_rms_dbfs < -24.0 and snr_db > 6.0:
            target_dbfs = -19.0
            gain_db = min(12.0, target_dbfs - speech_rms_dbfs)
            gain_linear = 10.0 ** (gain_db / 20.0)
            peak = float(np.max(np.abs(speech_float))) if len(speech_float) > 0 else 0.0
            if peak > 1e-6:
                max_safe_gain = 0.90 / peak
                gain_linear = min(gain_linear, max_safe_gain)
            if gain_linear > 1.05:
                boosted = np.clip(speech_float * gain_linear, -1.0, 1.0)
                pcm_trimmed = (boosted * 32767.0).astype(np.int16)

        pcm_int16 = pcm_trimmed
        duration_sec = len(pcm_int16) / float(cls.TARGET_SAMPLE_RATE)
        rms_dbfs = speech_rms_dbfs

        if clipping_ratio > 0.025:
            warnings.append("Phát hiện âm thanh bị rè hoặc vỡ tiếng (clipping). Hãy giảm âm lượng micro một chút.")

        if snr_db < 8.0:
            warnings.append("Môi trường có nhiều tạp âm hoặc tiếng ồn xung quanh.")

        if max_pause_sec > 2.2:
            warnings.append("Có khoảng dừng kéo dài giữa các từ khi phát âm.")

        # 4. Save normalized 16kHz mono WAV to disk
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
            wav_path = os.path.join(output_dir, f"prep_{os.getpid()}_{id(pcm_int16)}.wav")
        else:
            fd, wav_path = tempfile.mkstemp(suffix=".wav", prefix="boru_preproc_")
            os.close(fd)

        if sf is not None:
            sf.write(wav_path, pcm_int16, cls.TARGET_SAMPLE_RATE, subtype="PCM_16")
        else:
            with wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(cls.TARGET_SAMPLE_RATE)
                wf.writeframes(pcm_int16.tobytes())

        metrics = AudioQualityMetrics(
            duration_sec=round(duration_sec, 3),
            sample_rate=cls.TARGET_SAMPLE_RATE,
            channels=1,
            rms_dbfs=round(rms_dbfs, 1),
            clipping_ratio=round(clipping_ratio, 4),
            snr_db=round(snr_db, 1),
            leading_silence_sec=round(leading_silence_sec, 2),
            trailing_silence_sec=round(trailing_silence_sec, 2),
            max_pause_sec=round(max_pause_sec, 2),
            is_valid=True,
            warnings=warnings
        )

        return pcm_int16, wav_path, metrics

    @classmethod
    def _decode_to_pcm(cls, audio_input: Union[str, bytes, io.BytesIO]) -> np.ndarray:
        """
        Robustly decode any audio container (WebM, WAV, MP4, M4A, OGG, MP3) into 16kHz Mono 16-bit PCM.
        """
        # If input is a path and standard WAV readable by soundfile
        if sf is not None and isinstance(audio_input, str) and os.path.exists(audio_input):
            try:
                data, sr = sf.read(audio_input, dtype="int16")
                if sr == cls.TARGET_SAMPLE_RATE and (data.ndim == 1 or data.shape[1] == 1):
                    return data if data.ndim == 1 else data[:, 0]
            except Exception:
                pass  # Fall through to PyAV decoder

        # Fallback to PyAV (handles WebM Opus, MP4, AAC, OGG etc.)
        if isinstance(audio_input, bytes):
            source = io.BytesIO(audio_input)
        elif isinstance(audio_input, str):
            source = audio_input
        else:
            source = audio_input

        try:
            container = av.open(source)
            if not container.streams.audio:
                raise ValueError("No audio stream found in container")

            stream = container.streams.audio[0]
            orig_format = getattr(container.format, "name", "unknown")
            orig_sr = getattr(stream, "rate", 0)
            orig_channels = getattr(stream.codec_context, "channels", getattr(stream, "channels", 1))
            print(f"[AUDIO VALIDATION] Audio format: {orig_format}, Sample rate: {orig_sr} Hz, Channels: {orig_channels}")
            resampler = av.AudioResampler(
                format="s16",
                layout="mono",
                rate=cls.TARGET_SAMPLE_RATE
            )

            chunks = []
            for packet in container.demux(stream):
                for frame in packet.decode():
                    r_frames = resampler.resample(frame)
                    for rf in r_frames:
                        chunks.append(rf.to_ndarray())

            container.close()

            if not chunks:
                raise ValueError("No decoded audio frames")

            pcm = np.concatenate(chunks, axis=1).squeeze()
            if pcm.ndim > 1:
                pcm = pcm[0]
            return pcm.astype(np.int16)
        except Exception as e:
            raise AudioQualityException(
                "AUDIO_INVALID_FORMAT",
                f"Định dạng audio không hợp lệ hoặc bị lỗi giải mã: {str(e)}"
            )
