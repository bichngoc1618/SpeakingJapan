<<<<<<< HEAD
# 🎌 LearnSpeak AI - Ứng Dụng Luyện Nói Tiếng Nhật Bằng Video & AI

Dự án Đồ Án Tốt Nghiệp: Ứng dụng hỗ trợ người học luyện phát âm, phản xạ và giao tiếp tiếng Nhật tự nhiên thông qua **Video hội thoại thực tế**, **Luyện Shadowing từng câu có AI chấm điểm**, và **AI Roleplay theo tình huống**.

> 💡 **Thiết kế & Game hóa:** Kế thừa trọn vẹn phong cách giao diện và cơ chế game hóa từ dự án [MagicFlashcard](https://github.com/bichngoc1618/MagicFlashcard):
> - **Bản đồ Study Journey uốn lượn (Zigzag SVG Map)** với các nút trạm 3D Duolingo-style nổi khối.
> - **Hệ thống Gamification khuyến khích:** Chuỗi ngày luyện nói liên tiếp (**Streak 🔥**), Điểm kinh nghiệm (**XP ⚡**), Đánh giá phát âm chuẩn (**Stars ⭐**), **Rương báu bí ẩn 🎁**, và **Huy hiệu danh giá 🏆**.
> - **BỎ HOÀN TOÀN HỆ THỐNG TIM:** Người học được tự do luyện nói, lặp lại câu nhiều lần mà không bị phạt hay giới hạn lượt nói!

---

## 🏗️ Kiến Trúc Hệ Thống (Tech Stack)

```
learnSpeak/
├── frontend/                  # React Native (Expo) - TypeScript (Chạy đa nền tảng Web & Mobile)
│   ├── src/
│   │   ├── api/               # API client kết nối FastAPI backend (có sẵn offline fallback)
│   │   ├── components/        # TopGamificationHeader, BottomNavigation, JourneyMap, JourneyNodeButton, SpeakingFeedbackModal, TreasureChestModal
│   │   ├── context/           # ThemeContext (Xanh Emerald/Dark Mode), GamificationContext (Streak, Stars, XP, Level - No Hearts)
│   │   ├── screens/           # StudyJourneyScreen, VideoShadowingScreen, AIRoleplayScreen, AchievementsScreen, ProfileScreen
│   │   └── types/             # TypeScript definitions
│   └── App.tsx                # Ứng dụng chính điều hướng 4 phân khu (Học, Nói, Thành tích, Cá nhân)
│
└── backend/                   # Python (FastAPI) - Tối ưu cho AI & Speech Processing
    ├── app/
    │   ├── api/               # auth, journey, lessons, speaking, roleplay, gamification
    │   ├── core/              # config, database (Async SQLite / PostgreSQL ready), security (bcrypt), seed_data
    │   ├── models/            # SQLAlchemy ORM (User, Stage, JourneyNode, VideoLesson, SubtitleSentence, UserSpeakingRecord, RoleplayScenario, Badge)
    │   ├── schemas/           # Pydantic schemas
    │   └── services/          # speech_service.py (Chấm điểm phát âm & ngữ điệu), ai_roleplay_service.py (Gemini 2.5), gamification_service.py
    └── main.py                # FastAPI app entrypoint (CORS, OpenAPI Swagger docs tại /docs)
```

---

## 🚀 Hướng Dẫn Chạy Dự Án

### 1. Khởi động Backend (FastAPI)
Mở một cửa sổ Terminal tại thư mục `backend`:

```powershell
cd backend
.\.venv\Scripts\activate
uvicorn main:app --reload --port 8000
```
- API Docs (Swagger UI): `http://localhost:8000/docs`
- Cơ sở dữ liệu và dữ liệu mẫu (các chặng hội thoại Chào hỏi, Quán mì Ramen, Konbini...) đã được tự động seed sẵn.

### 2. Khởi động Frontend (Expo React Native)
Mở một cửa sổ Terminal thứ hai tại thư mục `frontend`:

```powershell
cd frontend
npm run web
# hoặc chạy trên điện thoại qua Expo Go:
# npx expo start
```
Trình duyệt sẽ tự động mở giao diện ứng dụng tại `http://localhost:8081`.

---

## 🎯 Các Chức Năng Cốt Lõi Đã Triển Khai

1. **Top Gamification Header (Không có Tim):**
   - Đếm chuỗi ngày học 🔥 **Streak**.
   - Tích lũy ⭐ **Sao hoàn hảo** (1-3 sao).
   - Tích lũy ⚡ **XP** và thăng cấp (Level 1 $\rightarrow$ Level 2...).
   - Nút chuyển đổi giao diện Sáng / Tối (**Dark / Light Theme**).

2. **Bản đồ Study Journey uốn lượn (Zigzag Road):**
   - Các trạm nút 3D: Trạm Video Shadowing (Xanh ngọc), Trạm AI Roleplay (Xanh dương), Trạm Rương báu bí ẩn (Đỏ), và Trạm Boss (Vàng Amber).
   - Đường cong SVG nối các trạm mềm mại.
   - Con trỏ mascot hiển thị tại trạm hiện tại đang học.

3. **Màn hình Luyện Nói & Video Shadowing (Trọng tâm dự án):**
   - Video player trực quan đồng bộ phụ đề câu thoại theo thời gian thực.
   - Bật/tắt linh hoạt **Furigana**, **Romaji** và **Bản dịch tiếng Việt**.
   - Nghe giọng đọc mẫu bản ngữ 🔊.
   - Ghi âm câu thoại của người dùng 🎙️ $\rightarrow$ AI phân tích và trả về:
     - Điểm tổng quan (0-100%).
     - Thanh chỉ số: Độ chính xác âm, Độ trôi chảy, Ngữ điệu.
     - **Tô màu từng từ:** Xanh (phát âm đúng), Vàng (tạm được), Đỏ (cần sửa).
     - Lời khuyên ngữ điệu từ AI.
     - Tự do bấm "Nói lại" không giới hạn để đạt kết quả tối đa!

4. **Khu vực Luyện Nói với AI (Roleplay):**
   - Tình huống thực tế (Làm quen bạn mới Sakura, Quán Ramen Shinjuku...).
   - AI phản hồi bằng giọng nói tiếng Nhật + phụ đề Furigana & dịch nghĩa tiếng Việt.
   - Gợi ý câu trả lời nhanh tự nhiên cho người học.
   - Nhận xét ngữ pháp trực tiếp ngay sau mỗi lượt đối thoại.

5. **Thành Tích & Huy Hiệu:**
   - Theo dõi chuỗi tuần lễ hoạt động.
   - Bộ sưu tập huy hiệu mở khóa theo thành tích thực tế.

6. **Cá Nhân Hóa (Profile):**
   - Thiết lập mục tiêu giao tiếp (Hằng ngày, Quán ăn, Du lịch, Công sở).
   - Chọn trình độ phản xạ hiện tại.
=======
# SpeakingJapan
>>>>>>> 195ed51d70240a5e290f94303ef9a3c78a0ad2d4
