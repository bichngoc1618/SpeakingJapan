import os
import re
import json
import sqlite3
import subprocess
import numpy as np
import soundfile as sf
from scipy import signal
import imageio_ffmpeg

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

def natural_sort_key(s):
    """Sort strings with embedded numbers naturally (e.g. audio 1 < audio 2 < audio 10)"""
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', s)]

def extract_audio_from_video(video_path: str, output_wav: str, sample_rate: int = 16000):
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
        raise RuntimeError(f"FFmpeg failed: {res.stderr.decode('utf-8', errors='ignore')}")

def convert_to_wav(input_path: str, output_wav: str, sample_rate: int = 16000):
    cmd = [
        FFMPEG, "-y",
        "-i", input_path,
        "-acodec", "pcm_s16le",
        "-ar", str(sample_rate),
        "-ac", "1",
        output_wav
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {res.stderr.decode('utf-8', errors='ignore')}")

def find_acoustic_alignment_fft(haystack: np.ndarray, needle: np.ndarray, sr: int):
    """
    Ultra-fast FFT cross-correlation with energy normalization.
    Returns (start_sec, end_sec, confidence).
    """
    needle_len = len(needle)
    if needle_len == 0 or len(haystack) < needle_len:
        return 0.0, 0.0, 0.0

    # Subtract mean
    n_mean = np.mean(needle)
    h_mean = np.mean(haystack)
    n = needle - n_mean
    h = haystack - h_mean

    n_std = np.std(n)
    if n_std < 1e-6:
        return 0.0, 0.0, 0.0
    n = n / n_std

    # FFT cross-correlation (valid mode)
    # scipy.signal.fftconvolve with reversed needle
    corr = signal.fftconvolve(h, n[::-1], mode='valid')

    # Compute rolling energy of haystack for true Pearson correlation coefficient
    h_sq = h ** 2
    window = np.ones(needle_len)
    energy = signal.fftconvolve(h_sq, window, mode='valid')
    norm_factor = np.sqrt(np.maximum(energy * needle_len, 1e-8))

    norm_corr = corr / norm_factor
    best_idx = np.argmax(norm_corr)
    confidence = float(norm_corr[best_idx])

    start_sec = round(best_idx / sr, 3)
    end_sec = round((best_idx + needle_len) / sr, 3)

    return start_sec, end_sec, confidence

def process_all_videos():
    base_dir = r"D:\ĐỒ ÁN TỐT NGHIỆP\video"
    temp_dir = "backend/data/temp_align"
    os.makedirs(temp_dir, exist_ok=True)

    video_folders = sorted(
        [d for d in os.listdir(base_dir) if os.path.isdir(os.path.join(base_dir, d))],
        key=natural_sort_key
    )

    all_alignments = {}

    for folder_name in video_folders:
        folder_path = os.path.join(base_dir, folder_name)
        v_path = os.path.join(folder_path, "video.mp4")
        if not os.path.exists(v_path):
            continue

        print(f"\n==========================================")
        print(f"Processing {folder_name}...")
        v_wav = os.path.join(temp_dir, f"{folder_name}_video.wav")
        extract_audio_from_video(v_path, v_wav)
        v_data, sr = sf.read(v_wav)
        v_duration = len(v_data) / sr
        print(f"Video duration: {v_duration:.2f}s")

        audio_files = [
            f for f in os.listdir(folder_path)
            if f.lower().endswith(".mp3")
        ]
        audio_files.sort(key=natural_sort_key)

        folder_alignments = []
        for a_file in audio_files:
            a_path = os.path.join(folder_path, a_file)
            a_wav = os.path.join(temp_dir, f"{folder_name}_{a_file}.wav")
            convert_to_wav(a_path, a_wav)
            a_data, _ = sf.read(a_wav)
            a_dur = len(a_data) / sr

            start_sec, end_sec, conf = find_acoustic_alignment_fft(v_data, a_data, sr)
            status = "ALIGNED" if conf >= 0.70 else ("NEEDS_REVIEW" if conf >= 0.40 else "FAILED")

            print(f"  [{a_file:16s}] {start_sec:6.2f}s -> {end_sec:6.2f}s (dur: {a_dur:4.2f}s) | Conf: {conf:.4f} | Status: {status}")

            folder_alignments.append({
                "original_filename": a_file,
                "audio_duration": a_dur,
                "start_time": start_sec,
                "end_time": end_sec,
                "confidence": round(conf, 4),
                "status": status
            })

        all_alignments[folder_name] = {
            "video_duration": v_duration,
            "alignments": folder_alignments
        }

    # Save summary report
    with open("backend/data/alignment_report.json", "w", encoding="utf-8") as f:
        json.dump(all_alignments, f, indent=2, ensure_ascii=False)
    print("\nAlignment report saved to backend/data/alignment_report.json")

if __name__ == "__main__":
    process_all_videos()
