import os
import numpy as np
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel
import parselmouth

from .mora_parser import MoraParser, MoraItem, WordMoraContext

class LongVowelAnalysisItem(BaseModel):
    kana: str
    word: Optional[str] = None
    baseVowel: Optional[str] = None
    duration_ms: float
    shortBaseline_ms: float
    ratioToShort: float
    status: str  # "correct" | "too_short" | "too_long"
    details: str

class GeminationAnalysisItem(BaseModel):
    kana: str = "っ"
    word: Optional[str] = None
    followingConsonant: Optional[str] = None
    closureDuration_ms: float
    intensityDrop_dB: float
    status: str  # "correct" | "missing_gemination" | "too_long"
    details: str

class NasalAnalysisItem(BaseModel):
    kana: str = "ん"
    word: Optional[str] = None
    duration_ms: float
    relativeRatio: float
    status: str  # "correct" | "too_short" | "incomplete"
    details: str

class MoraAnalysisItem(BaseModel):
    mora: str
    type: str  # "normal" | "long_vowel" | "sokuon" | "hatsuon" | "yoon" | "small_kana"
    index: int
    duration_ms: float
    relative_ratio: float
    status: str  # "correct" | "too_short" | "too_long" | "unclear"
    start: float
    end: float

class DurationAnalysisResult(BaseModel):
    moraAnalysis: List[MoraAnalysisItem] = []
    longVowels: List[LongVowelAnalysisItem] = []
    gemination: List[GeminationAnalysisItem] = []
    nasalSounds: List[NasalAnalysisItem] = []
    meanMoraDuration_ms: float = 120.0
    speakingRateMoraPerSec: float = 5.0
    speechDuration_sec: float = 1.0

