"""
BORU Multi-Provider LLM Failover Router
Tự động luân phiên:
  1. GEMINI_API_KEY
  2. GEMINI_API_KEY_2 / GEMINI_API_KEY2
  3. GROK_API_KEY / GROQ_API_KEY (tự nhận diện prefix gsk_ -> Groq Cloud, hoặc xAI Grok)
"""

from typing import List, Dict, Optional
import os
import httpx
from app.core.config import settings


def _read_extra_env_keys(prefixes: tuple[str, ...]) -> List[str]:
    """Đọc an toàn cả các dòng như 'GEMINI_API_KEY 2=...' (có dấu cách) trong backend/.env mà python-dotenv bỏ qua."""
    found: List[str] = []
    env_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        ".env",
    )
    if not os.path.exists(env_path):
        return found
    try:
        with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k_name, k_val = s.split("=", 1)
                norm_name = k_name.strip().upper().replace(" ", "_")
                if any(norm_name == p or norm_name.startswith(p + "_") for p in prefixes):
                    val = k_val.strip().strip('"').strip("'")
                    if val:
                        found.append(val)
    except Exception:
        pass
    return found


def _collect_gemini_keys() -> List[str]:
    raw = [
        getattr(settings, "GEMINI_API_KEY", ""),
        getattr(settings, "GEMINI_API_KEY_2", ""),
        getattr(settings, "GEMINI_API_KEY2", ""),
        os.getenv("GEMINI_API_KEY", ""),
        os.getenv("GEMINI_API_KEY_2", ""),
        os.getenv("GEMINI_API_KEY2", ""),
        *_read_extra_env_keys(("GEMINI_API_KEY", "GEMINI_API_KEY2")),
    ]
    seen = set()
    keys: List[str] = []
    for item in raw:
        for part in str(item or "").split(","):
            k = part.strip().strip('"').strip("'")
            if k and k not in seen:
                seen.add(k)
                keys.append(k)
    return keys


def _collect_grok_keys() -> List[str]:
    raw = [
        getattr(settings, "GROK_API_KEY", ""),
        getattr(settings, "GROQ_API_KEY", ""),
        os.getenv("GROK_API_KEY", ""),
        os.getenv("GROQ_API_KEY", ""),
        *_read_extra_env_keys(("GROK_API_KEY", "GROQ_API_KEY")),
    ]
    seen = set()
    keys: List[str] = []
    for item in raw:
        for part in str(item or "").split(","):
            k = part.strip().strip('"').strip("'")
            if k and k not in seen:
                seen.add(k)
                keys.append(k)
    return keys


async def _call_gemini(api_key: str, system_prompt: str, messages: List[Dict[str, str]]) -> str:
    from google import genai
    from google.genai import types
    import asyncio

    contents = []
    for m in messages:
        role = "model" if m.get("role") == "assistant" else "user"
        txt = (m.get("content") or "").strip()
        if txt:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=txt)]))

    if not contents:
        return ""

    primary_model = getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"
    models_to_try = []
    for m in (
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
        primary_model,
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
    ):
        if m and m not in models_to_try:
            models_to_try.append(m)

    def _sync_call() -> str:
        # Luôn ưu tiên Google AI Studio (vertexai=False) — hỗ trợ cả key AIza... lẫn AQ.Ab... mới của Google AI Studio
        client = genai.Client(api_key=api_key)
        last_err = None
        for model_name in models_to_try:
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.65,
                        max_output_tokens=260,
                    ),
                )
                txt = (resp.text or "").strip()
                if txt:
                    return txt
            except Exception as err:
                last_err = err
                err_s = str(err)
                # Nếu là lỗi 404 model không tồn tại thì thử model kế tiếp, còn lỗi key/quota thì dừng để xoay sang key khác
                if "404" in err_s or "NOT_FOUND" in err_s:
                    continue
                raise err
        if last_err:
            raise last_err
        return ""

    return await asyncio.to_thread(_sync_call)


async def _call_grok_or_groq(api_key: str, system_prompt: str, messages: List[Dict[str, str]]) -> str:
    is_groq = api_key.startswith("gsk_")
    endpoint = (
        "https://api.groq.com/openai/v1/chat/completions"
        if is_groq
        else "https://api.x.ai/v1/chat/completions"
    )
    model = "llama-3.3-70b-versatile" if is_groq else "grok-2-latest"

    payload_msgs = [{"role": "system", "content": system_prompt}]
    for m in messages:
        role = "assistant" if m.get("role") == "assistant" else "user"
        txt = (m.get("content") or "").strip()
        if txt:
            payload_msgs.append({"role": role, "content": txt})

    async with httpx.AsyncClient(timeout=25.0) as client:
        res = await client.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": payload_msgs,
                "temperature": 0.7,
                "max_tokens": 500,
            },
        )
        res.raise_for_status()
        data = res.json()
        choices = data.get("choices") or []
        if choices:
            return (choices[0].get("message", {}).get("content") or "").strip()
        return ""


async def generate_assistant_reply(
    messages: List[Dict[str, str]],
    system_prompt: str,
) -> tuple[str, str]:
    """
    Returns (reply_text, provider_used).
    Rotates across all configured Gemini keys, then falls back to Grok/Groq.
    """
    last_err: Optional[Exception] = None

    for idx, g_key in enumerate(_collect_gemini_keys(), start=1):
        try:
            text = await _call_gemini(g_key, system_prompt, messages)
            if text:
                return text, f"gemini_{idx}"
        except Exception as exc:
            last_err = exc
            print(f"[LLM Router] Gemini key #{idx} failed, rotating -> {exc}")

    for idx, x_key in enumerate(_collect_grok_keys(), start=1):
        try:
            text = await _call_grok_or_groq(x_key, system_prompt, messages)
            if text:
                provider = "groq" if x_key.startswith("gsk_") else "grok"
                return text, f"{provider}_{idx}"
        except Exception as exc:
            last_err = exc
            print(f"[LLM Router] Grok/Groq key #{idx} failed -> {exc}")

    if last_err:
        print(f"[LLM Router] All LLM providers failed: {last_err}")
    return (
        "こんにちは！(Konnichiwa!) Mình đang hơi bận kết nối AI một chút, nhưng bạn vẫn có thể luyện đọc câu tiếng Nhật hoặc hỏi lại sau vài giây nhé 🌸",
        "fallback",
    )
