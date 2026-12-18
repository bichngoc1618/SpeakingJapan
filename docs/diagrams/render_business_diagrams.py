import os
from diagram_theme import (
    PALETTE,
    create_canvas,
    draw_card,
    draw_wrapped_text,
    get_font,
    text_size,
)

OUT_DIR = os.path.dirname(os.path.abspath(__file__))


# ==============================================================================
# 1. FIG 2.1 - COMPETITOR COMPARISON MATRIX
# ==============================================================================
def render_fig_2_1():
    W, H = 2860, 1840
    img, draw, _ = create_canvas(
        W,
        H,
        "MA TRẬN ĐỐI SÁNH GIẢI PHÁP BORU (learnSpeak) VỚI CÁC ỨNG DỤNG HỌC NGOẠI NGỮ PHỔ BIẾN",
        "Đánh giá theo 8 tiêu chí cốt lõi về phương pháp phản xạ giao tiếp tiếng Nhật, chấm điểm ngữ âm AI, nhân vật 3D VRM và kết nối ôn tập SRS",
    )

    cols = [
        ("Tiêu chí đánh giá kỹ thuật & sư phạm", 660, PALETTE["navy_dark"], "#F8FAFC"),
        ("Duolingo\n(Gamified App)", 395, PALETTE["slate"], "#FFFFFF"),
        ("ELSA Speak\n(AI Pronunciation)", 415, PALETTE["slate"], "#FFFFFF"),
        ("HeyJapan\n(JLPT / Cơ bản)", 395, PALETTE["slate"], "#FFFFFF"),
        ("Mazii + Anki\n(Từ điển & SRS)", 405, PALETTE["slate"], "#FFFFFF"),
        ("BORU • learnSpeak\n(Giải pháp Đề tài)", 470, PALETTE["navy"], "#EFF6FF"),
    ]

    # Status codes: ("FULL", badge_label, detail), ("PART", badge_label, detail), ("NONE", badge_label, detail)
    rows = [
        (
            "1. Chuyên biệt cho giao tiếp tiếng Nhật sơ cấp (từ con số 0)",
            ("PART", "Một phần", "Đa ngôn ngữ, nặng ghép câu dịch thuật"),
            ("NONE", "Không hỗ trợ", "Tập trung chuyên sâu vào tiếng Anh"),
            ("FULL", "Hỗ trợ tốt", "Từ vựng, ngữ pháp & mẫu câu JLPT N5-N3"),
            ("PART", "Công cụ tra cứu", "Mạnh về tra từ, thiếu lộ trình dẫn dắt"),
            ("FULL", "Trọng tâm cốt lõi", "Lộ trình 4 đảo mùa (26 ải) từ chào hỏi tới hội thoại thực tế"),
        ),
        (
            "2. Học qua Video hội thoại thực tế kèm phụ đề đa tầng",
            ("NONE", "Không có", "Câu đơn tĩnh, không có video ngữ cảnh"),
            ("PART", "Đoạn mẫu ngắn", "Có video/âm mẫu tiếng Anh, không tiếng Nhật"),
            ("PART", "Hạn chế", "Chủ yếu âm thanh tĩnh & hình minh họa 2D"),
            ("NONE", "Không có", "Chỉ hiển thị mục từ điển và thẻ chữ tĩnh"),
            ("FULL", "Đầy đủ 4 lớp", "Video thực tế đồng bộ Kanji, Furigana, Romaji & nghĩa Việt"),
        ),
        (
            "3. Tách biệt Bắt chước (Shadowing) & Tự nhớ Phản xạ (không câu mẫu)",
            ("NONE", "Không tách biệt", "Nhìn chữ chọn đáp án hoặc đọc lại câu hiện sẵn"),
            ("PART", "Thiên về đọc mẫu", "Đọc theo văn bản hiển thị để chấm phát âm"),
            ("NONE", "Không có", "Luyện tập trắc nghiệm nhận diện mặt chữ"),
            ("PART", "Gợi nhớ thẻ tĩnh", "Nhớ mặt chữ thẻ Anki, không bắt buộc bật âm"),
            ("FULL", "Chu trình 2 giai đoạn", "GĐ1 Shadowing -> GĐ2 ẩn chữ & tắt loa mẫu, tự tái tạo từ trí nhớ"),
        ),
        (
            "4. Chấm phát âm tiếng Nhật (Âm vị Mora + Cao độ F0 & Nhịp nPVI)",
            ("PART", "Cơ bản", "Nhận diện đúng/sai cấp câu qua STT chung"),
            ("NONE", "Khác ngôn ngữ", "Chấm âm vị sâu nhưng chỉ dành cho tiếng Anh"),
            ("PART", "Cơ bản", "So khớp văn bản nhận dạng giọng nói đơn giản"),
            ("NONE", "Không chấm nói", "Chỉ phát âm mẫu TTS để người học tự nghe"),
            ("FULL", "Chấm 2 tầng CPU", "Pronunciada ZIPA ONNX + Faster-Whisper + Praat F0 & nPVI"),
        ),
        (
            "5. Đối thoại nhập vai AI tình huống & thử thách Boss cuối chương",
            ("PART", "Gói trả phí Max", "Roleplay giới hạn ở một số cặp ngôn ngữ lớn"),
            ("PART", "Tiếng Anh AI", "Hội thoại AI tiếng Anh, chưa hỗ trợ tiếng Nhật"),
            ("NONE", "Không hỗ trợ", "Chưa có đối thoại nhập vai tự do theo kịch bản"),
            ("NONE", "Không hỗ trợ", "Không có tác nhân hội thoại tương tác"),
            ("FULL", "Tích hợp sẵn", "AI Speaking có Ví gợi ý 3 cấp + Chapter Boss 4 pha không gợi ý"),
        ),
        (
            "6. Bạn đồng hành 3D VRM nhép miệng & phản hồi cảm xúc thời gian thực",
            ("PART", "Nhân vật 2D", "Hoạt ảnh 2D Lottie cố định theo sự kiện"),
            ("NONE", "Giao diện phẳng", "Trợ lý biểu tượng 2D/3D tĩnh, không chuẩn VRM"),
            ("PART", "Linh vật 2D", "Hình vẽ minh họa 2D trang trí màn hình"),
            ("NONE", "Không có", "Giao diện tra cứu học thuật thuần túy"),
            ("FULL", "3D VRM WebGL", "Amai & Mika (PersistentVRMHost) lip-sync 5 nguyên âm & nhận quà 7s"),
        ),
        (
            "7. Bút Highlight trên video liên thông Từ điển Mazii & SRS Speak-to-Flip",
            ("NONE", "Không liên thông", "Từ vựng cố định theo bài, không tra Hán tự sâu"),
            ("NONE", "Không hỗ trợ", "Không có sổ tay Hán tự tiếng Nhật"),
            ("PART", "Sổ từ nội bộ", "Lưu từ trong bài nhưng ôn tập trắc nghiệm bấm chọn"),
            ("FULL", "Thế mạnh tra cứu", "Từ điển Mazii & SRS mạnh nhưng tách rời bài luyện nói"),
            ("FULL", "Khép kín 1 chạm", "Bút chạm từ video -> Cache Mazii -> Tự gom câu <80% -> Đọc để lật thẻ"),
        ),
        (
            "8. Tối ưu chi phí suy luận cục bộ & Mở miễn phí lộ trình cốt lõi",
            ("PART", "Giới hạn Tim/Quảng cáo", "Cơ chế trừ Tim (Hearts) khi sai gây gián đoạn"),
            ("NONE", "Khóa lượt miễn phí", "Giới hạn chặt số bài chấm AI sâu mỗi ngày"),
            ("PART", "Freemium khóa chương", "Khóa nhiều bài học nâng cao sau tường thu phí"),
            ("FULL", "Miễn phí tra cứu", "Miễn phí tính năng cốt lõi (có quảng cáo trên Mazii)"),
            ("FULL", "100% CPU Local + Cache", "ONNX/Whisper chạy CPU (380MB RAM) + Cache từ điển, không giới hạn Tim"),
        ),
    ]

    x_start = 60
    y_header = 175
    header_h = 84
    row_h = 182

    f_ch = get_font(20, bold=True)
    f_crit = get_font(19, bold=True)
    f_badge = get_font(15, bold=True)
    f_cell = get_font(16, bold=False)

    # Draw Column Backgrounds & Headers
    cx = x_start
    col_bounds = []
    for idx, (ctitle, cw, hcol, bgcol) in enumerate(cols):
        x1, x2 = cx, cx + cw
        col_bounds.append((x1, x2, cw, hcol, bgcol))
        total_h = header_h + len(rows) * row_h
        is_boru = idx == len(cols) - 1
        draw.rectangle([x1, y_header, x2, y_header + total_h], fill=bgcol, outline=PALETTE["navy"] if is_boru else PALETTE["border"], width=3 if is_boru else 1)
        draw.rectangle([x1, y_header, x2, y_header + header_h], fill=hcol)
        draw_wrapped_text(draw, x1 + 12, y_header + 14, ctitle, f_ch, cw - 24, fill="#FFFFFF", line_gap=4, align="center")
        cx += cw

    # Draw Rows
    for r_idx, row in enumerate(rows):
        ry1 = y_header + header_h + r_idx * row_h
        ry2 = ry1 + row_h
        # Alternating subtle stripe on non-BORU columns
        for c_idx, (x1, x2, cw, _, bgcol) in enumerate(col_bounds):
            if c_idx < len(col_bounds) - 1 and r_idx % 2 == 1:
                draw.rectangle([x1 + 1, ry1, x2 - 1, ry2], fill="#F8FAFC")
            draw.line([(x1, ry2), (x2, ry2)], fill=PALETTE["border"], width=2)

        # Criterion column 0
        x1, x2, cw, _, _ = col_bounds[0]
        draw_wrapped_text(draw, x1 + 20, ry1 + 36, row[0], f_crit, cw - 40, fill=PALETTE["navy_dark"], line_gap=7)

        # Competitor cells 1..5
        def draw_status_icon(kind: str, icx: int, icy: int, fg: str):
            if kind == "FULL":
                draw.line([(icx - 6, icy), (icx - 2, icy + 5), (icx + 7, icy - 5)], fill=fg, width=3)
            elif kind == "PART":
                draw.ellipse([icx - 6, icy - 6, icx + 6, icy + 6], outline=fg, width=2)
                draw.pieslice([icx - 6, icy - 6, icx + 6, icy + 6], start=90, end=270, fill=fg)
            else:
                draw.line([(icx - 5, icy - 5), (icx + 5, icy + 5)], fill=fg, width=2)
                draw.line([(icx - 5, icy + 5), (icx + 5, icy - 5)], fill=fg, width=2)

        for c_idx in range(1, 6):
            st_code, st_label, detail = row[c_idx]
            x1, x2, cw, _, _ = col_bounds[c_idx]
            is_boru = c_idx == 5
            if st_code == "FULL":
                b_bg = "#1E3A8A" if is_boru else "#DCFCE7"
                b_fg = "#FFFFFF" if is_boru else "#15803D"
                b_bd = "#1E3A8A" if is_boru else "#86EFAC"
            elif st_code == "PART":
                b_bg = "#FEF3C7"
                b_fg = "#B45309"
                b_bd = "#FCD34D"
            else:
                b_bg = "#F1F5F9"
                b_fg = "#64748B"
                b_bd = "#CBD5E1"

            pw, ph = text_size(draw, st_label, f_badge)
            px1 = x1 + 18
            py1 = ry1 + 18
            pill_h = ph + 14
            draw.rounded_rectangle([px1, py1, px1 + pw + 44, py1 + pill_h], radius=12, fill=b_bg, outline=b_bd, width=2)
            draw_status_icon(st_code, px1 + 16, py1 + pill_h // 2, b_fg)
            draw.text((px1 + 30, py1 + 5), st_label, font=f_badge, fill=b_fg)

            draw_wrapped_text(
                draw,
                x1 + 18,
                py1 + pill_h + 12,
                detail,
                get_font(16, bold=is_boru),
                cw - 36,
                fill=PALETTE["navy_dark"] if is_boru else PALETTE["slate"],
                line_gap=6,
            )

    # Re-stroke BORU highlight border cleanly on top
    bx1, bx2, _, _, _ = col_bounds[-1]
    draw.rectangle([bx1, y_header, bx2, y_header + header_h + len(rows) * row_h], outline=PALETTE["navy"], width=4)

    # Legend footer with vector icons (zero missing-glyph boxes)
    leg_y = y_header + header_h + len(rows) * row_h + 16
    f_leg = get_font(18, bold=True)
    draw.text((64, leg_y + 4), "Chú giải mức độ đáp ứng:", font=f_leg, fill=PALETTE["navy_dark"])
    legend_items = [
        ("FULL", "Đầy đủ / Chuyên sâu", "#DCFCE7", "#15803D", "#86EFAC", 330),
        ("PART", "Hỗ trợ một phần / Giới hạn", "#FEF3C7", "#B45309", "#FCD34D", 615),
        ("NONE", "Không hỗ trợ / Khác ngôn ngữ", "#F1F5F9", "#64748B", "#CBD5E1", 965),
    ]
    for lkind, ltxt, lbg, lfg, lbd, lx in legend_items:
        lw, lh = text_size(draw, ltxt, f_badge)
        ph = lh + 12
        draw.rounded_rectangle([lx, leg_y + 2, lx + lw + 44, leg_y + 2 + ph], radius=11, fill=lbg, outline=lbd, width=2)
        if lkind == "FULL":
            draw.line([(lx + 10, leg_y + 2 + ph // 2), (lx + 14, leg_y + 7 + ph // 2), (lx + 23, leg_y - 3 + ph // 2)], fill=lfg, width=3)
        elif lkind == "PART":
            icy = leg_y + 2 + ph // 2
            draw.ellipse([lx + 10, icy - 6, lx + 22, icy + 6], outline=lfg, width=2)
            draw.pieslice([lx + 10, icy - 6, lx + 22, icy + 6], start=90, end=270, fill=lfg)
        else:
            icy = leg_y + 2 + ph // 2
            draw.line([(lx + 11, icy - 5), (lx + 21, icy + 5)], fill=lfg, width=2)
            draw.line([(lx + 11, icy + 5), (lx + 21, icy - 5)], fill=lfg, width=2)
        draw.text((lx + 30, leg_y + 6), ltxt, font=f_badge, fill=lfg)

    out_path = os.path.join(OUT_DIR, "fig_2_1_competitor_comparison.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


# ==============================================================================
# 2. FIG 2.2 - SWOT MATRIX
# ==============================================================================
def render_fig_2_2():
    W, H = 2800, 1840
    img, draw, _ = create_canvas(
        W,
        H,
        "MA TRẬN PHÂN TÍCH SWOT CỦA DỰ ÁN HỌC GIAO TIẾP TIẾNG NHẬT BORU (learnSpeak)",
        "Đánh giá khách quan năng lực nội tại của phiên bản MVP hiện tại và các yếu tố cơ hội - thách thức từ thị trường EdTech Việt - Nhật",
    )

    quads = [
        (
            (60, 175, 1380, 845),
            "S — ĐIỂM MẠNH NỘI TẠI (STRENGTHS)",
            "#1E3A8A",
            "#EFF6FF",
            [
                "S1. Chu trình học phản xạ khép kín tách bạch rõ Giai đoạn 1 (Video Shadowing bắt chước mẫu) và Giai đoạn 2 (Luyện Phản Xạ tự nhớ & tái tạo câu không nghe mẫu).",
                "S2. Engine chấm phát âm tiếng Nhật 2 tầng chạy song song 100% trên CPU (Pronunciada ZIPA ONNX + Faster-Whisper + Praat F0/nPVI), độ trễ ~1,1 giây, RAM chỉ 380 MB.",
                "S3. Kiến trúc nhân vật đồng hành 3D VRM đơn phiên bản (PersistentVRMHost) cho Amai & Mika nhép miệng mượt mà, chống rò rỉ bộ nhớ GPU trên di động.",
                "S4. Tích hợp Bút Highlight trên video với bộ nhớ đệm từ điển Mazii (word_dictionary_cache), tự gom câu < 80% và thẻ nhớ SRS Speak-to-Flip.",
            ],
        ),
        (
            (1420, 175, 2740, 845),
            "W — ĐIỂM YẾU & HẠN CHẾ HIỆN TẠI (WEAKNESSES)",
            "#475569",
            "#F8FAFC",
            [
                "W1. Độ phủ video tự sản xuất mới hoàn thiện ở Chương 1 (08 video gốc) và Chương 2 (04 video gốc); Chương 3 và 4 đang tạm ánh xạ video Chương 1 để kiểm thử luồng 4 mùa.",
                "W2. Tập dữ liệu kiểm chuẩn nội bộ BORU-JaVi-Bench-v1.0 mới có 16 mẫu âm thanh; các nhãn siêu đoạn tính (PITCH_ACCENT, SOKUON) còn nhạy với tạp âm micro phòng ồn.",
                "W3. Ứng dụng hiện chạy qua Expo Web và Expo Go, chưa phát hành bản dựng độc lập trên App Store / Google Play và chưa khảo sát người dùng thực địa quy mô lớn.",
                "W4. Các luồng Faster-Whisper và Parselmouth thực thi trên CPU máy chủ sẽ cần hàng đợi phân tán (Worker Queue) khi lượng truy cập đồng thời tăng cao.",
            ],
        ),
        (
            (60, 880, 1380, 1530),
            "O — CƠ HỘI THỊ TRƯỜNG & CÔNG NGHỆ (OPPORTUNITIES)",
            "#0F766E",
            "#F0FDFA",
            [
                "O1. Nhu cầu học giao tiếp tiếng Nhật thực hành của sinh viên CNTT (kỹ sư cầu nối BrSE), thực tập sinh, du học sinh và khách du lịch Việt - Nhật tăng trưởng bền vững.",
                "O2. Khoảng trống thị trường rõ rệt: đa số ứng dụng hiện có tại Việt Nam thiên về luyện thi trắc nghiệm JLPT hoặc chỉ chuyên chấm phát âm tiếng Anh.",
                "O3. Thế hệ người học trẻ (Gen Z) yêu thích thẩm mỹ Anime RPG 4 mùa Nhật Bản và phương thức học ngắn gọn Micro-learning 10 – 15 phút mỗi ngày trên điện thoại.",
                "O4. Sự phát triển của thời gian chạy ONNX trên thiết bị di động mở ra khả năng đưa mô hình chấm âm vị xuống chạy trực tiếp trên máy người học (On-device AI).",
            ],
        ),
        (
            (1420, 880, 2740, 1530),
            "T — THÁCH THỨC & RỦI RO BÊN NGOÀI (THREATS)",
            "#B45309",
            "#FFFBEB",
            [
                "T1. Áp lực cạnh tranh thương hiệu và ngân sách marketing từ các nền tảng học ngoại ngữ đa quốc gia quy mô lớn (Duolingo, HeyJapan, Mazii).",
                "T2. Rủi ro biến động chính sách giá, giới hạn tần suất gọi (rate-limit) hoặc thay đổi cấu trúc phản hồi từ các API đám mây bên thứ ba (LLM, từ điển trực tuyến).",
                "T3. Môi trường thu âm thực tế của người học trên thiết bị di động rất đa dạng (tiếng ồn quán cà phê, micro tai nghe chất lượng thấp) dễ ảnh hưởng độ ổn định điểm số.",
                "T4. Tâm lý ngại nói to ngoại ngữ ở giai đoạn đầu khiến tỷ lệ rời bỏ ứng dụng trong 7 ngày đầu của nhóm tự học thường ở mức cao nếu thiếu cơ chế giữ chân.",
            ],
        ),
    ]

    f_item = get_font(19, bold=False)
    f_num = get_font(19, bold=True)

    for box, title, hcol, bg, items in quads:
        draw_card(draw, box, fill=bg, outline=hcol, radius=18, width=3, header_text=title, header_fill=hcol, header_height=52, header_font_size=22)
        x1, y1, x2, _ = box
        cy = y1 + 72
        for it in items:
            code, rest = it.split(". ", 1)
            # Small pill badge for S1/W1/O1/T1
            draw.rounded_rectangle([x1 + 24, cy + 2, x1 + 76, cy + 34], radius=8, fill=hcol)
            cw, _ = text_size(draw, code, f_num)
            draw.text((x1 + 50 - cw // 2, cy + 4), code, font=f_num, fill="#FFFFFF")
            next_y = draw_wrapped_text(draw, x1 + 94, cy, rest, f_item, (x2 - x1) - 120, fill=PALETTE["slate_dark"], line_gap=7)
            cy = max(next_y + 18, cy + 124)

    # Bottom Strategic Combination Strip (S-O, W-O, S-T, W-T)
    draw_card(
        draw,
        (60, 1565, 2740, 1785),
        fill="#FFFFFF",
        outline=PALETTE["navy_dark"],
        radius=16,
        width=3,
        header_text="ĐỊNH HƯỚNG CHIẾN LƯỢC TRỌNG TÂM RÚT RA TỪ MA TRẬN SWOT",
        header_fill=PALETTE["navy_dark"],
        header_height=44,
        header_font_size=20,
    )
    strat_text = (
        "• Chiến lược S-O (Tận dụng thế mạnh nắm bắt cơ hội): Định vị BORU vào phân khúc ngách \"Luyện phản xạ nói tiếng Nhật cùng bạn đồng hành 3D VRM\" cho sinh viên CNTT & người mới bắt đầu.\n"
        "• Chiến lược S-T & W-T (Giảm phụ thuộc & Lọc nhiễu): Phát huy chấm điểm ONNX/Whisper cục bộ + Rule-based Fast-path + WordDictionaryCache để triệt tiêu rủi ro chi phí API; bổ sung khử nhiễu VAD.\n"
        "• Chiến lược W-O (Hoàn thiện sản phẩm chuẩn bị Pilot): Tận dụng đường ống Auto Lesson Loader & TimelineAligner để nhanh chóng bổ sung video gốc Chương 3 – 4 và chạy thử nghiệm Pilot tại CLB Nhật ngữ."
    )
    draw_wrapped_text(draw, 86, 1624, strat_text, get_font(18, bold=False), 2625, fill=PALETTE["slate_dark"], line_gap=9)

    out_path = os.path.join(OUT_DIR, "fig_2_2_swot_matrix.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


# ==============================================================================
# 3. FIG 4.1 - BUSINESS MODEL CANVAS (9 BLOCKS)
# ==============================================================================
def render_fig_4_1():
    W, H = 3000, 1940
    img, draw, _ = create_canvas(
        W,
        H,
        "MÔ HÌNH KINH DOANH ĐỀ XUẤT BUSINESS MODEL CANVAS (9 YẾU TỐ) CHO DỰ ÁN BORU (learnSpeak)",
        "Định hướng khởi nghiệp đổi mới sáng tạo theo mô hình Freemium nhân văn kết hợp giải pháp B2B cho các đơn vị đào tạo Nhật ngữ",
    )

    # Classic 5-column top grid + 2-column bottom grid
    # Total inner box: x = 60..2940 (width = 2880 -> 5 cols of 560px with 20px gaps)
    # Top row height: y = 175..1345 (height = 1170 -> split blocks at y = 750)
    # Bottom row height: y = 1365..1880 (height = 515 -> 2 cols of 1430px with 20px gap)

    cw = 560
    gap = 20
    xs = [60 + i * (cw + gap) for i in range(5)]
    top_y1, mid_y, top_y2 = 175, 750, 1345
    bot_y1, bot_y2 = 1365, 1880

    blocks = [
        # 8. Key Partners (Col 0 full height)
        (
            (xs[0], top_y1, xs[0] + cw, top_y2),
            "8. Đối tác chính\n(Key Partners)",
            "#1E3A8A",
            "#F8FAFC",
            "• Đơn vị học thuật & Khảo thí:\n  Giảng viên tiếng Nhật bản ngữ cố vấn ngữ âm, thẩm định kịch bản hội thoại 4 mùa & nhãn kiểm chuẩn BORU-JaVi-Bench.\n\n"
            "• Đối tác thử nghiệm & B2B:\n  Các khoa tiếng Nhật, CLB Nhật ngữ sinh viên CNTT, trung tâm đào tạo du học và doanh nghiệp phái cử kỹ sư Việt - Nhật.\n\n"
            "• Hạ tầng Công nghệ & Dữ liệu:\n  Google Cloud / Gemini API (LLM đối thoại mở), nền tảng từ điển Mazii, kho ứng dụng Apple App Store & Google Play (Expo EAS).\n\n"
            "• Cộng đồng Thiết kế 3D:\n  Các nhà sáng tạo mô hình & trang phục chuẩn mã nguồn mở VRM.",
        ),
        # 7. Key Activities (Col 1 top)
        (
            (xs[1], top_y1, xs[1] + cw, mid_y - 10),
            "7. Hoạt động chính (Key Activities)",
            "#1D4ED8",
            "#FFFFFF",
            "• Nghiên cứu & Tinh chỉnh Engine Ngữ âm:\n  Cải tiến mô hình chấm âm vị ONNX, lọc nhiễu VAD & hiệu chuẩn lỗi giao thoa Việt - Nhật.\n\n"
            "• Sản xuất Học liệu 4 Mùa:\n  Quay dựng video tình huống thực tế và đồng bộ phụ đề tự động qua TimelineAligner.\n\n"
            "• Vận hành & Phát triển Sản phẩm:\n  Tối ưu đồ họa 3D PersistentVRMHost, duy trì máy chủ API và chăm sóc cộng đồng tự học.",
        ),
        # 6. Key Resources (Col 1 bottom)
        (
            (xs[1], mid_y + 10, xs[1] + cw, top_y2),
            "6. Nguồn lực chính (Key Resources)",
            "#1D4ED8",
            "#FFFFFF",
            "• Tài sản Công nghệ Cốt lõi:\n  PronunciationEngine 2 tầng chạy CPU (380MB RAM), kiến trúc đơn ngữ cảnh 3D PersistentVRMHost & đường ống nạp bài tự động.\n\n"
            "• Tài sản Dữ liệu & Học liệu:\n  Cơ sở dữ liệu 33 bảng ORM, bộ nhớ đệm từ điển word_dictionary_cache, kho kịch bản AI & tập kiểm chuẩn BORU-JaVi-Bench.\n\n"
            "• Tài sản Thương hiệu:\n  Hai nhân vật đồng hành 3D Amai & Mika cùng hệ nhận diện Anime RPG 4 mùa.",
        ),
        # 2. Value Propositions (Col 2 full height - Highlighted Center!)
        (
            (xs[2], top_y1, xs[2] + cw, top_y2),
            "2. Giải pháp giá trị cốt lõi\n(Value Propositions)",
            "#0F172A",
            "#EFF6FF",
            "• Chuyển hóa từ Bắt chước sang Tự Phản Xạ:\n  Tách bạch rõ GĐ1 (Video Shadowing làm quen mẫu) và GĐ2 (Tự nhớ & tái tạo câu không chữ, không loa mẫu) giúp nói được thật.\n\n"
            "• Chấm phát âm Tiếng Nhật Tức thì (~1,1s):\n  Phân tích chi tiết tới từng từ, âm vị Mora, cao độ F0 và nhịp điệu nPVI mà không giới hạn lượt nói lại (không trừ Tim).\n\n"
            "• Bạn đồng hành 3D VRM Gắn kết Cảm xúc:\n  Đối thoại nhập vai và tương tác tặng quà cùng Amai & Mika nhép miệng thời gian thực.\n\n"
            "• Sổ tay Chủ động Khép kín 1 Chạm:\n  Bút Highlight trên video + Từ điển Mazii + Tự gom câu < 80% + Flashcard Speak-to-Flip.",
        ),
        # 4. Customer Relationships (Col 3 top)
        (
            (xs[3], top_y1, xs[3] + cw, mid_y - 10),
            "4. Quan hệ khách hàng (Relationships)",
            "#0F766E",
            "#FFFFFF",
            "• Đồng hành Cá nhân hóa tự động:\n  Nhân vật 3D Amai/Mika dẫn dắt học tập, phản hồi khích lệ theo tiến độ và điểm thân thiết.\n\n"
            "• Cơ chế Duy trì Thói quen Nhân văn:\n  Khởi động 60s đầu ngày, Chuỗi ngày học Streak kèm Khiên bảo vệ (Streak Shield), 25 mẫu nhiệm vụ Ngày/Tuần/Tháng & nhắc ôn SRS.",
        ),
        # 3. Channels (Col 3 bottom)
        (
            (xs[3], mid_y + 10, xs[3] + cw, top_y2),
            "3. Kênh tiếp cận (Channels)",
            "#0F766E",
            "#FFFFFF",
            "• Kênh Phân phối Trực tiếp:\n  Ứng dụng Web đa nền tảng (PWA) và kho ứng dụng di động iOS App Store / Google Play.\n\n"
            "• Truyền thông Nội dung Ngắn:\n  Chuỗi video ngắn tình huống giao tiếp Nhật Bản cùng nhân vật 3D Amai/Mika trên TikTok, YouTube Shorts & Facebook CLB tiếng Nhật.\n\n"
            "• Kênh Hợp tác B2B:\n  Triển khai Pilot trực tiếp tại các CLB sinh viên và trung tâm đào tạo tiếng Nhật.",
        ),
        # 1. Customer Segments (Col 4 full height)
        (
            (xs[4], top_y1, xs[4] + cw, top_y2),
            "1. Phân khúc khách hàng\n(Customer Segments)",
            "#334155",
            "#F8FAFC",
            "• Phân khúc B2C1 — Sinh viên & Kỹ sư CNTT:\n  Sinh viên IT định hướng thị trường Nhật (BrSE), cần rèn phản xạ nghe - nói thực tế từ sơ cấp song song chương trình đại học.\n\n"
            "• Phân khúc B2C2 — Người đi làm & Tự học bận rộn:\n  Người mới bắt đầu chỉ có 10 – 15 phút/ngày, ngại nói trước đám đông, cần môi trường luyện nói riêng tư với AI 3D.\n\n"
            "• Phân khúc B2C3 — Du học / Lao động / Du lịch:\n  Người chuẩn bị sang Nhật cần nắm nhanh các tình huống giao tiếp đời sống hằng ngày.\n\n"
            "• Phân khúc B2B — Đơn vị Đào tạo:\n  Trung tâm Nhật ngữ sơ cấp cần công cụ giao bài luyện nói về nhà có chấm điểm tự động.",
        ),
        # 9. Cost Structure (Bottom Left 50%)
        (
            (60, bot_y1, 1490, bot_y2),
            "9. Cơ cấu chi phí vận hành & phát triển (Cost Structure)",
            "#475569",
            "#F8FAFC",
            "• Hạ tầng Máy chủ & Lưu trữ Đám mây (Đã tối ưu mạnh): Chi phí VPS/CPU vận hành FastAPI + PostgreSQL và CDN phân phối video bài học — tiết kiệm đáng kể nhờ Engine chấm phát âm ONNX/Faster-Whisper chạy 100% trên CPU (380MB RAM, không thuê GPU đắt đỏ).\n"
            "• Chi phí API Đám mây Biến đổi cực thấp: Nhờ tầng khớp luật nhanh (Rule-based Fast-path) trong AI Speaking và bảng bộ nhớ đệm word_dictionary_cache cho từ điển Mazii, lượng gọi LLM/API ngoài giảm tối đa.\n"
            "• Chi phí Sản xuất Nội dung & Tăng trưởng: Quay dựng học liệu video hội thoại gốc theo mùa, thiết kế tài nguyên 3D VRM mới, phí tài khoản nhà phát triển App Store/Google Play và truyền thông cộng đồng.",
        ),
        # 5. Revenue Streams (Bottom Right 50%)
        (
            (1510, bot_y1, 2940, bot_y2),
            "5. Dòng doanh thu đề xuất khi thương mại hóa (Revenue Streams)",
            "#B45309",
            "#FFFBEB",
            "• Nguyên tắc cốt lõi (Bản MVP hiện mở miễn phí 100%): Giữ miễn phí trọn vẹn lộ trình học giao tiếp 4 mùa, chấm phát âm và Sổ tay SRS để người học miễn phí vẫn tiến bộ thực chất.\n"
            "• Gói thuê bao cá nhân BORU Plus (Freemium B2C — tháng / năm): Mở khóa các mô-đun hội thoại nhập vai chuyên ngành (Tiếng Nhật CNTT/BrSE, Phỏng vấn, Nhà hàng - Du lịch), báo cáo phân tích biểu đồ ngữ âm dài hạn và bộ sưu tập trang phục 3D VRM theo sự kiện.\n"
            "• Gói Cấp phép Quản lý Lớp học (B2B SaaS cho Trung tâm Nhật ngữ): Thu phí theo quy mô lớp học/học viên đối với bảng điều khiển giao bài tập Shadowing - Phản xạ và thống kê lỗi phát âm tự động.",
        ),
    ]

    f_body = get_font(18, bold=False)
    for box, title, hcol, bg, body in blocks:
        hh = 68 if "\n" in title else 48
        draw_card(draw, box, fill=bg, outline=hcol, radius=16, width=3 if hcol == "#0F172A" else 2, header_text=title, header_fill=hcol, header_height=hh, header_font_size=20)
        x1, y1, x2, _ = box
        draw_wrapped_text(draw, x1 + 20, y1 + hh + 18, body, f_body, (x2 - x1) - 40, fill=PALETTE["slate_dark"], line_gap=7)

    out_path = os.path.join(OUT_DIR, "fig_4_1_business_model_canvas.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


if __name__ == "__main__":
    render_fig_2_1()
    render_fig_2_2()
    render_fig_4_1()
