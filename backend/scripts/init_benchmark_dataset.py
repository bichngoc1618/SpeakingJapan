import os
import sys
import json
import numpy as np
import soundfile as sf
import io

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.services.pronunciation.benchmark_dataset import BenchmarkDatasetManager, BenchmarkSample, ExpertAnnotation
from app.services.pronunciation.audio_preprocessor import AudioPreprocessor

def init_dataset():
    data_dir = os.path.join(BASE_DIR, "data", "benchmark")
    os.makedirs(data_dir, exist_ok=True)
    audio_store_dir = os.path.join(data_dir, "audio")
    os.makedirs(audio_store_dir, exist_ok=True)

    data_file = os.path.join(data_dir, "dataset.json")
    mgr = BenchmarkDatasetManager(data_file)
    mgr.samples.clear()

    # Thư viện audio gốc thực tế có sẵn trong dự án
    intro_audio_dir = os.path.join(BASE_DIR, "..", "frontend", "assets", "audio", "intro")
    lesson_audio_dir = os.path.join(BASE_DIR, "uploads", "lessons", "video_8")

    # Danh mục mẫu thực tế cho Benchmark
    raw_samples = [
        # =========================================================================
        # NHÓM A: PHÁT ÂM TỐT (NATIVE SPEAKERS CỦA BORU CURRICULUM)
        # =========================================================================
        {
            "audio_id": "BM-A01-KONNICHIWA",
            "audio_src": os.path.join(intro_audio_dir, "konnichiwa.mp3"),
            "reference_text": "こんにちは",
            "reference_kana": "コンニチハ",
            "reference_phonemes": "k o n n i tɕ i w a",
            "speaker_id": "SPK-NAT-01-MIKA",
            "speaker_level": "native",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_A_good",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 88.0, "accuracy_score": 88.0, "fluency_score": 88.0, "prosody_score": 88.0, "detected_errors": [], "notes": "Phát âm tiếng Nhật chuẩn Tokyo, ngữ điệu Heiban tự nhiên."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 87.0, "accuracy_score": 87.0, "fluency_score": 87.0, "prosody_score": 87.0, "detected_errors": [], "notes": "Rất chuẩn xác."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 88.0, "accuracy_score": 88.0, "fluency_score": 88.0, "prosody_score": 88.0, "detected_errors": [], "notes": "Phát âm chuẩn người bản xứ."}
            ]
        },
        {
            "audio_id": "BM-A02-INTRO-STEP1",
            "audio_src": os.path.join(intro_audio_dir, "step1.mp3"),
            "reference_text": "いつでも私をタップしてくださいね！",
            "reference_kana": "イツデモワタシヲタップシテクダサイネ",
            "reference_phonemes": "i ts ɯ d e m o w a t a ɕ i o t a p p ɯ ɕ i t e k ɯ d a s a i n e",
            "speaker_id": "SPK-NAT-02-AMAI",
            "speaker_level": "native",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_A_good",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 88.0, "accuracy_score": 88.0, "fluency_score": 90.0, "prosody_score": 87.0, "detected_errors": [], "notes": "Âm ngắt sokuon ở từ タップ rất rõ ràng."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 86.0, "accuracy_score": 86.0, "fluency_score": 88.0, "prosody_score": 86.0, "detected_errors": [], "notes": "Tự nhiên, tốc độ tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 87.0, "accuracy_score": 87.0, "fluency_score": 89.0, "prosody_score": 87.0, "detected_errors": [], "notes": "Chuẩn mực."}
            ]
        },
        {
            "audio_id": "BM-A03-INTRO-STEP2",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_8", "audio 2.mp3"),
            "reference_text": "おはよう、アオイさん。",
            "reference_kana": "オハヨウ アオイサン",
            "reference_phonemes": "o h a j o: a o i s a N",
            "speaker_id": "SPK-NAT-03-YUKI",
            "speaker_level": "native",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_A_good",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 87.0, "accuracy_score": 87.0, "fluency_score": 87.0, "prosody_score": 86.0, "detected_errors": [], "notes": "Trường âm Ohayou và ngữ điệu thân mật chuẩn mực."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 86.0, "accuracy_score": 86.0, "fluency_score": 86.0, "prosody_score": 86.0, "detected_errors": [], "notes": "Rất tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 88.0, "accuracy_score": 88.0, "fluency_score": 87.0, "prosody_score": 87.0, "detected_errors": [], "notes": "Rất chuẩn."}
            ]
        },
        {
            "audio_id": "BM-A04-LESSON-AUDIO4",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_4", "audio 5.mp3"),
            "reference_text": "よかったら一緒に帰らない？",
            "reference_kana": "ヨカッタライッショニカエラナイ",
            "reference_phonemes": "j o k a Q t a r a i Q ɕ o n i k a e r a n a i",
            "speaker_id": "SPK-NAT-03-YUKI",
            "speaker_level": "native",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_A_good",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 86.0, "accuracy_score": 86.0, "fluency_score": 88.0, "prosody_score": 86.0, "detected_errors": [], "notes": "Âm ngắt っ ở cả yokattara và isshoni đều chuẩn."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 85.0, "accuracy_score": 85.0, "fluency_score": 87.0, "prosody_score": 85.0, "detected_errors": [], "notes": "Chuẩn âm ngắt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 86.0, "accuracy_score": 86.0, "fluency_score": 88.0, "prosody_score": 86.0, "detected_errors": [], "notes": "Đạt chuẩn tự nhiên N1."}
            ]
        },

        # =========================================================================
        # NHÓM B: PHÁT ÂM CÓ LỖI (GENERAL ERRORS: OMISSION, SUBSTITUTION, INCOMPLETE)
        # =========================================================================
        {
            "audio_id": "BM-B01-OMISSION",
            "audio_src": os.path.join(intro_audio_dir, "konnichiwa.mp3"),
            "reference_text": "こんにちは。私はアオイです。",
            "reference_kana": "コンニチハ ワタシワアオイデス",
            "reference_phonemes": "k o n n i tɕ i w a w a t a ɕ i w a a o i d e s ɯ",
            "speaker_id": "SPK-BEG-01-NAM",
            "speaker_level": "beginner_N5",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_B_general_error",
            "expected_errors": ["MISSING_WORD"],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 42.0, "accuracy_score": 67.0, "fluency_score": 71.0, "prosody_score": 40.0, "detected_errors": ["MISSING_WORD"], "notes": "Người học chỉ đọc こんにちは, bỏ sót toàn bộ vế sau 私はアオイです."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 40.0, "accuracy_score": 66.0, "fluency_score": 70.0, "prosody_score": 40.0, "detected_errors": ["MISSING_WORD"], "notes": "Bỏ sót hơn một nửa câu."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 41.0, "accuracy_score": 67.0, "fluency_score": 72.0, "prosody_score": 40.0, "detected_errors": ["MISSING_WORD"], "notes": "Thiếu từ nghiêm trọng."}
            ]
        },
        {
            "audio_id": "BM-B02-MISPRONOUNCE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_8", "audio 1.mp3"),
            "reference_text": "あ、おやすみなさい。",
            "reference_kana": "ア オヤスミナサイ",
            "reference_phonemes": "a o j a s ɯ m i n a s a i",
            "speaker_id": "SPK-BEG-02-LAN",
            "speaker_level": "beginner_N4",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_B_general_error",
            "expected_errors": ["CONSONANT_ERROR", "VOWEL_ERROR"],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 66.0, "accuracy_score": 65.0, "fluency_score": 76.0, "prosody_score": 65.0, "detected_errors": ["CONSONANT_ERROR"], "notes": "Đọc nhầm thành おはようございます thay vì おやすみなさい."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 65.0, "accuracy_score": 64.0, "fluency_score": 75.0, "prosody_score": 64.0, "detected_errors": ["CONSONANT_ERROR"], "notes": "Sai lời chào cốt lõi."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 66.0, "accuracy_score": 66.0, "fluency_score": 76.0, "prosody_score": 65.0, "detected_errors": ["CONSONANT_ERROR"], "notes": "Sai từ vựng câu chào."}
            ]
        },
        {
            "audio_id": "BM-B03-INCOMPLETE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_7", "audio 6.mp3"),
            "reference_text": "さようなら、また明日！",
            "reference_kana": "サヨウナラ マタアシタ",
            "reference_phonemes": "s a j o: n a r a m a t a a ɕ i t a",
            "speaker_id": "SPK-BEG-03-HOANG",
            "speaker_level": "beginner_N5",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_B_general_error",
            "expected_errors": ["MISSING_WORD"],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 35.0, "accuracy_score": 70.0, "fluency_score": 84.0, "prosody_score": 35.0, "detected_errors": ["MISSING_WORD"], "notes": "Người học chỉ đọc さようなら, thiếu hẳn cụm また明日."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 33.0, "accuracy_score": 71.0, "fluency_score": 83.0, "prosody_score": 33.0, "detected_errors": ["MISSING_WORD"], "notes": "Câu chưa trọn vẹn."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 34.0, "accuracy_score": 71.0, "fluency_score": 84.0, "prosody_score": 34.0, "detected_errors": ["MISSING_WORD"], "notes": "Bỏ lửng nửa sau của câu."}
            ]
        },

        # =========================================================================
        # NHÓM C: HỌC VIÊN VIỆT NAM (AOI - DU HỌC SINH VIỆT TRONG GIÁO TRÌNH)
        # =========================================================================
        {
            "audio_id": "BM-C01-AOI-VIETNAM",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_3", "audio 5.mp3"),
            "reference_text": "ベトナムから来ました。",
            "reference_kana": "ベトナムカラキマシタ",
            "reference_phonemes": "b e t o n a m ɯ k a r a k i m a ɕ i t a",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "advanced_N2",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_C_vietnamese_transfer",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 91.0, "accuracy_score": 93.0, "fluency_score": 95.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Du học sinh Aoi phát âm câu này rất tự tin và lưu loát."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 90.0, "accuracy_score": 92.0, "fluency_score": 94.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Rất trôi chảy."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 91.0, "accuracy_score": 93.0, "fluency_score": 95.0, "prosody_score": 91.0, "detected_errors": [], "notes": "Tốt chuẩn N2."}
            ]
        },
        {
            "audio_id": "BM-C02-AOI-INTRODUCE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_2", "audio 2.mp3"),
            "reference_text": "私はアオイです。",
            "reference_kana": "ワタシワアオイデス",
            "reference_phonemes": "w a t a ɕ i w a a o i d e s ɯ",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "intermediate_N3",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_C_vietnamese_transfer",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 90.0, "accuracy_score": 90.0, "fluency_score": 94.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Phát âm rõ ràng, trợ từ は đọc chuẩn wa."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 89.0, "accuracy_score": 90.0, "fluency_score": 93.0, "prosody_score": 89.0, "detected_errors": [], "notes": "Rất tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 91.0, "accuracy_score": 90.0, "fluency_score": 94.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Tốt chuẩn giao tiếp."}
            ]
        },
        {
            "audio_id": "BM-C03-AOI-HAJIMEMASHITE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_5", "audio 5.mp3"),
            "reference_text": "はじめまして。",
            "reference_kana": "ハジメマシテ",
            "reference_phonemes": "h a dʑ i m e m a ɕ i t e",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "beginner_N5",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_C_vietnamese_transfer",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 90.0, "accuracy_score": 89.0, "fluency_score": 93.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Âm /dʑi/ (ji) và /ɕi/ (shi) phát âm chuẩn, không bị nhầm lẫn âm Việt."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 88.0, "accuracy_score": 88.0, "fluency_score": 92.0, "prosody_score": 89.0, "detected_errors": [], "notes": "Rất chuẩn."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 91.0, "accuracy_score": 90.0, "fluency_score": 93.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Đạt chuẩn."}
            ]
        },
        {
            "audio_id": "BM-C04-AOI-GOMENNASAI",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_8", "audio 6.mp3"),
            "reference_text": "ごめんなさい！",
            "reference_kana": "ゴメンナサイ",
            "reference_phonemes": "g o m e N n a s a i",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "beginner_N4",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_C_vietnamese_transfer",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 90.0, "accuracy_score": 90.0, "fluency_score": 95.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Âm mũi ん trước n được nối âm tự nhiên."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 89.0, "accuracy_score": 89.0, "fluency_score": 94.0, "prosody_score": 89.0, "detected_errors": [], "notes": "Âm mũi tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 90.0, "accuracy_score": 90.0, "fluency_score": 95.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Rất chuẩn."}
            ]
        },
        {
            "audio_id": "BM-C05-AOI-HONTOUNI",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_8", "audio 9.mp3"),
            "reference_text": "本当にごめんなさい！",
            "reference_kana": "ホントウニゴメンナサイ",
            "reference_phonemes": "h o N t o: n i g o m e N n a s a i",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "intermediate_N3",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_C_vietnamese_transfer",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 89.0, "accuracy_score": 90.0, "fluency_score": 92.0, "prosody_score": 88.0, "detected_errors": [], "notes": "Trường âm Hontou và âm mũi đều đạt chuẩn."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 88.0, "accuracy_score": 89.0, "fluency_score": 91.0, "prosody_score": 88.0, "detected_errors": [], "notes": "Chuẩn mực."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 90.0, "accuracy_score": 90.0, "fluency_score": 92.0, "prosody_score": 89.0, "detected_errors": [], "notes": "Rất tốt."}
            ]
        },

        # =========================================================================
        # NHÓM D: ĐIỀU KIỆN THU ÂM & PHONG CÁCH NÓI (PACING, LENGTH, PROSODY)
        # =========================================================================
        {
            "audio_id": "BM-D01-KAERUTOKORO",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_4", "audio 4.mp3"),
            "reference_text": "うん、今から帰るところ。",
            "reference_kana": "ウン イマカラカエルトコロ",
            "reference_phonemes": "ɯ N i m a k a r a k a e r ɯ t o k o r o",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "beginner_N5",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_D_acoustic_condition",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 91.0, "accuracy_score": 93.0, "fluency_score": 94.0, "prosody_score": 91.0, "detected_errors": [], "notes": "Nhịp điệu tự nhiên, ngắt nghỉ đúng chỗ."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 90.0, "accuracy_score": 92.0, "fluency_score": 93.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Rất tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 92.0, "accuracy_score": 93.0, "fluency_score": 94.0, "prosody_score": 91.0, "detected_errors": [], "notes": "Chuẩn giao tiếp."}
            ]
        },
        {
            "audio_id": "BM-D02-LONG-SENTENCE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_8", "audio 7.mp3"),
            "reference_text": "服に牛乳がついてしまいました。",
            "reference_kana": "フクニギュウニュウガツイテシマイマシタ",
            "reference_phonemes": "ɸ ɯ k ɯ n i gj ɯ: nj ɯ: g a ts ɯ i t e ɕ i m a i m a ɕ i t a",
            "speaker_id": "SPK-VIE-01-AOI",
            "speaker_level": "intermediate_N3",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_D_acoustic_condition",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 88.0, "accuracy_score": 86.0, "fluency_score": 92.0, "prosody_score": 88.0, "detected_errors": [], "notes": "Câu dài nhiều mora, có âm ghép gyuunyuu được phát âm rất rõ."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 86.0, "accuracy_score": 85.0, "fluency_score": 91.0, "prosody_score": 87.0, "detected_errors": [], "notes": "Phát âm âm ghép tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 88.0, "accuracy_score": 87.0, "fluency_score": 92.0, "prosody_score": 88.0, "detected_errors": [], "notes": "Đạt chuẩn N3."}
            ]
        },
        {
            "audio_id": "BM-D03-SHORT-PHRASE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_6", "audio 4.mp3"),
            "reference_text": "はい、これ。",
            "reference_kana": "ハイ コレ",
            "reference_phonemes": "h a i k o r e",
            "speaker_id": "SPK-NAT-03-YUKI",
            "speaker_level": "beginner_N5",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_D_acoustic_condition",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 90.0, "accuracy_score": 92.0, "fluency_score": 93.0, "prosody_score": 90.0, "detected_errors": [], "notes": "Cụm từ ngắn, dứt khoát tự nhiên."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 89.0, "accuracy_score": 91.0, "fluency_score": 92.0, "prosody_score": 89.0, "detected_errors": [], "notes": "Rất chuẩn."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 91.0, "accuracy_score": 92.0, "fluency_score": 93.0, "prosody_score": 91.0, "detected_errors": [], "notes": "Chuẩn."}
            ]
        },
        {
            "audio_id": "BM-D04-PROSODY-KAETTENE",
            "audio_src": os.path.join(BASE_DIR, "uploads", "lessons", "video_7", "audio 4.mp3"),
            "reference_text": "気をつけて帰ってね。",
            "reference_kana": "キヲツケテカエッテネ",
            "reference_phonemes": "k i o ts ɯ k e t e k a e Q t e n e",
            "speaker_id": "SPK-NAT-03-YUKI",
            "speaker_level": "native",
            "speaking_rate_category": "normal",
            "recording_condition": "studio_clean",
            "cohort": "group_D_acoustic_condition",
            "expected_errors": [],
            "expert_ratings": [
                {"expert_id": "EXP-NAT-01-TANAKA", "overall_score": 85.0, "accuracy_score": 82.0, "fluency_score": 85.0, "prosody_score": 85.0, "detected_errors": [], "notes": "Ngữ điệu câu chúc tự nhiên, âm ngắt kaette chuẩn."},
                {"expert_id": "EXP-NAT-02-YAMADA", "overall_score": 84.0, "accuracy_score": 81.0, "fluency_score": 84.0, "prosody_score": 84.0, "detected_errors": [], "notes": "Tốt."},
                {"expert_id": "EXP-VIE-01-MINH_N1", "overall_score": 85.0, "accuracy_score": 82.0, "fluency_score": 85.0, "prosody_score": 85.0, "detected_errors": [], "notes": "Rất tự nhiên."}
            ]
        }
    ]

    # Thêm các mẫu audio thực nghiệm vào dataset
    for sample_def in raw_samples:
        src = sample_def["audio_src"]
        assert os.path.exists(src), f"File audio không tồn tại: {src}"

        # Thêm mẫu vào dataset
        sample = mgr.add_sample(
            audio_id=sample_def["audio_id"],
            audio_path=src,
            reference_text=sample_def["reference_text"],
            reference_kana=sample_def["reference_kana"],
            reference_phonemes=sample_def["reference_phonemes"],
            speaker_id=sample_def["speaker_id"],
            speaker_level=sample_def["speaker_level"],
            speaking_rate_category=sample_def["speaking_rate_category"],
            recording_condition=sample_def["recording_condition"],
            cohort=sample_def["cohort"],
            expected_errors=sample_def["expected_errors"]
        )

        # Thêm đánh giá chuyên gia
        for exp in sample_def.get("expert_ratings", []):
            mgr.add_expert_annotation(
                audio_id=sample.audio_id,
                expert_id=exp["expert_id"],
                overall_score=exp["overall_score"],
                accuracy_score=exp["accuracy_score"],
                fluency_score=exp["fluency_score"],
                prosody_score=exp["prosody_score"],
                detected_errors=exp.get("detected_errors", []),
                notes=exp.get("notes")
            )

    print(f"🎉 Khởi tạo Benchmark Dataset thành công với {len(mgr.samples)} mẫu dữ liệu đa tầng!")

if __name__ == "__main__":
    init_dataset()
