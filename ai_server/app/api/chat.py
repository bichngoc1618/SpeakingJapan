import json
import logging
import re
import asyncio
from typing import Optional, List, Dict, Any, AsyncGenerator
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.config import settings
from app.database.database import get_db, SessionLocal
from app.services.gemini_service import GeminiService
from app.services.ollama_service import OllamaService
from app.services.conversation_service import ConversationService

logger = logging.getLogger("ai_server.chat")
router = APIRouter(prefix="/api/assistant", tags=["Assistant Chat"])

class ChatRequest(BaseModel):
    conversation_id: Optional[str] = Field(None, description="UUID của cuộc hội thoại nếu muốn tiếp tục phiên cũ")
    message: str = Field(..., min_length=1, description="Nội dung câu nói hoặc câu hỏi của người dùng")
    language: Optional[str] = Field("ja", description="Ngôn ngữ mục tiêu: 'ja' (tiếng Nhật) hoặc 'vi' (tiếng Việt)")
    context: Optional[str] = Field(None, description="Ngữ cảnh bài học bổ sung (tuỳ chọn)")
    stream: Optional[bool] = Field(False, description="Bật chế độ Streaming phản hồi theo thời gian thực (SSE)")
    model: Optional[str] = Field(None, description="Tên model ghi đè nếu muốn chỉ định model khác mặc định")

class ChatResponse(BaseModel):
    conversation_id: str
    response: str
    model: str
    provider: str = "external"  # external | local | fast-path | error
    processing_time: float
    status: str
    error: Optional[str] = None

def clean_ai_output(text: str) -> str:
    """
    Loại bỏ an toàn các đoạn CoT / suy nghĩ tiếng Anh / P/s context leak
    trước khi lưu DB hoặc trả về cho người dùng, không cắt cụt câu trả lời.
    """
    if not text:
        return ""
    cleaned = text
    # 1. Bỏ <think>...</think>
    if "</think>" in cleaned:
        cleaned = cleaned.split("</think>", 1)[1]
    elif "<think>" in cleaned:
        cleaned = re.sub(r'<think>[\s\S]*?</think>', '', cleaned)

    # 2. Bỏ các đoạn suy nghĩ nháp mở đầu trước khi vào khối trả lời chính
    cleaned = re.sub(
        r'^(?:Hmm|Wait|Let me think|First,\s*I need|In the context of N5|The user is asking|So the assistant)[\s\S]*?(?=(?:【\s*日本語\s*】|【\s*Tiếng Việt\s*】|$))',
        '',
        cleaned,
        flags=re.IGNORECASE
    )

    # 3. Loại bỏ P/s context leak (P/s: Tớ là Mika-chan trong ứng dụng BOR...)
    cleaned = re.sub(r'P/s\s*:\s*Tớ là\s+[^\n]+(?:XP|streak|Bài)[^\n]*', '', cleaned, flags=re.IGNORECASE)

    return cleaned.strip()

