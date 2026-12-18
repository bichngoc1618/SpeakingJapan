from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from .phonetic_analyzer import PhoneticAnalysisPackage
from .text_audio_aligner import AlignmentResult
from .audio_preprocessor import AudioQualityMetrics

class SmartFeedbackItem(BaseModel):
    errorType: str           # "LONG_VOWEL" | "SHORT_VOWEL" | "SOKUON" | "HATSUON" | "CONSONANT_ERROR" | "VOWEL_ERROR" | "PITCH_ACCENT" | "FLAT_PITCH" | "RHYTHM_TOO_FAST" | "UNNATURAL_PAUSE" | "UNSTABLE_MORA" | "MISSING_WORD" | "EXTRA_WORD"
    category: str            # "phoneme" | "duration" | "pitch" | "rhythm"
    targetText: str          # Từ hoặc câu chứa lỗi
    affectedUnit: str        # Ký tự/âm cụ thể bị lỗi (ví dụ "あ", "っ", "つ", "ふ")
    severity: str            # "high" | "moderate" | "low"
    confidence: float        # 0.0 -> 1.0 (Ngưỡng tin cậy)
    explanation: str         # Lời giải thích sư phạm tiếng Việt
    recommendation: str      # Hướng dẫn cách khắc phục khẩu hình/nhịp điệu
    practiceSuggestion: str  # Gợi ý luyện tập cụ thể

class SmartFeedbackPackage(BaseModel):
    items: List[SmartFeedbackItem] = []
    strengths: List[str] = []          # Điểm sáng phát âm tốt
    improvements: List[str] = []       # Các điểm cần khắc phục
    summary_vietnamese: str = ""       # Tóm tắt chung có tính khích lệ

