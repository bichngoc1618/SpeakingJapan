import asyncio
import os
import json
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from app.core.database import AsyncSessionLocal, Base, engine
from app.models.models import (
    User, Stage, JourneyNode, VideoLesson, SubtitleSentence, 
    RoleplayScenario, Badge, UserNodeProgress, UserSpeakingRecord, UserBadge,
    XPLedger, ShopItem, UserInventory, ShopTransaction,
    AISpeakingSession, ChapterBossSession
)
from app.core.security import get_password_hash

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LESSONS_DIR = os.path.join(BACKEND_DIR, "uploads", "lessons")

async def seed_database(force: bool = True):
    print("=== SEEDING KOTOHA MASTER CURRICULUM & REAL 8 VIDEOS / 55 AUDIOS ===")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        if force:
            print("Purging existing records...")
            for model in [
                ChapterBossSession, AISpeakingSession, ShopTransaction, UserInventory, ShopItem,
                XPLedger, UserSpeakingRecord, SubtitleSentence, VideoLesson, UserNodeProgress,
                UserBadge, Badge, RoleplayScenario, JourneyNode, Stage, User
            ]:
                try:
                    await db.execute(delete(model))
                except Exception as e:
                    print(f"Delete warning on {model.__name__}: {e}")
            await db.commit()

        # 1. Default Learner
        demo_user = User(
            id=1,
            username="Learner",
            email="learner@kotoha.jp",
            hashed_password=get_password_hash("123456"),
            streak_days=1,
            total_xp=50,
            available_xp=50,
            total_stars=0,
            level=1,
            companion_id="amai",
            daily_minutes=10,
            target_goal="daily_conversation",
            speaking_level="zero_beginner",
            onboarding_completed=True
        )
        db.add(demo_user)
        await db.flush()

        # 2. Four Seasons Stages (春・夏・秋・冬)
        stage1 = Stage(
            id=1,
            order_index=1,
            title="SPRING – はじめまして",
            description="Những cuộc gặp gỡ mùa xuân (8 Video Hội Thoại & Đại Thử Thách)",
            banner_color="#FB7185",
            icon="flower"
        )
        stage2 = Stage(
            id=2,
            order_index=2,
            title="SUMMER – 日常生活",
            description="Giao tiếp trong sinh hoạt hằng ngày tại Tokyo",
            banner_color="#0284C7",
            icon="ship"
        )
        stage3 = Stage(
            id=3,
            order_index=3,
            title="AUTUMN – 人とのつながり",
            description="Giao tiếp xã hội và xây dựng mối quan hệ bền chặt",
            banner_color="#EA580C",
            icon="building"
        )
        stage4 = Stage(
            id=4,
            order_index=4,
            title="WINTER – 社会と仕事",
            description="Giao tiếp tự tin trong môi trường xã hội và công việc",
            banner_color="#6366F1",
            icon="mountain"
        )
        db.add_all([stage1, stage2, stage3, stage4])
        await db.flush()

        # 3. Nodes for Chapter 1: Exactly 8 Video Nodes, 2 AI Speaking Nodes (25 audio threshold), 1 Chapter Boss!
        # Threshold:
        # Vid 1 (2 audios): acc 2
        # Vid 2 (7 audios): acc 9
        # Vid 3 (7 audios): acc 16
        # Vid 4 (6 audios): acc 22
        # Vid 5 (11 audios): acc 33 -> REACHES 25 AUDIOS! -> AI Speaking 1 (Node 6)
        # Vid 6 (7 audios): acc 8 + 7 = 15
        # Vid 7 (6 audios): acc 15 + 6 = 21
        # Vid 8 (9 audios): acc 21 + 9 = 30 -> REACHES 25 AUDIOS! -> AI Speaking 2 (Node 10)
        # Chapter Boss (Node 11) at end of Chapter 1!

        chapter1_nodes = [
            JourneyNode(id=1, stage_id=1, order_index=1, title="Ải 1.1 • Chào hỏi", description="Chào hỏi hàng xóm: こんにちは", node_type="VIDEO_SHADOWING", xp_reward=2, pos_x=0.35, pos_y=0.10),
            JourneyNode(id=2, stage_id=1, order_index=2, title="Ải 1.2 • Giới thiệu tên", description="Tự giới thiệu: 私はアオイです", node_type="VIDEO_SHADOWING", xp_reward=7, pos_x=0.68, pos_y=0.20),
            JourneyNode(id=3, stage_id=1, order_index=3, title="Ải 1.3 • Hỏi quê quán", description="Quê hương: ベトナムから来ました", node_type="VIDEO_SHADOWING", xp_reward=7, pos_x=0.50, pos_y=0.30),
            JourneyNode(id=4, stage_id=1, order_index=4, title="Ải 1.4 • Rủ rê cùng về", description="Rủ bạn cùng về: よかったら一緒に帰らない？", node_type="VIDEO_SHADOWING", xp_reward=6, pos_x=0.32, pos_y=0.40),
            JourneyNode(id=5, stage_id=1, order_index=5, title="Ải 1.5 • Làm quen bạn mới", description="Gặp bạn Tanaka: はじめまして、田中です", node_type="VIDEO_SHADOWING", xp_reward=11, pos_x=0.65, pos_y=0.50),
            JourneyNode(id=6, stage_id=1, order_index=6, title="Ải 1.6 • AI Speaking 1", description="Đối đáp thực chiến Mùa Xuân (Tích lũy 25 câu thoại)", node_type="AI_SPEAKING", xp_reward=25, pos_x=0.50, pos_y=0.60),
            JourneyNode(id=7, stage_id=1, order_index=7, title="Ải 1.7 • Cảm ơn", description="Món quà nhỏ: ありがとうございます", node_type="VIDEO_SHADOWING", xp_reward=7, pos_x=0.35, pos_y=0.70),
            JourneyNode(id=8, stage_id=1, order_index=8, title="Ải 1.8 • Tạm biệt", description="Hẹn gặp lại: また明日ね！さようなら", node_type="VIDEO_SHADOWING", xp_reward=6, pos_x=0.68, pos_y=0.80),
            JourneyNode(id=9, stage_id=1, order_index=9, title="Ải 1.9 • Xin lỗi", description="Sự cố làm đổ sữa: 本当にごめんなさい", node_type="VIDEO_SHADOWING", xp_reward=9, pos_x=0.45, pos_y=0.90),
            JourneyNode(id=10, stage_id=1, order_index=10, title="Ải 1.10 • AI Speaking 2", description="Đối đáp thực chiến Mùa Xuân 2 (Tích lũy 25 câu thoại)", node_type="AI_SPEAKING", xp_reward=25, pos_x=0.60, pos_y=1.00),
            JourneyNode(id=11, stage_id=1, order_index=11, title="FINAL REVIEW • クラブの友達と会う", description="Gặp gỡ bạn cùng câu lạc bộ (Tổng ôn Chương 1)", node_type="CHAPTER_BOSS", xp_reward=50, pos_x=0.50, pos_y=1.10),
        ]
        db.add_all(chapter1_nodes)
        await db.flush()

        # Unlock Node 1 by default
        p1 = UserNodeProgress(user_id=1, node_id=1, is_unlocked=True, is_completed=False, stars_earned=0, high_score=0.0)
        db.add(p1)

        # 4. Populate 8 Video Lessons & 55 Subtitle Sentences from info.json
        # Map video index (1..8) to journey node id:
        VID_TO_NODE = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 7, 7: 8, 8: 9}

        total_seeded_sentences = 0
        for vid_idx in range(1, 9):
            folder_name = f"video_{vid_idx}"
            node_id = VID_TO_NODE[vid_idx]
            info_path = os.path.join(LESSONS_DIR, folder_name, "info.json")
            
            with open(info_path, "r", encoding="utf-8") as f:
                info_data = json.load(f)

            lesson = VideoLesson(
                id=vid_idx,
                node_id=node_id,
                title=info_data["title"],
                scenario_context=info_data["scenario_context"],
                video_url=f"/static/lessons/{folder_name}/video.mp4",
                duration_seconds=info_data["duration_seconds"],
                difficulty=info_data["difficulty"]
            )
            db.add(lesson)
            await db.flush()

            for s_idx, s in enumerate(info_data["sentences"]):
                total_seeded_sentences += 1
                safe_audio = s.get("audio_file", f"audio_{s['order_index']}.mp3")
                sub = SubtitleSentence(
                    id=total_seeded_sentences,
                    lesson_id=lesson.id,
                    order_index=s["order_index"],
                    start_time=float(s_idx * 2.5),
                    end_time=float((s_idx + 1) * 2.5),
                    speaker=s["speaker"],
                    japanese_text=s["japanese_text"],
                    furigana_text=s["furigana_text"],
                    romaji_text=s["romaji_text"],
                    vietnamese_text=s["vietnamese_text"],
                    grammar_tip=s["grammar_tip"],
                    sample_audio_url=f"/static/lessons/{folder_name}/{safe_audio}"
                )
                db.add(sub)

        print(f"Seeded 8 VideoLessons and {total_seeded_sentences} SubtitleSentences successfully!")

        # 5. Roleplay Scenarios for AI Speaking (Node 6 & Node 10) & Chapter Boss (Node 11)
        rp_ai_1 = RoleplayScenario(
            id=1, node_id=6,
            title="Luyện giao tiếp Mùa Xuân 1: Làm quen & Rủ rê",
            topic="Làm quen, quê quán & rủ bạn cùng về",
            user_role="Du học sinh Việt Nam (Aoi)",
            ai_role="Yuki (Cô bạn nữ sinh Tokyo năng động)",
            context_description="Sau giờ tan học, bạn gặp Yuki tại sân trường. Yuki muốn trò chuyện về xuất thân của bạn và rủ bạn cùng đi bộ về chung.",
            initial_ai_message="アオイちゃん、お疲れ様！もう帰るところ？よかったら駅まで一緒に帰らない？",
            initial_ai_translation="Aoi ơi, cậu học mệt không! Cậu chuẩn bị về đấy hả? Nếu được thì cùng đi bộ ra ga với mình nhé?",
            suggested_answers_json='["うん、いいね！一緒に帰ろう。", "うん、今から帰るところだよ。", "ありがとう、一緒に行こう！"]'
        )

        rp_ai_2 = RoleplayScenario(
            id=2, node_id=10,
            title="Luyện giao tiếp Mùa Xuân 2: Cảm ơn, Tạm biệt & Xin lỗi",
            topic="Văn hóa ứng xử, cảm ơn và xin lỗi tinh tế",
            user_role="Du học sinh Aoi",
            ai_role="Tanaka (Anh bạn cùng trường chu đáo)",
            context_description="Bạn và Tanaka cùng đi bộ trên đường về nhà. Tanaka mang theo chút quà vặt mời bạn, và hai bạn trò chuyện chia tay ở ngã rẽ.",
            initial_ai_message="アオイさん、これ２人にどうぞ！今日はお疲れ様でした。気をつけて帰ってね！",
            initial_ai_translation="Aoi ơi, cái này tặng hai bạn này! Hôm nay vất vả rồi. Đi đường về cẩn thận nhé!",
            suggested_answers_json='["ありがとうございます！いただきます。", "田中さんも気をつけて帰ってね！", "また明日ね！さようなら。"]'
        )

        rp_boss = RoleplayScenario(
            id=3, node_id=11,
            title="Đại Thử Thách Đàm Thoại Mùa Xuân (Chapter Boss)",
            topic="Thử thách giao tiếp tổng hợp 4 Phase mùa hoa anh đào",
            user_role="Du học sinh xuất sắc Aoi",
            ai_role="Bậc thầy giao tiếp Sakura-senpai",
            context_description="Thử thách 4 giai đoạn: Phase 1 (First Meeting), Phase 2 (Get to Know), Phase 3 (Let's Hang Out), Phase 4 (Final Conversation).",
            initial_ai_message="ようこそ、春の試練へ！まずは初対面の挨拶と自己紹介から聞かせてくださいね。",
            initial_ai_translation="Chào mừng bạn đến với Thử Thách Mùa Xuân! Trước tiên, hãy cho mình nghe lời chào và phần tự giới thiệu bản thân nhé.",
            suggested_answers_json='["はじめまして！私はアオイです。ベトナムから来ました。", "こんにちは！よろしくお願いします。"]'
        )
        db.add_all([rp_ai_1, rp_ai_2, rp_boss])

        # 6. Shop Items Catalog (Master Prompt Phần XIV)
        shop_items = [
            # Common (100 - 150 XP)
            ShopItem(id=1, code="headphone_pearl", name="Tai nghe Ngọc Trai Chibi", category="accessory", rarity="common", price_xp=100, icon="headphones", description="Tai nghe phong cách pastel dễ thương cho bé đồng hành 3D."),
            ShopItem(id=2, code="sakura_hairpin", name="Kẹp tóc Hoa Anh Đào", category="accessory", rarity="common", price_xp=120, icon="flower", description="Kẹp tóc cánh hoa anh đào nở rộ tinh tế mùa xuân Tokyo."),
            ShopItem(id=3, code="tokyo_backpack", name="Balo Học Sinh Tokyo", category="accessory", rarity="common", price_xp=150, icon="briefcase", description="Chiếc balo da màu nâu ấm áp của nữ sinh trung học Nhật."),
            
            # Rare (250 - 350 XP)
            ShopItem(id=4, code="cyber_pastel_outfit", name="Đồng phục Cyber Pastel", category="outfit", rarity="rare", price_xp=280, icon="shirt", description="Bộ đồng phục thủy thủ phối màu cyberpunk trẻ trung hiện đại."),
            ShopItem(id=5, code="shibuya_hoodie", name="Áo Hoodie Phố Shibuya", category="outfit", rarity="rare", price_xp=320, icon="shirt", description="Áo khoác hoodie oversize phong cách đường phố Shibuya năng động."),

            # Epic (500 - 650 XP)
            ShopItem(id=6, code="miko_shrine_dress", name="Trang phục Vu Nữ Thần Xã (Miko)", category="outfit", rarity="epic", price_xp=550, icon="sparkles", description="Bộ lễ phục Vu nữ truyền thống tại đền thần Asakusa linh thiêng."),
            ShopItem(id=7, code="neon_cyber_jacket", name="Áo Khoác Dạ Quang Akihabara", category="outfit", rarity="epic", price_xp=620, icon="zap", description="Áo khoác viền đèn neon phát sáng nổi bật đậm chất tương lai."),

            # Legendary (900 - 1200 XP)
            ShopItem(id=8, code="sakura_goddess_kimono", name="Kimono Nữ Thần Sakura Hoàng Kim", category="outfit", rarity="legendary", price_xp=950, icon="crown", description="Bộ Kimono dệt chỉ vàng lộng lẫy nhất xứ sở Phù Tang."),
            ShopItem(id=9, code="cyber_mecha_wings", name="Cánh Cơ Khí Thiên Thần Mecha", category="accessory", rarity="legendary", price_xp=1100, icon="feather", description="Đôi cánh công nghệ cơ khí phát quang bay lượn trên bầu trời Tokyo."),
            ShopItem(id=10, code="boru_hint_pack", name="Gợi ý BORU", category="consumable", rarity="common", price_xp=25, icon="lightbulb", description="Mua thêm một lượt gợi ý để BORU giúp bạn trong lúc luyện nói."),
            # 6 Avatar Frames
            ShopItem(id=11, code="avatar_frame_blue", name="Khung Sakura Phú Sĩ", category="avatar_frame", rarity="rare", price_xp=300, icon="frame", description="Khung avatar hoa anh đào, núi Phú Sĩ và cổng Torii."),
            ShopItem(id=12, code="avatar_frame_sky_wave", name="Khung Sóng Biển Seigaiha", category="avatar_frame", rarity="common", price_xp=180, icon="frame", description="Khung avatar họa tiết sóng biển Seigaiha truyền thống xanh pastel."),
            ShopItem(id=13, code="avatar_frame_torii_crimson", name="Khung Cổng Torii Hoàng Hôn", category="avatar_frame", rarity="rare", price_xp=320, icon="frame", description="Khung avatar cổng Torii đỏ thắm cùng cánh hoa anh đào bay."),
            ShopItem(id=14, code="avatar_frame_cyber_tokyo", name="Khung Neon Akihabara", category="avatar_frame", rarity="epic", price_xp=450, icon="frame", description="Khung avatar ánh sáng neon công nghệ tương lai giữa lòng Tokyo."),
            ShopItem(id=15, code="avatar_frame_lantern_night", name="Khung Đèn Lồng Matsuri", category="avatar_frame", rarity="epic", price_xp=480, icon="frame", description="Khung avatar lễ hội đèn lồng Nhật Bản ấm áp rực rỡ."),
            ShopItem(id=16, code="avatar_frame_kintsugi_gold", name="Khung Hoàng Kim Kintsugi", category="avatar_frame", rarity="legendary", price_xp=700, icon="frame", description="Khung avatar sơn mài dát vàng Kintsugi kết hợp hoa anh đào quý phái."),
            # 6 Shop Badges
            ShopItem(id=17, code="title_master", name="Huy Hiệu Chinh Phục", category="badge", rarity="epic", price_xp=400, icon="award", description="Ghi nhận thành tích và nỗ lực bền bỉ cùng BORU."),
            ShopItem(id=18, code="badge_sakura_first", name="Huy Hiệu Mầm Hoa Anh Đào", category="badge", rarity="common", price_xp=150, icon="flower", description="Biểu tượng khởi đầu hành trình nói tiếng Nhật đầy cảm hứng."),
            ShopItem(id=19, code="badge_kaiwa_voice", name="Huy Hiệu Giọng Nói Tokyo", category="badge", rarity="common", price_xp=250, icon="mic", description="Tôn vinh kỹ năng giao tiếp Kaiwa tự nhiên và chuẩn ngữ điệu."),
            ShopItem(id=20, code="badge_samurai_streak", name="Huy Hiệu Chiến Binh Bền Bỉ", category="badge", rarity="rare", price_xp=350, icon="flame", description="Ngọn lửa Samurai dành cho người học kiên trì không bỏ cuộc."),
            ShopItem(id=21, code="badge_fuji_scholar", name="Huy Hiệu Học Giả Phú Sĩ", category="badge", rarity="epic", price_xp=500, icon="award", description="Biểu trưng cho trí tuệ và sự am hiểu sâu sắc tiếng Nhật."),
            ShopItem(id=22, code="badge_boru_legend", name="Huy Hiệu Huyền Thoại BORU", category="badge", rarity="legendary", price_xp=850, icon="crown", description="Danh hiệu tối thượng dành cho bậc thầy giao tiếp tiếng Nhật."),
        ]
        db.add_all(shop_items)

        # 7. Badges (Huy hiệu KOTOHA)
        badges = [
            Badge(id=1, code="first_step", title="Tiếng Nói Đầu Tiên", description="Hoàn thành bài luyện phát âm đầu tiên tại Mùa Xuân", icon="mic", badge_type="xp", target_value=30),
            Badge(id=2, code="streak_3", title="Ngọn Lửa Bền Bỉ (3 Ngày)", description="Đạt chuỗi luyện tập 3 ngày liên tiếp (+10 XP)", icon="flame", badge_type="streak", target_value=3),
            Badge(id=3, code="star_hunter", title="Bậc Thầy Phát Âm", description="Tích lũy được 5 ngôi sao hoàn hảo", icon="star", badge_type="stars", target_value=5),
            Badge(id=4, code="spring_graduate", title="Tốt Nghiệp Mùa Xuân", description="Vượt qua toàn bộ 8 Video và Chapter Boss Mùa Xuân", icon="award", badge_type="xp", target_value=150),
            Badge(id=5, code="streak_7", title="Kỷ Luật Thép (7 Ngày)", description="Duy trì nói tiếng Nhật suốt 7 ngày (+25 XP)", icon="award", badge_type="streak", target_value=7),
            Badge(id=6, code="streak_14", title="Chiến Binh Bất Bại (14 Ngày)", description="Chuỗi 14 ngày nói tiếng Nhật kiên trì (+50 XP)", icon="zap", badge_type="streak", target_value=14),
            Badge(id=7, code="streak_30", title="Huyền Thoại 30 Ngày", description="Chuỗi 30 ngày giao tiếp không ngừng nghỉ (+100 XP)", icon="crown", badge_type="streak", target_value=30),
        ]
        db.add_all(badges)

        await db.commit()
        print("=== DATABASE RESEEDED SUCCESSFULLY WITH ALL REAL ASSETS! ===")

if __name__ == "__main__":
    asyncio.run(seed_database(force=True))