def get_fast_path_response(clean_msg: str, context: Optional[str] = None) -> Optional[str]:
    """
    Fast-path chỉ áp dụng CHÍNH XÁC cho các câu chào hỏi đơn giản ngắn gọn
    hoặc hỏi tên nhân vật, để phản hồi tức thì.
    KHÔNG dùng pattern so sánh substring quá rộng (tránh match nhầm các câu hỏi ngữ pháp hay câu dài).
    """
    norm = clean_msg.lower().strip()
    norm_no_punct = re.sub(r'[!?,.:;~🌺🌸]+', '', norm).strip()

    is_mika = "mika" in (context or "").lower() or "mika" in norm_no_punct or "mika" in clean_msg.lower()
    char_name_vi = "Mika-chan" if is_mika else "Amai-chan"
    char_name_jp = "ミカ" if is_mika else "アマイ"
    char_name_romaji = "Mika" if is_mika else "Amai"

    # 1. Người dùng chào hỏi rất ngắn (dưới 15 ký tự và chỉ chứa từ chào)
    greetings = {
        "chào", "xin chào", "chào bạn", "chào em", "chào chị", "hello", "hi",
        "hey", "konnichiwa", "こんにちは", "mika ơi", "amai ơi", "ohayou", "ohayo", "おはよう"
    }
    if norm_no_punct in greetings:
        if is_mika:
            return (
                "【日本語】\n"
                "ヤッホー！今日も一緒に楽しく日本語を勉強しようね！\n"
                "(Yahho-! Kyou mo issho ni tanoshiku nihongo wo benkyou shiyou ne!)\n\n"
                "【Tiếng Việt】\n"
                "Yahho! Mika chào bạn nè! Hôm nay chúng mình cùng nhau luyện tập tiếng Nhật thật vui nhé! Cậu có thắc mắc gì cứ hỏi Mika nha!"
            )
        else:
            return (
                "【日本語】\n"
                "こんにちは！今日も一緒に楽しく日本語を練習しましょう！\n"
                "(Konnichiwa! Kyou mo issho ni tanoshiku nihongo wo renshuu shimashou!)\n\n"
                "【Tiếng Việt】\n"
                "Chào bạn! Amai rất vui được đồng hành cùng bạn. Hôm nay chúng mình cùng nhau luyện tập tiếng Nhật thật chăm chỉ nhé!"
            )

    # 2. Người dùng hỏi tên trợ lý
    ask_name_exact = {
        "cậu tên gì", "bạn tên gì", "em tên gì", "tên bạn là gì", "tên cậu là gì",
        "bạn là ai", "cậu là ai", "bạn tên là gì", "onamae wa", "お名前は何ですか"
    }
    if norm_no_punct in ask_name_exact:
        if is_mika:
            return (
                "【日本語】\n"
                "私の名前はミカです！BORUであなたの日本語の勉強をサポートする友達だよ！\n"
                "(Watashi no namae wa Mika desu! BORU de anata no nihongo no benkyou wo sapo-to suru tomodachi da yo!)\n\n"
                "【Tiếng Việt】\n"
                "Tớ là Mika-chan đây! Tớ là người bạn đồng hành 3D luôn bên cạnh giúp bạn luyện nói tiếng Nhật trên BORU mỗi ngày nè!"
            )
        else:
            return (
                "【日本語】\n"
                "私の名前はアマイです。BORUであなたの日本語学習をサポートする先輩ですよ。\n"
                "(Watashi no namae wa Amai desu. BORU de anata no nihongo gakushuu wo sapo-to suru senpai desu yo.)\n\n"
                "【Tiếng Việt】\n"
                "Mình là Amai-chan, người bạn đồng hành của bạn trên hành trình học tiếng Nhật tại BORU. Có điều gì chưa rõ, bạn cứ thoải mái hỏi mình nhé!"
            )

    return None

async def generate_response_with_fallback(
    messages: List[Dict[str, str]],
    model_override: Optional[str] = None
) -> Dict[str, Any]:
    """
    Cơ chế gọi AI 2 tầng:
    Tầng 1 (Ưu tiên): External API (Google Gemini).
    Tầng 2 (Dự phòng): Local Ollama nếu External API gặp sự cố (quota 429, 5xx, timeout, network error).
    """
    # 1. Thử gọi External API nếu có GEMINI_API_KEY
    if GeminiService.is_available():
        gemini_model = model_override or settings.GEMINI_MODEL
        logger.info(f"[AI Chat] Calling External API Primary (model: {gemini_model})...")
        res = await GeminiService.chat_completion(messages=messages, model=gemini_model)
        if res.get("status") == "success" and res.get("response"):
            return {
                "status": "success",
                "response": res["response"],
                "model": res.get("model", gemini_model),
                "provider": "external",
                "processing_time": res.get("processing_time", 0.5)
            }
        logger.warning(f"[AI Chat] External API failed ({res.get('error')}), falling back to Local Ollama...")

    # 2. Fallback sang Local Ollama
    ollama_model = settings.OLLAMA_MODEL
    logger.info(f"[AI Chat] Calling Local Ollama Fallback (model: {ollama_model})...")
    res = await OllamaService.chat_completion(messages=messages, model=ollama_model)
    if res.get("status") == "success" and res.get("response"):
        return {
            "status": "success",
            "response": res["response"],
            "model": res.get("model", ollama_model),
            "provider": "local",
            "processing_time": res.get("processing_time", 1.0)
        }

    # Nếu cả 2 đều không thành công
    return {
        "status": "error",
        "error": res.get("error", "Cả External API và Local Ollama đều không phản hồi."),
        "model": ollama_model,
        "provider": "error",
        "processing_time": 0.0
    }

