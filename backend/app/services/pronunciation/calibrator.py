import os
import json
import logging
from typing import Dict, Any, List, Tuple, Optional
from pydantic import BaseModel
import numpy as np

logger = logging.getLogger(__name__)

class CalibrationConfig(BaseModel):
    version: str = "v4.0-calibrated"
    weights: Dict[str, float] = {
        "accuracy": 0.58,
        "fluency": 0.16,
        "completeness": 0.12,
        "rhythm": 0.09,
        "pitch": 0.05
    }
    confidence_threshold: float = 0.65
    long_vowel_min_ratio: float = 1.50      # Trường âm: >= 1.50x là đạt
    sokuon_min_closure_ms: float = 75.0     # Âm ngắt: >= 75ms khoảng lặng là đạt
    score_calibration_slope: float = 1.02   # Hiệu chỉnh độ dốc tuyến tính
    score_calibration_intercept: float = -1.2 # Loại bỏ thiên lệch chấm điểm quá rộng rãi (Over-scoring bias)
    vietnamese_slow_pacing_tolerance: float = 0.95 # Chống phạt oan người Việt nói chậm nhưng đều
    last_updated: Optional[str] = None

class PronunciationCalibrator:
    """
    Hệ thống Hiệu chỉnh (Calibration & Tuning Engine) cho BORU:
    - Điều chỉnh trọng số tối ưu hóa tương quan với chuyên gia
    - Hiệu chuẩn đường cong điểm số (Score Calibration) khắc phục Over-scoring / Under-scoring
    - Tinh chỉnh ngưỡng trường độ âm dài & âm ngắt
    - Giảm thiên lệch phát âm tiếng Việt (Vietnamese Accent Bias Mitigation)
    """
    DEFAULT_CONFIG_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
        "data", "benchmark", "calibration_config.json"
    )

    _current_config: Optional[CalibrationConfig] = None

    @classmethod
    def get_config(cls, config_path: Optional[str] = None) -> CalibrationConfig:
        if cls._current_config is not None:
            return cls._current_config
        path = config_path or cls.DEFAULT_CONFIG_PATH
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    cls._current_config = CalibrationConfig(**data)
                    return cls._current_config
            except Exception as e:
                logger.warning(f"[Calibrator] Failed to load calibration config: {e}. Using defaults.")
        cls._current_config = CalibrationConfig()
        return cls._current_config

    @classmethod
    def save_config(cls, config: CalibrationConfig, config_path: Optional[str] = None):
        path = config_path or cls.DEFAULT_CONFIG_PATH
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(config.model_dump(), f, ensure_ascii=False, indent=2)
        cls._current_config = config
        logger.info(f"[Calibrator] Saved calibrated configuration to {path}")

    @classmethod
    def calibrate_score(cls, raw_score: float) -> int:
        """
        Áp dụng hàm hiệu chuẩn tuyến tính để dịch chuyển điểm AI tiệm cận điểm đồng thuận chuyên gia.
        y_calibrated = slope * raw_score + intercept
        """
        cfg = cls.get_config()
        calibrated = cfg.score_calibration_slope * raw_score + cfg.score_calibration_intercept
        return max(0, min(100, int(round(calibrated))))

    @classmethod
    def fit_linear_calibration(
        cls,
        ai_scores: List[float],
        human_scores: List[float]
    ) -> Tuple[float, float]:
        """
        Học hệ số slope và intercept bằng phương pháp bình phương tối thiểu (Ordinary Least Squares)
        để giảm thiểu sai số tuyệt đối MAE giữa AI và chuyên gia.
        """
        if len(ai_scores) < 3 or len(ai_scores) != len(human_scores):
            return 1.0, 0.0
        
        x = np.array(ai_scores, dtype=np.float64)
        y = np.array(human_scores, dtype=np.float64)
        
        # OLS fit: y = slope * x + intercept
        A = np.vstack([x, np.ones(len(x))]).T
        slope, intercept = np.linalg.lstsq(A, y, rcond=None)[0]
        
        # Giới hạn slope trong khoảng hợp lý [0.85, 1.15] tránh biến dạng điểm
        slope = float(np.clip(slope, 0.85, 1.15))
        intercept = float(np.clip(intercept, -8.0, 8.0))
        
        return round(slope, 4), round(intercept, 2)

    @classmethod
    def optimize_component_weights(
        cls,
        component_scores_list: List[Dict[str, float]],
        human_scores: List[float]
    ) -> Dict[str, float]:
        """
        Tối ưu hóa trọng số 5 thành phần (Accuracy, Fluency, Completeness, Rhythm, Pitch)
        bằng phương pháp tìm kiếm lưới có ràng buộc (Constrained Grid Search)
        sao cho tương quan Pearson với chuyên gia đạt cực đại và MAE đạt cực tiểu.
        """
        best_weights = {
            "accuracy": 0.58,
            "fluency": 0.16,
            "completeness": 0.12,
            "rhythm": 0.09,
            "pitch": 0.05
        }
        best_mae = 999.0
        best_r = -1.0

        if len(component_scores_list) < 5 or len(component_scores_list) != len(human_scores):
            return best_weights

        # Không gian tìm kiếm lân cận trọng số chuẩn (Accuracy chiếm 50%-65%)
        for w_acc in [0.55, 0.58, 0.60, 0.62]:
            for w_flu in [0.12, 0.15, 0.18]:
                for w_comp in [0.10, 0.12, 0.14]:
                    for w_rhy in [0.08, 0.10, 0.12]:
                        w_pitch = round(1.0 - (w_acc + w_flu + w_comp + w_rhy), 3)
                        if 0.03 <= w_pitch <= 0.08:
                            # Thử nghiệm tính điểm tổng
                            predicted = []
                            for cs in component_scores_list:
                                score = (
                                    cs.get("accuracy", 80) * w_acc +
                                    cs.get("fluency", 80) * w_flu +
                                    cs.get("completeness", 80) * w_comp +
                                    cs.get("rhythm", 80) * w_rhy +
                                    cs.get("pitch", 85) * w_pitch
                                )
                                predicted.append(score)

                            # Tính MAE
                            mae = sum(abs(p - h) for p, h in zip(predicted, human_scores)) / len(human_scores)
                            if mae < best_mae:
                                best_mae = mae
                                best_weights = {
                                    "accuracy": w_acc,
                                    "fluency": w_flu,
                                    "completeness": w_comp,
                                    "rhythm": w_rhy,
                                    "pitch": w_pitch
                                }

        return best_weights
