import os
import re
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
import pronunciada

class PhoneScore(BaseModel):
    phone: str
    ipa: str
    score: float  # 0 to 100
    start: Optional[float] = None
    end: Optional[float] = None
    length_expected: Optional[str] = None
    length_prob: Optional[float] = None
    status: str  # "correct" | "warning" | "error"

class SyllableScore(BaseModel):
    text: str  # Mora kana (e.g. コ, ン, ニ)
    start: Optional[float] = None
    end: Optional[float] = None

class ScoredWord(BaseModel):
    word: str
    score: float  # 0 to 100
    prob: float
    start: Optional[float] = None
    end: Optional[float] = None
    status: str  # "correct" | "warning" | "error"
    omitted: bool = False
    phones: List[PhoneScore] = []
    syllables: List[SyllableScore] = []

class ScorerResult(BaseModel):
    accuracy_score: float  # 0 to 100
    fluency_score: float   # 0 to 100
    prosodic_score: float  # 0 to 100
    completeness_score: float # 0 to 100
    raw_total_score: float # 0 to 100
    words: List[ScoredWord] = []
    warnings: List[str] = []

class PronunciationScorer:
    """
    PronunciationScorer based on Pronunciada (ZIPA model, ACL 2025).
    - Runs ONNX Runtime locally on CPU.
    - Evaluates sound-by-sound, phoneme-by-phoneme, mora-by-mora.
    - Measures vowel length ('short' vs 'long') and sokuon timing.
    """

    @classmethod
    def score(
        cls,
        audio_path_or_pcm: Any,
        reference_text: str,
        strictness: float = 0.5
    ) -> ScorerResult:
        """
        Evaluate Japanese speech audio against reference Japanese text.
        """
        # Clean Japanese punctuation for text front-end
        clean_text = re.sub(r"[「」『』【】（）()、。！？!?\s]", "", reference_text)
        if not clean_text:
            clean_text = reference_text.strip()

        try:
            res = pronunciada.score(
                audio_path_or_pcm,
                clean_text,
                lang="ja",
                strictness=strictness
            )
        except Exception as e:
            # If front-end had trouble with unusual characters, fallback to hiragana/katakana
            raise RuntimeError(f"Pronunciada scoring failed: {str(e)}")

        scores = res.scores or {}
        acc_raw = float(scores.get("accuracy", 0.0)) * 100.0
        flu_raw = float(scores.get("fluency", 0.0)) * 100.0
        pro_raw = float(scores.get("prosodic", 0.0)) * 100.0
        tot_raw = float(scores.get("total", 0.0)) * 100.0
        comp_raw = float(getattr(res, "completeness", 1.0)) * 100.0

        scored_words: List[ScoredWord] = []
        for w in (res.words or []):
            word_score = round(float(w.prob) * 100.0, 1)
            is_omitted = getattr(w, "omitted", False)

            if is_omitted or word_score < 45.0:
                word_status = "error"
            elif word_score < 75.0:
                word_status = "warning"
            else:
                word_status = "correct"

            phones_list: List[PhoneScore] = []
            for p in (w.phones or []):
                p_score = round(float(p.prob) * 100.0, 1)
                if p_score >= 75.0:
                    p_status = "correct"
                elif p_score >= 45.0:
                    p_status = "warning"
                else:
                    p_status = "error"

                phones_list.append(PhoneScore(
                    phone=p.ipa,
                    ipa=p.ipa,
                    score=p_score,
                    start=round(p.start, 2) if p.start is not None else None,
                    end=round(p.end, 2) if p.end is not None else None,
                    length_expected=p.length_expected,
                    length_prob=round(p.length_prob, 3) if p.length_prob is not None else None,
                    status=p_status
                ))

            syllables_list: List[SyllableScore] = []
            for syl in (w.syllables or []):
                syllables_list.append(SyllableScore(
                    text=syl.text,
                    start=round(syl.start, 2) if syl.start is not None else None,
                    end=round(syl.end, 2) if syl.end is not None else None
                ))

            scored_words.append(ScoredWord(
                word=w.text,
                score=word_score,
                prob=round(float(w.prob), 3),
                start=round(w.start, 2) if w.start is not None else None,
                end=round(w.end, 2) if w.end is not None else None,
                status=word_status,
                omitted=is_omitted,
                phones=phones_list,
                syllables=syllables_list
            ))

        warnings: List[str] = []
        if getattr(res, "warnings", None):
            warnings.extend([str(x) for x in res.warnings])

        return ScorerResult(
            accuracy_score=round(acc_raw, 1),
            fluency_score=round(flu_raw, 1),
            prosodic_score=round(pro_raw, 1),
            completeness_score=round(comp_raw, 1),
            raw_total_score=round(tot_raw, 1),
            words=scored_words,
            warnings=warnings
        )
