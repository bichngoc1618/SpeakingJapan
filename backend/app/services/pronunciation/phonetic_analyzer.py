from typing import List, Dict, Any, Optional
from pydantic import BaseModel

from .mora_parser import MoraParser, MoraItem, WordMoraContext
from .duration_analyzer import (
    DurationAnalyzer, DurationAnalysisResult,
    MoraAnalysisItem, LongVowelAnalysisItem,
    GeminationAnalysisItem, NasalAnalysisItem
)
from .pitch_accent_analyzer import PitchAccentAnalyzer, PitchAccentResult, MoraPitchPoint
from .rhythm_analyzer import RhythmAnalyzer, RhythmResult
from .phoneme_analyzer import PhonemeAnalyzer, PhonemeAnalysisResult, DetailedPhoneAssessment

class PitchAccentOutput(BaseModel):
    available: bool = False
    score: Optional[int] = None
    accentType: Optional[str] = None
    targetPattern: Optional[str] = None
    observedPattern: Optional[str] = None
    confidence: float = 0.0
    issues: List[str] = []

class RhythmOutput(BaseModel):
    score: Optional[int] = None
    speakingRateMoraPerSec: float = 0.0
    nPVI: float = 0.0
    isochronyStatus: str = "good"
    confidence: float = 0.0
    issues: List[str] = []

class PhoneticAnalysisPackage(BaseModel):
    phonemes: List[DetailedPhoneAssessment] = []
    moraAnalysis: List[MoraAnalysisItem] = []
    longVowels: List[LongVowelAnalysisItem] = []
    gemination: List[GeminationAnalysisItem] = []
    nasalSounds: List[NasalAnalysisItem] = []
    pitchAccent: PitchAccentOutput
    rhythm: RhythmOutput

class JapanesePhoneticAnalyzer:
    """
    Central Coordinator for Japanese Phonetic, Mora, Duration, Pitch Accent, and Rhythm Analysis.
    Combines:
    - MoraParser: Discrete mora structure, contract sounds, small kana, sokuon.
    - DurationAnalyzer: Relative duration analysis (Chouon, Sokuon, Hatsuon) via Praat/Parselmouth.
    - PitchAccentAnalyzer: Tokyo F0 contour extraction, semitone normalization, and accent nucleus matching.
    - RhythmAnalyzer: nPVI isochrony and mora/sec speaking rate.
    - PhonemeAnalyzer: Japanese Phoneme Inventory error diagnostic.
    """

    @classmethod
    def analyze(
        cls,
        wav_path: str,
        reference_text: str,
        syllables_aligned: List[Any],
        phones_aligned: List[Any],
        total_audio_duration_sec: float = 1.0,
        max_pause_sec: float = 0.0
    ) -> PhoneticAnalysisPackage:
        # 1. Parse linguistic Mora structure from reference text
        words_ctx = MoraParser.parse_sentence(reference_text)
        all_morae = MoraParser.get_all_morae(reference_text)

        # 2. Acoustic Duration & Mora Analysis
        dur_res = DurationAnalyzer.analyze(
            wav_path=wav_path,
            reference_text=reference_text,
            parsed_morae=all_morae,
            syllables_aligned=syllables_aligned,
            phones_aligned=phones_aligned
        )

        # 3. Tokyo Pitch Accent F0 Contour Analysis
        pa_res = PitchAccentAnalyzer.analyze(
            wav_path=wav_path,
            reference_text=reference_text,
            words_mora_context=words_ctx,
            aligned_morae=dur_res.moraAnalysis
        )

        # 4. Rhythm & nPVI Mora Isochrony Analysis
        rhy_res = RhythmAnalyzer.analyze(
            aligned_morae=dur_res.moraAnalysis,
            total_audio_duration_sec=total_audio_duration_sec,
            max_pause_sec=max_pause_sec
        )

        # 5. Japanese Phoneme Inventory Analysis
        ph_res = PhonemeAnalyzer.analyze(phones_aligned)

        # Format pitch accent output
        pitch_output = PitchAccentOutput(
            available=pa_res.available,
            score=pa_res.score,
            accentType=pa_res.accentType,
            targetPattern=pa_res.targetPattern,
            observedPattern=pa_res.observedPattern,
            confidence=pa_res.confidence,
            issues=pa_res.issues
        )

        # Format rhythm output
        rhythm_output = RhythmOutput(
            score=rhy_res.score,
            speakingRateMoraPerSec=rhy_res.speakingRateMoraPerSec,
            nPVI=rhy_res.nPVI,
            isochronyStatus=rhy_res.isochronyStatus,
            confidence=rhy_res.confidence,
            issues=rhy_res.issues
        )

        return PhoneticAnalysisPackage(
            phonemes=ph_res.phonemes,
            moraAnalysis=dur_res.moraAnalysis,
            longVowels=dur_res.longVowels,
            gemination=dur_res.gemination,
            nasalSounds=dur_res.nasalSounds,
            pitchAccent=pitch_output,
            rhythm=rhythm_output
        )
