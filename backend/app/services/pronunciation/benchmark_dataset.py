import os
import json
import uuid
import logging
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

class ExpertAnnotation(BaseModel):
    """
    Đánh giá độc lập từ chuyên gia tiếng Nhật (Giáo viên bản xứ / Giảng viên JLPT N1-N2).
    """
    expert_id: str
    overall_score: float = Field(..., ge=0.0, le=100.0)
    accuracy_score: float = Field(..., ge=0.0, le=100.0)
    fluency_score: float = Field(..., ge=0.0, le=100.0)
    prosody_score: float = Field(..., ge=0.0, le=100.0)
    detected_errors: List[str] = [] # Ví dụ: ["LONG_VOWEL", "SOKUON", "CONSONANT_TS"]
    word_scores: Dict[str, float] = {} # Điểm từng từ
    notes: Optional[str] = None
    created_at: Optional[str] = None

class BenchmarkSample(BaseModel):
    """
    Bản ghi dữ liệu thực nghiệm trong bộ Benchmark BORU.
    Phân tầng theo trình độ, điều kiện ghi âm và phân nhóm lỗi.
    """
    audio_id: str
    audio_path: str  # Đường dẫn đến file audio thực tế (.wav, .mp3, .webm)
    reference_text: str
    reference_kana: str
    reference_phonemes: str  # IPA chuẩn
    speaker_id: str
    speaker_level: str  # "beginner_N5" | "beginner_N4" | "intermediate_N3" | "advanced_N2" | "native"
    speaking_rate_category: str  # "slow" | "normal" | "fast"
    recording_condition: str  # "studio_clean" | "laptop_mic" | "phone_mic" | "noisy_room" | "whisper_quiet"
    cohort: str  # "group_A_good" | "group_B_general_error" | "group_C_vietnamese_transfer" | "group_D_acoustic_condition"
    expected_errors: List[str] = []
    human_ratings: List[ExpertAnnotation] = []
    human_consensus_score: Optional[float] = None
    ai_evaluation: Optional[Dict[str, Any]] = None

    def compute_consensus(self) -> float:
        """
        Tính điểm đồng thuận của các chuyên gia (Consensus Ground Truth).
        Sử dụng trung bình loại bỏ ngoại lai hoặc trung bình số học khi ít hơn 3 người.
        """
        if not self.human_ratings:
            return 80.0
        scores = [r.overall_score for r in self.human_ratings]
        if len(scores) >= 3:
            # Bỏ min và max để giảm thiểu đánh giá chủ quan cá nhân
            sorted_scores = sorted(scores)
            consensus = sum(sorted_scores[1:-1]) / (len(sorted_scores) - 2)
        else:
            consensus = sum(scores) / len(scores)
        self.human_consensus_score = round(consensus, 2)
        return self.human_consensus_score

class BenchmarkDatasetManager:
    """
    Quản trị và nạp bộ dữ liệu kiểm nghiệm Benchmark cho Pronunciation Engine.
    Hỗ trợ lưu trữ JSON bền vững, nạp audio thực tế và phân tầng dữ liệu (Stratification).
    """
    DEFAULT_DATA_DIR = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
        "data", "benchmark"
    )
    DEFAULT_DATA_FILE = os.path.join(DEFAULT_DATA_DIR, "dataset.json")

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = data_file or self.DEFAULT_DATA_FILE
        self.samples: Dict[str, BenchmarkSample] = {}
        self.load()

    def load(self):
        """Nạp dataset từ đĩa"""
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for item in data.get("samples", []):
                        sample = BenchmarkSample(**item)
                        if sample.human_ratings and sample.human_consensus_score is None:
                            sample.compute_consensus()
                        self.samples[sample.audio_id] = sample
                logger.info(f"[Benchmark] Loaded {len(self.samples)} benchmark samples from {self.data_file}")
            except Exception as e:
                logger.error(f"[Benchmark] Failed to load dataset: {e}")
        else:
            logger.info("[Benchmark] Dataset file does not exist yet. Initializing empty dataset.")
            self.samples = {}

    def save(self):
        """Lưu dataset xuống đĩa"""
        os.makedirs(os.path.dirname(self.data_file), exist_ok=True)
        data = {
            "version": "1.0.0",
            "total_samples": len(self.samples),
            "samples": [s.model_dump() for s in self.samples.values()]
        }
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def add_sample(
        self,
        audio_path: str,
        reference_text: str,
        reference_kana: str,
        reference_phonemes: str,
        speaker_id: str,
        speaker_level: str,
        speaking_rate_category: str = "normal",
        recording_condition: str = "studio_clean",
        cohort: str = "group_A_good",
        expected_errors: Optional[List[str]] = None,
        audio_id: Optional[str] = None
    ) -> BenchmarkSample:
        """
        Thêm một mẫu audio thực tế vào bộ dữ liệu benchmark.
        """
        aid = audio_id or f"BM-{uuid.uuid4().hex[:8].upper()}"
        sample = BenchmarkSample(
            audio_id=aid,
            audio_path=audio_path,
            reference_text=reference_text,
            reference_kana=reference_kana,
            reference_phonemes=reference_phonemes,
            speaker_id=speaker_id,
            speaker_level=speaker_level,
            speaking_rate_category=speaking_rate_category,
            recording_condition=recording_condition,
            cohort=cohort,
            expected_errors=expected_errors or [],
            human_ratings=[]
        )
        self.samples[aid] = sample
        self.save()
        return sample

    def add_expert_annotation(
        self,
        audio_id: str,
        expert_id: str,
        overall_score: float,
        accuracy_score: float,
        fluency_score: float,
        prosody_score: float,
        detected_errors: Optional[List[str]] = None,
        word_scores: Optional[Dict[str, float]] = None,
        notes: Optional[str] = None
    ) -> Optional[BenchmarkSample]:
        """
        Thêm đánh giá của một chuyên gia cho bản ghi audio.
        """
        if audio_id not in self.samples:
            return None
        
        annotation = ExpertAnnotation(
            expert_id=expert_id,
            overall_score=overall_score,
            accuracy_score=accuracy_score,
            fluency_score=fluency_score,
            prosody_score=prosody_score,
            detected_errors=detected_errors or [],
            word_scores=word_scores or {},
            notes=notes
        )
        sample = self.samples[audio_id]
        # Xóa annotation cũ của chuyên gia này nếu đã tồn tại
        sample.human_ratings = [r for r in sample.human_ratings if r.expert_id != expert_id]
        sample.human_ratings.append(annotation)
        sample.compute_consensus()
        self.save()
        return sample

    def get_cohort(self, cohort_name: str) -> List[BenchmarkSample]:
        """Lọc danh sách mẫu theo phân nhóm A, B, C, D"""
        return [s for s in self.samples.values() if s.cohort == cohort_name]

    def get_by_speaker_level(self, level: str) -> List[BenchmarkSample]:
        """Lọc theo trình độ: beginner_N5, beginner_N4, intermediate_N3, advanced_N2, native"""
        return [s for s in self.samples.values() if s.speaker_level == level]

    def get_by_recording_condition(self, condition: str) -> List[BenchmarkSample]:
        """Lọc theo điều kiện ghi âm"""
        return [s for s in self.samples.values() if s.recording_condition == condition]

    def get_all_samples(self) -> List[BenchmarkSample]:
        return list(self.samples.values())
