import os
import re
import json
import logging
from typing import List, Dict, Any, Optional, Tuple
from app.schemas.schemas import WordFeedback
from app.core.config import settings
from app.services.acoustic_analyzer import AcousticAnalyzer

logger = logging.getLogger(__name__)

# Basic Hiragana/Katakana to Romaji transliteration dictionary
KANA_TO_ROMAJI = {
    # Gojūon (Hiragana)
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
    # Dakuon & Handakuon
    'が': 'ga', 'ぎ': 'gi', 'ぐ': 'gu', 'げ': 'ge', 'ご': 'go',
    'ざ': 'za', 'じ': 'ji', 'ず': 'zu', 'ぜ': 'ze', 'ぞ': 'zo',
    'だ': 'da', 'ぢ': 'ji', 'づ': 'zu', 'で': 'de', 'ど': 'do',
    'ば': 'ba', 'び': 'bi', 'ぶ': 'bu', 'べ': 'be', 'ぼ': 'bo',
    'ぱ': 'pa', 'ぴ': 'pi', 'ぷ': 'pu', 'ぺ': 'pe', 'ぽ': 'po',
    # Yoon (Compound sounds)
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
    'ぴゃ': 'pya', 'ぴゅ': 'pyu', 'ぴょ': 'pyo',
    # Common Katakana
    'ア': 'a', 'イ': 'i', 'ウ': 'u', 'エ': 'e', 'オ': 'o',
    'カ': 'ka', 'キ': 'ki', 'ク': 'ku', 'ケ': 'ke', 'コ': 'ko',
    'サ': 'sa', 'シ': 'shi', 'ス': 'su', 'セ': 'se', 'ソ': 'so',
    'タ': 'ta', 'チ': 'chi', 'ツ': 'tsu', 'テ': 'te', 'ト': 'to',
    'ナ': 'na', 'ニ': 'ni', 'ヌ': 'nu', 'ネ': 'ne', 'ノ': 'no',
    'ハ': 'ha', 'ヒ': 'hi', 'フ': 'fu', 'ヘ': 'he', 'ホ': 'ho',
    'マ': 'ma', 'ミ': 'mi', 'ム': 'mu', 'メ': 'me', 'モ': 'mo',
    'ヤ': 'ya', 'ユ': 'yu', 'ヨ': 'yo',
    'ラ': 'ra', 'リ': 'ri', 'ル': 'ru', 'レ': 're', 'ロ': 'ro',
    'ワ': 'wa', 'ヲ': 'o', 'ン': 'n',
    'ガ': 'ga', 'ギ': 'gi', 'グ': 'gu', 'ゲ': 'ge', 'ゴ': 'go',
    'ザ': 'za', 'ジ': 'ji', 'ズ': 'zu', 'ゼ': 'ze', 'ゾ': 'zo',
    'ダ': 'da', 'ヂ': 'ji', 'ヅ': 'zu', 'デ': 'de', 'ド': 'do',
    'バ': 'ba', 'ビ': 'bi', 'ブ': 'bu', 'ベ': 'be', 'ボ': 'bo',
    'パ': 'pa', 'ピ': 'pi', 'プ': 'pu', 'ペ': 'pe', 'ポ': 'po',
    'キャ': 'kya', 'キュ': 'kyu', 'キョ': 'kyo',
    'シャ': 'sha', 'シュ': 'shu', 'ショ': 'sho',
    'チャ': 'cha', 'チュ': 'chu', 'チョ': 'cho',
}

# Common Kanji to Hiragana mapping for lessons
COMMON_KANJI_READINGS = {
    '今日': 'きょう',
    '天気': 'てんき',
    '元気': 'げんき',
    '最近': 'さいきん',
    '今週': 'こんしゅう',
    '頑張りましょう': 'がんばりましょう',
    '田中': 'たなか',
    '挨拶': 'あいさつ',
    '初めまして': 'はじめまして',
    '会計': 'かいけい',
    '一': 'ひと',
    '一つ': 'ひとつ',
    '願': 'ねが',
    'お願いします': 'おねがいします',
    '決': 'き',
    '待': 'ま',
    '少々': 'しょうしょう',
    '円': 'えん',
}

