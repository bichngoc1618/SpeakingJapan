import os
from PIL import ImageDraw
from diagram_theme import (
    PALETTE,
    create_canvas,
    draw_card,
    draw_polyline_arrow,
    draw_stick_actor,
    draw_wrapped_text,
    get_font,
    text_size,
)

OUT_DIR = os.path.dirname(os.path.abspath(__file__))


# ==============================================================================
# 1. FIG 3.1 - SYSTEM ARCHITECTURE
# ==============================================================================
def render_fig_3_1():
    W, H = 2800, 1940
    img, draw, top_y = create_canvas(
        W,
        H,
        "KIẾN TRÚC TỔNG THỂ HỆ THỐNG HỌC GIAO TIẾP TIẾNG NHẬT BORU (learnSpeak)",
        "Kiến trúc đa nền tảng React Native/Expo kết hợp FastAPI bất đồng bộ, chấm phát âm 2 tầng CPU (ONNX + Faster-Whisper) và 3D VRM đơn phiên bản",
    )

    f_sec = get_font(22, bold=True)
    f_b = get_font(20, bold=True)
    f_r = get_font(18, bold=False)
    f_m = get_font(17, bold=False, mono=True)

    # --- TIER 1: FRONTEND CLIENT (y = 165..520) ---
    t1_y1, t1_y2 = 168, 520
    draw_card(
        draw,
        (60, t1_y1, 2740, t1_y2),
        fill=PALETTE["navy_soft"],
        outline=PALETTE["navy"],
        header_text="TẦNG GIAO DIỆN ĐA NỀN TẢNG — FRONTEND CLIENT (React Native 0.81 • Expo SDK 54 • TypeScript • Web & iOS/Android)",
        header_fill=PALETTE["navy"],
        header_height=48,
    )

    fe_cards = [
        (
            "Hệ thống Màn hình Học tập",
            "• WorldMapScreen & IslandChapterMapScreen\n• VideoShadowingScreen (GĐ1 Shadowing -> GĐ2 Tự Nhớ & Phản Xạ)\n• AISpeakingQuestScreen & Boss\n• PhrasebookScreen • QuestsScreen",
        ),
        (
            "Quản lý Trạng thái & Chủ đề Mùa",
            "• AuthContext (JWT Session)\n• GamificationContext (XP, Sao, Streak)\n• ThemeContext (Seasonal 4 Mùa)\n• WakeWordContext (Quản lý Micro)\n• BoruDialogHost & DailyWarmupModal",
        ),
        (
            "Đồ họa Nhân vật 3D Đơn phiên bản",
            "• PersistentVRMHost (Single WebGL)\n• chibi_3d_viewer.html & Real3DViewer\n• Three.js 0.166 + @pixiv/three-vrm 3.3\n• Amai & Mika Lip-Sync (aa,ih,ou,ee,oh)\n• CompanionGiftReactionModal (7s)",
        ),
        (
            "Thu phát Đa phương tiện & Bút Từ",
            "• expo-av & Web HTML5 Video/Audio\n• AudioWaveformVisualizer (16kHz)\n• HighlighterSentenceText (Bút chọn từ)\n• FuriganaText & expo-speech TTS",
        ),
    ]
    cw = 635
    gap = 28
    sx = 88
    for idx, (ctitle, cbody) in enumerate(fe_cards):
        cx1 = sx + idx * (cw + gap)
        cx2 = cx1 + cw
        draw_card(
            draw,
            (cx1, t1_y1 + 66, cx2, t1_y2 - 20),
            fill="#FFFFFF",
            outline="#93C5FD",
            header_text=ctitle,
            header_fill="#1D4ED8",
            header_height=42,
            header_font_size=19,
        )
        draw_wrapped_text(draw, cx1 + 16, t1_y1 + 120, cbody, f_r, cw - 32, line_gap=7)

    # --- TIER 2: BACKEND FASTAPI (Left) + AUX/CLOUD AI (Right) (y = 635..1295) ---
    t2_y1, t2_y2 = 635, 1295
    draw_card(
        draw,
        (60, t2_y1, 1880, t2_y2),
        fill=PALETTE["canvas_tint"],
        outline=PALETTE["navy_dark"],
        header_text="TẦNG MÁY CHỦ NGHIỆP VỤ & NGỮ ÂM — FASTAPI BACKEND (Python 3.11+ • Uvicorn • Port 8000)",
        header_fill=PALETTE["navy_dark"],
        header_height=48,
    )

    # API Router Strip inside FastAPI
    draw_card(
        draw,
        (88, t2_y1 + 66, 1852, t2_y1 + 188),
        fill="#FFFFFF",
        outline=PALETTE["navy"],
        header_text="10 Nhóm Cổng Giao tiếp RESTful API (/api/v1/*) + Xác thực Bảo mật PyJWT & Bcrypt",
        header_fill="#1E40AF",
        header_height=40,
        header_font_size=19,
    )
    draw_wrapped_text(
        draw,
        106,
        t2_y1 + 118,
        "/auth  •  /journey  •  /lessons  •  /speaking (/evaluate-fast, /evaluate-detail)  •  /ai-speaking  •  /roleplay  •  /vocabulary  •  /quests  •  /gamification  •  /benchmark",
        f_m,
        1725,
        fill=PALETTE["navy_dark"],
        line_gap=6,
    )

    # Left Sub-box: PronunciationEngine (100% Local CPU)
    draw_card(
        draw,
        (88, t2_y1 + 210, 995, t2_y2 - 22),
        fill=PALETTE["teal_bg"],
        outline=PALETTE["teal_dark"],
        header_text="PronunciationEngine (Chấm phát âm 2 tầng CPU • 380MB RAM)",
        header_fill=PALETTE["teal_dark"],
        header_height=42,
        header_font_size=19,
    )
    pe_steps = (
        "1. AudioPreprocessor: Chuẩn hóa WAV 16kHz PCM & lọc âm lượng\n"
        "2. ThreadPoolExecutor chạy song song 2 mô hình cục bộ:\n"
        "   • SpeechRecognizer: Faster-Whisper (CTranslate2 ASR)\n"
        "   • PronunciationScorer: Pronunciada ZIPA (ONNX Runtime)\n"
        "3. TextAudioAligner: Phân tách hình thái học Mora (SudachiPy)\n"
        "4. JapanesePhoneticAnalyzer: Trích xuất Cao độ F0 (Praat-\n"
        "   Parselmouth) & chỉ số nhịp điệu nPVI (Duration/Rhythm)\n"
        "5. Calibrator v4.0 & AdaptivePracticeManager (Gom câu < 80%)"
    )
    draw_wrapped_text(draw, 108, t2_y1 + 266, pe_steps, f_r, 868, fill=PALETTE["slate_dark"], line_gap=9)

    # Right Sub-box: Core Domain & Content Pipeline Services
    draw_card(
        draw,
        (1022, t2_y1 + 210, 1852, t2_y2 - 22),
        fill="#FFFFFF",
        outline=PALETTE["slate_mid"],
        header_text="Tầng Dịch vụ Nghiệp vụ & Đường ống Học liệu Tự động",
        header_fill=PALETTE["slate"],
        header_height=42,
        header_font_size=19,
    )
    svc_text = (
        "• AISpeakingService & AIRoleplayService:\n"
        "  Khớp kịch bản nhanh (Rule-based Fast-path) kết hợp Ví gợi ý\n"
        "  3 cấp độ & chế độ vượt ải Chapter Boss 4 pha\n"
        "• GamificationService & MissionService:\n"
        "  Sổ cái XP (xp_ledger chống cộng trùng), Chuỗi Streak + Khiên,\n"
        "  25 mẫu nhiệm vụ Ngày/Tuần/Tháng & Cửa hàng 37 vật phẩm\n"
        "• Đường ống Quản trị Học liệu & Đo kiểm:\n"
        "  LessonLoader • TimelineAligner (căn chỉnh phụ đề tự động) •\n"
        "  BenchmarkRunner (kiểm chuẩn hồi quy BORU-JaVi-Bench)"
    )
    draw_wrapped_text(draw, 1042, t2_y1 + 266, svc_text, f_r, 790, fill=PALETTE["slate_dark"], line_gap=8)

    # Right Tier-2 Panel: Auxiliary & Cloud Services (x = 1990..2740)
    draw_card(
        draw,
        (1990, t2_y1, 2740, t2_y2),
        fill="#FFFBEB",
        outline=PALETTE["amber_dark"],
        header_text="DỊCH VỤ AI BỔ TRỢ & ĐÁM MÂY CÓ BỘ NHỚ ĐỆM",
        header_fill=PALETTE["amber_dark"],
        header_height=48,
        header_font_size=19,
    )

    aux_cards = [
        (
            "Máy chủ AI Bổ trợ (ai_server • Port 8001)",
            "Dịch vụ Python độc lập hỗ trợ hội thoại trợ lý nổi và tổng hợp giọng đọc tiếng Nhật dự phòng.",
        ),
        (
            "Google Gemini LLM (gemini-2.5-flash)",
            "Sinh lời thoại nhập vai tự nhiên có kiểm soát ngữ cảnh khi câu trả lời nằm ngoài tập luật Fast-path.",
        ),
        (
            "Mazii Dictionary API & Edge-TTS / gTTS",
            "Tra cứu từ vựng, ví dụ, bộ thủ Hán tự chuẩn Mazii (chỉ gọi khi Cache Miss) & tạo âm thanh câu thoại.",
        ),
    ]
    ay = t2_y1 + 70
    for atitle, abody in aux_cards:
        draw_card(
            draw,
            (2016, ay, 2714, ay + 176),
            fill="#FFFFFF",
            outline="#FCD34D",
            header_text=atitle,
            header_fill="#D97706",
            header_height=38,
            header_font_size=18,
        )
        draw_wrapped_text(draw, 2034, ay + 50, abody, f_r, 662, line_gap=7)
        ay += 196

    # --- TIER 3: STORAGE & STATIC ASSETS (y = 1410..1875) ---
    t3_y1, t3_y2 = 1410, 1880
    draw_card(
        draw,
        (60, t3_y1, 2740, t3_y2),
        fill=PALETTE["surface_alt"],
        outline=PALETTE["slate_dark"],
        header_text="TẦNG LƯU TRỮ DỮ LIỆU QUAN HỆ BẤT ĐỒNG BỘ & KHO HỌC LIỆU TĨNH (DATA & ASSET PERSISTENCE)",
        header_fill=PALETTE["slate_dark"],
        header_height=48,
    )

    draw_card(
        draw,
        (88, t3_y1 + 68, 1520, t3_y2 - 22),
        fill="#FFFFFF",
        outline=PALETTE["navy"],
        header_text="Cơ sở dữ liệu SQLite 3 (backend/data/learn_speak.db • Chế độ WAL • SQLAlchemy 2.0 Async + aiosqlite)",
        header_fill=PALETTE["navy"],
        header_height=42,
        header_font_size=18,
    )
    db_summary = (
        "Quản lý bất đồng bộ 33 bảng dữ liệu chuẩn hóa theo 5 phân hệ nghiệp vụ:\n"
        "• Định danh & Sổ cái: users, user_study_time_logs, xp_ledger (idempotent transaction_id)\n"
        "• Hành trình & Video: stages (4 mùa), journey_nodes (26 ải), user_node_progress, video_lessons, subtitle_sentences (149 câu), user_speaking_records\n"
        "• Hội thoại AI & Sổ tay SRS: node_conversation_scripts, ai_speaking_sessions, ai_speaking_attempts, user_hint_wallets, word_dictionary_cache, user_noted_words, user_saved_sentences\n"
        "• Nhiệm vụ & Cửa hàng: mission_templates (25), user_missions, shop_items (37), user_inventory, shop_transactions, badges (7)"
    )
    draw_wrapped_text(draw, 108, t3_y1 + 124, db_summary, f_r, 1410, line_gap=8)

    draw_card(
        draw,
        (1552, t3_y1 + 68, 2712, t3_y2 - 22),
        fill="#FFFFFF",
        outline=PALETTE["slate_mid"],
        header_text="Hệ thống Tệp Tĩnh Đa phương tiện, Mô hình 3D VRM & Tập Kiểm Chuẩn",
        header_fill=PALETTE["slate"],
        header_height=42,
        header_font_size=18,
    )
    fs_summary = (
        "• /static (backend/uploads/): Lưu trữ tệp Video hội thoại (.mp4), ảnh Thumbnail trích xuất tự động và tệp thu âm giọng nói (.wav/.m4a)\n"
        "• /models & /animations (frontend/public/): Tệp mô hình nhân vật 3D VRM của Amai & Mika, trang phục theo mùa và chuyển động xương\n"
        "• backend/data/benchmark/: Bộ dữ liệu kiểm chuẩn nội bộ BORU-JaVi-Bench-v1.0 (dataset.json 16 mẫu, regression_history.json) & alignment_report.json"
    )
    draw_wrapped_text(draw, 1572, t3_y1 + 124, fs_summary, f_r, 1120, line_gap=8)

    # --- CLEAN ORTHOGONAL ARROWS IN DEDICATED CHANNELS ---
    # Channel 1: Tier 1 (y=520) <-> Tier 2 (y=635)
    draw_polyline_arrow(
        draw,
        [(960, 520), (960, 635)],
        color=PALETTE["navy"],
        width=4,
        both_ends=True,
        label="HTTP REST / JSON + JWT + Multipart Audio (/api/v1/*)",
        label_pos=(960, 578),
    )
    draw_polyline_arrow(
        draw,
        [(2350, 520), (2350, 635)],
        color=PALETTE["amber_dark"],
        width=3,
        both_ends=True,
        dashed=True,
        label="Tương tác trợ lý & luồng TTS bổ trợ",
        label_pos=(2350, 578),
    )
    # Direct static asset stream line on far right margin channel (x=1935)
    draw_polyline_arrow(
        draw,
        [(1935, 520), (1935, 1410)],
        color=PALETTE["slate_mid"],
        width=3,
        both_ends=True,
        dashed=True,
        label="Tải .VRM & Video",
        label_pos=(1935, 578),
    )

    # Horizontal channel between FastAPI Services (x=1880) and Aux/Cloud (x=1990)
    draw_polyline_arrow(
        draw,
        [(1880, 965), (1990, 965)],
        color=PALETTE["amber_dark"],
        width=4,
        both_ends=True,
        label="LLM / Mazii",
        label_pos=(1935, 922),
        font_size=16,
    )

    # Channel 2: Tier 2 (y=1295) <-> Tier 3 (y=1410)
    draw_polyline_arrow(
        draw,
        [(540, 1295), (540, 1410)],
        color=PALETTE["teal_dark"],
        width=4,
        both_ends=False,
        label="Lưu bản ghi điểm UserSpeakingRecord",
        label_pos=(540, 1352),
    )
    draw_polyline_arrow(
        draw,
        [(1320, 1295), (1320, 1410)],
        color=PALETTE["navy"],
        width=4,
        both_ends=True,
        label="Truy vấn Async ORM & Cache từ điển",
        label_pos=(1320, 1352),
    )
    draw_polyline_arrow(
        draw,
        [(2140, 1295), (2140, 1410)],
        color=PALETTE["slate"],
        width=3,
        both_ends=True,
        label="Đọc/ghi Video, Phụ đề & Benchmark JSON",
        label_pos=(2140, 1352),
    )

    out_path = os.path.join(OUT_DIR, "fig_3_1_system_architecture.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


# ==============================================================================
# 2. FIG 3.2 - USE CASE DIAGRAM
# ==============================================================================
def render_fig_3_2():
    W, H = 2800, 1880
    img, draw, _ = create_canvas(
        W,
        H,
        "SƠ ĐỒ USE CASE TỔNG QUÁT CỦA HỆ THỐNG BORU (learnSpeak)",
        "Mô hình hóa đầy đủ các tác nhân (Người học, Quản trị học liệu, Dịch vụ AI/Từ điển ngoài) và 11 nhóm chức năng thực tế",
    )

    # System Boundary Box
    bx1, by1, bx2, by2 = 470, 175, 2310, 1815
    draw_card(
        draw,
        (bx1, by1, bx2, by2),
        fill=PALETTE["canvas_tint"],
        outline=PALETTE["navy_dark"],
        header_text="HỆ THỐNG HỌC GIAO TIẾP TIẾNG NHẬT BORU (learnSpeak Application & FastAPI Backend)",
        header_fill=PALETTE["navy_dark"],
        header_height=50,
    )

    # Actors
    learner_x, learner_y = 215, 860
    draw_stick_actor(draw, learner_x, learner_y, "Người học\n(Learner)", PALETTE["navy"])

    ext_x, ext_y = 2565, 540
    draw_stick_actor(draw, ext_x, ext_y, "Dịch vụ AI & Từ điển\n(Gemini LLM / Mazii API)", PALETTE["amber_dark"])

    admin_x, admin_y = 2565, 1360
    draw_stick_actor(draw, admin_x, admin_y, "Quản trị học liệu\n(Admin / Content Pipeline)", PALETTE["teal_dark"])

    f_uc_id = get_font(17, bold=True)
    f_uc = get_font(19, bold=True)

    def draw_usecase_oval(box: tuple[int, int, int, int], code: str, title: str, fill="#FFFFFF", border=PALETTE["navy"]):
        x1, y1, x2, y2 = box
        draw.rounded_rectangle([x1 + 3, y1 + 4, x2 + 3, y2 + 4], radius=52, fill=PALETTE["shadow"])
        draw.rounded_rectangle([x1, y1, x2, y2], radius=52, fill=fill, outline=border, width=3)
        # Badge pill
        cw, ch = text_size(draw, code, f_uc_id)
        draw.rounded_rectangle([x1 + 22, y1 + 14, x1 + 38 + cw, y1 + 20 + ch], radius=10, fill=border)
        draw.text((x1 + 30, y1 + 15), code, font=f_uc_id, fill="#FFFFFF")
        draw_wrapped_text(draw, x1 + 30 + cw + 22, y1 + 16, title, f_uc, (x2 - x1) - cw - 76, fill=PALETTE["slate_dark"], line_gap=5)

    # Column A: 7 Learner Use Cases (x = 535..1345) ordered so <<include>> links never cross!
    col_a = [
        ("UC01", "Đăng ký, Đăng nhập JWT, Onboarding\n& Quản lý Hồ sơ, Bạn đồng hành 3D"),
        ("UC02", "Khám phá Bản đồ 4 Đảo Mùa, Mở rương\nLucky & Khởi động phản xạ 60 giây"),
        ("UC03", "Học Video Shadowing (GĐ1) & Dùng\nBút Highlight chạm lưu từ vựng mới"),
        ("UC04", "Luyện Phản Xạ tự nhớ và tái tạo câu\n(GĐ2 Active Reflex không nghe mẫu)"),
        ("UC05", "Tra cứu Sổ tay từ điển Mazii (Cache)\n& Ôn thẻ nhớ SRS Speak-to-Flip"),
        ("UC06", "Đối thoại nhập vai AI Speaking, Ví gợi ý\n3 cấp & Vượt ải Chapter Boss cùng 3D VRM"),
        ("UC07", "Thực hiện Nhiệm vụ Ngày/Tuần/Tháng,\nĐổi trang phục & Tặng quà 3D tại Shop"),
    ]
    a_x1, a_x2 = 535, 1345
    a_centers: list[tuple[int, int]] = []
    start_y = 260
    step_y = 218
    for i, (code, label) in enumerate(col_a):
        y1 = start_y + i * step_y
        y2 = y1 + 116
        draw_usecase_oval((a_x1, y1, a_x2, y2), code, label, fill="#FFFFFF", border=PALETTE["navy"])
        cy = (y1 + y2) // 2
        a_centers.append((a_x2, cy))
        # Line from Learner Actor to left edge of UC
        draw.line([(learner_x + 55, learner_y + 38), (a_x1, cy)], fill=PALETTE["navy"], width=3)

    # Column B: 4 Engine & Admin Use Cases (x = 1545..2265)
    col_b = [
        ("UC08", 680, "Chấm điểm phát âm 2 tầng trên CPU\n(ONNX + Faster-Whisper + Praat F0/nPVI)", PALETTE["teal_bg"], PALETTE["teal_dark"]),
        ("UC09", 1350, "Khớp kịch bản Fast-path & Sinh lời thoại\nnhập vai có kiểm soát qua Gemini LLM", "#FFFBEB", PALETTE["amber_dark"]),
        ("UC10", 1555, "Tải lên Video bài học & Căn chỉnh mốc\nphụ đề tự động (TimelineAligner)", "#F0FDFA", PALETTE["teal_dark"]),
        ("UC11", 310, "Chạy đo kiểm hồi quy mô hình phát âm\n(BORU-JaVi-Bench-v1.0 & Lịch sử)", "#F0FDFA", PALETTE["teal_dark"]),
    ]
    # Place Admin actor top-right and External AI actor middle-right so ZERO lines cross!
    # Re-draw right background strip cleanly over old actors before drawing repositioned actors
    draw.rectangle([2320, 165, 2775, 1820], fill="#FFFFFF")
    admin_x, admin_y = 2565, 330
    draw_stick_actor(draw, admin_x, admin_y, "Quản trị học liệu\n(Admin / Content Pipeline)", PALETTE["teal_dark"])

    ext_x, ext_y = 2565, 1180
    draw_stick_actor(draw, ext_x, ext_y, "Dịch vụ AI & Từ điển\n(Gemini LLM / Mazii API)", PALETTE["amber_dark"])

    # Put UC10 & UC11 together at top-right (y=260, y=455), UC08 in middle (y=750), UC09 at y=1350!
    col_b = [
        ("UC10", 260, "Tải lên Video bài học & Căn chỉnh mốc\nphụ đề tự động (TimelineAligner)", "#F0FDFA", PALETTE["teal_dark"]),
        ("UC11", 455, "Chạy đo kiểm hồi quy mô hình phát âm\n(BORU-JaVi-Bench-v1.0 & Lịch sử)", "#F0FDFA", PALETTE["teal_dark"]),
        ("UC08", 850, "Chấm điểm phát âm 2 tầng trên CPU\n(ONNX + Faster-Whisper + Praat F0/nPVI)", PALETTE["teal_bg"], PALETTE["teal_dark"]),
        ("UC09", 1350, "Khớp kịch bản Fast-path & Sinh lời thoại\nnhập vai có kiểm soát qua Gemini LLM", "#FFFBEB", PALETTE["amber_dark"]),
    ]
    b_x1, b_x2 = 1545, 2265
    b_boxes = {}
    for code, y1, label, fill, border in col_b:
        y2 = y1 + 122
        draw_usecase_oval((b_x1, y1, b_x2, y2), code, label, fill=fill, border=border)
        b_boxes[code] = (b_x1, y1, b_x2, y2, (y1 + y2) // 2)

    # Clean orthogonal <<include>> bus from UC03 (idx 2), UC04 (idx 3), UC05 (idx 4) -> UC08
    uc8_x1, _, _, _, uc8_cy = b_boxes["UC08"]
    bus_x = 1415
    from diagram_theme import draw_dashed_segment
    draw_dashed_segment(draw, (a_x2, a_centers[2][1]), (bus_x, a_centers[2][1]), PALETTE["teal_dark"], width=3)
    draw_dashed_segment(draw, (a_x2, a_centers[3][1]), (bus_x, a_centers[3][1]), PALETTE["teal_dark"], width=3)
    draw_dashed_segment(draw, (a_x2, a_centers[4][1]), (bus_x, a_centers[4][1]), PALETTE["teal_dark"], width=3)
    draw_dashed_segment(draw, (bus_x, a_centers[2][1]), (bus_x, a_centers[4][1]), PALETTE["teal_dark"], width=3)
    draw_polyline_arrow(draw, [(bus_x, uc8_cy), (uc8_x1, uc8_cy)], color=PALETTE["teal_dark"], dashed=True, label="<<include>>", label_pos=(1480, uc8_cy - 26), font_size=15)

    # <<include>> arrow from UC06 (idx 5) -> UC09 (straight horizontal!)
    uc9_x1, _, uc9_x2, _, uc9_cy = b_boxes["UC09"]
    draw_polyline_arrow(draw, [(a_x2, a_centers[5][1]), (uc9_x1, uc9_cy)], color=PALETTE["amber_dark"], dashed=True, label="<<include>>", label_pos=(1445, uc9_cy - 26), font_size=15)

    # UC05 (idx 4, Sổ tay Mazii) Cache Miss link straight through open gap (y=1215) to External AI Actor!
    draw_polyline_arrow(
        draw,
        [(a_x2, a_centers[4][1] + 28), (1850, a_centers[4][1] + 28), (2495, ext_y + 28)],
        color=PALETTE["amber_dark"],
        dashed=True,
        label="Tra từ Mazii khi Cache Miss",
        label_pos=(1890, a_centers[4][1] + 28),
        font_size=15,
    )
    # UC09 -> External AI Actor (Gemini LLM)
    draw.line([(uc9_x2, uc9_cy), (2495, ext_y + 52)], fill=PALETTE["amber_dark"], width=3)

    # Admin Actor links to UC10 & UC11 at top-right (straight, zero crossings!)
    _, _, uc10_x2, _, uc10_cy = b_boxes["UC10"]
    _, _, uc11_x2, _, uc11_cy = b_boxes["UC11"]
    draw.line([(admin_x - 60, admin_y + 26), (uc10_x2, uc10_cy)], fill=PALETTE["teal_dark"], width=3)
    draw.line([(admin_x - 60, admin_y + 52), (uc11_x2, uc11_cy)], fill=PALETTE["teal_dark"], width=3)

    out_path = os.path.join(OUT_DIR, "fig_3_2_use_case.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


# ==============================================================================
# 3. FIG 3.3 - PRONUNCIATION & GAMIFICATION SEQUENCE DIAGRAM
# ==============================================================================
def render_fig_3_3():
    W, H = 2860, 2060
    img, draw, _ = create_canvas(
        W,
        H,
        "SƠ ĐỒ TUẦN TỰ LUỒNG THU ÂM, CHẤM PHÁT ÂM 2 TẦNG VÀ CẬP NHẬT PHẦN THƯỞNG 3D",
        "Luồng tương tác thực tế giữa Người học, VideoShadowingScreen, FastAPI, PronunciationEngine (CPU), SQLite WAL và PersistentVRMHost",
    )

    participants = [
        (200, "Người học\n(Learner)", PALETTE["navy_dark"]),
        (670, "VideoShadowingScreen\n(Expo Client)", PALETTE["navy"]),
        (1170, "FastAPI Routers\n(/speaking & /gamification)", PALETTE["navy_mid"]),
        (1690, "PronunciationEngine\n(ONNX + Whisper + Praat)", PALETTE["teal_dark"]),
        (2190, "SQLite 3 WAL\n(learn_speak.db)", PALETTE["slate_dark"]),
        (2630, "PersistentVRMHost\n(3D Amai / Mika)", PALETTE["amber_dark"]),
    ]

    top_box_y1, top_box_y2 = 175, 268
    bottom_y = 1975
    f_part = get_font(19, bold=True)

    for px, plabel, pcol in participants:
        # Lifeline dashed vertical line
        y = top_box_y2
        while y < bottom_y - 30:
            draw.line([(px, y), (px, min(y + 14, bottom_y - 30))], fill="#94A3B8", width=3)
            y += 24
        draw_card(draw, (px - 175, top_box_y1, px + 175, top_box_y2), fill="#FFFFFF", outline=pcol, radius=12, width=3)
        draw.rectangle([px - 175, top_box_y1, px + 175, top_box_y1 + 10], fill=pcol)
        draw_wrapped_text(draw, px - 165, top_box_y1 + 20, plabel, f_part, 330, fill=pcol, line_gap=4, align="center")

    # Combined fragment frames (par & alt) drawn behind messages
    f_frag = get_font(17, bold=True)

    def draw_fragment(y1: int, y2: int, x1: int, x2: int, tag: str, cond: str, border_col: str, bg_tint: str):
        draw.rounded_rectangle([x1, y1, x2, y2], radius=10, fill=None, outline=border_col, width=2)
        tw, th = text_size(draw, tag, f_frag)
        draw.polygon([(x1, y1), (x1 + tw + 28, y1), (x1 + tw + 28, y1 + th + 12), (x1 + tw + 14, y1 + th + 22), (x1, y1 + th + 22)], fill=border_col)
        draw.text((x1 + 10, y1 + 4), tag, font=f_frag, fill="#FFFFFF")
        draw.text((x1 + tw + 42, y1 + 5), cond, font=f_frag, fill=border_col)

    # PAR frame around parallel Whisper + ONNX execution
    draw_fragment(565, 795, 1450, 2020, "par", "[Thực thi song song trên ThreadPoolExecutor CPU]", PALETTE["teal_dark"], "#F0FDFA")

    # ALT frame around Lesson Completion vs Retry Cued-Recall
    draw_fragment(1225, 1935, 80, 2790, "alt", "[Hoàn thành GĐ1 Shadowing (>= 65%) & GĐ2 Tự Nhớ Phản Xạ (>= 60%)]", PALETTE["navy"], "#EFF6FF")
    # Divider for [else] inside alt
    draw.line([(80, 1790), (2790, 1790)], fill=PALETTE["navy"], width=2)
    draw.text((100, 1800), "[else: Câu phản xạ chưa đạt (< 60%) — Gợi mở trí nhớ không phát âm mẫu]", font=f_frag, fill=PALETTE["amber_dark"])

    f_msg = get_font(18, bold=True)

    def send_msg(step_no: int, src_idx: int, dst_idx: int, y: int, text: str, dashed: bool = False, color: str = PALETTE["navy"]):
        x1 = participants[src_idx][0]
        x2 = participants[dst_idx][0]
        full_label = f"({step_no}) {text}"
        if src_idx == dst_idx:
            # Self-call loop to the right
            pts = [(x1, y), (x1 + 85, y), (x1 + 85, y + 42), (x1, y + 42)]
            draw_polyline_arrow(draw, pts, color=color, width=3, dashed=dashed)
            lw, lh = text_size(draw, full_label, f_msg)
            lx = x1 + 98
            ly = y + 6
            draw.rounded_rectangle([lx - 6, ly - 4, lx + lw + 10, ly + lh + 6], radius=6, fill="#FFFFFF", outline=color, width=1)
            draw.text((lx + 2, ly), full_label, font=f_msg, fill=color)
        else:
            draw_polyline_arrow(draw, [(x1, y), (x2, y)], color=color, width=3, dashed=dashed)
            mx = (x1 + x2) // 2
            lw, lh = text_size(draw, full_label, f_msg)
            draw.rounded_rectangle([mx - lw // 2 - 10, y - lh - 15, mx + lw // 2 + 10, y - 5], radius=6, fill="#FFFFFF", outline=color, width=1)
            draw.text((mx - lw // 2, y - lh - 12), full_label, font=f_msg, fill=color)

    send_msg(1, 0, 1, 335, "Bấm Micro thu âm câu tiếng Nhật (Shadowing / Tự nhớ Phản xạ)", color=PALETTE["navy_dark"])
    send_msg(2, 1, 2, 425, "POST /api/v1/speaking/evaluate-fast (audio_file, sentence_id)", color=PALETTE["navy"])
    send_msg(3, 2, 3, 515, "AudioPreprocessor.process_audio() -> Chuẩn hóa 16kHz PCM WAV", color=PALETTE["teal_dark"])
    send_msg(4, 3, 3, 615, "SpeechRecognizer.transcribe() (Faster-Whisper CTranslate2)", color=PALETTE["teal_dark"])
    send_msg(5, 3, 3, 710, "PronunciationScorer.score() (Pronunciada ZIPA ONNX)", color=PALETTE["teal_dark"])
    send_msg(6, 3, 3, 845, "SudachiPy Mora Align + Praat-Parselmouth (Pitch F0 & Rhythm nPVI)", color=PALETTE["teal_dark"])
    send_msg(7, 3, 2, 965, "Kết quả chấm: overall_score, words_feedback, pitch, rhythm, ai_advice", dashed=True, color=PALETTE["teal_dark"])
    send_msg(8, 2, 4, 1060, "INSERT INTO user_speaking_records (lưu điểm & JSON lỗi từng từ)", color=PALETTE["slate_dark"])
    send_msg(9, 2, 1, 1155, "SpeechEvaluationResponse (hiển thị màu từng từ & tự gom câu < 80%)", dashed=True, color=PALETTE["navy"])

    # Inside ALT true branch
    send_msg(10, 1, 2, 1320, "POST /api/v1/gamification/complete-lesson-video (node_id)", color=PALETTE["navy"])
    send_msg(11, 2, 4, 1420, "UPSERT user_node_progress + INSERT xp_ledger (idempotent)", color=PALETTE["slate_dark"])
    send_msg(12, 2, 4, 1515, "UPDATE users (total_xp, available_xp, total_stars, streak_days) & user_missions", color=PALETTE["slate_dark"])
    send_msg(13, 2, 1, 1615, "CompleteLessonResponse (delta_xp_awarded, stars_earned, streak_result)", dashed=True, color=PALETTE["navy"])
    send_msg(14, 1, 5, 1715, "Kích hoạt CompletionCelebration + Biểu cảm chúc mừng 3D Amai/Mika", color=PALETTE["amber_dark"])

    # Inside ALT else branch
    send_msg(15, 1, 0, 1885, "Giữ sáng mảnh từ đã nhớ đúng + Mở gợi ý chữ đầu để tự tái tạo lại", dashed=True, color=PALETTE["amber_dark"])

    out_path = os.path.join(OUT_DIR, "fig_3_3_pronunciation_sequence.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


# ==============================================================================
# 4. FIG 3.4 - DATABASE ERD (33 ACTUAL ORM TABLES, CORE ENTITIES + COLUMNS)
# ==============================================================================
def render_fig_3_4():
    W, H = 3200, 2240
    img, draw, _ = create_canvas(
        W,
        H,
        "LƯỢC ĐỒ QUAN HỆ CƠ SỞ DỮ LIỆU (ERD) HỆ THỐNG BORU — learn_speak.db (SQLite 3 WAL)",
        "Trích xuất chính xác từ backend/app/models/models.py (SQLAlchemy 2.0 Async ORM • Tổng cộng 33 bảng thuộc 5 phân hệ nghiệp vụ)",
    )

    f_th = get_font(19, bold=True)
    f_col_k = get_font(15, bold=True, mono=True)
    f_col = get_font(15, bold=False, mono=True)
    f_type = get_font(14, bold=False, mono=True)

    def draw_entity(x1: int, y1: int, w: int, name: str, header_color: str, cols: list[tuple[str, str, str]]) -> tuple[int, int, int, int]:
        row_h = 26
        hh = 38
        h = hh + 12 + len(cols) * row_h
        x2, y2 = x1 + w, y1 + h
        draw_card(draw, (x1, y1, x2, y2), fill="#FFFFFF", outline=header_color, radius=10, width=2, header_text=name, header_fill=header_color, header_height=hh, header_font_size=18)
        cy = y1 + hh + 6
        for idx, (key_tag, cname, ctype) in enumerate(cols):
            if idx % 2 == 1:
                draw.rectangle([x1 + 2, cy - 2, x2 - 2, cy + row_h - 3], fill="#F8FAFC")
            if key_tag:
                kcol = "#1D4ED8" if "PK" in key_tag else ("#0F766E" if "FK" in key_tag else "#B45309")
                draw.text((x1 + 10, cy), key_tag, font=f_col_k, fill=kcol)
            draw.text((x1 + 66, cy), cname, font=f_col_k if "PK" in key_tag else f_col, fill=PALETTE["navy_dark"])
            tw, _ = text_size(draw, ctype, f_type)
            draw.text((x2 - 12 - tw, cy + 1), ctype, font=f_type, fill=PALETTE["slate_muted"])
            cy += row_h
        return (x1, y1, x2, y2)

    # 4 Clean Columns of Entities with 125px Horizontal Routing Gutters:
    # Col 1 (x=60, w=650): Lộ trình & Bài học Video (stages, journey_nodes, video_lessons, subtitle_sentences)
    # Col 2 (x=835, w=660): Tiến độ, Người dùng trung tâm & Chấm nói (user_node_progress, users, user_speaking_records, xp_ledger)
    # Col 3 (x=1620, w=680): Hội thoại AI & Sổ tay SRS (node_conversation_scripts, ai_speaking_sessions, ai_speaking_attempts, user_noted_words, user_saved_sentences, word_dictionary_cache)
    # Col 4 (x=2425, w=715): Cửa hàng, Nhiệm vụ & Huy hiệu (shop_items, user_inventory, shop_transactions, mission_templates, mission_periods, user_missions, badges, user_badges)

    c1_x, c1_w = 60, 650
    b_stages = draw_entity(c1_x, 180, c1_w, "stages (4 Đảo mùa)", "#1E3A8A", [
        ("PK", "id", "INTEGER"),
        ("UK", "order_index", "INTEGER"),
        ("", "title", "VARCHAR(100)"),
        ("", "banner_color", "VARCHAR(50)"),
        ("", "icon", "VARCHAR(50)"),
    ])
    b_nodes = draw_entity(c1_x, 425, c1_w, "journey_nodes (26 Ải học)", "#1E3A8A", [
        ("PK", "id", "INTEGER"),
        ("FK", "stage_id", "INT -> stages.id"),
        ("", "order_index", "INTEGER"),
        ("", "title", "VARCHAR(100)"),
        ("", "node_type", "VARCHAR(50)"),
        ("", "xp_reward", "INTEGER"),
        ("", "sentence_count", "INTEGER"),
        ("", "source_lesson_id", "INTEGER"),
    ])
    b_lessons = draw_entity(c1_x, 760, c1_w, "video_lessons (20 Bài Video)", "#1E3A8A", [
        ("PK", "id", "INTEGER"),
        ("FK", "node_id", "INT -> journey_nodes"),
        ("", "stage_id", "INTEGER"),
        ("", "title", "VARCHAR(150)"),
        ("", "video_url", "VARCHAR(255)"),
        ("", "duration_seconds", "INTEGER"),
        ("", "difficulty", "VARCHAR(50)"),
    ])
    b_sents = draw_entity(c1_x, 1080, c1_w, "subtitle_sentences (149 Câu thoại)", "#1E3A8A", [
        ("PK", "id", "INTEGER"),
        ("FK", "lesson_id", "INT -> video_lessons"),
        ("", "order_index", "INTEGER"),
        ("", "start_time / end_time", "FLOAT"),
        ("", "speaker", "VARCHAR(50)"),
        ("", "japanese_text", "VARCHAR(255)"),
        ("", "furigana_text", "VARCHAR(500)"),
        ("", "romaji_text", "VARCHAR(255)"),
        ("", "vietnamese_text", "VARCHAR(255)"),
        ("", "alignment_status", "VARCHAR(50)"),
    ])
    b_hint = draw_entity(c1_x, 1485, c1_w, "user_hint_wallets (Ví gợi ý AI)", "#0F766E", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id (UK)"),
        ("", "daily_free_remaining", "INTEGER"),
        ("", "purchased_hints", "INTEGER"),
        ("", "per_node_free_json", "TEXT"),
    ])
    b_cache = draw_entity(c1_x, 1745, c1_w, "word_dictionary_cache (Mazii Cache)", "#3730A3", [
        ("PK", "id", "INTEGER"),
        ("UK", "lookup_key", "VARCHAR(160)"),
        ("", "word_surface", "VARCHAR(160)"),
        ("", "reading_kana / romaji", "VARCHAR"),
        ("", "meaning_vi", "VARCHAR(300)"),
        ("", "source", "VARCHAR(30)"),
    ])

    c2_x, c2_w = 835, 660
    b_unp = draw_entity(c2_x, 180, c2_w, "user_node_progress (Tiến độ ải)", "#1E3A8A", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "node_id", "INT -> journey_nodes"),
        ("", "is_unlocked / is_completed", "BOOLEAN"),
        ("", "stars_earned", "INTEGER (0..3)"),
        ("", "high_score", "FLOAT"),
    ])
    b_users = draw_entity(c2_x, 455, c2_w, "users (Thực thể Người học Trung tâm)", "#0F172A", [
        ("PK", "id", "INTEGER"),
        ("UK", "username / email", "VARCHAR"),
        ("", "hashed_password", "VARCHAR(255)"),
        ("", "avatar_url", "VARCHAR(255)"),
        ("", "streak_days / streak_shields", "INTEGER"),
        ("", "total_xp / available_xp", "INTEGER"),
        ("", "total_stars / level", "INTEGER"),
        ("", "bond_points", "INTEGER"),
        ("", "companion_id", "VARCHAR (amai|mika)"),
        ("", "ai_model_id", "VARCHAR(50)"),
        ("", "speaking_level", "VARCHAR(50)"),
    ])
    b_records = draw_entity(c2_x, 895, c2_w, "user_speaking_records (Lịch sử chấm nói)", "#0F766E", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "sentence_id", "INT -> subtitle_sentences"),
        ("", "transcribed_text", "VARCHAR(255)"),
        ("", "accuracy / fluency_score", "FLOAT"),
        ("", "pitch / rhythm_score", "FLOAT"),
        ("", "overall_score", "FLOAT"),
        ("", "word_feedback_json", "TEXT (JSON)"),
        ("", "ai_advice", "TEXT"),
    ])
    b_ledger = draw_entity(c2_x, 1285, c2_w, "xp_ledger (Sổ cái XP chống cộng trùng)", "#B45309", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("", "activity_id / xp_type", "VARCHAR"),
        ("", "amount", "INTEGER"),
        ("UK", "transaction_id", "VARCHAR(100)"),
        ("", "created_at", "DATETIME"),
    ])
    b_ubadges = draw_entity(c2_x, 1575, c2_w, "user_badges & badges (7 Thành tích)", "#B45309", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "badge_id", "INT -> badges.id"),
        ("UK", "badges.code / title", "VARCHAR"),
        ("", "badges.target_value", "INTEGER"),
    ])

    c3_x, c3_w = 1620, 680
    b_scripts = draw_entity(c3_x, 180, c3_w, "node_conversation_scripts (Kịch bản AI)", "#0F766E", [
        ("PK", "id", "INTEGER"),
        ("FK", "node_id", "INT -> journey_nodes (UK)"),
        ("", "node_type", "VARCHAR (AI|BOSS)"),
        ("", "scenario_title", "VARCHAR(200)"),
        ("", "user_role / ai_role", "VARCHAR(120)"),
        ("", "turns_json", "TEXT (JSON)"),
    ])
    b_aisess = draw_entity(c3_x, 465, c3_w, "ai_speaking_sessions (Phiên hội thoại AI)", "#0F766E", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("", "node_id / script_id", "INTEGER"),
        ("", "status", "VARCHAR(30)"),
        ("", "total_targets / mastered_count", "INTEGER"),
        ("", "xp_earned / stars_earned", "INTEGER"),
        ("", "conversation_history_json", "TEXT"),
    ])
    b_aiatt = draw_entity(c3_x, 790, c3_w, "ai_speaking_attempts (Lượt đối thoại AI)", "#0F766E", [
        ("PK", "id", "INTEGER"),
        ("FK", "session_id", "INT -> ai_speaking_sessions"),
        ("", "turn_index", "INTEGER"),
        ("", "user_transcript", "TEXT"),
        ("", "evaluation_status", "VARCHAR(30)"),
        ("", "ai_reply_jp / ai_reply_vi", "TEXT"),
    ])
    b_nwords = draw_entity(c3_x, 1085, c3_w, "user_noted_words (Từ vựng Bút Highlight + SRS)", "#3730A3", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "source_sentence_id", "INT -> subtitle_sentences"),
        ("", "word_surface / reading_kana", "VARCHAR"),
        ("", "meaning_vi", "VARCHAR(300)"),
        ("", "review_level / review_count", "INTEGER (SRS)"),
        ("", "next_review_at", "DATETIME"),
    ])
    b_ssents = draw_entity(c3_x, 1410, c3_w, "user_saved_sentences (Câu Sổ tay & <80% SRS)", "#3730A3", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "sentence_id", "INT -> subtitle_sentences"),
        ("", "japanese_text / romaji_text", "TEXT"),
        ("", "vietnamese_text", "TEXT"),
        ("", "review_level / review_count", "INTEGER (SRS)"),
        ("", "next_review_at", "DATETIME"),
    ])

    c4_x, c4_w = 2425, 715
    b_shop = draw_entity(c4_x, 180, c4_w, "shop_items (37 Vật phẩm 3D, Khung, Quà mùa)", "#B45309", [
        ("PK", "id", "INTEGER"),
        ("UK", "code", "VARCHAR(50)"),
        ("", "name / category / rarity", "VARCHAR"),
        ("", "price_xp", "INTEGER"),
        ("", "character_type", "VARCHAR (amai|mika)"),
    ])
    b_inv = draw_entity(c4_x, 440, c4_w, "user_inventory (Tủ đồ người học)", "#B45309", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "item_id", "INT -> shop_items.id"),
        ("", "is_equipped", "BOOLEAN"),
        ("", "acquired_at", "DATETIME"),
    ])
    b_tx = draw_entity(c4_x, 695, c4_w, "shop_transactions (Giao dịch Cửa hàng)", "#B45309", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "item_id", "INT -> shop_items.id"),
        ("", "price_xp", "INTEGER"),
        ("UK", "transaction_id", "VARCHAR(100)"),
    ])
    b_mtemp = draw_entity(c4_x, 960, c4_w, "mission_templates (25 Mẫu Nhiệm vụ)", "#334155", [
        ("PK", "id", "INTEGER"),
        ("UK", "template_key", "VARCHAR(80)"),
        ("", "mission_type / period_type", "VARCHAR"),
        ("", "target_value", "INTEGER"),
        ("", "reward_xp / reward_stars", "INTEGER"),
    ])
    b_mper = draw_entity(c4_x, 1225, c4_w, "mission_periods (Chu kỳ Ngày/Tuần/Tháng)", "#334155", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("", "period_type / period_key", "VARCHAR"),
        ("", "completion_bonus_claimed", "BOOLEAN"),
    ])
    b_umis = draw_entity(c4_x, 1465, c4_w, "user_missions (Tiến độ Nhiệm vụ)", "#334155", [
        ("PK", "id", "INTEGER"),
        ("FK", "user_id", "INT -> users.id"),
        ("FK", "mission_template_id", "INT -> mission_templates"),
        ("FK", "period_id", "INT -> mission_periods"),
        ("", "current_progress / status", "INT / VARCHAR"),
    ])

    # Helper to draw Crow's-Foot 1..N connector strictly inside gutters
    def draw_crow_link(pts: list[tuple[int, int]], col: str = "#475569", many_end: bool = True):
        for i in range(len(pts) - 1):
            draw.line([pts[i], pts[i + 1]], fill=col, width=3)
        # "1" tick near start
        sx, sy = pts[0]
        nx, ny = pts[1]
        if nx != sx:
            tx = sx + (12 if nx > sx else -12)
            draw.line([(tx, sy - 8), (tx, sy + 8)], fill=col, width=3)
        else:
            ty = sy + (12 if ny > sy else -12)
            draw.line([(sx - 8, ty), (sx + 8, ty)], fill=col, width=3)
        # Crow's foot at end
        ex, ey = pts[-1]
        px, py = pts[-2]
        if many_end:
            if ex != px:
                bx = ex - (16 if ex > px else -16)
                draw.line([(bx, ey), (ex, ey - 10)], fill=col, width=3)
                draw.line([(bx, ey), (ex, ey + 10)], fill=col, width=3)
            else:
                by = ey - (16 if ey > py else -16)
                draw.line([(ex, by), (ex - 10, ey)], fill=col, width=3)
                draw.line([(ex, by), (ex + 10, ey)], fill=col, width=3)

    # Vertical 1..N links inside Column 1
    draw_crow_link([(385, b_stages[3]), (385, b_nodes[1])], "#1E3A8A")
    draw_crow_link([(385, b_nodes[3]), (385, b_lessons[1])], "#1E3A8A", many_end=False)
    draw_crow_link([(385, b_lessons[3]), (385, b_sents[1])], "#1E3A8A")

    # Gutter 1 (x = 710..835) links between Col 1 and Col 2
    draw_crow_link([(b_nodes[2], 510), (765, 510), (765, 275), (b_unp[0], 275)], "#1E3A8A")
    draw_crow_link([(b_sents[2], 1210), (780, 1210), (780, 1015), (b_records[0], 1015)], "#0F766E")
    draw_crow_link([(b_users[0], 680), (745, 680), (745, 1580), (b_hint[2], 1580)], "#0F766E", many_end=False)

    # Vertical links from central `users` in Column 2
    draw_crow_link([(1165, b_users[1]), (1165, b_unp[3])], "#0F172A")
    draw_crow_link([(1165, b_users[3]), (1165, b_records[1])], "#0F172A")
    draw_crow_link([(1495, 630), (1535, 630), (1535, 1380), (b_ledger[2], 1380)], "#B45309")
    draw_crow_link([(1495, 660), (1520, 660), (1520, 1665), (b_ubadges[2], 1665)], "#B45309")

    # Gutter 2 (x = 1495..1620) links from `users` / `journey_nodes` / `subtitle_sentences` to Column 3
    draw_crow_link([(b_nodes[2], 475), (795, 475), (795, 155), (1960, 155), (1960, b_scripts[1])], "#0F766E", many_end=False)
    draw_crow_link([(b_users[2], 575), (b_aisess[0], 575)], "#0F766E")
    draw_crow_link([(1960, b_aisess[3]), (1960, b_aiatt[1])], "#0F766E")
    draw_crow_link([(b_users[2], 605), (1570, 605), (1570, 1185), (b_nwords[0], 1185)], "#3730A3")
    draw_crow_link([(b_users[2], 605), (1570, 605), (1570, 1515), (b_ssents[0], 1515)], "#3730A3")

    # Gutter 3 (x = 2300..2425) & Column 4 links (Shop & Missions)
    draw_crow_link([(2780, b_shop[3]), (2780, b_inv[1])], "#B45309")
    draw_crow_link([(b_shop[0], 290), (2365, 290), (2365, 795), (b_tx[0], 795)], "#B45309")
    draw_crow_link([(2780, b_mtemp[3]), (2780, 1205), (2385, 1205), (2385, 1575), (b_umis[0], 1575)], "#334155")
    draw_crow_link([(2780, b_mper[3]), (2780, b_umis[1])], "#334155")
    # Spine from users to Col 4 via y=1765 corridor
    draw_crow_link([(b_users[2], 545), (1590, 545), (1590, 1755), (2340, 1755), (2340, 535), (b_inv[0], 535)], "#0F172A")
    draw_crow_link([(2340, 1320), (b_mper[0], 1320)], "#0F172A")

    # Bottom Summary Strip documenting the remaining supporting tables so all 33 ORM tables are 100% represented
    draw_card(
        draw,
        (835, 1815, 3140, 2175),
        fill=PALETTE["navy_soft"],
        outline=PALETTE["navy"],
        header_text="Các bảng nhật ký sự kiện, phiên phụ trợ & mốc thưởng liên kết khóa ngoại tới users / stages / journey_nodes (Hoàn thiện đủ 33/33 bảng ORM)",
        header_fill=PALETTE["navy"],
        header_height=42,
        header_font_size=18,
    )
    rest_tables = (
        "• Phân hệ Hội thoại & Nhập vai: roleplay_scenarios (kịch bản tình huống theo node_id), ai_speaking_review_sentences (snapshot câu mục tiêu cần chinh phục trong phiên AI), chapter_boss_sessions (tiến trình 4 pha & hạng Bronze/Silver/Gold của Boss cuối chương).\n"
        "• Phân hệ Hành trình & Thời lượng học: lucky_reward_logs (nhật ký mở rương may mắn idempotent user_id + node_id), user_study_time_logs (thời lượng học thực tế active_seconds theo study_date), chapter_star_milestone_claims (nhận rương mốc Sao chương).\n"
        "• Phân hệ Sự kiện Nhiệm vụ Chống Cộng Trùng: daily_quest_progress, daily_quest_event_logs (chống lặp sự kiện trong ngày), mission_events (sự kiện học tập gắn idempotency_key duy nhất), mission_reward_claims (lịch sử nhận thưởng nhiệm vụ & thưởng chu kỳ)."
    )
    draw_wrapped_text(draw, 858, 1872, rest_tables, get_font(17, bold=False), 2255, fill=PALETTE["slate_dark"], line_gap=9)

    out_path = os.path.join(OUT_DIR, "fig_3_4_erd_database.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


# ==============================================================================
# 5. FIG 5.1 - PRODUCT ROADMAP (4 PHASES OVER 24 MONTHS)
# ==============================================================================
def render_fig_5_1():
    W, H = 2800, 1660
    img, draw, _ = create_canvas(
        W,
        H,
        "LỘ TRÌNH PHÁT TRIỂN SẢN PHẨM VÀ THƯƠNG MẠI HÓA DỰ ÁN BORU (PRODUCT ROADMAP 24 THÁNG)",
        "Chiến lược nâng cấp từ sản phẩm khả dụng tối thiểu (MVP) sang nền tảng học phản xạ tiếng Nhật đa nền tảng Freemium & B2B",
    )

    phases = [
        (
            "GIAI ĐOẠN 1 • THÁNG 1 – 3",
            "Hoàn thiện Học liệu & Lọc nhiễu Âm học",
            "#1E3A8A",
            "#EFF6FF",
            [
                ("Học liệu 4 Mùa", "Hoàn tất quay & căn chỉnh phụ đề cho 100% video gốc Chương 3 (Mùa Thu) và Chương 4 (Mùa Đông), thay thế hoàn toàn video ánh xạ tạm."),
                ("Tinh chỉnh Engine AI", "Tích hợp bộ lọc VAD & khử nhiễu nền micro trước khi chấm ONNX; giảm dương tính giả ở các lỗi Sokuon, trường âm và Pitch Accent."),
                ("Mở rộng Kiểm chuẩn", "Nâng quy mô tập dữ liệu BORU-JaVi-Bench từ 16 mẫu nội bộ lên 200+ mẫu giọng đọc thực tế của người học Việt Nam."),
            ],
            "Mục tiêu KPI: 100% video gốc 4 mùa • Độ trễ CPU <= 1,1s • Giảm 40% cảnh báo nhiễu",
        ),
        (
            "GIAI ĐOẠN 2 • THÁNG 4 – 6",
            "Đóng gói Di động & Thử nghiệm Pilot",
            "#0F766E",
            "#F0FDFA",
            [
                ("Bản dựng Gốc iOS/Android", "Đóng gói ứng dụng độc lập qua Expo EAS Build phát hành lên TestFlight & Google Play Open Testing, tối ưu bộ nhớ WebGL 3D."),
                ("Hạ tầng Chịu tải", "Chuyển đổi CSDL từ SQLite sang PostgreSQL; bổ sung hàng đợi Redis + Worker phân tải luồng chấm điểm Faster-Whisper đồng thời."),
                ("Kiểm chứng Thực địa", "Triển khai Pilot 30 ngày với 100 - 200 học viên sơ cấp tại CLB & trung tâm Nhật ngữ để đo tỷ lệ duy trì và tiến bộ phản xạ."),
            ],
            "Mục tiêu KPI: 200+ người học Pilot • Day-7 Retention >= 35% • Tỷ lệ hoàn thành ải >= 75%",
        ),
        (
            "GIAI ĐOẠN 3 • THÁNG 7 – 12",
            "Thương mại hóa Freemium (BORU Plus)",
            "#B45309",
            "#FFFBEB",
            [
                ("Mô hình Freemium Nhân văn", "Giữ miễn phí 100% lộ trình học giao tiếp cốt lõi 4 mùa, chấm phát âm và Sổ tay SRS để không tạo rào cản cho người tự học."),
                ("Gói BORU Plus Cá nhân", "Ra mắt các nhánh hội thoại nhập vai chuyên ngành (CNTT/BrSE, Du lịch, Điều dưỡng), báo cáo phân tích âm học sâu & trang phục VRM giới hạn."),
                ("Cổng Thanh toán & Cộng đồng", "Tích hợp thanh toán trong ứng dụng (IAP / VietQR), bảng xếp hạng thử thách phản xạ theo mùa và chia sẻ thành tích ngắn."),
            ],
            "Mục tiêu KPI: 2.000+ MAU • Tỷ lệ chuyển đổi trả phí Plus 4% – 6% • Điểm hài lòng >= 4,5/5",
        ),
        (
            "GIAI ĐOẠN 4 • THÁNG 13 – 24",
            "Hệ sinh thái Lớp học B2B & On-Device AI",
            "#3730A3",
            "#EEF2FF",
            [
                ("Cổng Quản trị B2B (LMS)", "Cung cấp bảng điều khiển cho trung tâm Nhật ngữ & doanh nghiệp phái cử giao bài luyện nói về nhà và thống kê lỗi phát âm cả lớp."),
                ("Suy luận Âm học Trên Thiết bị", "Đưa mô hình âm vị ONNX nhẹ chạy trực tiếp trên NPU/CPU điện thoại (On-device Edge AI), giảm 70% chi phí máy chủ đám mây."),
                ("Mở rộng Trình độ & Thị trường", "Phát triển lộ trình giao tiếp trung cấp (N3 thực chiến công sở) và bản địa hóa giao diện cho người học Đông Nam Á."),
            ],
            "Mục tiêu KPI: 10+ đối tác trung tâm B2B • 10.000+ người học • Giảm 70% tải CPU máy chủ",
        ),
    ]

    # Timeline Spine at y = 240
    spine_y = 242
    draw.line([(160, spine_y), (2640, spine_y)], fill=PALETTE["border_strong"], width=8)

    col_w = 635
    gap = 34
    start_x = 68

    f_pbadge = get_font(18, bold=True)
    f_ptitle = get_font(22, bold=True)
    f_stitle = get_font(19, bold=True)
    f_sbody = get_font(18, bold=False)
    f_kpi = get_font(17, bold=True)

    for i, (pbadge, ptitle, col, soft_bg, items, kpi) in enumerate(phases):
        x1 = start_x + i * (col_w + gap)
        x2 = x1 + col_w
        cx = (x1 + x2) // 2

        # Timeline node circle on spine
        draw.ellipse([cx - 26, spine_y - 26, cx + 26, spine_y + 26], fill=col, outline="#FFFFFF", width=5)
        nf = get_font(20, bold=True)
        nw, nh = text_size(draw, str(i + 1), nf)
        draw.text((cx - nw // 2, spine_y - nh // 2 - 2), str(i + 1), font=nf, fill="#FFFFFF")

        if i < len(phases) - 1:
            nx_cx = start_x + (i + 1) * (col_w + gap) + col_w // 2
            draw_polyline_arrow(draw, [(cx + 32, spine_y), (nx_cx - 34, spine_y)], color=col, width=5)

        # Phase Card
        cy1, cy2 = 300, 1585
        draw_card(draw, (x1, cy1, x2, cy2), fill=soft_bg, outline=col, radius=18, width=3, header_text=pbadge, header_fill=col, header_height=48, header_font_size=19)

        # Phase Main Subtitle
        draw_wrapped_text(draw, x1 + 22, cy1 + 66, ptitle, f_ptitle, col_w - 44, fill=PALETTE["navy_dark"], line_gap=6)
        draw.line([(x1 + 22, cy1 + 132), (x2 - 22, cy1 + 132)], fill=col, width=2)

        # 3 Deliverable sub-cards
        iy = cy1 + 154
        for stitle, sbody in items:
            draw_card(draw, (x1 + 18, iy, x2 - 18, iy + 295), fill="#FFFFFF", outline=PALETTE["border_strong"], radius=14, width=2, shadow=False)
            draw.rectangle([x1 + 18, iy, x1 + 28, iy + 295], fill=col)
            draw.text((x1 + 42, iy + 16), stitle, font=f_stitle, fill=col)
            draw_wrapped_text(draw, x1 + 42, iy + 52, sbody, f_sbody, col_w - 82, fill=PALETTE["slate_dark"], line_gap=7)
            iy += 316

        # Bottom KPI Box inside Phase Card
        draw.rounded_rectangle([x1 + 18, cy2 - 148, x2 - 18, cy2 - 20], radius=12, fill="#FFFFFF", outline=col, width=2)
        draw_wrapped_text(draw, x1 + 32, cy2 - 134, kpi, f_kpi, col_w - 64, fill=col, line_gap=6)

    out_path = os.path.join(OUT_DIR, "fig_5_1_product_roadmap.png")
    img.save(out_path, "PNG", optimize=True)
    print("Saved:", out_path)


if __name__ == "__main__":
    render_fig_3_1()
    render_fig_3_2()
    render_fig_3_3()
    render_fig_3_4()
    render_fig_5_1()