async def generate_stream_with_fallback(
    messages: List[Dict[str, str]],
    conv_id: str,
    model_override: Optional[str] = None
) -> AsyncGenerator[str, None]:
    """
    Streaming 2 tầng:
    Tầng 1: Gemini streaming.
    Tầng 2: Nếu lỗi kết nối/quota ngay đầu stream -> Fallback sang Ollama streaming.
    """
    used_provider = "external"
    has_streamed_chunks = False
    full_text = ""

    if GeminiService.is_available():
        gemini_model = model_override or settings.GEMINI_MODEL
        try:
            async for event in GeminiService.chat_stream(messages=messages, model=gemini_model):
                if event.get("error"):
                    if not has_streamed_chunks:
                        logger.warning(f"[AI Stream] Gemini failed before output: {event.get('error')}. Falling back to Ollama...")
                        break
                    logger.warning(f"[AI Stream] Gemini mid-stream error: {event.get('error')}. Finalizing partial response cleanly.")
                    cleaned_full = clean_ai_output(full_text)
                    yield f"data: {json.dumps({'done': True, 'full_response': cleaned_full, 'conversation_id': conv_id, 'provider': 'external', 'model': gemini_model}, ensure_ascii=False)}\n\n"
                    return
                
                if event.get("chunk"):
                    has_streamed_chunks = True
                    full_text += event["chunk"]
                    yield f"data: {json.dumps({'chunk': event['chunk'], 'done': False, 'conversation_id': conv_id, 'provider': 'external'}, ensure_ascii=False)}\n\n"
                
                if event.get("done"):
                    cleaned_full = clean_ai_output(event.get("full_response") or full_text)
                    yield f"data: {json.dumps({'done': True, 'full_response': cleaned_full, 'conversation_id': conv_id, 'provider': 'external', 'model': gemini_model}, ensure_ascii=False)}\n\n"
                    return
        except Exception as e:
            logger.warning(f"[AI Stream] Gemini exception: {e}")

    # Fallback to Local Ollama nếu chưa xuất chunk nào ra client
    if not has_streamed_chunks:
        used_provider = "local"
        ollama_model = settings.OLLAMA_MODEL
        logger.info(f"[AI Stream] Streaming via Local Ollama ({ollama_model})...")
        async for sse_chunk in OllamaService.chat_stream(messages=messages, model=ollama_model):
            if sse_chunk.startswith("data: "):
                try:
                    parsed = json.loads(sse_chunk[6:].strip())
                    parsed["conversation_id"] = conv_id
                    parsed["provider"] = "local"
                    if parsed.get("done") and parsed.get("full_response"):
                        parsed["full_response"] = clean_ai_output(parsed["full_response"])
                    yield f"data: {json.dumps(parsed, ensure_ascii=False)}\n\n"
                    continue
                except Exception:
                    pass
            yield sse_chunk

