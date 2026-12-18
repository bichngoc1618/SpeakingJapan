import re
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel
from sudachipy import dictionary, tokenizer
from .speech_recognizer import SpeechRecognitionResult
from .pronunciation_scorer import ScorerResult, ScoredWord, PhoneScore

# Romaji mapping
KANA_TO_ROMAJI = {
    'あ': 'a', 'い': 'i', 'う': 'u', 'え': 'e', 'お': 'o',
    'か': 'ka', 'き': 'ki', 'く': 'ku', 'け': 'ke', 'こ': 'ko',
    'さ': 'sa', 'し': 'shi', 'す': 'su', 'せ': 'se', 'そ': 'so',
    'た': 'ta', 'ち': 'chi', 'つ': 'tsu', 'て': 'te', 'と': 'to',
    'な': 'na', 'に': 'ni', 'ぬ': 'nu', 'ね': 'ne', 'の': 'no',
    'は': 'ha', 'ひ': 'hi', 'ふ': 'fu', 'へ': 'he', 'ほ': 'ho',
    'ま': 'ma', 'み': 'mi', 'む': 'mu', 'め': 'me', 'も': 'mo',
    'や': 'ya', 'ゆ': 'yu', 'よ': 'yo',
    'ら': 'ra', 'り': 'ri', 'る': 'ru', 'れ': 're', 'ろ': 'ro',
    'わ': 'wa', 'を': 'o', 'ん': 'n',
    'が': 'ga', 'ぎ': 'gi', 'ぐ': 'gu', 'げ': 'ge', 'ご': 'go',
    'ざ': 'za', 'じ': 'ji', 'ず': 'zu', 'ぜ': 'ze', 'ぞ': 'zo',
    'だ': 'da', 'ぢ': 'ji', 'づ': 'zu', 'で': 'de', 'ど': 'do',
    'ば': 'ba', 'び': 'bi', 'ぶ': 'bu', 'べ': 'be', 'ぼ': 'bo',
    'ぱ': 'pa', 'ぴ': 'pi', 'ぷ': 'pu', 'ぺ': 'pe', 'ぽ': 'po',
    'っ': '', 'ー': '-',
}

def kana_to_romaji(kana: str) -> str:
    res = []
    # Katakana to Hiragana conversion
    hiragana = ""
    for ch in kana:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            hiragana += chr(code - 0x60)
        else:
            hiragana += ch

    i = 0
    n = len(hiragana)
    while i < n:
        # Check compound (yoon)
        if i + 1 < n and hiragana[i + 1] in 'ゃゅょぁぃぅぇぉ':
            base = hiragana[i : i + 2]
            yoon_map = {
                'きゃ': 'kya', 'きゅ': 'kyu', 'きょ': 'kyo',
                'しゃ': 'sha', 'しゅ': 'shu', 'しょ': 'sho',
                'ちゃ': 'cha', 'ちゅ': 'chu', 'ちょ': 'cho',
                'にゃ': 'nya', 'にゅ': 'nyu', 'にょ': 'nyo',
                'ひゃ': 'hya', 'ひゅ': 'hyu', 'ひょ': 'hyo',
                'みゃ': 'mya', 'みゅ': 'myu', 'みょ': 'myo',
                'りゃ': 'rya', 'りゅ': 'ryu', 'りょ': 'ryo',
                'ぎゃ': 'gya', 'ぎゅ': 'gyu', 'ぎょ': 'gyo',
                'じゃ': 'ja', 'じゅ': 'ju', 'じょ': 'jo',
                'びゃ': 'bya', 'びゅ': 'byu', 'びょ': 'byo',
                'ぴゃ': 'pya', 'ぴゅ': 'pyu', 'ぴょ': 'pyo'
            }
            if base in yoon_map:
                res.append(yoon_map[base])
                i += 2
                continue
        ch = hiragana[i]
        res.append(KANA_TO_ROMAJI.get(ch, ch))
        i += 1
    return "".join(res)

def katakana_to_hiragana(text: str) -> str:
    if not text:
        return ""
    out = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)

class AlignedWord(BaseModel):
    word: str
    status: str  # "correct" | "warning" | "error" | "unconfident"
    score: Optional[float] = None # 0 to 100, None if uncertain
    expected_reading: str
    reading_kana: str
    start: Optional[float] = None
    end: Optional[float] = None
    omitted: bool = False
    has_acoustic_evidence: bool = True
    error_reason: Optional[str] = None
    recognized_text: Optional[str] = None
    phones: List[PhoneScore] = []

