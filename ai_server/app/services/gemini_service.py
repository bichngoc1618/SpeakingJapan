import logging
import asyncio
import os
from typing import List, Dict, Any, AsyncGenerator, Optional
import httpx
from app.config import settings

logger = logging.getLogger("ai_server.gemini")


def _read_backend_env_keys(prefixes: tuple[str, ...]) -> List[str]:
    """Đọc an toàn các key (kể cả 'GEMINI_API_KEY 2=...' có dấu cách) từ backend/.env."""
    found: List[str] = []
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates = [
        os.path.join(project_root, "backend", ".env"),
        os.path.join(project_root, ".env"),
    ]
    for env_path in candidates:
        if not os.path.exists(env_path):
            continue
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


def _get_all_gemini_keys() -> List[str]:
    raw = [
        getattr(settings, "GEMINI_API_KEY", ""),
        os.getenv("GEMINI_API_KEY", ""),
        os.getenv("GEMINI_API_KEY_2", ""),
        os.getenv("GEMINI_API_KEY2", ""),
        *_read_backend_env_keys(("GEMINI_API_KEY", "GEMINI_API_KEY2")),
    ]
    seen = set()
    out: List[str] = []
    for item in raw:
        for part in str(item or "").split(","):
            k = part.strip().strip('"').strip("'")
            if k and k not in seen:
                seen.add(k)
                out.append(k)
    return out


def _get_all_grok_keys() -> List[str]:
    raw = [
        os.getenv("GROK_API_KEY", ""),
        os.getenv("GROQ_API_KEY", ""),
        *_read_backend_env_keys(("GROK_API_KEY", "GROQ_API_KEY")),
    ]
    seen = set()
    out: List[str] = []
    for item in raw:
        for part in str(item or "").split(","):
            k = part.strip().strip('"').strip("'")
            if k and k not in seen:
                seen.add(k)
                out.append(k)
    return out


class GeminiService:
    @classmethod
    def is_available(cls) -> bool:
        return bool(_get_all_gemini_keys() or _get_all_grok_keys())

    @classmethod
    def _format_contents(cls, messages: List[Dict[str, str]]) -> tuple[str, List[Dict]]:
        system_instruction = ""
        contents: List[Dict] = []

        for m in messages:
            role = m.get("role", "")
            content = (m.get("content") or "").strip()
            if not content:
                continue
            if role == "system":
                system_instruction = f"{system_instruction}\n\n{content}".strip() if system_instruction else content
            elif role == "user":
                contents.append({"role": "user", "parts": [{"text": content}]})
            elif role == "assistant":
                contents.append({"role": "model", "parts": [{"text": content}]})

        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Xin chào"}]}]

        return system_instruction, contents

    @classmethod
    async def _call_grok_fallback(cls, messages: List[Dict[str, str]]) -> Optional[tuple[str, str]]:
        for idx, x_key in enumerate(_get_all_grok_keys(), start=1):
            try:
                is_groq = x_key.startswith("gsk_")
                endpoint = (
                    "https://api.groq.com/openai/v1/chat/completions"
                    if is_groq
                    else "https://api.x.ai/v1/chat/completions"
                )
                model_name = "llama-3.3-70b-versatile" if is_groq else "grok-2-latest"
                payload_msgs = [
                    {
                        "role": m.get("role") if m.get("role") in ("system", "user", "assistant") else "user",
                        "content": (m.get("content") or "").strip(),
                    }
                    for m in messages
                    if (m.get("content") or "").strip()
                ]
                async with httpx.AsyncClient(timeout=25.0) as client:
                    res = await client.post(
                        endpoint,
                        headers={
                            "Authorization": f"Bearer {x_key}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": model_name,
                            "messages": payload_msgs,
                            "temperature": 0.7,
                            "max_tokens": 550,
                        },
                    )
                    res.raise_for_status()
                    data = res.json()
                    choices = data.get("choices") or []
                    if choices:
                        txt = (choices[0].get("message", {}).get("content") or "").strip()
                        if txt:
                            return txt, model_name
            except Exception as err:
                logger.warning(f"[Grok/Groq Fallback #{idx}] failed: {err}")
        return None

    @classmethod
    async def chat_completion(
        cls,
        messages: List[Dict[str, str]],
        model: Optional[str] = None
    ) -> Dict[str, Any]:
        selected_model = model or settings.GEMINI_MODEL
        sys_inst, contents = cls._format_contents(messages)
        gemini_keys = _get_all_gemini_keys()

        def _try_gemini_keys():
            from google import genai
            config: Dict[str, Any] = {}
            if sys_inst:
                config["system_instruction"] = sys_inst
            models_to_try = []
            for m in (
                "gemini-3.5-flash-lite",
                "gemini-3.5-flash",
                "gemini-3.1-flash-lite",
                selected_model,
                "gemini-2.5-flash",
                "gemini-2.5-flash-lite",
            ):
                if m and m not in models_to_try:
                    models_to_try.append(m)

            last_err = None
            for k_idx, api_key in enumerate(gemini_keys, start=1):
                try:
                    client = genai.Client(api_key=api_key)
                except Exception as init_err:
                    last_err = init_err
                    continue
                for m in models_to_try:
                    try:
                        resp = client.models.generate_content(
                            model=m,
                            contents=contents,
                            config=config,
                        )
                        txt = (resp.text or "").strip()
                        if txt:
                            return txt, m
                    except Exception as err:
                        last_err = err
                        logger.warning(f"[Gemini key #{k_idx} model={m}] error, rotating: {err}")
                        if "404" in str(err) or "NOT_FOUND" in str(err):
                            continue
                        break
            if last_err:
                raise last_err
            raise RuntimeError("No Gemini API key configured.")

        if gemini_keys:
            try:
                text, used_model = await asyncio.to_thread(_try_gemini_keys)
                return {
                    "status": "success",
                    "response": text,
                    "model": used_model,
                    "provider": "external",
                }
            except Exception as gem_err:
                logger.warning(f"[Gemini] All Gemini keys failed, trying Grok/Groq fallback: {gem_err}")

        grok_res = await cls._call_grok_fallback(messages)
        if grok_res:
            text, used_model = grok_res
            return {
                "status": "success",
                "response": text,
                "model": used_model,
                "provider": "external",
            }

        return {
            "status": "error",
            "error": "Tất cả API key (Gemini & Grok) đều tạm hết hạn mức hoặc lỗi kết nối.",
            "model": selected_model,
            "provider": "external",
        }

    @classmethod
    async def chat_stream(
        cls,
        messages: List[Dict[str, str]],
        model: Optional[str] = None
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Dùng cơ chế luân phiên toàn diện (Gemini Key 1 -> Gemini Key 2 -> Grok) trước khi phát chunk SSE,
        loại bỏ hoàn toàn lỗi 'streaming exception' giữa chừng khi 1 key bị quá tải/429.
        """
        res = await cls.chat_completion(messages, model=model)
        if res.get("status") != "success" or not res.get("response"):
            yield {
                "error": res.get("error") or "Không thể tạo phản hồi AI.",
                "done": True,
                "provider": "external",
            }
            return

        full_text = str(res["response"]).strip()
        used_model = str(res.get("model") or settings.GEMINI_MODEL)
        step = 18
        for i in range(0, len(full_text), step):
            delta = full_text[i:i + step]
            yield {
                "chunk": delta,
                "done": False,
                "provider": "external",
                "model": used_model,
            }
            await asyncio.sleep(0.005)

        yield {
            "chunk": "",
            "done": True,
            "full_response": full_text,
            "model": used_model,
            "provider": "external",
        }