@router.post("/chat")
async def chat_with_assistant(
    req: ChatRequest,
    db: Session = Depends(get_db)
):
    """
    Endpoint hội thoại AI Assistant tiêu chuẩn:
    - Fast-path cho câu chào hỏi đơn giản.
    - Đa tầng linh hoạt: External API (Gemini) -> Fallback Local (Ollama).
    - Hỗ trợ cả Streaming (SSE) và Non-streaming.
    """
    clean_msg = req.message.strip()
    if not clean_msg:
        raise HTTPException(status_code=400, detail="Nội dung tin nhắn không được để trống.")

    # 1. Tìm hoặc khởi tạo phiên hội thoại
    conv = ConversationService.get_or_create_conversation(
        db=db,
        conversation_id=req.conversation_id,
        language=req.language or "ja",
        initial_title=clean_msg[:45] + ("..." if len(clean_msg) > 45 else "")
    )
    conv_id = conv.id

    # 2. Lưu tin nhắn người dùng vào DB
    ConversationService.add_message(
        db=db,
        conversation_id=conv_id,
        role="user",
        content=clean_msg,
        language=req.language or "ja"
    )

    # 3. Kiểm tra Fast-path
    fast_reply = get_fast_path_response(clean_msg, req.context)
    if fast_reply:
        ConversationService.add_message(
            db=db,
            conversation_id=conv_id,
            role="assistant",
            content=fast_reply,
            language=req.language or "ja",
            model_name="fast-path"
        )
        if req.stream:
            async def fast_stream():
                half = len(fast_reply) // 2
                for c in [fast_reply[:half], fast_reply[half:]]:
                    yield f"data: {json.dumps({'chunk': c, 'done': False, 'conversation_id': conv_id, 'provider': 'fast-path'}, ensure_ascii=False)}\n\n"
                    await asyncio.sleep(0.02)
                yield f"data: {json.dumps({'done': True, 'full_response': fast_reply, 'conversation_id': conv_id, 'provider': 'fast-path', 'processing_time': 0.02}, ensure_ascii=False)}\n\n"

            return StreamingResponse(
                fast_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Conversation-Id": conv_id,
                }
            )
        else:
            return ChatResponse(
                conversation_id=conv_id,
                response=fast_reply,
                model="fast-path",
                provider="fast-path",
                processing_time=0.01,
                status="success"
            )

    # 4. Xây dựng tin nhắn ngữ cảnh
    context_messages = ConversationService.build_context_messages(
        db=db,
        conversation_id=conv_id,
        custom_system_context=req.context
    )

    # 5A. Chế độ Streaming (SSE)
    if req.stream:
        async def event_generator():
            full_response_text = ""
            async for sse_chunk in generate_stream_with_fallback(
                messages=context_messages,
                conv_id=conv_id,
                model_override=req.model
            ):
                if sse_chunk.startswith("data: "):
                    try:
                        parsed = json.loads(sse_chunk[6:].strip())
                        if parsed.get("done") and parsed.get("full_response"):
                            full_response_text = parsed["full_response"]
                    except Exception:
                        pass
                yield sse_chunk

            # Lưu DB sau khi stream xong
            if full_response_text:
                try:
                    with SessionLocal() as save_db:
                        ConversationService.add_message(
                            db=save_db,
                            conversation_id=conv_id,
                            role="assistant",
                            content=full_response_text,
                            language=req.language or "ja",
                            model_name="ai-stream"
                        )
                except Exception as save_err:
                    logger.warning(f"Error persisting streamed message to DB: {save_err}")

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Conversation-Id": conv_id,
            }
        )

    # 5B. Chế độ Non-Streaming
    result = await generate_response_with_fallback(
        messages=context_messages,
        model_override=req.model
    )

    if result.get("status") == "success":
        clean_text = clean_ai_output(result.get("response", ""))
        ConversationService.add_message(
            db=db,
            conversation_id=conv_id,
            role="assistant",
            content=clean_text,
            language=req.language or "ja",
            model_name=result.get("model", "ai")
        )
        return ChatResponse(
            conversation_id=conv_id,
            response=clean_text,
            model=result.get("model", "ai"),
            provider=result.get("provider", "external"),
            processing_time=result.get("processing_time", 0.5),
            status="success"
        )
    else:
        return ChatResponse(
            conversation_id=conv_id,
            response="",
            model=result.get("model", "error"),
            provider=result.get("provider", "error"),
            processing_time=0.0,
            status="error",
            error=result.get("error", "Lỗi phản hồi từ AI.")
        )
