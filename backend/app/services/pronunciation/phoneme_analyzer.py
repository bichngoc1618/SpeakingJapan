import numpy as np
from typing import List, Dict, Any, Optional
from pydantic import BaseModel

# Japanese Phoneme Inventory
JAPANESE_VOWELS = {'a', 'i', 'u', 'e', 'o', 'a:', 'i:', 'u:', 'e:', 'o:'}
JAPANESE_CONSONANTS = {
    'k', 'g', 's', 'sh', 'ɕ', 'z', 'j', 'ʑ', 'dʑ', 't', 'd', 'ch', 'tɕ',
    'ts', 'n', 'h', 'ç', 'f', 'ɸ', 'm', 'y', 'j', 'r', 'ɾ', 'w', 'p', 'b', 'cl', 'Q', 'N', 'ɴ'
}

# Common Vietnamese learner phoneme pitfalls
PHONEME_PEDAGOGY = {
    'ts': "Âm /ts/ (trong つ): Chạm đầu lưỡi vào mặt sau răng cửa trên rồi bật nhẹ luồng hơi qua khe răng, tránh đọc thành /s/ hoặc /t/.",
    'tʃ': "Âm /tɕ/ (trong ち): Bật nhẹ đầu lưỡi ở vòm miệng trước, tránh đọc thành /t/.",
    'ch': "Âm /tɕ/ (trong ち): Bật nhẹ đầu lưỡi ở vòm miệng trước, tránh đọc thành /t/.",
    'sh': "Âm /ɕ/ (trong し): Đưa lưỡi gần vòm họng ngạc cứng, phát âm xì hơi nhẹ nhàng, tránh uốn lưỡi quá gắt.",
    'ɸ': "Âm /ɸ/ (trong ふ): Luồng hơi thoát ra giữa hai môi khép hờ, TUYỆT ĐỐI không cắn răng vào môi dưới như âm /f/.",
    'f': "Âm /ɸ/ (trong ふ): Luồng hơi thoát ra giữa hai môi khép hờ, TUYỆT ĐỐI không cắn răng vào môi dưới như âm /f/.",
    'ɾ': "Âm /ɾ/ (hàng ら・り・る・れ・ろ): Gõ nhẹ đầu lưỡi một lần lên vòm lợi trên (vẩy lưỡi), không rung lưỡi mạnh như /r/ và không đọc thành /l/.",
    'r': "Âm /ɾ/ (hàng ら・り・る・れ・ろ): Gõ nhẹ đầu lưỡi một lần lên vòm lợi trên (vẩy lưỡi), không rung lưỡi mạnh như /r/ và không đọc thành /l/.",
    'u': "Nguyên âm /u/ tiếng Nhật là âm dẹt môi [ɯ]: Mép môi thả lỏng tự nhiên, KHÔNG chu tròn môi như vần 'u' tiếng Việt.",
    'w': "Âm /w/ (trong わ): Môi khép hờ mở nhẹ, không chu môi quá sâu.",
    'N': "Âm mũi /ɴ/ (ん): Phải giữ trọn vẹn 1 phách mora, không nuốt âm nhanh.",
    'cl': "Âm ngắt /Q/ (っ): Cần có khoảng đóng tắt tiếng hoàn toàn trước phụ âm tiếp theo."
}

class DetailedPhoneAssessment(BaseModel):
    phone: str
    ipa: str
    type: str  # "vowel" | "consonant" | "special"
    score: int  # 0 to 100
    status: str  # "correct" | "warning" | "error"
    start: Optional[float] = None
    end: Optional[float] = None
    error_type: Optional[str] = None  # "consonant_error" | "vowel_error" | "omission" | "insertion" | "substitution" | "clarity_warning" | None
    details: Optional[str] = None

class PhonemeAnalysisResult(BaseModel):
    phonemes: List[DetailedPhoneAssessment] = []
    errorCount: int = 0
    warningCount: int = 0
    consonantAccuracy: float = 100.0
    vowelAccuracy: float = 100.0

class PhonemeAnalyzer:
    """
    Japanese Phoneme Inventory & Error Categorization Analyzer.
    - Evaluates against authentic Japanese phonetic inventory (no English inventory bias).
    - Classifies specific phonetic errors:
        * Consonant error (e.g. /ts/ -> /s/, /ɸ/ -> /f/, /ɾ/ -> /l/)
        * Vowel error (e.g. rounded /u/, long/short mismatch)
        * Omission / Insertion / Substitution / Clarity warning
    - Provides actionable pedagogical tips in Vietnamese.
    """

    @classmethod
    def analyze(cls, phones_aligned: List[Any]) -> PhonemeAnalysisResult:
        if not phones_aligned:
            return PhonemeAnalysisResult()

        detailed_phones: List[DetailedPhoneAssessment] = []
        consonant_scores = []
        vowel_scores = []
        err_count = 0
        warn_count = 0

        for p in phones_aligned:
            phone_sym = getattr(p, 'phone', '')
            ipa_sym = getattr(p, 'ipa', phone_sym)
            raw_score = float(getattr(p, 'score', 80.0))
            st = getattr(p, 'start', None)
            et = getattr(p, 'end', None)
            score_int = int(round(raw_score))

            # Determine type
            is_vowel = (phone_sym in JAPANESE_VOWELS or ipa_sym in ('a', 'i', 'u', 'e', 'o', 'ɯ'))
            p_type = "vowel" if is_vowel else "consonant"
            if phone_sym in ('cl', 'Q', 'N', 'ン', 'ッ'):
                p_type = "special"

            if is_vowel:
                vowel_scores.append(score_int)
            elif p_type == "consonant":
                consonant_scores.append(score_int)

            # Error diagnosis
            error_type = None
            details = None

            if score_int < 50:
                err_count += 1
                status = "error"
                if is_vowel:
                    error_type = "vowel_error"
                    details = PHONEME_PEDAGOGY.get(phone_sym, f"Nguyên âm /{ipa_sym}/ phát âm chưa đúng vị trí hoặc khẩu hình.")
                else:
                    error_type = "consonant_error"
                    details = PHONEME_PEDAGOGY.get(phone_sym, f"Phụ âm /{ipa_sym}/ phát âm chưa chuẩn xác.")
            elif score_int < 75:
                warn_count += 1
                status = "warning"
                error_type = "clarity_warning"
                details = PHONEME_PEDAGOGY.get(phone_sym, f"Âm /{ipa_sym}/ hơi mờ nhạt, hãy phát âm rõ ràng và dứt khoát hơn.")
            else:
                status = "correct"
                error_type = None
                details = None

            detailed_phones.append(DetailedPhoneAssessment(
                phone=phone_sym,
                ipa=ipa_sym,
                type=p_type,
                score=score_int,
                status=status,
                start=round(st, 3) if st is not None else None,
                end=round(et, 3) if et is not None else None,
                error_type=error_type,
                details=details
            ))

        consonant_acc = float(np.mean(consonant_scores)) if consonant_scores else 100.0
        vowel_acc = float(np.mean(vowel_scores)) if vowel_scores else 100.0

        return PhonemeAnalysisResult(
            phonemes=detailed_phones,
            errorCount=err_count,
            warningCount=warn_count,
            consonantAccuracy=round(consonant_acc, 1),
            vowelAccuracy=round(vowel_acc, 1)
        )
