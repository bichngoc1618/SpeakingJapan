# BORU Local AI Server (Port 8001)

Hạ tầng Backend AI Server chạy cục bộ (On-premise / Localhost) phục vụ nhân vật 3D đồng hành BORU trong ứng dụng luyện nói tiếng Nhật.

---

## 1. Kiến Trúc Hệ Thống

```text
📱 iPhone BORU App (Expo Go)
       │
       │ Wi-Fi nội bộ LAN (HTTP / SSE Streaming)
       ▼
💻 Python FastAPI AI Server (Port 8001)
       │
       ├─► Ollama Runtime (127.0.0.1:11434)
       │     └─► LLM: Qwen3 4B (qwen3:4b)
       │
       ├─► SQLite Conversation Memory (ai_server/data/conversation_memory.db)
       │     ├─► Conversations (id, title, language, updated_at)
       │     └─► Messages (id, role, content, language, created_at)
       │
       └─► Speech-to-Text (faster-whisper tái sử dụng từ backend, giai đoạn C)
```

### Phân Định Cổng Dịch Vụ:
| Thành Phần | Cổng (Port) | Phạm Vi Truy Cập | Mục Đích |
| :--- | :--- | :--- | :--- |
| **ai_server (FastAPI)** | `8001` | `0.0.0.0` (LAN Wi-Fi) | API Chat, Memory, Streaming cho iPhone |
| **backend BORU cũ** | `8000` | Giữ nguyên | API nghiệp vụ học tập, bài học, XP |
| **Ollama Runtime** | `11434` | `127.0.0.1` (Nội bộ Laptop) | Chạy inference mô hình Qwen3 4B |

---

## 2. Chuẩn Bị & Cài Đặt Ollama

1. **Tải và cài đặt Ollama trên Windows:**
   - Truy cập trang chủ: [https://ollama.com/download](https://ollama.com/download)
   - Tải file cài đặt `OllamaSetup.exe` và cài đặt.

2. **Tải mô hình Qwen3 4B:**
   Mở PowerShell hoặc Command Prompt trên laptop:
   ```powershell
   ollama pull qwen3:4b
   ```
   *(Hoặc test chạy thử: `ollama run qwen3:4b`)*

3. **Kiểm tra Ollama đang chạy:**
   ```powershell
   curl http://127.0.0.1:11434/api/tags
   ```

---

## 3. Khởi Chạy AI Server

### Cách 1: Sử dụng file chạy nhanh (Khuyến nghị)
Nhấp đúp chuột vào file:
```cmd
start_ai_server.bat
```

### Cách 2: Chạy thủ công qua Terminal
```powershell
cd ai_server
..\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
```

---

## 4. Danh Sách API Endpoints

### 4.1. Kiểm tra trạng thái hệ thống
- **Endpoint:** `GET http://localhost:8001/health`
- **Mô tả:** Trả về trạng thái của AI Server, cấu hình model, và kiểm tra kết nối tới Ollama.
- **Test:**
  ```powershell
  curl.exe http://localhost:8001/health
  ```

### 4.2. Danh sách Model khả dụng
- **Endpoint:** `GET http://localhost:8001/api/assistant/models`
- **Mô tả:** Liệt kê các model LLM đang có sẵn trong Ollama.
- **Test:**
  ```powershell
  curl.exe http://localhost:8001/api/assistant/models
  ```

### 4.3. Trò chuyện với Trợ lý AI (JSON Response)
- **Endpoint:** `POST http://localhost:8001/api/assistant/chat`
- **Headers:** `Content-Type: application/json`
- **Body JSON:**
  ```json
  {
    "conversation_id": null,
    "message": "こんにちは！自己紹介してください。",
    "language": "ja",
    "stream": false
  }
  ```
- **Test:**
  ```powershell
  curl.exe -X POST http://localhost:8001/api/assistant/chat -H "Content-Type: application/json" -d "{\"message\": \"こんにちは！\"}"
  ```

### 4.4. Trò chuyện Real-time Streaming (Server-Sent Events - SSE)
- **Endpoint:** `POST http://localhost:8001/api/assistant/chat`
- **Body JSON:**
  ```json
  {
    "conversation_id": "YOUR_UUID_OPTIONAL",
    "message": "今日の天気を話しましょう。",
    "stream": true
  }
  ```

### 4.5. Quản lý Lịch Sử & Bộ Nhớ Hội Thoại
- **Danh sách phiên:** `GET http://localhost:8001/api/assistant/conversations?limit=20`
- **Chi tiết phiên & tin nhắn:** `GET http://localhost:8001/api/assistant/conversations/{conversation_id}`
- **Xóa phiên:** `DELETE http://localhost:8001/api/assistant/conversations/{conversation_id}`

### 4.6. Nhận diện giọng nói (STT - Speech-to-Text qua faster-whisper)
- **Endpoint:** `POST http://localhost:8001/api/assistant/transcribe`
- **Headers:** `multipart/form-data`
- **Tham số:**
  - `file`: File âm thanh từ thiết bị (`.wav`, `.m4a`, `.mp3`, `.caf`)
  - `language`: Ngôn ngữ mục tiêu (mặc định: `ja`)
- **Test:**
  ```powershell
  curl.exe -X POST http://localhost:8001/api/assistant/transcribe -F "file=@sample.wav" -F "language=ja"
  ```

---

## 5. Kết Nối Từ iPhone (Expo Go) Qua Wi-Fi

1. Đảm bảo iPhone và Laptop kết nối vào **cùng một mạng Wi-Fi**.
2. Tìm địa chỉ IP nội bộ của laptop:
   ```powershell
   ipconfig
   # Tìm IPv4 Address (ví dụ: 192.168.5.86)
   ```
3. Mở cổng Firewall Windows (nếu bị chặn):
   ```powershell
   New-NetFirewallRule -DisplayName "BORU AI Server (Port 8001)" -Direction Inbound -LocalPort 8001 -Protocol TCP -Action Allow
   ```
4. Trên trình duyệt Safari của iPhone, kiểm tra:
   `http://192.168.5.86:8001/health`
