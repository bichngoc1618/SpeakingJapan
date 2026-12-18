import json
import logging
import re
import httpx
from typing import List, Dict, Any, AsyncGenerator, Optional
from app.config import settings

logger = logging.getLogger("ai_server.ollama")

class OllamaService:
    @classmethod
    async def check_health(cls) -> Dict[str, Any]:
        """
        Kiểm tra trạng thái kết nối tới Ollama và sự sẵn sàng của model chỉ định.
        Không gây crash ứng dụng nếu Ollama chưa bật.
        """
        result = {
            "running": False,
            "url": settings.OLLAMA_URL,
            "configured_model": settings.OLLAMA_MODEL,
            "model_ready": False,
            "available_models": [],
            "error": None,
            "install_instructions": None
        }

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0)) as client:
                res = await client.get(f"{settings.OLLAMA_URL}/api/tags")
                if res.status_code == 200:
                    result["running"] = True
                    data = res.json()
                    models_list = [m.get("name") for m in data.get("models", []) if m.get("name")]
                    result["available_models"] = models_list
                    
                    # Kiểm tra xem configured_model có tồn tại trong danh sách không
                    # Lưu ý: 'qwen3:4b' hoặc 'qwen3:4b-latest' hoặc tương đương
                    target = settings.OLLAMA_MODEL.lower()
                    target_base = target.split(":")[0]
                    found = any(m.lower() == target or m.lower().startswith(f"{target_base}:") for m in models_list)
                    result["model_ready"] = found
                    
                    if not found:
                        result["error"] = f"Model '{settings.OLLAMA_MODEL}' chưa được tải trong Ollama."
                        result["install_instructions"] = f"Chạy lệnh sau trên terminal laptop: ollama pull {settings.OLLAMA_MODEL}"
                else:
                    result["error"] = f"Ollama HTTP {res.status_code}: {res.text[:100]}"
        except httpx.ConnectError:
            result["running"] = False
            result["error"] = f"Không thể kết nối tới Ollama tại {settings.OLLAMA_URL}. Hãy chắc chắn Ollama đang chạy trên laptop."
            result["install_instructions"] = "Khởi chạy ứng dụng Ollama hoặc gõ 'ollama serve' trong terminal."
        except Exception as e:
            result["running"] = False
            result["error"] = f"Lỗi kiểm tra Ollama: {str(e)}"

        return result

    @classmethod
    async def list_models(cls) -> Dict[str, Any]:
        """
        Lấy danh sách các models đã được tải trong Ollama.
        """
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0)) as client:
                res = await client.get(f"{settings.OLLAMA_URL}/api/tags")
                if res.status_code == 200:
                    data = res.json()
                    models = [
                        {
                            "name": m.get("name"),
                            "size": m.get("size"),
                            "modified_at": m.get("modified_at")
                        }
                        for m in data.get("models", [])
                    ]
                    return {"status": "success", "models": models}
                return {"status": "error", "error": f"Ollama error code {res.status_code}", "models": []}
        except Exception as e:
            logger.warning(f"[Ollama] list_models exception: {e}")
            return {"status": "error", "error": str(e), "models": []}

    @classmethod
    async def chat_completion(
        cls,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        num_predict: int = 2048,
    ) -> Dict[str, Any]:
        """
        Gọi chat completion một lượt (Non-streaming).
        """
        formatted_messages = list(messages)
        selected_model = model or settings.OLLAMA_MODEL
        payload = {
            "model": selected_model,
            "messages": formatted_messages,
            "stream": False,
            "keep_alive": "60m",
            "options": {
                "temperature": 0.4,
                "num_predict": min(num_predict, 1536),
                "num_ctx": 4096,
                "stop": ["<|im_start|>", "<|im_end|>", "\nuser:", "\nUser:"],
            }
        }

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(settings.OLLAMA_TIMEOUT_SECONDS, connect=3.0)) as client:
                res = await client.post(f"{settings.OLLAMA_URL}/api/chat", json=payload)
                
                if res.status_code == 200:
                    data = res.json()
                    message = data.get("message", {})
                    content = message.get("content", "").strip()
                    
                    # Loại bỏ khối <think>...</think> nếu có
                    if "</think>" in content:
                        content = content.split("</think>", 1)[1].strip()
                    elif "<think>" in content:
                        content = re.sub(r'<think>[\s\S]*?</think>', '', content).strip()

                    # Bỏ các tiền tố suy nghĩ nếu có ở đầu câu trả lời
                    content = re.sub(r'^(?:Hmm|Wait|Let me think|First,\s*I need|In the context of N5)[\s\S]*?(?=(?:【\s*日本語\s*】|【\s*Tiếng Việt\s*】|$))', '', content, flags=re.IGNORECASE).strip()
                        
                    total_duration = data.get("total_duration", 0) / 1e9 # convert nanoseconds to seconds
                    
                    return {
                        "status": "success",
                        "response": content,
                        "model": selected_model,
                        "processing_time": round(total_duration, 3),
                        "eval_count": data.get("eval_count", 0),
                    }
                elif res.status_code == 404:
                    return {
                        "status": "error",
                        "error": f"Model '{selected_model}' không tồn tại trong Ollama. Hãy tải trước bằng lệnh: ollama pull {selected_model}",
                        "model": selected_model,
                        "processing_time": 0
                    }
                else:
                    return {
                        "status": "error",
                        "error": f"Ollama HTTP {res.status_code}: {res.text[:150]}",
                        "model": selected_model,
                        "processing_time": 0
                    }
        except httpx.ConnectError:
            return {
                "status": "error",
                "error": f"Không thể kết nối tới Ollama tại {settings.OLLAMA_URL}. Hãy kiểm tra xem Ollama đã được khởi động chưa.",
                "model": selected_model,
                "processing_time": 0
            }
        except httpx.TimeoutException:
            return {
                "status": "error",
                "error": f"Quá thời gian chờ phản hồi ({settings.OLLAMA_TIMEOUT_SECONDS}s) từ model '{selected_model}'.",
                "model": selected_model,
                "processing_time": settings.OLLAMA_TIMEOUT_SECONDS
            }
        except Exception as e:
            return {
                "status": "error",
                "error": f"Lỗi không xác định khi gọi Ollama: {str(e)}",
                "model": selected_model,
                "processing_time": 0
            }

    @classmethod
    async def chat_stream(
        cls,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        num_predict: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """
        Gọi chat completion dạng Streaming trả về từng token (SSE format).
        """
        formatted_messages = list(messages)
        selected_model = model or settings.OLLAMA_MODEL
        payload = {
            "model": selected_model,
            "messages": formatted_messages,
            "stream": True,
            "keep_alive": "60m",
            "options": {
                "temperature": 0.4,
                "num_predict": min(num_predict, 1536),
                "num_ctx": 4096,
                "stop": ["<|im_start|>", "<|im_end|>", "\nuser:", "\nUser:"],
            }
        }

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(settings.OLLAMA_TIMEOUT_SECONDS, connect=3.0)) as client:
                async with client.stream("POST", f"{settings.OLLAMA_URL}/api/chat", json=payload) as response:
                    if response.status_code != 200:
                        error_msg = f"Ollama stream error code: {response.status_code}"
                        yield f"data: {json.dumps({'error': error_msg, 'done': True})}\n\n"
                        return

                    full_text = ""

                    accumulated_thinking = ""
                    raw_buffer = ""
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                            msg = chunk.get("message", {})
                            delta = msg.get("content", "")
                            thinking_chunk = msg.get("thinking", "")
                            is_done = chunk.get("done", False)

                            if thinking_chunk:
                                accumulated_thinking += thinking_chunk

                            # Xử lý trường hợp thẻ <think> xuất hiện trong content
                            if delta:
                                raw_buffer += delta
                                if "<think>" in raw_buffer and "</think>" not in raw_buffer:
                                    if not is_done:
                                        continue
                                elif "</think>" in raw_buffer:
                                    delta = raw_buffer.split("</think>", 1)[1]
                                    raw_buffer = ""

                            # Bỏ qua các token thinking ngầm, chỉ stream câu trả lời thực tế
                            if not delta and not is_done:
                                continue

                            # Bỏ qua suy nghĩ nội bộ bằng tiếng Anh (chain-of-thought leak)
                            if re.search(r'^(?:Hmm|Wait|Let me think|First, I need|In the context)', delta.strip(), re.IGNORECASE):
                                continue

                            full_text += delta
                            event_data = {
                                "chunk": delta,
                                "done": is_done,
                            }
                            if is_done:
                                total_duration = chunk.get("total_duration", 0) / 1e9
                                final_ans = full_text.strip()
                                if not final_ans and raw_buffer:
                                    final_ans = raw_buffer.split("</think>")[-1].strip()
                                # Tuyệt đối KHÔNG gán final_ans = accumulated_thinking
                                for tm in ["Hmm, the user", "Hmm,", "Let me think", "Wait, the user", "First, I need", "In the context of", "Rule :", "Rule:"]:
                                    if tm in final_ans:
                                        final_ans = final_ans.split(tm)[0].strip()
                                event_data["full_response"] = final_ans
                                event_data["processing_time"] = round(total_duration, 3)

                            yield f"data: {json.dumps(event_data, ensure_ascii=False)}\n\n"
                        except Exception:
                            continue
        except httpx.ConnectError:
            err = {"error": "Không thể kết nối tới Ollama. Hãy đảm bảo Ollama đang chạy.", "done": True}
            yield f"data: {json.dumps(err, ensure_ascii=False)}\n\n"
        except Exception as e:
            err = {"error": f"Streaming exception: {str(e)}", "done": True}
            yield f"data: {json.dumps(err, ensure_ascii=False)}\n\n"
