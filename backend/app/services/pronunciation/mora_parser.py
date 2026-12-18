import re
import threading
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
import pyopenjtalk

_OPENJTALK_LOCK = threading.Lock()

SMALL_KANA_COMPOUNDS = {
    'キャ', 'キュ', 'キョ',
    'シャ', 'シュ', 'ショ',
    'チャ', 'チュ', 'チョ',
    'ニャ', 'ニュ', 'ニョ',
    'ヒャ', 'ヒュ', 'ヒョ',
    'ミャ', 'ミュ', 'ミョ',
    'リャ', 'リュ', 'リョ',
    'ギャ', 'ギュ', 'ギョ',
    'ジャ', 'ジュ', 'ジョ',
    'ビャ', 'ビュ', 'ビョ',
    'ピャ', 'ピュ', 'ピョ',
    'ティ', 'ディ', 'トゥ', 'ドゥ',
    'ファ', 'フィ', 'フェ', 'フォ',
    'チェ', 'シェ', 'ジェ',
    'ツァ', 'ツィ', 'ツェ', 'ツォ',
    'ウィ', 'ウェ', 'ウォ',
    'ヴァ', 'ヴィ', 'ヴ', 'ヴェ', 'ヴォ'
}

SMALL_KANA_CHARS = set('ァィゥェォャュョヮ')

# Vowel mappings for long vowel detection
VOWEL_MAP = {
    'ア': 'a', 'カ': 'a', 'サ': 'a', 'タ': 'a', 'ナ': 'a', 'ハ': 'a', 'マ': 'a', 'ヤ': 'a', 'ラ': 'a', 'ワ': 'a', 'ガ': 'a', 'ザ': 'a', 'ダ': 'a', 'バ': 'a', 'パ': 'a',
    'イ': 'i', 'キ': 'i', 'シ': 'i', 'チ': 'i', 'ニ': 'i', 'ヒ': 'i', 'ミ': 'i', 'リ': 'i', 'ギ': 'i', 'ジ': 'i', 'ヂ': 'i', 'ビ': 'i', 'ピ': 'i',
    'ウ': 'u', 'ク': 'u', 'ス': 'u', 'ツ': 'u', 'ヌ': 'u', 'フ': 'u', 'ム': 'u', 'ユ': 'u', 'ル': 'u', 'グ': 'u', 'ズ': 'u', 'ヅ': 'u', 'ブ': 'u', 'プ': 'u', 'ヴ': 'u',
    'エ': 'e', 'ケ': 'e', 'セ': 'e', 'テ': 'e', 'ネ': 'e', 'ヘ': 'e', 'メ': 'e', 'レ': 'e', 'ゲ': 'e', 'ゼ': 'e', 'デ': 'e', 'ベ': 'e', 'ペ': 'e',
    'オ': 'o', 'コ': 'o', 'ソ': 'o', 'ト': 'o', 'ノ': 'o', 'ホ': 'o', 'モ': 'o', 'ヨ': 'o', 'ロ': 'o', 'ヲ': 'o', 'ゴ': 'o', 'ゾ': 'o', 'ド': 'o', 'ボ': 'o', 'ポ': 'o'
}

class MoraItem(BaseModel):
    mora: str                     # e.g. "コ", "ビョ", "ー", "ッ", "ン"
    mora_type: str                # "normal" | "long_vowel" | "sokuon" | "hatsuon" | "yoon" | "small_kana"
    mora_index: int               # 1-based index in the full sentence
    word_index: int               # 0-based index of host word
    word_surface: str             # e.g. "おばあさん"
    base_vowel: Optional[str] = None # 'a', 'i', 'u', 'e', 'o' for vowels
    expected_pitch: str = "H"     # "L" or "H"
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration_ms: Optional[float] = None

class WordMoraContext(BaseModel):
    word_surface: str
    reading: str
    pronunciation: str
    accent_nucleus: int
    mora_count: int
    morae: List[MoraItem] = []