class AlignmentResult(BaseModel):
    reference_text: str
    recognized_text: str
    aligned_words: List[AlignedWord]
    missing_words: List[str]
    extra_words: List[str]
    matched_words_count: int
    total_target_words: int
    completeness_ratio: float
    asr_phonetic_similarity: float = 1.0

class TextAudioAligner:
    """
    TextAudioAligner cross-references the expected reference Japanese text
    with the recognized transcription (ASR) and phoneme scores (Pronunciada).
    """
    _tokenizer = None

    @classmethod
    def get_tokenizer(cls):
        if cls._tokenizer is None:
            cls._tokenizer = dictionary.Dictionary().create(mode=tokenizer.Tokenizer.SplitMode.C)
        return cls._tokenizer

    @classmethod
    def align(
        cls,
        reference_text: str,
        asr_result: SpeechRecognitionResult,
        scorer_result: ScorerResult
    ) -> AlignmentResult:
        tok = cls.get_tokenizer()
        morphemes = tok.tokenize(reference_text)

        target_tokens: List[Tuple[str, str, str]] = [] # (surface, reading_kana, reading_romaji)
        for m in morphemes:
            surface = m.surface().strip()
            # Skip pure punctuation
            if not surface or surface in "。、！？!?「」『』【】（）() \t\n":
                continue
            reading = m.reading_form()
            furigana = katakana_to_hiragana(reading)
            # Convert katakana reading to romaji
            romaji = kana_to_romaji(reading)
            target_tokens.append((surface, furigana, romaji))

        if not target_tokens:
            target_tokens = [(reference_text.strip(), reference_text.strip(), reference_text.strip())]

        # Sequential alignment of Pronunciada scored_words (prevents duplicate words like は/です overwriting each other)
        scored_words_list = list(scorer_result.words or [])
        used_scored_indices = set()

        def _match_scored_word(surface: str, reading: str, target_idx_hint: int) -> Optional[ScoredWord]:
            # 1. Positional exact / close index match first
            for idx, sw in enumerate(scored_words_list):
                if idx in used_scored_indices:
                    continue
                if sw.word == surface or sw.word == reading:
                    used_scored_indices.add(idx)
                    return sw
            # 2. Substring / overlap match in order (only multi-char or exact single-char when near same index)
            for idx, sw in enumerate(scored_words_list):
                if idx in used_scored_indices:
                    continue
                if len(surface) >= 2 and (surface in sw.word or sw.word in surface):
                    used_scored_indices.add(idx)
                    return sw
            return None

        def _normalize_phonetic_romaji(txt: str) -> str:
            # Handle common Japanese particle/reading variations (は/わ, へ/え, を/お) & normalize
            return txt.replace("ha", "wa").replace("wo", "o").replace("ou", "oo").replace("ei", "ee")

        clean_recognized = asr_result.clean_text
        # Convert recognized text to full romaji + word-level romaji tokens via SudachiPy
        rec_tokens_romaji: List[str] = []
        rec_romaji_parts: List[str] = []
        if clean_recognized:
            for rm in tok.tokenize(clean_recognized):
                r_surf = rm.surface().strip()
                if not r_surf or r_surf in "。、！？!?「」『』【】（）() \t\n":
                    continue
                r_roma = kana_to_romaji(rm.reading_form() or r_surf)
                rec_romaji_parts.append(r_roma)
                rec_tokens_romaji.append(_normalize_phonetic_romaji(r_roma))
        recognized_romaji = "".join(rec_romaji_parts)
        target_romaji_full = "".join(r for _, _, r in target_tokens)

        # Word-level sequence alignment between target tokens and recognized tokens via SequenceMatcher
        tgt_norm_tokens = [_normalize_phonetic_romaji(r) for _, _, r in target_tokens]
        asr_matched_positions = set()
        if tgt_norm_tokens and rec_tokens_romaji:
            from difflib import SequenceMatcher
            sm = SequenceMatcher(None, tgt_norm_tokens, rec_tokens_romaji)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    for k in range(i1, i2):
                        asr_matched_positions.add(k)
                elif tag == "replace" and (i2 - i1) == 1 and (j2 - j1) == 1:
                    sim_tok = SequenceMatcher(None, tgt_norm_tokens[i1], rec_tokens_romaji[j1]).ratio()
                    if sim_tok >= 0.65:
                        asr_matched_positions.add(i1)

        # Sequence similarity (0.0 to 1.0) on phonetic romaji
        if target_romaji_full and recognized_romaji:
            from difflib import SequenceMatcher
            norm_tgt_full = _normalize_phonetic_romaji(target_romaji_full)
            norm_rec_full = _normalize_phonetic_romaji(recognized_romaji)
            asr_phonetic_similarity = round(
                max(
                    SequenceMatcher(None, target_romaji_full, recognized_romaji).ratio(),
                    SequenceMatcher(None, norm_tgt_full, norm_rec_full).ratio(),
                ),
                3,
            )
        elif not clean_recognized:
            asr_phonetic_similarity = 0.0
        else:
            asr_phonetic_similarity = 0.0

        aligned_words: List[AlignedWord] = []
        missing_words: List[str] = []
        matched_count = 0

        for idx_tok, (surface, reading, romaji) in enumerate(target_tokens):
            # Ordered ASR word match OR unambiguous surface/reading containment
            has_asr_text = bool(clean_recognized)
            is_in_asr = (
                (idx_tok in asr_matched_positions)
                or (surface in clean_recognized and (len(surface) >= 2 or not has_asr_text))
                or (reading in clean_recognized and len(reading) >= 2)
                or (bool(romaji) and len(romaji) >= 3 and romaji in recognized_romaji)
            )

            sw = _match_scored_word(surface, reading, idx_tok)

            if sw is not None:
                score: Optional[float] = sw.score
                status = sw.status
                phones = sw.phones
                start = sw.start
                end = sw.end
                omitted = sw.omitted
                has_acoustic = True
                error_reason: Optional[str] = None

                if omitted:
                    error_reason = "Bỏ sót hoặc đọc quá nhỏ từ này."
                elif status in ("warning", "error"):
                    long_err = next((p for p in phones if p.length_expected == "long" and p.length_prob is not None and p.length_prob < 0.55), None)
                    weak_phone = next((p for p in phones if p.score < 55.0), None)
                    if long_err:
                        error_reason = "Chưa kéo dài đủ nguyên âm (trường âm)."
                    elif "っ" in surface and sw.score < 70.0:
                        error_reason = "Chưa ngắt rõ nhịp âm ngắt 「っ」."
                    elif weak_phone:
                        error_reason = f"Âm /{weak_phone.ipa}/ phát âm chưa rõ."
                    else:
                        error_reason = "Phát âm chưa thật rõ, hãy nghe mẫu và đọc chậm lại."
            else:
                phones = []
                start = None
                end = None
                has_acoustic = False
                # Do NOT fabricate a high score from ASR text alone when acoustic alignment is missing
                score = None
                status = "unconfident"
                omitted = not is_in_asr
                error_reason = (
                    "Bỏ sót từ này."
                    if not is_in_asr
                    else "Chưa đủ dữ liệu âm học để chấm chi tiết từ này."
                )

            # If word was completely missing from user speech (or scored < 45% error without ASR match)
            if not is_in_asr and (sw is None or sw.omitted or (sw.score < 45.0)):
                status = "error"
                score = min(score, 20.0) if score is not None else 0.0
                omitted = True
                error_reason = "Bỏ sót hoặc phát âm chưa khớp từ này."
                missing_words.append(surface)
            else:
                matched_count += 1

            aligned_words.append(AlignedWord(
                word=surface,
                status=status,
                score=round(score, 1) if score is not None else None,
                expected_reading=romaji,
                reading_kana=reading,
                start=start,
                end=end,
                omitted=omitted,
                has_acoustic_evidence=has_acoustic,
                error_reason=error_reason,
                recognized_text=surface if is_in_asr else None,
                phones=phones
            ))

        total_words = len(target_tokens)
        completeness_ratio = round(matched_count / max(1, total_words), 3)

        # Detect extra words said by user that are not in reference
        extra_words: List[str] = []
        clean_ref = re.sub(r"[。、！？!?「」『』\s]", "", reference_text)
        for rw in asr_result.words:
            if rw.word not in clean_ref and rw.word not in extra_words:
                extra_words.append(rw.word)

        return AlignmentResult(
            reference_text=reference_text,
            recognized_text=asr_result.recognized_text,
            aligned_words=aligned_words,
            missing_words=missing_words,
            extra_words=extra_words,
            matched_words_count=matched_count,
            total_target_words=total_words,
            completeness_ratio=completeness_ratio,
            asr_phonetic_similarity=asr_phonetic_similarity,
        )