class FeedbackClassifier:
    """
    Chuyên gia phân loại lỗi phát âm tiếng Nhật sư phạm cho BORU.
    Phân tích kết quả từ Giai đoạn 1 & 2 thành 4 nhóm lỗi chuẩn:
    A. Lỗi âm vị (Phoneme)
    B. Lỗi trường độ (Duration)
    C. Lỗi cao độ (Pitch Accent)
    D. Lỗi nhịp điệu (Rhythm)
    """

    CONFIDENCE_THRESHOLD = 0.65  # Ngưỡng tin cậy: >= 0.65 mới gắn nhãn lỗi chắc chắn

    # Từ điển hướng dẫn sửa khẩu hình tiếng Nhật cho người Việt
    VIETNAMESE_PRONUNCIATION_TIPS = {
        "ts": {
            "name": "Âm /ts/ (nhóm つ)",
            "tip": "Khép nhẹ hai hàm răng, đặt đầu lưỡi chạm mặt trong răng trên, sau đó bật luồng khí nhẹ qua khe răng mà không làm rung dây thanh quản (khác với âm 'ch' hay 'x' tiếng Việt).",
            "practice": "Luyện đọc chậm: つ (tsu) -> つき (tsuki) -> つくえ (tsukue)."
        },
        "ɸ": {
            "name": "Âm /ɸ/ (âm ふ)",
            "tip": "Khép hờ hai môi lại, thổi luồng khí nhẹ lọt qua khe giữa hai môi. Tuyệt đối không cắn môi dưới vào răng trên như âm 'ph' trong tiếng Việt.",
            "practice": "Luyện đọc: ふ (fu) -> ふね (fune) -> ふじさん (fujisan)."
        },
        "ɾ": {
            "name": "Âm /ɾ/ (hàng ら、り、る、れ、ろ)",
            "tip": "Đầu lưỡi gõ nhẹ một lần vào nướu răng trên rồi thu về ngay (flap consonant), không uốn cong lưỡi sâu như 'r' tiếng Việt và không phát âm cứng như 'l'.",
            "practice": "Luyện đọc: ら (ra) -> り (ri) -> る (ru) -> さくら (sakura)."
        },
        "ɯ": {
            "name": "Nguyên âm [ɯ] (nhóm う)",
            "tip": "Mở miệng phát âm âm 'u' nhưng không chu tròn môi, giữ môi dẹt và thả lỏng cơ mặt.",
            "practice": "Luyện so sánh: う (môi dẹt) khác với 'u' tiếng Việt (môi tròn)."
        },
        "ç": {
            "name": "Âm /ç/ (nhóm ひ、ひゃ、ひゅ、ひょ)",
            "tip": "Nâng thân lưỡi áp sát ngạc cứng, thổi luồng hơi nhẹ qua khe hẹp tạo tiếng xì nhẹ không rung.",
            "practice": "Luyện đọc: ひ (hi) -> ひと (hito) -> ひこうき (hikouki)."
        }
    }

    @classmethod
    def classify(
        cls,
        reference_text: str,
        metrics: AudioQualityMetrics,
        alignment_result: AlignmentResult,
        phonetic_analysis: Optional[PhoneticAnalysisPackage] = None,
        asr_confidence: float = 0.8
    ) -> SmartFeedbackPackage:
        items: List[SmartFeedbackItem] = []
        strengths: List[str] = []
        improvements: List[str] = []

        # -------------------------------------------------------------
        # 1. NHÓM B: LỖI TRƯỜNG ĐỘ (DURATION ERRORS)
        # -------------------------------------------------------------
        if phonetic_analysis:
            # B1. Nguyên âm dài (Long Vowels / Chouon)
            for lv in getattr(phonetic_analysis, "longVowels", []):
                vowel_char = getattr(lv, "kana", "") or getattr(lv, "vowelChar", "") or "あ"
                target_word = getattr(lv, "word", "") or reference_text
                ratio = getattr(lv, "ratioToShort", 0.0) or getattr(lv, "actualRatioToNormal", 1.0)
                status = getattr(lv, "status", "correct")

                if status == "too_short":
                    ratio_pct = int(round(ratio * 100))
                    item = SmartFeedbackItem(
                        errorType="LONG_VOWEL",
                        category="duration",
                        targetText=target_word,
                        affectedUnit=vowel_char,
                        severity="high" if ratio < 1.2 else "moderate",
                        confidence=min(0.98, max(0.70, asr_confidence + 0.1)),
                        explanation=f"Nguyên âm dài 「{vowel_char}」 trong từ 「{target_word}」 chưa được duy trì đủ thời lượng (chỉ đạt {ratio_pct}% so với chuẩn 2 mora).",
                        recommendation="Trong tiếng Nhật, nguyên âm dài chiếm trọn 2 nhịp đập mora. Hãy giữ hơi và kéo dài nguyên âm gấp đôi nguyên âm đơn để không bị nhầm nghĩa.",
                        practiceSuggestion=f"Luyện ngắt nhịp: Hãy đập tay 2 nhịp đều khi phát âm từ 「{target_word}」."
                    )
                    items.append(item)
                    improvements.append(f"Kéo dài nguyên âm 「{vowel_char}」 trong 「{target_word}」 đủ 2 nhịp.")
                elif status in ["correct", "good"]:
                    strengths.append(f"Duy trì trường độ nguyên âm dài rất chuẩn xác ở từ 「{target_word}」.")

            # B2. Âm ngắt (Sokuon っ)
            for gem in getattr(phonetic_analysis, "gemination", []):
                gem_char = getattr(gem, "kana", "っ")
                target_word = getattr(gem, "word", "") or reference_text
                status = getattr(gem, "status", "correct")

                if status == "missing_gemination":
                    item = SmartFeedbackItem(
                        errorType="SOKUON",
                        category="duration",
                        targetText=target_word,
                        affectedUnit=gem_char,
                        severity="high",
                        confidence=0.92,
                        explanation=f"Âm ngắt 「{gem_char}」 trong từ 「{target_word}」 chưa thể hiện rõ khoảng lặng đóng thanh môn.",
                        recommendation="Hãy khựng lại đúng 1 nhịp (khoảng lặng tuyệt đối) trước khi bật phụ âm tiếp theo. Hãy nén hơi ở cổ họng.",
                        practiceSuggestion=f"Luyện so sánh nhịp: Nghe kỹ câu mẫu ở từ 「{target_word}」 và giữ khoảng lặng 1 nhịp trước phụ âm sau."
                    )
                    items.append(item)
                    improvements.append(f"Thể hiện khoảng ngắt 1 nhịp cho âm 「{gem_char}」 ở từ 「{target_word}」.")
                elif status in ["correct", "good"]:
                    strengths.append(f"Khoảng lặng ngắt âm 「{gem_char}」 trong từ 「{target_word}」 rất dứt khoát và đúng nhịp.")

            # B3. Âm mũi (Hatsuon ん)
            for hatsu in (getattr(phonetic_analysis, "nasalSounds", []) or getattr(phonetic_analysis, "moraAnalysis", [])):
                m_type = getattr(hatsu, "type", "") or getattr(hatsu, "moraType", "") or getattr(hatsu, "kana", "")
                m_status = getattr(hatsu, "status", "correct")
                if ("hatsuon" in m_type or m_type == "ん") and m_status in ["too_short", "short", "incomplete"]:
                    item = SmartFeedbackItem(
                        errorType="HATSUON",
                        category="duration",
                        targetText=reference_text,
                        affectedUnit="ん",
                        severity="moderate",
                        confidence=0.85,
                        explanation="Âm mũi 「ん」 bị ngắt quá nhanh hoặc phát âm chưa đủ thời lượng 1 mora độc lập.",
                        recommendation="Âm 「ん」 là một mora hoàn chỉnh có giá trị thời gian bằng một chữ cái thông thường. Hãy giữ âm vang trong khoang mũi trọn 1 nhịp.",
                        practiceSuggestion="Đọc tròn 1 nhịp cho chữ 「ん」 trước khi chuyển sang từ kế tiếp."
                    )
                    items.append(item)
                    improvements.append("Giữ âm mũi 「ん」 đủ thời lượng 1 mora.")
                    break

        # -------------------------------------------------------------
        # 2. NHÓM C: LỖI CAO ĐỘ (PITCH ACCENT ERRORS)
        # -------------------------------------------------------------
        if phonetic_analysis and phonetic_analysis.pitchAccent and phonetic_analysis.pitchAccent.available:
            pa = phonetic_analysis.pitchAccent
            if pa.issues:
                for issue_text in pa.issues:
                    # Kiểm tra độ phẳng của cao độ
                    if "quá phẳng" in issue_text:
                        item = SmartFeedbackItem(
                            errorType="FLAT_PITCH",
                            category="pitch",
                            targetText=reference_text,
                            affectedUnit="F0",
                            severity="moderate",
                            confidence=0.88,
                            explanation="Đường cao độ (Pitch Contour) khá bằng phẳng, giọng nói đều đều chưa thể hiện rõ độ cao thấp tự nhiên của tiếng Nhật Tokyo.",
                            recommendation="Tiếng Nhật là ngôn ngữ trọng âm cao độ (Pitch-accent). Hãy thả lỏng thanh quản để thể hiện rõ mora nào đọc cao (H) và mora nào đọc thấp (L).",
                            practiceSuggestion="Lắng nghe lại mẫu của Sensei và bắt chước sự lượn sóng của ngữ điệu."
                        )
                        items.append(item)
                        improvements.append("Thả lỏng giọng để thể hiện rõ độ cao thấp (Pitch Accent) tự nhiên hơn.")
                    else:
                        item = SmartFeedbackItem(
                            errorType="PITCH_ACCENT",
                            category="pitch",
                            targetText=reference_text,
                            affectedUnit="Accent",
                            severity="low",
                            confidence=0.75,
                            explanation=issue_text,
                            recommendation="Hãy chú ý vị trí hạ giọng (accent nucleus) của từ để nói chuẩn giọng Tokyo.",
                            practiceSuggestion="Tập trung lắng nghe điểm nhấn cao độ của từ mẫu."
                        )
                        items.append(item)
                        improvements.append(issue_text)
            else:
                strengths.append("Đường cao độ tự nhiên, bám sát mẫu ngữ điệu tiếng Nhật chuẩn Tokyo.")

        # -------------------------------------------------------------
        # 3. NHÓM D: LỖI NHỊP ĐIỆU (RHYTHM ERRORS)
        # -------------------------------------------------------------
        if phonetic_analysis and phonetic_analysis.rhythm:
            rhy = phonetic_analysis.rhythm
            if rhy.speakingRateMoraPerSec > 8.0:
                item = SmartFeedbackItem(
                    errorType="RHYTHM_TOO_FAST",
                    category="rhythm",
                    targetText=reference_text,
                    affectedUnit="Speed",
                    severity="moderate",
                    confidence=0.90,
                    explanation=f"Tốc độ nói hiện tại ({rhy.speakingRateMoraPerSec} mora/giây) khá nhanh, dễ làm nuốt âm hoặc mất độ chính xác của các nguyên âm.",
                    recommendation="Hãy giảm tốc độ nói xuống mức 4.0 - 6.0 mora/giây để phát âm tròn vành rõ chữ từng âm tiết.",
                    practiceSuggestion="Nói chậm lại một chút và kiểm soát hơi thở đều đặn."
                )
                items.append(item)
                improvements.append("Nói chậm lại một chút để các âm vị được tròn vành rõ chữ.")
            elif getattr(rhy, "isochronyStatus", "") in ["good", "fluent_isochronous"] or getattr(rhy, "evaluation", "") == "fluent_isochronous":
                strengths.append(f"Tốc độ nói vừa vặn ({rhy.speakingRateMoraPerSec} mora/giây), nhịp điệu mora đều đặn tự nhiên.")

            if rhy.nPVI > 65.0 and rhy.speakingRateMoraPerSec >= 3.5:
                item = SmartFeedbackItem(
                    errorType="UNSTABLE_MORA",
                    category="rhythm",
                    targetText=reference_text,
                    affectedUnit="nPVI",
                    severity="low",
                    confidence=0.72,
                    explanation="Thời lượng giữa các âm tiết dao động không đồng đều (chỉ số nPVI hơi cao).",
                    recommendation="Tiếng Nhật có nhịp đẳng thời mora (mora-timed rhythm), nghĩa là mỗi âm tiết cơ bản chiếm một khoảng thời gian xấp xỉ nhau.",
                    practiceSuggestion="Hãy đập nhịp đều đặn theo từng mora giống như nhịp máy gõ nhịp (metronome)."
                )
                items.append(item)
                improvements.append("Giữ thời lượng các âm tiết cơ bản đồng đều nhau.")

        if metrics.max_pause_sec > 2.0:
            item = SmartFeedbackItem(
                errorType="UNNATURAL_PAUSE",
                category="rhythm",
                targetText=reference_text,
                affectedUnit="Pause",
                severity="moderate",
                confidence=0.95,
                explanation=f"Phát hiện khoảng dừng dài ({metrics.max_pause_sec} giây) ngắt quãng giữa câu nói.",
                recommendation="Hãy ghép nối các từ liền mạch hơn, chỉ ngắt hơi tại các dấu ngắt câu hoặc trợ từ.",
                practiceSuggestion="Tập đọc nhẩm câu thoại 1-2 lần cho trơn tru trước khi bấm nút thu âm."
            )
            items.append(item)
            improvements.append("Hạn chế khoảng ngập ngừng dài giữa chừng câu nói.")

        # -------------------------------------------------------------
        # 4. NHÓM A: LỖI ÂM VỊ (PHONEME & ALIGNMENT ERRORS)
        # -------------------------------------------------------------
        # A1. Thiếu từ (Missing Words)
        if alignment_result.missing_words:
            missing_str = ", ".join([f"「{w}」" for w in alignment_result.missing_words])
            item = SmartFeedbackItem(
                errorType="MISSING_WORD",
                category="phoneme",
                targetText=reference_text,
                affectedUnit=missing_str,
                severity="high",
                confidence=0.95,
                explanation=f"Bạn đã bỏ sót từ: {missing_str} trong câu thoại chuẩn.",
                recommendation="Hãy lắng nghe lại và đọc trọn vẹn cả câu mà không bỏ sót từ nào.",
                practiceSuggestion=f"Tập trung đọc rõ từ {missing_str} khi luyện lại."
            )
            items.append(item)
            improvements.append(f"Đọc đầy đủ các từ bị bỏ sót: {missing_str}.")

        # A2. Thừa từ (Extra Words)
        if alignment_result.extra_words:
            extra_str = ", ".join([f"「{w}」" for w in alignment_result.extra_words[:2]])
            item = SmartFeedbackItem(
                errorType="EXTRA_WORD",
                category="phoneme",
                targetText=reference_text,
                affectedUnit=extra_str,
                severity="low",
                confidence=0.85,
                explanation=f"Phát hiện từ thừa không có trong câu chuẩn: {extra_str}.",
                recommendation="Hãy bám sát nội dung câu chuẩn, tránh phát âm thêm các từ đệm ngoài câu.",
                practiceSuggestion="Đọc đúng theo văn bản hướng dẫn trên màn hình."
            )
            items.append(item)

        # A3. Chi tiết từng từ và từng âm vị (Phoneme Mispronunciation)
        for aw in alignment_result.aligned_words:
            if aw.status == "correct":
                strengths.append(f"Phát âm chính xác từ 「{aw.word}」 ({aw.expected_reading}).")
                continue

            # Phân tích từng phone trong từ lỗi/cảnh báo
            for p in aw.phones:
                if p.status in ["error", "warning"]:
                    phone_key = p.phone.lower()
                    tip_data = cls.VIETNAMESE_PRONUNCIATION_TIPS.get(phone_key)
                    if not tip_data:
                        # Kiểm tra xem có thuộc âm /ts/, /ɸ/, /ɾ/, /ɯ/ không
                        for k, val in cls.VIETNAMESE_PRONUNCIATION_TIPS.items():
                            if k in phone_key or k in p.ipa:
                                tip_data = val
                                break

                    # Tính confidence cho lỗi âm vị: Dựa vào confidence tổng thể và điểm của phone
                    # Điểm càng thấp + ASR confidence cao -> confidence của lỗi càng cao
                    phone_err_confidence = round(min(0.95, max(0.60, asr_confidence * (1.0 - (p.score / 200.0)))), 2)

                    if tip_data:
                        expl = f"Âm vị [{p.ipa or p.phone}] trong từ 「{aw.word}」 phát âm chưa chuẩn ({tip_data['name']})."
                        recom = tip_data["tip"]
                        sugg = tip_data["practice"]
                    else:
                        expl = f"Âm vị [{p.ipa or p.phone}] trong từ 「{aw.word}」 chưa đạt độ rõ ràng chuẩn xác."
                        recom = f"Chú ý khẩu hình miệng khi phát âm âm [{p.ipa or p.phone}], tránh phát âm theo thói quen tiếng Việt."
                        sugg = f"Nghe lại mẫu phát âm của từ 「{aw.word}」 ({aw.expected_reading})."

                    item = SmartFeedbackItem(
                        errorType="CONSONANT_ERROR" if p.phone not in ['a', 'i', 'u', 'e', 'o'] else "VOWEL_ERROR",
                        category="phoneme",
                        targetText=aw.word,
                        affectedUnit=p.ipa or p.phone,
                        severity="high" if p.status == "error" else "moderate",
                        confidence=phone_err_confidence,
                        explanation=expl,
                        recommendation=recom,
                        practiceSuggestion=sugg
                    )
                    items.append(item)
                    improvements.append(f"Chỉnh sửa âm [{p.ipa or p.phone}] trong từ 「{aw.word}」.")

        # Lọc bớt trùng lặp trong strengths và improvements
        strengths = list(dict.fromkeys(strengths))[:4]
        improvements = list(dict.fromkeys(improvements))[:4]

        # Sinh lời tóm tắt sư phạm chung
        if not items:
            summary_vi = "Tuyệt vời! Bạn phát âm rất chuẩn xác, nhịp điệu và ngữ điệu tự nhiên như người bản xứ."
        elif len(items) <= 2 and all(it.severity != "high" for it in items):
            summary_vi = "Rất tốt! Bạn đã phát âm đúng phần lớn câu, chỉ cần chú ý tinh chỉnh một vài điểm nhỏ để hoàn hảo hơn."
        else:
            summary_vi = "Khá tốt! Bạn đã nắm được nội dung câu. Hãy xem các hướng dẫn chỉnh khẩu hình và nhịp điệu bên dưới để cải thiện điểm số nhé."

        return SmartFeedbackPackage(
            items=items,
            strengths=strengths,
            improvements=improvements,
            summary_vietnamese=summary_vi
        )