class MoraParser:
    """
    Japanese Mora & Pitch Accent Structure Parser.
    - Accurately decomposes Japanese text (Kanji/Kana) into discrete Mora units.
    - Disambiguates Normal (CV), Long Vowel (Chouon), Gemination (Sokuon っ),
      Nasal (Hatsuon ん), and Contracted (Yoon ゃ/ゅ/ょ).
    - Derives theoretical Tokyo Pitch Accent pattern (L/H) per mora from Open JTalk.
    """

    @classmethod
    def parse_sentence(cls, text: str) -> List[WordMoraContext]:
        """
        Parse Japanese sentence into list of WordMoraContext objects.
        """
        clean_text = text.strip()
        if not clean_text:
            return []

        try:
            with _OPENJTALK_LOCK:
                fe_items = pyopenjtalk.run_frontend(clean_text)
        except Exception:
            # Fallback if text contains unsupported symbols
            fe_items = [{'string': clean_text, 'read': clean_text, 'pron': clean_text, 'acc': 0, 'mora_size': len(clean_text)}]

        result_words: List[WordMoraContext] = []
        global_mora_idx = 1

        for w_idx, item in enumerate(fe_items):
            surface = item.get('string', '')
            read = item.get('read', '')
            pron = item.get('pron', '')
            acc = int(item.get('acc', 0))

            # Skip punctuation/spaces
            if re.match(r"^[\s、。！？!?・「」『』（）()]+$", surface):
                continue

            # Segment pronunciation into individual mora units
            mora_tokens = cls._segment_katakana_to_morae(pron, surface)
            mora_count = len(mora_tokens)

            # Assign theoretical Pitch Accent (L/H) for each mora in this word
            pitch_pattern = cls._derive_pitch_pattern(mora_count, acc)

            mora_objects: List[MoraItem] = []
            prev_vowel = 'a'

            for m_i, (m_text, m_type) in enumerate(mora_tokens):
                # Determine base vowel if applicable
                vowel = None
                if m_type == 'long_vowel':
                    vowel = prev_vowel
                elif m_text in VOWEL_MAP:
                    vowel = VOWEL_MAP[m_text]
                    prev_vowel = vowel
                elif len(m_text) == 2 and m_text[-1] in 'ャュョァィゥェォ':
                    small_ch = m_text[-1]
                    small_vowel_map = {'ャ': 'a', 'ュ': 'u', 'ョ': 'o', 'ァ': 'a', 'ィ': 'i', 'ゥ': 'u', 'ェ': 'e', 'ォ': 'o', 'ヮ': 'a'}
                    vowel = small_vowel_map.get(small_ch, 'a')
                    prev_vowel = vowel

                m_pitch = pitch_pattern[m_i] if m_i < len(pitch_pattern) else "H"

                mora_item = MoraItem(
                    mora=m_text,
                    mora_type=m_type,
                    mora_index=global_mora_idx,
                    word_index=w_idx,
                    word_surface=surface,
                    base_vowel=vowel,
                    expected_pitch=m_pitch
                )
                mora_objects.append(mora_item)
                global_mora_idx += 1

            result_words.append(WordMoraContext(
                word_surface=surface,
                reading=read,
                pronunciation=pron,
                accent_nucleus=acc,
                mora_count=mora_count,
                morae=mora_objects
            ))

        return result_words

    @classmethod
    def get_all_morae(cls, text: str) -> List[MoraItem]:
        """
        Convenience method to get flat list of all MoraItems in sentence.
        """
        words = cls.parse_sentence(text)
        flat_list = []
        for w in words:
            flat_list.extend(w.morae)
        return flat_list

    @classmethod
    def _segment_katakana_to_morae(cls, pron_katakana: str, surface: str = "") -> List[tuple]:
        """
        Segment a Katakana pronunciation string into [(mora_text, mora_type), ...].
        Accurately recognizes:
        - Yoon (contracted sounds like キャ, シュ, ビョ): 1 mora
        - Chouon (ー or prolonged vowel like オバーサン): 1 mora
        - Sokuon (ッ): 1 mora
        - Hatsuon (ン): 1 mora
        - Normal (CV, V): 1 mora
        """
        # Clean out pronunciation symbols like apostrophes used by Open JTalk for pitch fall
        clean_pron = re.sub(r"['’*^]", "", pron_katakana)
        morae = []
        i = 0
        n = len(clean_pron)

        while i < n:
            ch = clean_pron[i]
            if ch in ' 、。！？!?・':
                i += 1
                continue

            # Check for Yoon / Compound small kana
            if i + 1 < n and (clean_pron[i:i+2] in SMALL_KANA_COMPOUNDS or clean_pron[i+1] in SMALL_KANA_CHARS):
                morae.append((clean_pron[i:i+2], 'yoon'))
                i += 2
            elif ch == 'ッ':
                morae.append((ch, 'sokuon'))
                i += 1
            elif ch == 'ー':
                morae.append((ch, 'long_vowel'))
                i += 1
            elif ch == 'ン':
                morae.append((ch, 'hatsuon'))
                i += 1
            else:
                # Check for prolonged vowels written without 'ー' (e.g. おばあさん -> pron might be オバアサン or オバーサン)
                if morae and len(morae[-1][0]) > 0 and ch in 'アイウエオ':
                    prev_char = morae[-1][0]
                    prev_v = VOWEL_MAP.get(prev_char[-1])
                    curr_v = VOWEL_MAP.get(ch)
                    # If same vowel repeats or e+i or o+u in Sino-Japanese/native readings
                    if prev_v and curr_v and (prev_v == curr_v or (prev_v == 'e' and curr_v == 'i') or (prev_v == 'o' and curr_v == 'u')):
                        morae.append((ch, 'long_vowel'))
                        i += 1
                        continue

                morae.append((ch, 'normal'))
                i += 1

        return morae

    @classmethod
    def _derive_pitch_pattern(cls, mora_count: int, accent_nucleus: int) -> List[str]:
        """
        Derive theoretical Tokyo Pitch Accent pattern (L/H) for a word.
        Rules:
        - Acc = 0 (Heiban / Flat): L-H-H-H... (1st low, 2nd onwards high)
        - Acc = 1 (Atamadaka / Head-high): H-L-L-L... (1st high, 2nd onwards low)
        - Acc = K (2 <= K < N, Nakadaka): L-H...H (at K)-L-L... (1st low, rises to K, then drops)
        - Acc = N (Odaka / Tail-high): L-H-H...H (1st low, rest high, drops on particle)
        """
        if mora_count <= 0:
            return []
        if mora_count == 1:
            return ["H"] if accent_nucleus == 1 else ["L"]

        pattern = ["L"] * mora_count

        if accent_nucleus == 0:
            # Heiban: 1st is L, rest are H
            pattern[0] = "L"
            for k in range(1, mora_count):
                pattern[k] = "H"
        elif accent_nucleus == 1:
            # Atamadaka: 1st is H, rest are L
            pattern[0] = "H"
            for k in range(1, mora_count):
                pattern[k] = "L"
        else:
            # Nakadaka (2 <= K < N) or Odaka (K == N)
            pattern[0] = "L"
            k_limit = min(accent_nucleus, mora_count)
            for k in range(1, k_limit):
                pattern[k] = "H"
            for k in range(k_limit, mora_count):
                pattern[k] = "L"

        return pattern