class SpeechService:
    @staticmethod
    def normalize_japanese(text: str) -> str:
        """Strip punctuation, spaces, and normalize text."""
        if not text:
            return ""
        cleaned = re.sub(r'[、。！？\s\.,!\?…・「」『』（）\(\)\-\_]', '', text)
        return cleaned.strip()

    @classmethod
    def kanji_to_hiragana(cls, text: str) -> str:
        """Replace known Kanji phrases with Hiragana."""
        result = text
        for kanji, kana in COMMON_KANJI_READINGS.items():
            result = result.replace(kanji, kana)
        return result

    @classmethod
    def kana_to_romaji(cls, text: str) -> str:
        """Convert Japanese Kana/Kanji string into phonetic Romaji."""
        if not text:
            return ""
        # 1. Convert Kanji to Hiragana if known
        text = cls.kanji_to_hiragana(text)
        
        # 2. Normalize Katakana to Hiragana (unicode offset 0x60)
        chars = []
        for ch in text:
            code = ord(ch)
            if 0x30A1 <= code <= 0x30F6:
                chars.append(chr(code - 0x60))
            else:
                chars.append(ch)
        hira_text = "".join(chars)

        # 3. Handle special greetings / particles
        # "こんにちは" -> konnichiwa (the last は is pronounced wa)
        if hira_text == 'こんにちは':
            return 'konnichiwa'
        if hira_text == 'こんばんは':
            return 'kombanwa'

        romaji = []
        i = 0
        n = len(hira_text)
        while i < n:
            # Check 2-character Yoon first (e.g. きゃ)
            if i + 1 < n and hira_text[i:i+2] in KANA_TO_ROMAJI:
                romaji.append(KANA_TO_ROMAJI[hira_text[i:i+2]])
                i += 2
                continue

            # Check Sokuon っ (geminate)
            if hira_text[i] in ('っ', 'ッ'):
                if i + 1 < n:
                    next_r = KANA_TO_ROMAJI.get(hira_text[i+1], '')
                    if next_r:
                        romaji.append(next_r[0])
                i += 1
                continue

            # Check Chōon ー (long vowel)
            if hira_text[i] == 'ー':
                if romaji:
                    last_ch = romaji[-1][-1]
                    romaji.append(last_ch)
                i += 1
                continue

            # Check single character
            ch = hira_text[i]
            if ch in KANA_TO_ROMAJI:
                # If topic particle は at end of word/sentence, pronounced wa
                if ch == 'は' and (i == n - 1 or hira_text[i+1] in (' ', '、', '。', '！', '？')):
                    romaji.append('wa')
                else:
                    romaji.append(KANA_TO_ROMAJI[ch])
            elif 'a' <= ch.lower() <= 'z' or '0' <= ch <= '9':
                romaji.append(ch.lower())
            i += 1

        return "".join(romaji)

    @staticmethod
    def levenshtein_distance(s1: str, s2: str) -> int:
        """Compute Levenshtein edit distance between two strings."""
        if len(s1) < len(s2):
            return SpeechService.levenshtein_distance(s2, s1)
        if len(s2) == 0:
            return len(s1)

        previous_row = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            current_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)
                current_row.append(min(insertions, deletions, substitutions))
            previous_row = current_row

        return previous_row[-1]

    @classmethod
    def levenshtein_similarity(cls, s1: str, s2: str) -> float:
        """Similarity ratio between 0.0 and 1.0 based on edit distance."""
        if not s1 and not s2:
            return 1.0
        if not s1 or not s2:
            return 0.0
        dist = cls.levenshtein_distance(s1, s2)
        max_len = max(len(s1), len(s2))
        return max(0.0, 1.0 - (dist / max_len))

    @classmethod
    def tokenize_sentence(cls, text: str) -> List[str]:
        """Split Japanese sentence into realistic morpheme tokens."""
        clean = cls.normalize_japanese(text)
        if not clean:
            return []
        # Split by known grammar particles or kanji/kana groups
        pattern = r'[\u4e00-\u9faf]+|[ぁ-ん]+|[ァ-ヴー]+|[a-zA-Z0-9]+'
        tokens = re.findall(pattern, text)
        if not tokens:
            tokens = [clean]
        return tokens

    @classmethod
    def parse_to_romaji_morae(cls, text: str) -> List[str]:
        """
        Phân tách văn bản tiếng Nhật (Kana, Kanji hoặc Romaji) thành mảng các Mora (拍).
        Hỗ trợ âm ngắt (っ), âm mũi (ん), âm ghép (Yoon: kya, sho...) và trường âm.
        """
        clean = cls.normalize_japanese(text).lower()
        if not clean:
            return []
            
        hira = cls.kanji_to_hiragana(clean)
        # Katakana sang Hiragana
        hira_norm = ""
        for ch in hira:
            code = ord(ch)
            if 0x30A1 <= code <= 0x30F6:
                hira_norm += chr(code - 0x60)
            else:
                hira_norm += ch

        # Nếu là chuỗi ký tự Latin / Romaji thuần túy (VD: "kon ni chi ha")
        if not re.search(r'[\u3040-\u309f]', hira_norm):
            morae = []
            i = 0
            s = hira_norm
            n = len(s)
            while i < n:
                # Âm ngắt: phụ âm kép liên tiếp (tt, kk, pp, ss...)
                if i + 1 < n and s[i] == s[i+1] and s[i] not in 'aiueon':
                    morae.append(s[i])
                    i += 1
                    continue
                # Âm mũi n / nn
                if s[i] == 'n':
                    if i + 1 < n and s[i+1] == 'n':
                        morae.append('n')
                        i += 1
                        if i + 1 < n and s[i+1] in 'aiueo':
                            morae.append(s[i:i+2])
                            i += 2
                        else:
                            morae.append('n')
                            i += 1
                        continue
                    elif i + 1 == n or (i + 1 < n and s[i+1] not in 'aiueoy'):
                        morae.append('n')
                        i += 1
                        continue
                # Âm ghép Yoon / phụ âm phức hợp (sha, chi, tsu, kya...)
                if i + 2 < n and s[i:i+2] in ('sh', 'ch', 'ts', 'ky', 'sy', 'ty', 'ny', 'hy', 'my', 'ry', 'gy', 'by', 'py') and s[i+2] in 'aiueo':
                    morae.append(s[i:i+3])
                    i += 3
                    continue
                # Mora phụ âm + nguyên âm chuẩn (ka, ki, sa, to...)
                if i + 1 < n and s[i] not in 'aiueo' and s[i+1] in 'aiueo':
                    morae.append(s[i:i+2])
                    i += 2
                    continue
                # Nguyên âm đơn
                morae.append(s[i])
                i += 1
            return morae

        # Chuỗi Hiragana chuẩn
        morae = []
        i = 0
        n = len(hira_norm)
        while i < n:
            # Âm ghép Yoon (VD: きゃ, しゅ, ちょ)
            if i + 1 < n and hira_norm[i+1] in ('ゃ', 'ゅ', 'ょ', 'ゎ', 'ぃ', 'ぇ'):
                tok = hira_norm[i:i+2]
                r = cls.kana_to_romaji(tok)
                morae.append(r or tok)
                i += 2
                continue
            tok = hira_norm[i]
            r = cls.kana_to_romaji(tok)
            morae.append(r or tok)
            i += 1
        return morae

    @classmethod
    def mora_similarity(cls, t_mora: str, u_mora: str, is_last_ha: bool = False) -> float:
        """So sánh độ tương đồng giữa 2 mora đơn lẻ."""
        t = t_mora.lower()
        u = u_mora.lower()
        if t == u:
            return 1.0
        # Quy tắc đọc wa cho chữ は ở cuối câu chào
        if is_last_ha and ((t == 'wa' and u == 'ha') or (t == 'ha' and u == 'wa')):
            return 0.95
        # Biến thể phiên âm Hepburn / Kunrei
        pairs = [('si', 'shi'), ('ti', 'chi'), ('tu', 'tsu'), ('hu', 'fu'), ('zi', 'ji'), ('o', 'wo'), ('e', 'he')]
        for p1, p2 in pairs:
            if (t == p1 and u == p2) or (t == p2 and u == p1):
                return 0.95
        dist = cls.levenshtein_distance(t, u)
        max_len = max(len(t), len(u))
        sim = max(0.0, 1.0 - dist / max_len)
        return sim if sim >= 0.50 else 0.0

    @classmethod
    def evaluate_transcription(
        cls,
        target_text: str,
        user_speech: str,
        acoustic_metrics: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Đánh giá phát âm bằng thuật toán Căn chỉnh Chuỗi Âm vị & Mora (Mora-based Sequence Alignment).
        Hỗ trợ:
        - Nhận diện câu nói từng phần (Partial speech: Kon, Konni, Konnich...).
        - Nhận diện và xử lý âm lặp / ngập ngừng (Stutter / Repetition: Kon kon).
        - Nhận diện tự sửa phát âm trong cùng 1 lượt (Self-correction: Kon konnichiha).
        - Thang điểm liên tục từ 0 - 100%, phản ánh chính xác sự tiến bộ của người học.
        """
        norm_target = cls.normalize_japanese(target_text)
        norm_user = cls.normalize_japanese(user_speech)
        tokens = cls.tokenize_sentence(target_text)

        # 1. Trường hợp không phát hiện âm thanh
        if not norm_user:
            return {
                "transcribed_text": user_speech or "",
                "accuracy_score": 0.0,
                "fluency_score": 0.0,
                "pronunciation_score": 0.0,
                "overall_score": 0.0,
                "phoneme_score": 0.0,
                "pitch_score": 0.0,
                "mora_score": 0.0,
                "pause_score": 0.0,
                "mora_pacing": 0.0,
                "pitch_pattern": "Không có âm thanh",
                "words_feedback": [
                    {"word": w, "status": "missing", "expected_reading": None}
                    for w in tokens
                ],
                "morae_feedback": [],
                "ai_advice": "Chưa phát hiện giọng nói của bạn! Hãy bấm vào Micro và nói to, rõ ràng theo câu mẫu nhé.",
                "is_passed": False
            }

        # 2. Phân rã chuỗi Mora mục tiêu & Mora người dùng phát âm
        t_morae = cls.parse_to_romaji_morae(norm_target)
        # Nếu は ở cuối câu chào / trợ từ câu kết thì phiên âm chuẩn là 'wa'
        if norm_target.endswith('は') and t_morae and t_morae[-1] in ('ha', 'wa'):
            t_morae[-1] = 'wa'

        u_morae = cls.parse_to_romaji_morae(norm_user)
        M = len(t_morae)
        N = len(u_morae)

        if M == 0 or N == 0:
            return {
                "transcribed_text": user_speech,
                "accuracy_score": 0.0,
                "overall_score": 0.0,
                "words_feedback": [{"word": w, "status": "error"} for w in tokens],
                "ai_advice": "Chưa nhận diện được âm tiết.",
                "is_passed": False
            }

        # 3. Thuật toán Quy hoạch động Căn chỉnh Mora (Hỗ trợ ngập ngừng, lặp âm, tự sửa)
        best_matched_info = None
        max_tot = 0.0

        for start_u in range(N):
            curr_u = start_u
            matched_scores = [0.0] * M
            matched_indices = [-1] * M
            for m in range(M):
                is_last = (m == M - 1)
                best_sim = 0.0
                best_idx = -1
                # Cho phép nhìn trước tối đa 4 mora để vượt qua các âm lặp, ngập ngừng
                search_end = min(N, curr_u + 4)
                for cand_u in range(curr_u, search_end):
                    sim = cls.mora_similarity(t_morae[m], u_morae[cand_u], is_last)
                    if sim > best_sim:
                        best_sim = sim
                        best_idx = cand_u
                if best_sim >= 0.60 and best_idx != -1:
                    matched_scores[m] = best_sim
                    matched_indices[m] = best_idx
                    curr_u = best_idx + 1
                if curr_u >= N:
                    break
            tot = sum(matched_scores)
            if tot > max_tot:
                max_tot = tot
                best_matched_info = (matched_scores, matched_indices)

        if not best_matched_info:
            matched_scores = [0.0] * M
        else:
            matched_scores, _ = best_matched_info

        effective_matched = sum(matched_scores)
        completion_ratio = effective_matched / M
        extra_syllables = max(0, N - int(effective_matched))

        # Kiểm tra nếu người dùng nói ngôn ngữ hoàn toàn khác (VD tiếng Việt, tiếng Anh)
        target_romaji = cls.kana_to_romaji(norm_target)
        user_romaji = cls.kana_to_romaji(norm_user)
        direct_romaji_sim = cls.levenshtein_similarity(target_romaji, user_romaji)

        is_partial_prefix = (
            user_romaji in target_romaji or
            target_romaji.startswith(user_romaji) or
            norm_user in norm_target or
            norm_target.startswith(norm_user) or
            (matched_scores and matched_scores[0] >= 0.70 and effective_matched >= 1.0)
        )

        if not is_partial_prefix and direct_romaji_sim < 0.32 and completion_ratio < 0.35:
            return {
                "transcribed_text": user_speech,
                "accuracy_score": 0.0,
                "fluency_score": 0.0,
                "pronunciation_score": 0.0,
                "overall_score": 0.0,
                "phoneme_score": 0.0,
                "pitch_score": 0.0,
                "mora_score": 0.0,
                "pause_score": 0.0,
                "mora_pacing": 0.0,
                "pitch_pattern": "Chưa nhận diện tiếng Nhật",
                "words_feedback": [{"word": w, "status": "error", "expected_reading": None} for w in tokens],
                "morae_feedback": [],
                "ai_advice": f"Hệ thống nghe bạn phát âm 「{user_speech}」 chưa khớp với tiếng Nhật của câu mẫu. Hãy nghe mẫu rồi đọc lại nhé!",
                "is_passed": False
            }

        # 4. Thang điểm đường cong liên tục từ 0 - 100%
        if completion_ratio == 0:
            final_score = 0.0
        elif completion_ratio < 0.35:
            # Nói được 1 phần đầu (VD: Kon trong Konnichiwa) -> 6% - 10%
            final_score = round(max(5.0, (completion_ratio ** 1.3) * 48.0), 1)
        elif completion_ratio < 0.55:
            # Nói được 2 âm (VD: Konni) -> 10% - 16%
            final_score = round(max(9.0, 8.0 + (completion_ratio - 0.2) * 25.0), 1)
        elif completion_ratio < 0.75:
            # Nói được 3 âm (VD: Konnich...) -> 16% - 25%
            final_score = round(14.0 + (completion_ratio - 0.4) * 40.0, 1)
        elif completion_ratio < 0.95:
            # Nói được gần hết câu (VD: ko ni chi ha) -> 45% - 65%
            final_score = round(42.0 + (completion_ratio - 0.6) * 75.0, 1)
        else:
            # Phát âm trọn vẹn cả câu (100% mora)
            avg_quality = effective_matched / M
            if avg_quality >= 0.98 and extra_syllables <= 1:
                final_score = round(min(100.0, 95.0 + (avg_quality - 0.98) * 250.0), 1)
            elif avg_quality >= 0.92:
                final_score = round(90.0 + (avg_quality - 0.92) * 80.0, 1)
            else:
                final_score = round(75.0 + (avg_quality - 0.85) * 150.0, 1)

        # 5. Phân loại phản hồi chi tiết: âm đúng, âm cảnh báo, âm còn thiếu
        morae_feedback = []
        for m in range(M):
            sim = matched_scores[m]
            status = 'correct' if sim >= 0.90 else 'warning' if sim >= 0.60 else 'missing'
            morae_feedback.append({
                'mora': t_morae[m],
                'status': status,
                'sim': round(sim, 2)
            })

        # Phân loại trạng thái từng từ trong câu
        words_feedback = []
        mora_idx = 0
        for token in tokens:
            token_clean = cls.normalize_japanese(token)
            token_mora_count = max(1, len(cls.parse_to_romaji_morae(token_clean)))
            token_mora_scores = matched_scores[mora_idx : mora_idx + token_mora_count]
            mora_idx += token_mora_count

            if not token_mora_scores or all(s == 0 for s in token_mora_scores):
                status = "missing" if completion_ratio > 0 else "error"
            elif all(s >= 0.90 for s in token_mora_scores):
                status = "correct"
            elif any(s >= 0.60 for s in token_mora_scores):
                status = "warning"
            else:
                status = "error"

            words_feedback.append({
                "word": token,
                "status": status,
                "expected_reading": cls.kana_to_romaji(token_clean)
            })

        # 6. Lời khuyên sư phạm bằng tiếng Việt dễ hiểu
        correct_morae = [item['mora'] for item in morae_feedback if item['status'] == 'correct']
        missing_morae = [item['mora'] for item in morae_feedback if item['status'] == 'missing']
        warning_morae = [item['mora'] for item in morae_feedback if item['status'] == 'warning']

        advice_parts = []
        if completion_ratio < 0.70:
            if correct_morae:
                advice_parts.append(f"Bạn đã phát âm đúng phần đầu: 「{'-'.join(correct_morae)}」!")
            if missing_morae:
                advice_parts.append(f"Hãy tiếp tục nói các âm còn lại: 「{'-'.join(missing_morae)}」 để đạt tối thiểu 40% hoàn thành nhé.")
        elif final_score >= 85:
            advice_parts.append(f"Xuất sắc! Bạn phát âm câu 「{target_text}」 rất tròn vành rõ chữ và tự nhiên.")
        else:
            advice_parts.append("Khá tốt! Bạn đã nói đủ câu.")

        # Mẹo phát âm đặc thù (trợ từ は và âm mũi ん)
        if norm_target.endswith('は') and (user_romaji.endswith('ha') or 'ha' in user_romaji or 'ha' in user_speech.lower()) and 40 <= final_score < 95:
            advice_parts.append("💡 Chú ý: Chữ 「は」 ở cuối câu chào こんにちは được người Nhật phát âm là 「wa」 (oa) thay vì 「ha」.")
        if 'ん' in norm_target and ('n' not in user_romaji and 'ん' not in norm_user) and 40 <= final_score < 90:
            advice_parts.append("💡 Chú ý: Hãy phát âm rõ âm mũi 「ん」 (n) ở giữa câu (ví dụ: kon-ni-chi thay vì ko-ni-chi).")
        elif 'ん' in norm_target and 'nn' not in user_romaji and 'ん' not in norm_user and 40 <= final_score < 90:
            advice_parts.append("💡 Chú ý: Nhớ ngân nhẹ âm mũi 「ん」 một nhịp trước khi sang âm tiếp theo (kon-ni-chi-wa).")

        ai_advice = " ".join(advice_parts)
        is_passed = final_score >= 40.0

        return {
            "transcribed_text": user_speech,
            "accuracy_score": final_score,
            "fluency_score": round(max(final_score, completion_ratio * 100), 1),
            "pronunciation_score": final_score,
            "overall_score": final_score,
            "phoneme_score": final_score,
            "pitch_score": final_score,
            "mora_score": round(completion_ratio * 100, 1),
            "pause_score": 85.0 if is_passed else 50.0,
            "mora_pacing": 5.4,
            "pitch_pattern": "Tự nhiên",
            "words_feedback": words_feedback,
            "morae_feedback": morae_feedback,
            "ai_advice": ai_advice,
            "is_passed": is_passed
        }

    @classmethod
    async def evaluate_audio(
        cls,
        audio_path: str,
        target_text: str,
        transcribed_text: Optional[str] = None,
        romaji_text: Optional[str] = None,
        vietnamese_text: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Hybrid Pronunciation Evaluation Engine:
        1. Runs local AcousticMoraAnalyzer on raw PCM audio (zero cloud dependency).
        2. If GEMINI_API_KEY is available, feeds measured physical acoustic data + audio
           to Gemini 2.5 Flash to synthesize expert pedagogical advice.
        3. If GEMINI_API_KEY is absent or fails, uses deterministic rule-based engine.
        """
        target_has_sokuon = 'っ' in target_text or 'ッ' in target_text
        is_question = '？' in target_text or '?' in target_text or target_text.endswith('か')

        # Step 1: Run Local Open-Source Pronunciation Assessment Engine
        try:
            from app.services.pronunciation import PronunciationEngine
            engine_res = PronunciationEngine.assess(audio_path, target_text)
            if engine_res.get("status") == "success":
                rec_text = engine_res.get("recognizedText", "")
                acc_sc = float(engine_res.get("accuracyScore", 80))
                flu_sc = float(engine_res.get("fluencyScore", 80))
                overall_sc = float(engine_res.get("overallScore", 80))
                comp_sc = float(engine_res.get("completenessScore", 100))
                rhy_sc = float(engine_res.get("rhythmScore", 80))
                pit_sc = float(engine_res["pitchScore"]) if engine_res.get("pitchScore") is not None else None
                words_fb = engine_res.get("words", [])
                ai_advice = engine_res.get("ai_advice", "Hoàn thành bài luyện phát âm.")
                strengths = engine_res.get("strengths", [])
                improvements = engine_res.get("improvements", [])
                smart_fb = engine_res.get("smartFeedback")
                comp_scores = engine_res.get("componentScores")

                return {
                    "transcribed_text": rec_text,
                    "accuracy_score": acc_sc,
                    "fluency_score": flu_sc,
                    "pronunciation_score": acc_sc,
                    "overall_score": overall_sc,
                    "phoneme_score": acc_sc,
                    "pitch_score": pit_sc,
                    "mora_score": rhy_sc,
                    "pause_score": flu_sc,
                    "rhythm_score": rhy_sc,
                    "completeness_score": comp_sc,
                    "mora_pacing": 5.5,
                    "pitch_pattern": "Tự nhiên" if pit_sc is not None else "Không khả dụng",
                    "words_feedback": words_fb,
                    "strengths": strengths,
                    "improvements": improvements,
                    "smart_feedback": smart_fb,
                    "component_scores": comp_scores,
                    "ai_advice": ai_advice,
                    "is_passed": overall_sc >= 40.0
                }
            if engine_res.get("status") in ("error", "low_confidence"):
                return {
                    "status": engine_res.get("status", "error"),
                    "error_code": engine_res.get("error_code", "LOW_CONFIDENCE" if engine_res.get("status") == "low_confidence" else "AUDIO_ERROR"),
                    "need_rerecord": True,
                    "transcribed_text": engine_res.get("recognizedText", ""),
                    "accuracy_score": 0.0,
                    "fluency_score": 0.0,
                    "pronunciation_score": 0.0,
                    "overall_score": 0.0,
                    "phoneme_score": 0.0,
                    "pitch_score": None,
                    "mora_score": 0.0,
                    "pause_score": 0.0,
                    "rhythm_score": 0.0,
                    "completeness_score": 0.0,
                    "mora_pacing": 0.0,
                    "pitch_pattern": "Không khả dụng",
                    "words_feedback": [],
                    "strengths": [],
                    "improvements": engine_res.get("improvements", []),
                    "smart_feedback": None,
                    "component_scores": None,
                    "ai_advice": engine_res.get("ai_advice") or engine_res.get("message") or "Âm thanh chưa đủ rõ để chấm điểm chính xác. Vui lòng ghi âm lại.",
                    "is_passed": False
                }
        except Exception as e:
            logger.warning(f"PronunciationEngine fallback to legacy acoustic analyzer: {e}")

        # Step 2: Local Acoustic DSP Fallback (AcousticAnalyzer)
        acoustic_stats = AcousticAnalyzer.analyze_audio_file(
            audio_path, target_text, target_has_sokuon=target_has_sokuon, is_question=is_question
        )

        # Step 2: Cloud AI Enhancement if GEMINI_API_KEY is available
        if settings.GEMINI_API_KEY and os.path.exists(audio_path) and os.path.getsize(audio_path) > 300:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=settings.GEMINI_API_KEY)

                with open(audio_path, "rb") as f:
                    audio_bytes = f.read()

                mime_type = "audio/wav" if audio_path.lower().endswith(".wav") else "audio/webm"
                audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)

                prompt = f"""
                Bạn là gia sư phát âm tiếng Nhật thân thiện, tận tâm cho học viên Việt Nam trong ứng dụng Kotoha/LearnSpeak.
                Học viên đang luyện nói câu mẫu:
                - Tiếng Nhật: "{target_text}"
                - Romaji: "{romaji_text or ''}"
                - Nghĩa tiếng Việt: "{vietnamese_text or ''}"

                Nhiệm vụ của bạn:
                1. Nghe kỹ audio và nhận diện chính xác những gì học viên thực sự phát âm (transcribed_text).
                   Nếu học viên im lặng, nói thiếu từ, nói sai từ hoặc nói tiếng Việt/Anh/tạp âm, hãy ghi nhận trung thực.
                2. So khớp từng từ trong câu mẫu:
                   - "correct": phát âm đúng, rõ ràng.
                   - "warning": phát âm gần đúng, nói hơi nhỏ hoặc nuốt âm nhẹ.
                   - "error": phát âm sai, phát âm nhầm từ khác, hoặc bỏ sót hoàn toàn từ đó.
                3. Đánh giá độ chính xác (phoneme_score: từ 0.0 đến 100.0):
                   - BẮT BUỘC CHẤM CHẶT CHẼ, KHÔNG NỂ NANG.
                   - Nếu học viên nói sai hầu hết hoặc im lặng: cho điểm từ 0 đến 25.
                   - Nếu học viên nói thiếu từ: điểm tối đa không được vượt quá tỷ lệ từ nói được (ví dụ chỉ nói 1/2 câu thì tối đa 50 điểm).
                   - Chỉ cho trên 85 điểm khi phát âm chuẩn xác, đầy đủ tất cả các từ trong câu.
                4. Viết lời khuyên cải thiện (ai_advice) bằng tiếng Việt thật dễ hiểu, thực tế:
                   - TUYỆT ĐỐI KHÔNG dùng các thuật ngữ học thuật khó hiểu như "nhịp mora", "mora/giây", "cao độ Heiban", "âm vị".
                   - Nói rõ người dùng đã phát âm chưa đúng hoặc thiếu từ nào (chỉ đích danh từ trong ngoặc 「...」).
                   - Hướng dẫn cụ thể cách làm thế nào để tăng điểm khi nói lại: ví dụ nhấn vào biểu tượng loa để nghe lại từ đó, cách lấy hơi, cách bật âm dứt khoát, hoặc cách ngắt giọng ở âm ngắt (っ).

                Trả về JSON đúng cấu trúc:
                {{
                    "transcribed_text": "chuỗi nhận diện được",
                    "phoneme_score": 85.0,
                    "words_feedback": [
                        {{"word": "từ", "status": "correct", "expected_reading": "romaji"}}
                    ],
                    "ai_advice": "lời khuyên hướng dẫn cụ thể cách tăng điểm"
                }}
                """

                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=[audio_part, prompt],
                    config={"response_mime_type": "application/json"}
                )

                if response.text:
                    parsed = json.loads(response.text)
                    rec_text = parsed.get("transcribed_text", transcribed_text or "")
                    phoneme_sc = float(parsed.get("phoneme_score", 0.0))
                    pitch_sc = float(acoustic_stats.get("pitch_score", 85.0))
                    mora_sc = float(acoustic_stats.get("mora_score", 85.0))
                    pause_sc = float(acoustic_stats.get("pause_score", 85.0))

                    words_fb = parsed.get("words_feedback", [])
                    if not words_fb:
                        local_eval = cls.evaluate_transcription(target_text, rec_text, acoustic_metrics=acoustic_stats)
                        words_fb = local_eval["words_feedback"]

                    # Calculate ratio of matched words
                    total_words = len(words_fb) or 1
                    correct_words = sum(1 for w in words_fb if w.get("status") == "correct")
                    warn_words = sum(1 for w in words_fb if w.get("status") == "warning")
                    word_ratio = (correct_words * 1.0 + warn_words * 0.4) / total_words

                    # Strict penalty for missing or mispronounced words
                    if word_ratio < 0.8:
                        phoneme_sc = min(phoneme_sc, round(word_ratio * 100, 1))

                    # Strict overall score: do not allow acoustic defaults to inflate failing scores!
                    if phoneme_sc < 50.0:
                        overall_sc = phoneme_sc
                    else:
                        overall_sc = round(phoneme_sc * 0.70 + pitch_sc * 0.15 + pause_sc * 0.15, 1)

                    return {
                        "transcribed_text": rec_text,
                        "accuracy_score": phoneme_sc,
                        "fluency_score": round(mora_sc * 0.6 + pause_sc * 0.4, 1),
                        "pronunciation_score": round(phoneme_sc * 0.7 + pitch_sc * 0.3, 1),
                        "overall_score": overall_sc,
                        "phoneme_score": phoneme_sc,
                        "pitch_score": pitch_sc,
                        "mora_score": mora_sc,
                        "pause_score": pause_sc,
                        "mora_pacing": acoustic_stats.get("mora_pacing", 5.4),
                        "pitch_pattern": acoustic_stats.get("pitch_pattern", "Tự nhiên"),
                        "words_feedback": words_fb,
                        "ai_advice": parsed.get("ai_advice", "Hoàn thành bài luyện phát âm."),
                        "is_passed": overall_sc >= 50.0
                    }
            except Exception as e:
                logger.error(f"Gemini audio evaluation error, falling back to local acoustic engine: {e}")

        # Step 3: Local Hybrid Engine (Zero external dependencies)
        return cls.evaluate_transcription(target_text, transcribed_text or "", acoustic_metrics=acoustic_stats)
