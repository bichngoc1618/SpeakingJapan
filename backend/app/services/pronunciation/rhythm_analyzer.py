import numpy as np
from typing import List, Dict, Any, Optional
from pydantic import BaseModel

from .duration_analyzer import MoraAnalysisItem

class RhythmResult(BaseModel):
    score: Optional[int] = None
    speakingRateMoraPerSec: float = 0.0
    nPVI: float = 0.0
    isochronyStatus: str = "good"  # "good" | "moderate" | "irregular"
    speechDuration_sec: float = 0.0
    pauseRatio: float = 0.0
    confidence: float = 0.0
    issues: List[str] = []

class RhythmAnalyzer:
    """
    Japanese Rhythm & Mora Timing Analyzer.
    - Evaluates Mora-timed isochrony using Normalized Pairwise Variability Index (nPVI).
    - Measures speaking rate in morae per second.
    - Follows Master Prompt: does NOT penalize learners for speaking slowly;
      evaluates evenness, flow, and natural pauses.
    """

    @classmethod
    def analyze(
        cls,
        aligned_morae: List[MoraAnalysisItem],
        total_audio_duration_sec: float,
        max_pause_sec: float = 0.0
    ) -> RhythmResult:
        if not aligned_morae or len(aligned_morae) < 2:
            return RhythmResult(
                score=80,
                speakingRateMoraPerSec=4.0,
                nPVI=40.0,
                isochronyStatus="good",
                confidence=0.5,
                issues=[]
            )

        # Step 1: Compute Mora Durations
        durations = [m.duration_ms for m in aligned_morae if m.duration_ms > 0]
        m = len(durations)

        if m < 2:
            return RhythmResult(score=80, confidence=0.5)

        # Step 2: Compute nPVI (Normalized Pairwise Variability Index)
        # nPVI = (100 / (m - 1)) * sum( |d_k - d_{k+1}| / ((d_k + d_{k+1}) / 2) )
        npvi_sum = 0.0
        for k in range(m - 1):
            d1 = durations[k]
            d2 = durations[k + 1]
            avg = (d1 + d2) / 2.0
            if avg > 1e-4:
                npvi_sum += abs(d1 - d2) / avg

        npvi = (100.0 / (m - 1)) * npvi_sum

        # Step 3: Speaking Rate (morae / active speech time)
        first_st = aligned_morae[0].start
        last_et = aligned_morae[-1].end
        active_speech_sec = max(0.2, last_et - first_st)
        speaking_rate = len(aligned_morae) / active_speech_sec

        pause_ratio = max(0.0, min(1.0, 1.0 - (active_speech_sec / max(0.2, total_audio_duration_sec))))

        # Step 4: Isochrony Classification & Issues Diagnosis
        issues = []
        if npvi <= 55.0:
            isochrony_status = "good"
        elif npvi <= 72.0:
            isochrony_status = "moderate"
            issues.append(
                f"Độ dài giữa các phách mora có sự chênh lệch (chỉ số nPVI={npvi:.1f}, chuẩn ≤55). Hãy cố gắng giữ nhịp đều đặn hơn."
            )
        else:
            isochrony_status = "irregular"
            issues.append(
                f"Nhịp điệu mora chưa đều (nPVI={npvi:.1f} quá cao). Tiếng Nhật là ngôn ngữ nhịp mora đều nhau, tránh nhấn nhá kiểu trọng âm tiếng Anh hay tiếng Việt."
            )

        # Speaking rate pedagogical guidance (DO NOT penalize slow speakers!)
        if speaking_rate < 2.5:
            # Encouragement for slow learners, no point penalty!
            pass
        elif speaking_rate > 8.0:
            issues.append(
                f"Tốc độ phát âm hơi nhanh ({speaking_rate:.1f} mora/s), dễ dẫn đến tình trạng nuốt âm hoặc thiếu âm ngắt/trường âm."
            )

        if max_pause_sec > 1.8:
            issues.append(
                f"Có khoảng ngắt quãng dài ({max_pause_sec:.1f}s) giữa các từ làm giảm độ liền mạch của câu."
            )

        # Step 5: Scoring (Independent of slow speed)
        # Perfect nPVI is around 30-50 for Japanese
        npvi_score = 100
        if npvi > 50.0:
            npvi_score = max(50, 100 - int((npvi - 50.0) * 1.5))

        continuity_penalty = int(min(25, max_pause_sec * 8.0)) if max_pause_sec > 1.2 else 0
        rhythm_score = max(40, min(100, npvi_score - continuity_penalty))

        confidence = round(min(0.96, max(0.70, len(aligned_morae) * 0.1)), 2)

        return RhythmResult(
            score=rhythm_score,
            speakingRateMoraPerSec=round(speaking_rate, 2),
            nPVI=round(npvi, 1),
            isochronyStatus=isochrony_status,
            speechDuration_sec=round(active_speech_sec, 2),
            pauseRatio=round(pause_ratio, 2),
            confidence=confidence,
            issues=issues
        )