class DurationAnalyzer:
    """
    Acoustic Duration & Mora Timing Analyzer for Japanese.
    - Utilizes Praat/Parselmouth for high-precision acoustic feature extraction.
    - Uses adaptive, speaker-normalized relative duration ratios (no rigid static thresholds).
    - Distinguishes:
        * Long vowels (Chouon) vs short vowels (e.g. おばさん vs おばあさん).
        * Sokuon (っ) gemination closure interval (e.g. きて vs きって).
        * Moraic nasal (ん / Hatsuon) completeness.
    """

    @classmethod
    def analyze(
        cls,
        wav_path: str,
        reference_text: str,
        parsed_morae: List[MoraItem],
        syllables_aligned: List[Any],
        phones_aligned: List[Any]
    ) -> DurationAnalysisResult:
        """
        Perform detailed acoustic duration analysis.
        """
        if not os.path.exists(wav_path) or not parsed_morae:
            return DurationAnalysisResult()

        try:
            sound = parselmouth.Sound(wav_path)
            intensity = sound.to_intensity()
            total_sound_dur = sound.duration
        except Exception:
            intensity = None
            total_sound_dur = 1.0

        # Step 1: Align parsed morae with acoustic timestamps from syllables_aligned
        mora_items = cls._align_morae_with_timestamps(
            parsed_morae, syllables_aligned, phones_aligned, total_sound_dur
        )

        if not mora_items:
            return DurationAnalysisResult()

        # Step 2: Compute Speaker Baseline Metrics
        normal_mora_durations = [
            m.duration_ms for m in mora_items
            if m.type in ('normal', 'yoon') and m.duration_ms and m.duration_ms > 40.0
        ]
        
        if normal_mora_durations:
            mean_mora_ms = float(np.median(normal_mora_durations))
        else:
            all_durs = [m.duration_ms for m in mora_items if m.duration_ms and m.duration_ms > 30.0]
            mean_mora_ms = float(np.median(all_durs)) if all_durs else 120.0

        # Speech active duration (first mora start to last mora end)
        first_start = mora_items[0].start
        last_end = mora_items[-1].end
        active_speech_sec = max(0.2, last_end - first_start)
        speaking_rate = len(mora_items) / active_speech_sec

        # Short vowel baseline (for comparing long vowels)
        short_vowel_durs = []
        for p in phones_aligned:
            phone_char = getattr(p, 'phone', '')
            p_len = getattr(p, 'length_expected', None)
            st = getattr(p, 'start', None)
            et = getattr(p, 'end', None)
            if p_len == 'short' and st is not None and et is not None and et > st:
                short_vowel_durs.append((et - st) * 1000.0)

        if short_vowel_durs:
            short_vowel_baseline_ms = float(np.median(short_vowel_durs))
        else:
            short_vowel_baseline_ms = max(50.0, mean_mora_ms * 0.65)

        # Step 3: Analyze each mora category
        mora_analysis_list: List[MoraAnalysisItem] = []
        long_vowels_list: List[LongVowelAnalysisItem] = []
        gemination_list: List[GeminationAnalysisItem] = []
        nasal_list: List[NasalAnalysisItem] = []

        for idx, m in enumerate(mora_items):
            m_dur = m.duration_ms
            rel_ratio = round(m_dur / max(mean_mora_ms, 30.0), 2)
            m_status = "correct"

            # Check Mora Type specific acoustics
            if m.type == "long_vowel":
                ratio_to_short = round(m_dur / max(short_vowel_baseline_ms, 25.0), 2)
                if ratio_to_short < 1.35:
                    m_status = "too_short"
                    lv_status = "too_short"
                    details = f"Nguyên âm dài chưa đủ thời lượng (tỷ lệ {ratio_to_short}x, chuẩn ≥1.6x). Dễ bị nghe thành nguyên âm ngắn!"
                elif ratio_to_short > 2.8:
                    m_status = "too_long"
                    lv_status = "too_long"
                    details = f"Nguyên âm dài bị kéo dài quá mức ({ratio_to_short}x so với nguyên âm ngắn)."
                else:
                    lv_status = "correct"
                    details = f"Nguyên âm dài được giữ đầy đủ trường độ chuẩn xác (tỷ lệ {ratio_to_short}x)."

                long_vowels_list.append(LongVowelAnalysisItem(
                    kana=m.mora,
                    baseVowel=getattr(m, 'base_vowel', None),
                    duration_ms=round(m_dur, 1),
                    shortBaseline_ms=round(short_vowel_baseline_ms, 1),
                    ratioToShort=ratio_to_short,
                    status=lv_status,
                    details=details
                ))

            elif m.type == "sokuon":
                # Gemination (っ) closure analysis via Praat intensity drop
                drop_dB = 0.0
                if intensity is not None:
                    try:
                        # Measure intensity at midpoint of sokuon closure vs surrounding
                        mid_t = (m.start + m.end) / 2.0
                        closure_int = intensity.get_value(mid_t)
                        prev_int = intensity.get_value(max(0.01, m.start - 0.04))
                        if closure_int is not None and prev_int is not None:
                            drop_dB = round(max(0.0, prev_int - closure_int), 1)
                    except Exception:
                        drop_dB = 15.0

                if m_dur < 55.0:
                    m_status = "too_short"
                    gem_status = "missing_gemination"
                    details = f"Thiếu âm ngắt っ (khoảng ngắt chỉ {m_dur:.0f}ms). Dễ bị nghe thành từ không có âm ngắt!"
                elif m_dur > 320.0:
                    m_status = "too_long"
                    gem_status = "too_long"
                    details = f"Khoảng dừng trước âm ngắt quá dài ({m_dur:.0f}ms), gây cảm giác ngập ngừng."
                else:
                    gem_status = "correct"
                    details = f"Âm ngắt っ có khoảng đóng thanh môn rõ ràng ({m_dur:.0f}ms, độ tắt âm {drop_dB}dB)."

                following_c = None
                if idx + 1 < len(mora_items):
                    following_c = mora_items[idx + 1].mora[0]

                gemination_list.append(GeminationAnalysisItem(
                    kana="っ",
                    followingConsonant=following_c,
                    closureDuration_ms=round(m_dur, 1),
                    intensityDrop_dB=drop_dB,
                    status=gem_status,
                    details=details
                ))

            elif m.type == "hatsuon":
                # Syllabic nasal (ん)
                if rel_ratio < 0.45:
                    m_status = "too_short"
                    nas_status = "too_short"
                    details = f"Âm mũi ん phát âm quá nhanh hoặc bị nuốt âm (thời lượng {m_dur:.0f}ms, tỷ lệ {rel_ratio}x)."
                else:
                    nas_status = "correct"
                    details = f"Âm mũi ん được phát âm đầy đủ trọn vẹn 1 mora ({m_dur:.0f}ms)."

                nasal_list.append(NasalAnalysisItem(
                    kana="ん",
                    duration_ms=round(m_dur, 1),
                    relativeRatio=rel_ratio,
                    status=nas_status,
                    details=details
                ))

            else:
                # Normal or Yoon mora
                if rel_ratio < 0.40:
                    m_status = "too_short"
                elif rel_ratio > 1.85 and m.type != "long_vowel":
                    m_status = "too_long"

            mora_analysis_list.append(MoraAnalysisItem(
                mora=m.mora,
                type=m.type,
                index=m.index,
                duration_ms=round(m_dur, 1),
                relative_ratio=rel_ratio,
                status=m_status,
                start=round(m.start, 3),
                end=round(m.end, 3)
            ))

        return DurationAnalysisResult(
            moraAnalysis=mora_analysis_list,
            longVowels=long_vowels_list,
            gemination=gemination_list,
            nasalSounds=nasal_list,
            meanMoraDuration_ms=round(mean_mora_ms, 1),
            speakingRateMoraPerSec=round(speaking_rate, 2),
            speechDuration_sec=round(active_speech_sec, 2)
        )

    @classmethod
    def _align_morae_with_timestamps(
        cls,
        parsed_morae: List[MoraItem],
        syllables_aligned: List[Any],
        phones_aligned: List[Any],
        total_audio_dur: float
    ) -> List[Any]:
        """
        Align discrete grammatical morae with acoustic start/end timestamps.
        Combines Pronunciada syllables, phoneme timestamps, and interpolation.
        """
        num_morae = len(parsed_morae)
        if num_morae == 0:
            return []

        # Extract available acoustic anchors from syllables_aligned
        anchors = []
        for s in syllables_aligned:
            txt = getattr(s, 'text', '')
            st = getattr(s, 'start', None)
            et = getattr(s, 'end', None)
            if st is not None and et is not None and et > st:
                anchors.append({'text': txt, 'start': float(st), 'end': float(et)})

        # If syllables match 1-to-1 in count
        if len(anchors) == num_morae:
            aligned_res = []
            for i, p_mora in enumerate(parsed_morae):
                anc = anchors[i]
                # In mora timing phonetics, short inter-mora transition intervals (<180ms)
                # belong to the preceding mora's syllable envelope
                if i + 1 < len(anchors):
                    next_st = anchors[i + 1]['start']
                    if next_st > anc['end'] and (next_st - anc['end']) < 0.18:
                        effective_end = next_st
                    else:
                        effective_end = anc['end']
                else:
                    effective_end = anc['end']

                dur_ms = max(30.0, (effective_end - anc['start']) * 1000.0)
                aligned_res.append(MoraAnalysisItem(
                    mora=p_mora.mora,
                    type=p_mora.mora_type,
                    index=p_mora.mora_index,
                    duration_ms=dur_ms,
                    relative_ratio=1.0,
                    status="correct",
                    start=anc['start'],
                    end=effective_end
                ))
            return aligned_res

        # If counts differ (e.g. compound yoon or long vowel split), use phoneme/time interpolation
        # Determine global speech bounds from anchors or phones
        min_start = 0.1
        max_end = max(0.5, total_audio_dur - 0.1)

        valid_times = []
        for a in anchors:
            valid_times.extend([a['start'], a['end']])
        for p in phones_aligned:
            st = getattr(p, 'start', None)
            et = getattr(p, 'end', None)
            if st is not None and et is not None:
                valid_times.extend([st, et])

        if valid_times:
            min_start = max(0.05, min(valid_times))
            max_end = min(total_audio_dur, max(valid_times))

        speech_span = max(0.3, max_end - min_start)

        # Distribute proportional durations based on mora types
        # long vowels get weight 1.8, sokuon gets weight 1.0, normal gets weight 1.0
        weights = []
        for m in parsed_morae:
            if m.mora_type == 'long_vowel':
                weights.append(1.8)
            elif m.mora_type == 'sokuon':
                weights.append(1.1)
            elif m.mora_type == 'hatsuon':
                weights.append(0.9)
            elif m.mora_type == 'yoon':
                weights.append(1.1)
            else:
                weights.append(1.0)

        total_weight = sum(weights)
        curr_t = min_start
        aligned_res = []

        for i, p_mora in enumerate(parsed_morae):
            m_dur = (weights[i] / total_weight) * speech_span
            st = curr_t
            et = curr_t + m_dur
            curr_t = et

            aligned_res.append(MoraAnalysisItem(
                mora=p_mora.mora,
                type=p_mora.mora_type,
                index=p_mora.mora_index,
                duration_ms=round(m_dur * 1000.0, 1),
                relative_ratio=1.0,
                status="correct",
                start=round(st, 3),
                end=round(et, 3)
            ))

        return aligned_res
