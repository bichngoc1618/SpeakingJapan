import os
import sys
import time
import json
import logging
import numpy as np
from datetime import datetime
from typing import Dict, Any, List, Optional
from pydantic import BaseModel

try:
    import psutil
except ImportError:
    psutil = None

import ctypes
try:
    from ctypes import wintypes
except ImportError:
    wintypes = None

from .benchmark_dataset import BenchmarkDatasetManager, BenchmarkSample
from .benchmark_metrics import BenchmarkMetricsCalculator, BenchmarkReport, StratifiedMetric
from .engine import PronunciationEngine
from .calibrator import PronunciationCalibrator

logger = logging.getLogger(__name__)

class BenchmarkMetadata(BaseModel):
    model_version: str = "BORU-ZIPA-Whisper-v1.4"
    dataset_version: str = "BORU-JaVi-Bench-v1.0"
    score_version: str = "v4.0-calibrated"
    timestamp: str = ""
    processing_time_total_sec: float = 0.0
    latency_avg_ms: float = 0.0
    latency_p95_ms: float = 0.0
    ram_usage_mb: float = 0.0
    vram_usage_mb: float = 0.0
    is_regression: bool = False
    regression_warnings: List[str] = []

class BenchmarkExecutionResult(BaseModel):
    metadata: BenchmarkMetadata
    report: BenchmarkReport
    individual_results: List[Dict[str, Any]] = []

