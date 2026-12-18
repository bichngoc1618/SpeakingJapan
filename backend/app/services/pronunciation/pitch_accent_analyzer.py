import os
import math
import numpy as np
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
import parselmouth

from .mora_parser import MoraParser, MoraItem, WordMoraContext
from .duration_analyzer import MoraAnalysisItem

class MoraPitchPoint(BaseModel):
    mora: str
    index: int
    mean_f0_hz: Optional[float] = None
    relative_semitones: Optional[float] = None
    expected_pitch: str  # "L" or "H"
    observed_pitch: str  # "L" or "H" or "U" (unvoiced)
    is_match: bool

class PitchAccentResult(BaseModel):
    available: bool = True
    score: Optional[int] = None
    accentType: Optional[str] = None
    targetPattern: Optional[str] = None
    observedPattern: Optional[str] = None
    accentNucleus: Optional[int] = None
    observedPitchDropMora: Optional[int] = None
    speakerMedianF0_Hz: Optional[float] = None
    confidence: float = 0.0
    moraPitches: List[MoraPitchPoint] = []
    issues: List[str] = []

class PitchAccentAnalyzer:
    """
    Japanese Pitch Accent Analyzer.
    - Extracts F0 fundamental frequency contour using Praat/Parselmouth.
    - Speaker-normalized: Pitch is converted to relative semitones against speaker's median F0,
      ensuring fair, accurate evaluation across male, female, and child speakers.
    - References standard Tokyo Pitch Accent dictionary from Open JTalk.
    - Detects accent nucleus pitch drops and identifies pitch contour issues.
    - Follows Master Prompt: sets available=False / score=null if F0 is unreliable.
    """

    @classmethod
    def analyze(
        cls,
        wav_path: str,
        reference_text: str,
        words_mora_context: List[WordMoraContext],
        aligned_morae: List[MoraAnalysisItem]
    ) -> PitchAccentResult:
        """
        Analyze pitch accent contour against theoretical target dictionary.
        """
        if not os.path.exists(wav_path) or not aligned_morae:
            return PitchAccentResult(
                available=False,
                score=None,
                issues=["Không có file âm thanh hoặc không tìm thấy dữ liệu mora."]
            )

        # Step 1: Extract F0 using Praat Pitch algorithm
        try:
            sound = parselmouth.Sound(wav_path)
            # 75Hz - 500Hz covers male (80-160Hz) and female/child (180-450Hz)
            pitch = sound.to_pitch(time_step=0.01, pitch_floor=75.0, pitch_ceiling=500.0)
            num_frames = pitch.get_number_of_frames()
        except Exception as e:
            return PitchAccentResult(
                available=False,
                score=None,
                issues=[f"Lỗi trích xuất F0 qua Parselmouth: {str(e)}"]
            )

        if num_frames == 0:
            return PitchAccentResult(
                available=False,
                score=None,
                issues=["Không trích xuất được khung cao độ F0 từ file ghi âm."]
            )

        # Collect global voiced F0 values to establish speaker baseline
        all_voiced_f0 = []
        for f in range(num_frames):
            t = pitch.get_time_from_frame_number(f + 1)
            val = pitch.get_value_at_time(t)
            if val is not None and not np.isnan(val) and val > 0:
                all_voiced_f0.append(val)

        voiced_ratio = len(all_voiced_f0) / float(num_frames)
        if len(all_voiced_f0) < 10 or voiced_ratio < 0.15:
            # Insufficient voiced frames (whispering, unvoiced, or heavy background noise)
            return PitchAccentResult(
                available=False,
                score=None,
                confidence=round(voiced_ratio, 2),
                issues=["Âm thanh có quá ít dữ liệu rung thanh quản (F0) hoặc nhiều tạp âm để đánh giá pitch accent tin cậy."]
            )

        speaker_median_f0 = float(np.median(all_voiced_f0))

        # Step 2: Measure F0 per mora
        mora_pitch_list: List[MoraPitchPoint] = []
        observed_f0_per_mora: List[Optional[float]] = []

        for m in aligned_morae:
            st = m.start
            et = m.end
            mid = (st + et) / 2.0

            # Sample F0 points in mora window [st, et]
            times = np.linspace(st, et, num=7)
            mora_f0_samples = []
            for t in times:
                v = pitch.get_value_at_time(t)
                if v is not None and not np.isnan(v) and v > 0:
                    mora_f0_samples.append(v)

            if mora_f0_samples:
                m_mean_f0 = float(np.median(mora_f0_samples))
                # Semitones relative to speaker's median: 12 * log2(F0 / F0_median)
                rel_semi = 12.0 * math.log2(m_mean_f0 / max(speaker_median_f0, 50.0))
            else:
                m_mean_f0 = None
                rel_semi = None

            observed_f0_per_mora.append(m_mean_f0)

            # Determine observed Pitch Level (L or H or U)
            # In Tokyo accent, Low (L) is noticeably below median, High (H) is around or above median
            if rel_semi is None:
                obs_pitch = "U"  # Unvoiced (e.g. sokuon or unvoiced vowel like 'shi', 'su')
            elif rel_semi >= -1.2:
                obs_pitch = "H"
            else:
                obs_pitch = "L"

            # Expected pitch from Open JTalk context
            # Find matching MoraItem in words_mora_context
            exp_pitch = "H"
            for w in words_mora_context:
                for wm in w.morae:
                    if wm.mora_index == m.index:
                        exp_pitch = wm.expected_pitch
                        break

            is_match = (obs_pitch == exp_pitch) if obs_pitch != "U" else True

            mora_pitch_list.append(MoraPitchPoint(
                mora=m.mora,
                index=m.index,
                mean_f0_hz=round(m_mean_f0, 1) if m_mean_f0 else None,
                relative_semitones=round(rel_semi, 2) if rel_semi is not None else None,
                expected_pitch=exp_pitch,
                observed_pitch=obs_pitch,
                is_match=is_match
            ))

        # Step 3: Identify Primary Accent Type & Pitch Drop Location
        # Determine main word accent info
        accent_type = "Heiban"
        target_nucleus = 0
        if words_mora_context:
            primary_word = words_mora_context[0]
            target_nucleus = primary_word.accent_nucleus
            m_count = primary_word.mora_count
            if target_nucleus == 0:
                accent_type = "Heiban (Type 0 / 平板)"
            elif target_nucleus == 1:
                accent_type = "Atamadaka (Type 1 / 頭高)"
            elif target_nucleus >= m_count:
                accent_type = f"Odaka (Type {target_nucleus} / 尾高)"
            else:
                accent_type = f"Nakadaka (Type {target_nucleus} / 中高)"

        # Detect observed Pitch Drop (drop >= 2.0 semitones between voiced morae)
        observed_drop_mora = None
        max_drop_semi = 0.0

        for i in range(len(observed_f0_per_mora) - 1):
            f0_curr = observed_f0_per_mora[i]
            f0_next = observed_f0_per_mora[i + 1]
            if f0_curr and f0_next:
                drop_semi = 12.0 * math.log2(f0_curr / f0_next)
                if drop_semi >= 2.0 and drop_semi > max_drop_semi:
                    max_drop_semi = drop_semi
                    observed_drop_mora = i + 1  # 1-based index

        # Construct Pattern Strings
        target_pat = "-".join([mp.expected_pitch for mp in mora_pitch_list])
        obs_pat = "-".join([mp.observed_pitch for mp in mora_pitch_list])

        # Step 4: Pedagogical Pitch Issues Diagnosis
        issues = []
        matches_count = sum(1 for mp in mora_pitch_list if mp.is_match)
        voiced_morae_count = sum(1 for mp in mora_pitch_list if mp.observed_pitch != "U")
        base_match_ratio = matches_count / max(1, len(mora_pitch_list))

        # Issue 1: Missing pitch drop on accented word
        if target_nucleus > 0 and (observed_drop_mora is None or observed_drop_mora != target_nucleus):
            if observed_drop_mora is None:
                issues.append(
                    f"Từ này thuộc mẫu có trọng âm ({accent_type}), cần hạ giọng rõ rệt sau phách {target_nucleus}, nhưng cao độ của bạn bị bằng phẳng."
                )
            else:
                issues.append(
                    f"Vị trí hạ giọng chưa chuẩn: hạ sau phách {observed_drop_mora} thay vì phách {target_nucleus} theo chuẩn Tokyo."
                )

        # Issue 2: Unwanted pitch drop on Heiban word
        if target_nucleus == 0 and observed_drop_mora is not None and max_drop_semi >= 3.0:
            issues.append(
                f"Từ này là mẫu Heiban (ngữ điệu phẳng), không nên hạ giọng đột ngột sau phách {observed_drop_mora}."
            )

        # Issue 3: 1st mora raised wrongly on Heiban
        if target_nucleus == 0 and len(mora_pitch_list) >= 2:
            m1 = mora_pitch_list[0]
            m2 = mora_pitch_list[1]
            if m1.observed_pitch == "H" and m2.observed_pitch == "L":
                issues.append(
                    "Quy tắc Heiban: mora đầu tiên thường ở tông thấp (L) rồi mới đi lên tông cao (H) ở mora thứ hai."
                )

        # Step 5: Calculate Pitch Score
        # Weighting: 60% mora-by-mora pitch level alignment + 40% correct pitch drop nucleus
        nucleus_score = 100
        if target_nucleus > 0:
            if observed_drop_mora == target_nucleus:
                nucleus_score = 100
            elif observed_drop_mora is not None and abs(observed_drop_mora - target_nucleus) == 1:
                nucleus_score = 70
            else:
                nucleus_score = 45
        else:
            # Heiban: bonus for maintaining flat plateau without severe fall
            if observed_drop_mora is None or max_drop_semi < 2.5:
                nucleus_score = 100
            else:
                nucleus_score = 65

        pitch_score = int(round(base_match_ratio * 60.0 + (nucleus_score / 100.0) * 40.0))
        pitch_score = max(35, min(100, pitch_score))
        confidence = round(min(0.98, max(0.60, voiced_ratio + 0.1)), 2)

        return PitchAccentResult(
            available=True,
            score=pitch_score,
            accentType=accent_type,
            targetPattern=target_pat,
            observedPattern=obs_pat,
            accentNucleus=target_nucleus,
            observedPitchDropMora=observed_drop_mora,
            speakerMedianF0_Hz=round(speaker_median_f0, 1),
            confidence=confidence,
            moraPitches=mora_pitch_list,
            issues=issues
        )
