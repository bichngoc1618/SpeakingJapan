import os
import re
import json
import wave
import shutil
import subprocess
import numpy as np
from typing import Dict, List, Any, Optional

# Safe FFmpeg executable resolver
try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = shutil.which("ffmpeg") or "ffmpeg"

def natural_sort_key(s: str) -> List[Any]:
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', s)]

def read_wav_mono(wav_path: str) -> tuple[np.ndarray, int]:
    """
    Reads a standard WAV file into a normalized float32 mono numpy array
    using Python's built-in 'wave' module (Zero external dependencies).
    """
    with wave.open(wav_path, 'rb') as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        raw_bytes = wf.readframes(n_frames)

        if sampwidth == 2:
            data = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        elif sampwidth == 4:
            data = np.frombuffer(raw_bytes, dtype=np.int32).astype(np.float32) / 2147483648.0
        elif sampwidth == 1:
            data = (np.frombuffer(raw_bytes, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        else:
            data = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0

        if n_channels > 1:
            data = data.reshape(-1, n_channels).mean(axis=1)

        return data, framerate

def extract_video_audio(video_path: str, output_wav: str, sample_rate: int = 16000) -> float:
    cmd = [
        FFMPEG, "-y",
        "-i", video_path,
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", str(sample_rate),
        "-ac", "1",
        output_wav
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed extracting audio: {res.stderr.decode('utf-8', errors='ignore')}")

    data, sr = read_wav_mono(output_wav)
    return len(data) / sr

def convert_audio_to_wav(audio_path: str, output_wav: str, sample_rate: int = 16000) -> float:
    cmd = [
        FFMPEG, "-y",
        "-i", audio_path,
        "-acodec", "pcm_s16le",
        "-ar", str(sample_rate),
        "-ac", "1",
        output_wav
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed converting audio: {res.stderr.decode('utf-8', errors='ignore')}")

    data, sr = read_wav_mono(output_wav)
    return len(data) / sr

def _fft_convolve_valid(haystack: np.ndarray, needle: np.ndarray) -> np.ndarray:
    """
    Computes valid-mode convolution via scipy if available,
    otherwise falls back to numpy FFT (pure Python/numpy).
    """
    try:
        from scipy import signal
        return signal.fftconvolve(haystack, needle, mode='valid')
    except ImportError:
        n_h = len(haystack)
        n_n = len(needle)
        if n_h < n_n:
            return np.array([0.0], dtype=np.float32)
        n_fft = 1 << ((n_h + n_n - 1).bit_length())
        H = np.fft.rfft(haystack, n_fft)
        N = np.fft.rfft(needle, n_fft)
        corr_full = np.fft.irfft(H * N, n_fft)
        return corr_full[n_n - 1 : n_h]

def align_audio_segment(
    video_audio: np.ndarray,
    segment_audio: np.ndarray,
    sr: int = 16000,
    search_window: Optional[tuple] = None
) -> Dict[str, Any]:
    """
    Performs FFT cross-correlation with energy normalization.
    Optionally restricts search to a search_window = (start_sample, end_sample).
    Returns dict with start_time, end_time, confidence, status.
    """
    n_len = len(segment_audio)
    if n_len == 0 or len(video_audio) < n_len:
        return {"start_time": 0.0, "end_time": 0.0, "confidence": 0.0, "status": "FAILED"}

    if search_window:
        w_start, w_end = search_window
        w_start = max(0, int(w_start))
        w_end = min(len(video_audio), int(w_end))
        if w_end - w_start >= n_len:
            haystack = video_audio[w_start:w_end]
            offset_bias = w_start
        else:
            haystack = video_audio
            offset_bias = 0
    else:
        haystack = video_audio
        offset_bias = 0

    n = segment_audio - np.mean(segment_audio)
    n_std = np.std(n)
    if n_std < 1e-6:
        return {"start_time": 0.0, "end_time": round(n_len / sr, 3), "confidence": 0.0, "status": "FAILED"}
    n = n / n_std

    h = haystack - np.mean(haystack)

    # FFT cross-correlation (valid mode): h * n[::-1]
    corr = _fft_convolve_valid(h, n[::-1])

    # Rolling energy of haystack
    h_sq = h ** 2
    window = np.ones(n_len, dtype=np.float32)
    energy = _fft_convolve_valid(h_sq, window)
    norm_factor = np.sqrt(np.maximum(energy * n_len, 1e-8))

    norm_corr = corr / norm_factor
    best_idx = int(np.argmax(norm_corr))
    conf = float(norm_corr[best_idx])

    actual_start_sample = offset_bias + best_idx
    start_sec = round(actual_start_sample / sr, 3)
    end_sec = round((actual_start_sample + n_len) / sr, 3)

    status = "ALIGNED" if conf >= 0.70 else ("NEEDS_REVIEW" if conf >= 0.40 else "FAILED")

    return {
        "start_time": start_sec,
        "end_time": end_sec,
        "confidence": round(conf, 4),
        "status": status
    }

def align_lesson_folder(folder_path: str, temp_dir: Optional[str] = None) -> Dict[str, Any]:
    if temp_dir is None:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        temp_dir = os.path.join(base, "data", "temp_align")
    os.makedirs(temp_dir, exist_ok=True)
    video_path = os.path.join(folder_path, "video.mp4")
    info_path = os.path.join(folder_path, "info.json")

    if not os.path.exists(video_path):
        raise FileNotFoundError(f"video.mp4 not found in {folder_path}")

    folder_name = os.path.basename(folder_path)
    v_wav = os.path.join(temp_dir, f"{folder_name}_video.wav")
    v_duration = extract_video_audio(video_path, v_wav)
    v_data, sr = read_wav_mono(v_wav)

    # Read existing metadata
    metadata = {}
    if os.path.exists(info_path):
        with open(info_path, "r", encoding="utf-8") as f:
            metadata = json.load(f)

    sentences = metadata.get("sentences", [])
    audio_files = [f for f in os.listdir(folder_path) if f.lower().endswith((".mp3", ".wav", ".m4a"))]
    audio_files.sort(key=natural_sort_key)

    aligned_sentences = []

    # Process each sentence in info.json
    for i, s in enumerate(sentences):
        audio_name = s.get("original_filename") or s.get("audio_file")
        if not audio_name and i < len(audio_files):
            audio_name = audio_files[i]

        s_copy = dict(s)
        if audio_name and os.path.exists(os.path.join(folder_path, audio_name)):
            a_path = os.path.join(folder_path, audio_name)
            a_wav = os.path.join(temp_dir, f"{folder_name}_{audio_name}.wav")
            a_dur = convert_audio_to_wav(a_path, a_wav, sr)
            a_data, _ = read_wav_mono(a_wav)

            align_res = align_audio_segment(v_data, a_data, sr)

            # Boundary safety checks
            start_t = max(0.0, align_res["start_time"])
            end_t = min(round(v_duration, 3), max(start_t + 0.5, align_res["end_time"]))

            s_copy["start_time"] = start_t
            s_copy["end_time"] = end_t
            s_copy["alignment_confidence"] = align_res["confidence"]
            s_copy["alignment_status"] = align_res["status"]
            s_copy["original_filename"] = audio_name
            s_copy["audio_file"] = audio_name.replace(" ", "_")
        else:
            # Fallback for unlinked audio
            s_copy["alignment_status"] = "NEEDS_REVIEW"
            s_copy["alignment_confidence"] = 0.50

        aligned_sentences.append(s_copy)

    # Secondary Pass: Contextual Sequence Monotonicity
    for i in range(len(aligned_sentences)):
        curr = aligned_sentences[i]
        prev_end = aligned_sentences[i-1]["end_time"] if i > 0 else 0.0
        next_start = aligned_sentences[i+1]["start_time"] if i < len(aligned_sentences) - 1 else v_duration

        if curr.get("alignment_status") == "FAILED" or curr.get("start_time", 0.0) < prev_end - 0.5:
            avail_dur = max(0.8, next_start - prev_end)
            curr_dur = curr.get("end_time", 1.0) - curr.get("start_time", 0.0)
            if curr_dur <= 0 or curr_dur > avail_dur:
                curr_dur = min(avail_dur, 1.8)

            new_start = round(min(v_duration - curr_dur, max(prev_end, prev_end + 0.1)), 2)
            new_end = round(min(v_duration, new_start + curr_dur), 2)
            curr["start_time"] = new_start
            curr["end_time"] = new_end
            curr["alignment_status"] = "NEEDS_REVIEW"
            curr["review_notes"] = "Căn chỉnh ngữ cảnh liên tục dựa trên câu liền kề"

    # Update metadata
    metadata["duration_seconds"] = int(round(v_duration))
    metadata["sentences"] = aligned_sentences

    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    return metadata
