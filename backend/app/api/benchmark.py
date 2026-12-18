import os
import uuid
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends
from pydantic import BaseModel
from app.core.config import settings
from app.services.pronunciation import (
    BenchmarkDatasetManager,
    BenchmarkSample,
    BenchmarkRunner,
    BenchmarkMetricsCalculator,
    PronunciationCalibrator,
    CalibrationConfig
)

router = APIRouter(prefix="/benchmark", tags=["benchmark"])

class ExpertAnnotationRequest(BaseModel):
    audio_id: str
    expert_id: str
    overall_score: float
    accuracy_score: float
    fluency_score: float
    prosody_score: float
    detected_errors: List[str] = []
    word_scores: Dict[str, float] = {}
    notes: Optional[str] = None

@router.get("/summary")
async def get_benchmark_summary():
    """
    Lấy bản tóm tắt kết quả Benchmark và hiệu chuẩn mới nhất:
    Tương quan Pearson, Spearman, MAE, RMSE, PER, WER, ECE và phân tầng theo trình độ.
    """
    baseline = BenchmarkRunner.get_latest_baseline()
    if baseline:
        return {
            "status": "success",
            "source": "latest_run",
            "report": baseline,
            "calibrated_config": PronunciationCalibrator.get_config().model_dump()
        }
    
    # Nếu chưa chạy, thực thi benchmark ngay
    res = BenchmarkRunner.run_benchmark(save_history=True)
    return {
        "status": "success",
        "source": "new_run",
        "report": res.report.model_dump(),
        "metadata": res.metadata.model_dump(),
        "calibrated_config": PronunciationCalibrator.get_config().model_dump()
    }

@router.post("/run")
async def execute_benchmark():
    """
    Thực thi toàn bộ Benchmark Test Suite trên Dataset và kiểm tra hồi quy (Regression Test).
    """
    try:
        result = BenchmarkRunner.run_benchmark(save_history=True)
        return {
            "status": "success",
            "metadata": result.metadata.model_dump(),
            "report": result.report.model_dump(),
            "sample_results_count": len(result.individual_results)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi thực thi benchmark: {str(e)}")

@router.get("/samples")
async def list_benchmark_samples():
    """
    Lấy danh sách các mẫu trong Benchmark Dataset kèm thông tin phân tầng.
    """
    mgr = BenchmarkDatasetManager()
    samples = mgr.get_all_samples()
    return {
        "total_samples": len(samples),
        "samples": [
            {
                "audio_id": s.audio_id,
                "reference_text": s.reference_text,
                "speaker_level": s.speaker_level,
                "recording_condition": s.recording_condition,
                "cohort": s.cohort,
                "human_consensus_score": s.human_consensus_score,
                "ratings_count": len(s.human_ratings),
                "expected_errors": s.expected_errors
            }
            for s in samples
        ]
    }

@router.post("/record")
async def add_benchmark_record(
    audio_file: UploadFile = File(...),
    reference_text: str = Form(...),
    reference_kana: str = Form(...),
    reference_phonemes: str = Form(...),
    speaker_id: str = Form(...),
    speaker_level: str = Form(...), # "beginner_N5", "beginner_N4", "intermediate_N3", "advanced_N2", "native"
    speaking_rate_category: str = Form("normal"),
    recording_condition: str = Form("studio_clean"),
    cohort: str = Form("group_A_good"),
    expected_errors: Optional[str] = Form(None) # JSON string list
):
    """
    Cho phép người quản trị nhập thêm file audio thực tế của học viên vào Benchmark Dataset.
    """
    if not audio_file:
        raise HTTPException(status_code=400, detail="Thiếu file audio")

    data_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "data", "benchmark", "audio"
    )
    os.makedirs(data_dir, exist_ok=True)
    ext = os.path.splitext(audio_file.filename or "")[1] or ".wav"
    audio_id = f"BM-{uuid.uuid4().hex[:8].upper()}"
    saved_path = os.path.join(data_dir, f"{audio_id}{ext}")

    content = await audio_file.read()
    with open(saved_path, "wb") as f:
        f.write(content)

    err_list = []
    if expected_errors:
        import json
        try:
            err_list = json.loads(expected_errors)
        except Exception:
            err_list = [e.strip() for e in expected_errors.split(",") if e.strip()]

    mgr = BenchmarkDatasetManager()
    sample = mgr.add_sample(
        audio_path=saved_path,
        reference_text=reference_text,
        reference_kana=reference_kana,
        reference_phonemes=reference_phonemes,
        speaker_id=speaker_id,
        speaker_level=speaker_level,
        speaking_rate_category=speaking_rate_category,
        recording_condition=recording_condition,
        cohort=cohort,
        expected_errors=err_list,
        audio_id=audio_id
    )

    return {
        "status": "success",
        "message": "Đã thêm mẫu vào Benchmark Dataset",
        "sample": sample.model_dump()
    }

@router.post("/annotate")
async def add_expert_annotation(req: ExpertAnnotationRequest):
    """
    Quy trình cho người có chuyên môn tiếng Nhật đánh giá độc lập cho bản ghi.
    Tự động cập nhật lại Human Consensus Score (Ground Truth).
    """
    mgr = BenchmarkDatasetManager()
    updated_sample = mgr.add_expert_annotation(
        audio_id=req.audio_id,
        expert_id=req.expert_id,
        overall_score=req.overall_score,
        accuracy_score=req.accuracy_score,
        fluency_score=req.fluency_score,
        prosody_score=req.prosody_score,
        detected_errors=req.detected_errors,
        word_scores=req.word_scores,
        notes=req.notes
    )

    if not updated_sample:
        raise HTTPException(status_code=404, detail="Không tìm thấy audio_id trong dataset")

    return {
        "status": "success",
        "audio_id": updated_sample.audio_id,
        "new_consensus_score": updated_sample.human_consensus_score,
        "total_ratings": len(updated_sample.human_ratings)
    }

@router.get("/history")
async def get_regression_history():
    """
    Lấy lịch sử các lần chạy Benchmark và trạng thái cảnh báo hồi quy chất lượng.
    """
    history_file = BenchmarkRunner.HISTORY_FILE
    if not os.path.exists(history_file):
        return {"history": []}
    import json
    with open(history_file, "r", encoding="utf-8") as f:
        history = json.load(f)
    return {"history": history}