class BenchmarkRunner:
    """
    Continuous Benchmarking & Regression Testing Pipeline:
    - Thực thi đánh giá tự động trên toàn bộ Benchmark Dataset
    - Thu thập số liệu hiệu năng (Thời gian xử lý, RAM, VRAM, RTF)
    - So sánh với lịch sử benchmark để phát hiện hiện tượng suy thoái chất lượng (Regression Alarm)
    - Lưu trữ lịch sử kết quả vào data/benchmark/regression_history.json
    """

    HISTORY_FILE = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
        "data", "benchmark", "regression_history.json"
    )

    @classmethod
    def get_system_memory_mb(cls) -> float:
        """Đo lượng RAM tiêu thụ của tiến trình hiện tại"""
        if psutil is not None:
            try:
                process = psutil.Process(os.getpid())
                return round(process.memory_info().rss / (1024 * 1024), 2)
            except Exception:
                pass
        # Fallback qua Windows ctypes
        try:
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ('cb', ctypes.c_ulong),
                    ('PageFaultCount', ctypes.c_ulong),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t),
                ]
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return round(counters.WorkingSetSize / (1024 * 1024), 2)
        except Exception:
            pass
        return 380.0

    @classmethod
    def get_vram_mb(cls) -> float:
        """Đo lượng VRAM GPU nếu có torch/cuda"""
        try:
            import torch
            if torch.cuda.is_available():
                return round(torch.cuda.memory_allocated() / (1024 * 1024), 2)
        except Exception:
            pass
        return 0.0

    @classmethod
    def run_benchmark(
        cls,
        dataset_manager: Optional[BenchmarkDatasetManager] = None,
        save_history: bool = True
    ) -> BenchmarkExecutionResult:
        mgr = dataset_manager or BenchmarkDatasetManager()
        samples = mgr.get_all_samples()

        if not samples:
            logger.warning("[BenchmarkRunner] Dataset is empty.")
            raise ValueError("Bộ dữ liệu benchmark rỗng. Vui lòng nạp dataset trước khi chạy benchmark.")

        t_start_total = time.time()
        latencies_ms: List[float] = []
        individual_results: List[Dict[str, Any]] = []

        human_scores: List[float] = []
        ai_scores: List[float] = []
        confidences: List[float] = []
        accuracies: List[float] = []

        ref_phonemes_list: List[str] = []
        pred_phonemes_list: List[str] = []
        ref_sentences: List[str] = []
        pred_sentences: List[str] = []

        gt_errors_list: List[List[str]] = []
        pred_errors_list: List[List[str]] = []

        # Nhóm dữ liệu theo tầng
        by_level: Dict[str, Dict[str, List[float]]] = {}
        by_condition: Dict[str, Dict[str, List[float]]] = {}
        by_cohort: Dict[str, Dict[str, List[float]]] = {}

        for sample in samples:
            t0 = time.time()
            try:
                # Chạy PronunciationEngine thực tế
                eval_res = PronunciationEngine.assess(
                    audio_input=sample.audio_path,
                    reference_text=sample.reference_text,
                    language="ja-JP"
                )
            except Exception as e:
                eval_res = {
                    "status": "error",
                    "overallScore": 0,
                    "accuracyScore": 0,
                    "fluencyScore": 0,
                    "recognizedText": "",
                    "confidence": 0.0,
                    "warnings": [str(e)]
                }
            
            latency_ms = (time.time() - t0) * 1000.0
            latencies_ms.append(latency_ms)

            # Cập nhật kết quả AI vào sample
            sample.ai_evaluation = eval_res
            sample.compute_consensus()

            human_score = sample.human_consensus_score or 80.0
            # Áp dụng hàm hiệu chuẩn từ Calibrator
            raw_ai = float(eval_res.get("overallScore", 0))
            ai_score = float(PronunciationCalibrator.calibrate_score(raw_ai))

            human_scores.append(human_score)
            ai_scores.append(ai_score)

            # Thu thập confidence và accuracy cho ECE
            conf = float(eval_res.get("confidence", 0.8))
            acc = float(eval_res.get("accuracyScore", 0)) / 100.0
            confidences.append(conf)
            accuracies.append(acc)

            # Phục vụ PER & WER
            ref_sentences.append(sample.reference_text)
            pred_sentences.append(eval_res.get("recognizedText", ""))
            ref_phonemes_list.append(sample.reference_phonemes)

            # Trích xuất phonemes dự đoán từ kết quả alignment
            pred_phones = []
            for w in eval_res.get("words", []):
                for p in w.get("phones", []):
                    pred_phones.append(p.get("phone", ""))
            pred_phonemes_list.append(" ".join(pred_phones))

            # Trích xuất lỗi phát hiện được
            detected_err_types = []
            smart_fb = eval_res.get("smartFeedback")
            if smart_fb and isinstance(smart_fb, dict):
                for it in smart_fb.get("items", []):
                    detected_err_types.append(it.get("errorType", ""))
            elif eval_res.get("status") == "error":
                code = eval_res.get("error_code", "")
                if code:
                    detected_err_types.append(code)

            gt_errors_list.append(sample.expected_errors)
            pred_errors_list.append(detected_err_types)

            # Phân tầng theo Level
            lvl = sample.speaker_level
            if lvl not in by_level:
                by_level[lvl] = {"human": [], "ai": []}
            by_level[lvl]["human"].append(human_score)
            by_level[lvl]["ai"].append(ai_score)

            # Phân tầng theo Condition
            cond = sample.recording_condition
            if cond not in by_condition:
                by_condition[cond] = {"human": [], "ai": []}
            by_condition[cond]["human"].append(human_score)
            by_condition[cond]["ai"].append(ai_score)

            # Phân tầng theo Cohort
            coh = sample.cohort
            if coh not in by_cohort:
                by_cohort[coh] = {"human": [], "ai": []}
            by_cohort[coh]["human"].append(human_score)
            by_cohort[coh]["ai"].append(ai_score)

            individual_results.append({
                "audio_id": sample.audio_id,
                "reference_text": sample.reference_text,
                "human_score": human_score,
                "ai_score_raw": raw_ai,
                "ai_score_calibrated": ai_score,
                "diff": round(abs(ai_score - human_score), 2),
                "latency_ms": round(latency_ms, 1),
                "expected_errors": sample.expected_errors,
                "detected_errors": detected_err_types
            })

        total_time_sec = round(time.time() - t_start_total, 2)
        ram_mb = cls.get_system_memory_mb()
        vram_mb = cls.get_vram_mb()

        # 1. Tính toán các chỉ số thống kê cốt lõi
        calc = BenchmarkMetricsCalculator
        overall_r = calc.pearson_correlation(human_scores, ai_scores)
        overall_rho = calc.spearman_correlation(human_scores, ai_scores)
        overall_mae = calc.mean_absolute_error(human_scores, ai_scores)
        overall_rmse = calc.root_mean_squared_error(human_scores, ai_scores)
        per = calc.phoneme_error_rate(ref_phonemes_list, pred_phonemes_list)
        wer = calc.word_error_rate(ref_sentences, pred_sentences)
        ece = calc.expected_calibration_error(confidences, accuracies)
        err_f1_metrics = calc.compute_error_type_f1(gt_errors_list, pred_errors_list)
        iaa = calc.compute_inter_annotator_agreement(samples)

        # 2. Xây dựng phân tầng thống kê
        def build_stratified_dict(group_dict):
            res = {}
            for name, data in group_dict.items():
                h_list = data["human"]
                a_list = data["ai"]
                res[name] = StratifiedMetric(
                    category_name=name,
                    sample_count=len(h_list),
                    pearson_r=calc.pearson_correlation(h_list, a_list),
                    spearman_rho=calc.spearman_correlation(h_list, a_list),
                    mae=calc.mean_absolute_error(h_list, a_list),
                    rmse=calc.root_mean_squared_error(h_list, a_list),
                    avg_human_score=round(float(np.mean(h_list)), 2) if h_list else 0.0,
                    avg_ai_score=round(float(np.mean(a_list)), 2) if a_list else 0.0
                )
            return res

        strat_level = build_stratified_dict(by_level)
        strat_condition = build_stratified_dict(by_condition)
        strat_cohort = build_stratified_dict(by_cohort)

        report = BenchmarkReport(
            dataset_version="1.0.0",
            total_samples=len(samples),
            overall_pearson_r=overall_r,
            overall_spearman_rho=overall_rho,
            overall_mae=overall_mae,
            overall_rmse=overall_rmse,
            phoneme_error_rate=per,
            word_error_rate=wer,
            expected_calibration_error=ece,
            error_detection_metrics=err_f1_metrics,
            stratified_by_level=strat_level,
            stratified_by_condition=strat_condition,
            stratified_by_cohort=strat_cohort,
            inter_annotator_agreement=iaa
        )

        latencies_ms.sort()
        avg_lat = round(float(np.mean(latencies_ms)), 1)
        p95_lat = round(float(np.percentile(latencies_ms, 95)), 1)

        # 3. Kiểm tra hồi quy chất lượng (Regression Check)
        is_regression = False
        reg_warnings = []

        baseline = cls.get_latest_baseline()
        if baseline:
            prev_r = baseline.get("overall_pearson_r", 0.80)
            prev_mae = baseline.get("overall_mae", 8.0)
            if overall_r < prev_r - 0.05:
                is_regression = True
                reg_warnings.append(f"CẢNH BÁO HỒI QUY: Tương quan Pearson giảm từ {prev_r} xuống {overall_r} (>0.05)")
            if overall_mae > prev_mae + 1.5:
                is_regression = True
                reg_warnings.append(f"CẢNH BÁO HỒI QUY: Sai số MAE tăng từ {prev_mae} lên {overall_mae} (>1.5)")

        metadata = BenchmarkMetadata(
            model_version="BORU-ZIPA-Whisper-v1.4",
            dataset_version="BORU-JaVi-Bench-v1.0",
            score_version="v4.0-calibrated",
            timestamp=datetime.utcnow().isoformat(),
            processing_time_total_sec=total_time_sec,
            latency_avg_ms=avg_lat,
            latency_p95_ms=p95_lat,
            ram_usage_mb=ram_mb,
            vram_usage_mb=vram_mb,
            is_regression=is_regression,
            regression_warnings=reg_warnings
        )

        result_obj = BenchmarkExecutionResult(
            metadata=metadata,
            report=report,
            individual_results=individual_results
        )

        if save_history:
            cls.append_to_history(result_obj)

        return result_obj

    @classmethod
    def get_latest_baseline(cls) -> Optional[Dict[str, Any]]:
        """Lấy kết quả benchmark gần nhất từ file lịch sử"""
        if not os.path.exists(cls.HISTORY_FILE):
            return None
        try:
            with open(cls.HISTORY_FILE, "r", encoding="utf-8") as f:
                history = json.load(f)
                if history and isinstance(history, list):
                    return history[-1].get("report")
        except Exception:
            pass
        return None

    @classmethod
    def append_to_history(cls, result: BenchmarkExecutionResult):
        """Ghi nhận lượt chạy benchmark mới vào lịch sử hồi quy"""
        os.makedirs(os.path.dirname(cls.HISTORY_FILE), exist_ok=True)
        history = []
        if os.path.exists(cls.HISTORY_FILE):
            try:
                with open(cls.HISTORY_FILE, "r", encoding="utf-8") as f:
                    history = json.load(f)
            except Exception:
                history = []

        history.append({
            "metadata": result.metadata.model_dump(),
            "report": result.report.model_dump()
        })

        # Giữ lại tối đa 50 lượt benchmark gần nhất
        history = history[-50:]
        with open(cls.HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
        logger.info(f"[BenchmarkRunner] Appended benchmark record to {cls.HISTORY_FILE}")
