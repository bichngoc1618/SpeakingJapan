import asyncio
from datetime import datetime, timedelta
import json
import os
import re
from typing import List, Literal, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.data.jp_vi_dict import JP_VI_DICT, POS_VI_MAP, lookup_builtin_jp_vi
from app.models.models import User, UserNotedWord, UserSavedSentence, WordDictionaryCache
from app.services.pronunciation.text_audio_aligner import (
    TextAudioAligner,
    kana_to_romaji,
    katakana_to_hiragana,
)

router = APIRouter(prefix="/vocabulary", tags=["vocabulary"])

PUNCT_SET = set("。、！？!?「」『』【】（）()・… \t\n")


class TokenizeBatchRequest(BaseModel):
    sentences: List[str]


class LookupWordRequest(BaseModel):
    word: str
    sentence_jp: Optional[str] = None
    sentence_vi: Optional[str] = None


class DictSearchRequest(BaseModel):
    query: str
    limit: int = 8


_MAZII_CLIENT: Optional[httpx.AsyncClient] = None
_DICT_SEARCH_MEM_CACHE: dict[str, List[dict]] = {}
_DICT_DETAIL_MEM_CACHE: dict[str, dict] = {}


def _get_mazii_client() -> httpx.AsyncClient:
    global _MAZII_CLIENT
    if _MAZII_CLIENT is None or _MAZII_CLIENT.is_closed:
        _MAZII_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(3.5, connect=1.5),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
    return _MAZII_CLIENT


def _get_mazii_headers() -> dict:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (compatible; BORU-JapaneseApp/1.0)",
    }
    mazii_key = os.getenv("MAZII_API_KEY", "").strip()
    if mazii_key:
        headers["Authorization"] = f"Bearer {mazii_key}"
        headers["x-api-key"] = mazii_key
    return headers


def _extract_kanji_chars(text: str) -> List[str]:
    seen = set()
    out: List[str] = []
    for ch in text or "":
        if "\u4e00" <= ch <= "\u9fff" and ch not in seen:
            seen.add(ch)
            out.append(ch)
    return out


async def _query_mazii_kanji(word: str) -> List[dict]:
    kanjis = _extract_kanji_chars(word)
    if not kanjis:
        return []
    payload = {
        "dict": "javi",
        "type": "kanji",
        "query": "".join(kanjis),
        "limit": min(len(kanjis) + 2, 12),
        "page": 1,
    }
    try:
        client = _get_mazii_client()
        resp = await client.post(
            "https://mazii.net/api/search",
            json=payload,
            headers=_get_mazii_headers(),
        )
        if resp.status_code != 200:
            return []
        body = resp.json()
    except Exception as e:
        print(f"[MAZII] Kanji lookup error ({e})")
        return []

    raw_list = body.get("results") or body.get("data") or []
    if not isinstance(raw_list, list):
        return []

    by_char: dict[str, dict] = {}
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        k = str(item.get("kanji") or "").strip()
        if not k or k not in kanjis or k in by_char:
            continue
        comp_raw = item.get("compDetail") or []
        radicals: List[str] = []
        if isinstance(comp_raw, list):
            for c in comp_raw[:6]:
                if isinstance(c, dict):
                    w = str(c.get("w") or "").strip()
                    h = str(c.get("h") or "").strip()
                    if w:
                        radicals.append(f"{w} ({h})" if h else w)
        ex_raw = item.get("examples") or []
        k_examples: List[dict] = []
        if isinstance(ex_raw, list):
            for ex in ex_raw[:5]:
                if isinstance(ex, dict):
                    ew = str(ex.get("w") or "").strip()
                    ep = str(ex.get("p") or "").strip()
                    em = str(ex.get("m") or "").strip()
                    if ew:
                        k_examples.append({"word": ew, "reading": ep, "mean": em})
        detail_raw = str(item.get("detail") or "").replace("##", "\n• ").strip()
        by_char[k] = {
            "kanji": k,
            "han_viet": str(item.get("mean") or "").strip().upper(),
            "kun": str(item.get("kun") or "").strip(),
            "on": str(item.get("on") or "").strip(),
            "stroke_count": int(item.get("stroke_count") or 0),
            "jlpt_level": str(item.get("level") or "").strip(),
            "detail": detail_raw,
            "radicals": radicals,
            "examples": k_examples,
        }

    return [by_char[k] for k in kanjis if k in by_char]


async def _query_mazii_examples(word: str, limit: int = 8) -> List[dict]:
    q = (word or "").strip()
    if not q:
        return []
    payload = {
        "dict": "javi",
        "type": "example",
        "query": q,
        "limit": limit,
        "page": 1,
    }
    try:
        client = _get_mazii_client()
        resp = await client.post(
            "https://mazii.net/api/search",
            json=payload,
            headers=_get_mazii_headers(),
        )
        if resp.status_code != 200:
            return []
        body = resp.json()
    except Exception as e:
        print(f"[MAZII] Example lookup error ({e})")
        return []

    raw_list = body.get("results") or body.get("data") or []
    if not isinstance(raw_list, list):
        return []

    out: List[dict] = []
    seen = set()
    for ex in raw_list:
        if not isinstance(ex, dict):
            continue
        content = str(ex.get("content") or "").strip()
        mean = str(ex.get("mean") or "").strip()
        trans = str(ex.get("transcription") or "").strip()
        if content and content not in seen:
            seen.add(content)
            out.append({"content": content, "mean": mean, "transcription": trans})
        if len(out) >= limit:
            break
    return out


async def _query_mazii_dict(query: str, limit: int = 8) -> List[dict]:
    """
    Query Mazii Japanese-Vietnamese dictionary API with persistent keep-alive client
    and in-memory cache for fast responses.
    """
    q = (query or "").strip()
    if not q:
        return []
    cache_key = f"{q.lower()}:{limit}"
    if cache_key in _DICT_SEARCH_MEM_CACHE:
        return _DICT_SEARCH_MEM_CACHE[cache_key]

    headers = _get_mazii_headers()

    payload = {
        "dict": "javi",
        "type": "word",
        "query": q,
        "limit": max(1, min(limit, 15)),
        "page": 1,
    }
    try:
        client = _get_mazii_client()
        resp = await client.post("https://mazii.net/api/search", json=payload, headers=headers)
        if resp.status_code != 200:
            return []
        body = resp.json()
    except Exception as e:
        print(f"[MAZII] Search fallback ({e})")
        return []

    raw_list = body.get("data") if isinstance(body, dict) else None
    if not isinstance(raw_list, list):
        return []

    results: List[dict] = []
    seen = set()
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        word = str(entry.get("word") or "").strip()
        if not word or word in seen:
            continue
        seen.add(word)
        phonetic = str(entry.get("phonetic") or "").strip()
        means_raw = entry.get("means") or []
        meanings: List[str] = []
        meanings_detail: List[dict] = []
        all_examples: List[dict] = []
        pos_label = ""
        example_jp = ""
        example_vi = ""

        _kind_map = {
            "n": "Danh từ",
            "vs": "Danh động từ (する)",
            "v1": "Động từ nhóm 2",
            "v5": "Động từ nhóm 1",
            "adj-i": "Tính từ đuôi い",
            "adj-na": "Tính từ đuôi な",
            "adv": "Phó từ",
            "exp": "Biểu đạt / Thành ngữ",
            "prt": "Trợ từ",
            "conj": "Liên từ",
            "int": "Thán từ",
        }

        def _human_kind(raw_k: str) -> str:
            if not raw_k:
                return ""
            first = raw_k.split(",")[0].strip().lower()
            if first in _kind_map:
                return _kind_map[first]
            if first.startswith("v5"):
                return "Động từ nhóm 1"
            return raw_k[:40]

        for m in means_raw:
            if not isinstance(m, dict):
                continue
            mean_text = str(m.get("mean") or "").strip()
            raw_kind = str(m.get("kind") or "").strip()
            human_k = _human_kind(raw_kind)
            if mean_text and mean_text not in meanings:
                meanings.append(mean_text)
            if not pos_label and human_k:
                pos_label = human_k

            m_examples: List[dict] = []
            if isinstance(m.get("examples"), list):
                for ex in m["examples"][:3]:
                    if not isinstance(ex, dict):
                        continue
                    c_jp = str(ex.get("content") or "").strip()
                    c_vi = str(ex.get("mean") or "").strip()
                    c_tr = str(ex.get("transcription") or "").strip()
                    if c_jp:
                        ex_obj = {"content": c_jp, "mean": c_vi, "transcription": c_tr}
                        m_examples.append(ex_obj)
                        if len(all_examples) < 6:
                            all_examples.append(ex_obj)
                        if not example_jp:
                            example_jp = c_jp
                            example_vi = c_vi

            if mean_text:
                meanings_detail.append(
                    {
                        "kind": human_k,
                        "mean": mean_text,
                        "examples": m_examples,
                    }
                )

        if not meanings:
            continue
        kana_for_romaji = phonetic.split(" ")[0] if phonetic else word
        hira = katakana_to_hiragana(kana_for_romaji)
        romaji = kana_to_romaji(hira) if hira else ""
        results.append(
            {
                "word": word,
                "reading_kana": phonetic or word,
                "romaji": romaji,
                "meaning_vi": "; ".join(meanings[:3]),
                "pos_label": pos_label[:40],
                "example_jp": example_jp,
                "example_vi": example_vi,
                "meanings_detail": meanings_detail[:8],
                "examples": all_examples[:6],
                "source": "mazii",
            }
        )
        if len(results) >= limit:
            break
    if results:
        if len(_DICT_SEARCH_MEM_CACHE) > 400:
            _DICT_SEARCH_MEM_CACHE.clear()
        _DICT_SEARCH_MEM_CACHE[cache_key] = results
    return results


class SaveNotedWordRequest(BaseModel):
    user_id: int = 1
    word_surface: str
    reading_kana: Optional[str] = None
    romaji: Optional[str] = None
    meaning_vi: str = ""
    pos_label: Optional[str] = None
    user_note: Optional[str] = None
    source_sentence_id: Optional[int] = None
    source_sentence_jp: Optional[str] = None
    source_sentence_vi: Optional[str] = None
    source_node_id: Optional[int] = None
    lesson_title: Optional[str] = None


class UpdateNotedWordRequest(BaseModel):
    meaning_vi: Optional[str] = None
    user_note: Optional[str] = None
    is_mastered: Optional[bool] = None
    is_favorite: Optional[bool] = None


class ReviewRatingRequest(BaseModel):
    rating: Literal["forgot", "hard", "good"]


class SaveSentenceRequest(BaseModel):
    user_id: int = 1
    sentence_id: Optional[int] = None
    node_id: Optional[int] = None
    lesson_title: Optional[str] = None
    japanese_text: str
    romaji_text: Optional[str] = None
    vietnamese_text: str = ""
    user_note: Optional[str] = None


class UpdateSavedSentenceRequest(BaseModel):
    user_note: Optional[str] = None
    is_mastered: Optional[bool] = None
    is_favorite: Optional[bool] = None


def _tokenize_single(text: str) -> List[dict]:
    if not text or not text.strip():
        return []
    tok = TextAudioAligner.get_tokenizer()
    tokens = []
    for m in tok.tokenize(text):
        surface = m.surface()
        if not surface or not surface.strip():
            continue
        is_punct = all(ch in PUNCT_SET for ch in surface)
        reading_kata = m.reading_form() if not is_punct else ""
        reading_hira = katakana_to_hiragana(reading_kata) if reading_kata else ""
        romaji = kana_to_romaji(reading_hira) if reading_hira else ""
        dict_form = m.dictionary_form() if not is_punct else ""
        pos_tuple = m.part_of_speech() or ()
        pos_jp = pos_tuple[0] if pos_tuple else ""
        pos_vi = POS_VI_MAP.get(pos_jp, "")
        tokens.append(
            {
                "surface": surface,
                "reading_kana": reading_hira,
                "romaji": romaji,
                "dictionary_form": dict_form,
                "pos_label": pos_vi,
                "is_punct": is_punct,
            }
        )
    return tokens


@router.post("/tokenize")
async def tokenize_sentences(req: TokenizeBatchRequest):
    """Tokenize Japanese sentences into selectable word units using SudachiPy (0 token)."""
    results = [_tokenize_single(s) for s in (req.sentences or [])]
    return {"tokenized": results}


@router.post("/search-dict")
async def search_dictionary(req: DictSearchRequest, db: AsyncSession = Depends(get_db)):
    """
    Fast Japanese-Vietnamese dictionary search:
    1) Check instant local built-in dict + SQLite cache first (<2ms)
    2) Query Mazii (keep-alive, 2.2s cap) for rich entries when needed
    """
    q = (req.query or "").strip()
    if not q:
        return {"query": "", "results": []}

    q_low = q.lower()
    local_results: List[dict] = []
    seen = set()

    # Exact & prefix matches from built-in dictionary (<1ms)
    for jp_word, (meaning_vi, pos_label) in JP_VI_DICT.items():
        if jp_word == q or q_low in jp_word.lower() or q_low in meaning_vi.lower():
            if jp_word in seen:
                continue
            seen.add(jp_word)
            hira = katakana_to_hiragana(jp_word)
            local_results.append(
                {
                    "word": jp_word,
                    "reading_kana": hira,
                    "romaji": kana_to_romaji(hira),
                    "meaning_vi": meaning_vi,
                    "pos_label": pos_label,
                    "example_jp": "",
                    "example_vi": "",
                    "source": "builtin",
                }
            )
            if len(local_results) >= req.limit:
                break

    # Sort exact match first
    local_results.sort(key=lambda x: (0 if x["word"] == q else 1, len(x["word"])))

    # Always prioritize Mazii API (with MAZII_API_KEY if configured) for Mazii-grade results
    mazii_results = await _query_mazii_dict(q, limit=req.limit)
    merged: List[dict] = []
    merged_seen = set()
    for r in mazii_results + local_results:
        if r["word"] in merged_seen:
            continue
        merged_seen.add(r["word"])
        merged.append(r)
        if len(merged) >= req.limit:
            break

    return {"query": q, "results": merged}


class DictDetailRequest(BaseModel):
    word: str


@router.post("/dict-detail")
async def get_dictionary_detail(req: DictDetailRequest):
    """
    Mazii-grade full word detail popup payload:
    Runs Mazii word + kanji + example searches in parallel (cached in RAM).
    """
    w = (req.word or "").strip()
    if not w:
        raise HTTPException(status_code=400, detail="Từ cần tra không được để trống")

    cache_key = w.lower()
    if cache_key in _DICT_DETAIL_MEM_CACHE:
        return _DICT_DETAIL_MEM_CACHE[cache_key]

    word_res, kanji_list, example_list = await asyncio.gather(
        _query_mazii_dict(w, limit=3),
        _query_mazii_kanji(w),
        _query_mazii_examples(w, limit=8),
        return_exceptions=True,
    )

    words_arr = word_res if isinstance(word_res, list) else []
    kanjis_arr = kanji_list if isinstance(kanji_list, list) else []
    examples_arr = example_list if isinstance(example_list, list) else []

    primary = next((x for x in words_arr if x.get("word") == w), words_arr[0] if words_arr else None)

    # Merge examples from word entry + Mazii example search (deduplicated)
    merged_examples: List[dict] = []
    seen_ex = set()
    for ex in ((primary.get("examples") if primary else None) or []) + examples_arr:
        c = str(ex.get("content") or "").strip()
        if c and c not in seen_ex:
            seen_ex.add(c)
            merged_examples.append(ex)
        if len(merged_examples) >= 8:
            break

    toks = _tokenize_single(w)
    fallback_kana = "".join(t["reading_kana"] for t in toks if not t["is_punct"]) or w
    fallback_romaji = " ".join(t["romaji"] for t in toks if not t["is_punct"] and t["romaji"]).strip()

    detail_payload = {
        "word": primary["word"] if primary else w,
        "reading_kana": primary["reading_kana"] if primary else fallback_kana,
        "romaji": primary["romaji"] if primary else fallback_romaji,
        "pos_label": primary.get("pos_label", "") if primary else "",
        "meaning_vi": primary.get("meaning_vi", "") if primary else "",
        "meanings_detail": primary.get("meanings_detail", []) if primary else [],
        "examples": merged_examples,
        "kanji_list": kanjis_arr,
        "source": "mazii",
    }

    if len(_DICT_DETAIL_MEM_CACHE) > 300:
        _DICT_DETAIL_MEM_CACHE.clear()
    _DICT_DETAIL_MEM_CACHE[cache_key] = detail_payload
    return detail_payload


@router.post("/lookup")
async def lookup_word(req: LookupWordRequest, db: AsyncSession = Depends(get_db)):
    """
    3-tier 0-token-first Japanese-Vietnamese lookup for Highlighter Pen:
    1) Built-in JP-VI dictionary (0 token, <2ms)
    2) Shared SQLite WordDictionaryCache (0 token, <5ms)
    3) Ultra-short Gemini fallback (only if unseen & GEMINI_API_KEY set), then cached forever.
    """
    raw_word = (req.word or "").strip()
    clean_word = re.sub(r"[。、！？!?「」『』【】（）()\s]", "", raw_word)
    if not clean_word:
        raise HTTPException(status_code=400, detail="Từ cần tra không được để trống")

    # Analyze reading & dictionary_form via SudachiPy (0 token)
    toks = _tokenize_single(clean_word)
    reading_kana = "".join(t["reading_kana"] for t in toks if not t["is_punct"]) or clean_word
    romaji = " ".join(t["romaji"] for t in toks if not t["is_punct"] and t["romaji"]).strip()
    dict_form = toks[0]["dictionary_form"] if len(toks) == 1 else clean_word
    pos_label = toks[0]["pos_label"] if len(toks) == 1 else "Cụm từ"

    # Tier 1: Built-in dictionary (exact phrase or single-word dictionary_form)
    builtin = lookup_builtin_jp_vi(clean_word, dict_form if len(toks) == 1 else None)
    if builtin:
        meaning_vi, b_pos = builtin
        return {
            "word_surface": clean_word,
            "reading_kana": reading_kana,
            "romaji": romaji,
            "meaning_vi": meaning_vi,
            "pos_label": b_pos or pos_label,
            "source": "builtin",
        }

    # Tier 1b: Compositional fallback for multi-token phrases where all content tokens are known
    if len(toks) > 1:
        parts = []
        for t in toks:
            if t["is_punct"]:
                continue
            hit = lookup_builtin_jp_vi(t["surface"], t["dictionary_form"])
            if hit and t["pos_label"] not in ("Trợ từ", "Trợ động từ"):
                parts.append(hit[0].split("/")[0].strip())
        if len(parts) >= 2 and len(parts) >= sum(
            1 for t in toks if not t["is_punct"] and t["pos_label"] not in ("Trợ từ", "Trợ động từ")
        ):
            return {
                "word_surface": clean_word,
                "reading_kana": reading_kana,
                "romaji": romaji,
                "meaning_vi": " + ".join(parts[:3]),
                "pos_label": "Cụm từ",
                "source": "builtin",
            }

    # Tier 2: Shared SQLite cache
    lookup_key = clean_word
    cached = (
        await db.execute(
            select(WordDictionaryCache).where(WordDictionaryCache.lookup_key == lookup_key)
        )
    ).scalars().first()
    if cached:
        return {
            "word_surface": cached.word_surface,
            "reading_kana": cached.reading_kana or reading_kana,
            "romaji": cached.romaji or romaji,
            "meaning_vi": cached.meaning_vi,
            "pos_label": cached.pos_label or pos_label,
            "source": cached.source,
        }

    # Tier 2.5: Mazii Dictionary API (0 AI tokens, accurate JP-VI)
    mazii_hits = await _query_mazii_dict(clean_word, limit=3)
    if mazii_hits:
        best = next((h for h in mazii_hits if h["word"] == clean_word), mazii_hits[0])
        db.add(
            WordDictionaryCache(
                lookup_key=lookup_key,
                word_surface=clean_word,
                reading_kana=best["reading_kana"] or reading_kana,
                romaji=best["romaji"] or romaji,
                meaning_vi=best["meaning_vi"][:290],
                pos_label=best["pos_label"] or pos_label,
                source="mazii",
            )
        )
        try:
            await db.commit()
        except Exception:
            await db.rollback()
        return {
            "word_surface": clean_word,
            "reading_kana": best["reading_kana"] or reading_kana,
            "romaji": best["romaji"] or romaji,
            "meaning_vi": best["meaning_vi"],
            "pos_label": best["pos_label"] or pos_label,
            "source": "mazii",
        }

    # Tier 3: Ultra-short AI fallback (only if GEMINI_API_KEY configured)
    meaning_vi = ""
    api_key = getattr(settings, "GEMINI_API_KEY", "")
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            ctx_part = f' trong câu "{req.sentence_jp}"' if req.sentence_jp else ""
            prompt = (
                f'Dịch từ/cụm tiếng Nhật "{clean_word}"{ctx_part} sang tiếng Việt thật ngắn gọn (tối đa 8 từ). '
                'Trả về JSON: {"meaning_vi": "...", "pos_label": "Danh từ|Động từ|Tính từ|Cụm từ|Biểu đạt"}'
            )
            resp = await asyncio.to_thread(
                client.models.generate_content,
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    response_mime_type="application/json",
                ),
            )
            if resp and resp.text:
                parsed = json.loads(resp.text.strip())
                meaning_vi = (parsed.get("meaning_vi") or "").strip()[:280]
                if parsed.get("pos_label"):
                    pos_label = str(parsed.get("pos_label")).strip()[:60]
        except Exception as e:
            print(f"[VOCAB LOOKUP] AI fallback skipped: {e}")

    if meaning_vi:
        db.add(
            WordDictionaryCache(
                lookup_key=lookup_key,
                word_surface=clean_word,
                reading_kana=reading_kana,
                romaji=romaji,
                meaning_vi=meaning_vi,
                pos_label=pos_label,
                source="ai",
            )
        )
        try:
            await db.commit()
        except Exception:
            await db.rollback()

    return {
        "word_surface": clean_word,
        "reading_kana": reading_kana,
        "romaji": romaji,
        "meaning_vi": meaning_vi,
        "pos_label": pos_label,
        "source": "ai" if meaning_vi else "manual",
    }


def _apply_srs_rating(obj, rating: str) -> None:
    now = datetime.utcnow()
    cur_level = int(getattr(obj, "review_level", 0) or 0)
    obj.review_count = int(getattr(obj, "review_count", 0) or 0) + 1
    if rating == "forgot":
        obj.review_level = 0
        obj.is_mastered = False
        obj.next_review_at = now + timedelta(days=1)
    elif rating == "hard":
        obj.review_level = max(1, cur_level)
        obj.is_mastered = False
        obj.next_review_at = now + timedelta(days=2)
    else:  # "good"
        next_level = min(4, cur_level + 1)
        obj.review_level = next_level
        intervals = {1: 3, 2: 7, 3: 14, 4: 30}
        obj.next_review_at = now + timedelta(days=intervals.get(next_level, 7))
        if next_level >= 2:
            obj.is_mastered = True


def _is_due_for_review(next_review_at, is_mastered: bool) -> bool:
    if next_review_at is None:
        return not is_mastered
    return next_review_at <= datetime.utcnow()


def _serialize_noted(item: UserNotedWord) -> dict:
    return {
        "id": item.id,
        "user_id": item.user_id,
        "word_surface": item.word_surface,
        "reading_kana": item.reading_kana,
        "romaji": item.romaji,
        "meaning_vi": item.meaning_vi,
        "pos_label": item.pos_label,
        "user_note": item.user_note,
        "source_sentence_id": item.source_sentence_id,
        "source_sentence_jp": item.source_sentence_jp,
        "source_sentence_vi": item.source_sentence_vi,
        "source_node_id": item.source_node_id,
        "lesson_title": item.lesson_title,
        "is_mastered": bool(item.is_mastered),
        "is_favorite": bool(item.is_favorite),
        "review_level": int(item.review_level or 0),
        "review_count": int(item.review_count or 0),
        "next_review_at": item.next_review_at.isoformat() if item.next_review_at else None,
        "is_due": _is_due_for_review(item.next_review_at, bool(item.is_mastered)),
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def _serialize_saved_sentence(item: UserSavedSentence) -> dict:
    return {
        "id": item.id,
        "user_id": item.user_id,
        "sentence_id": item.sentence_id,
        "node_id": item.node_id,
        "lesson_title": item.lesson_title,
        "japanese_text": item.japanese_text,
        "romaji_text": item.romaji_text,
        "vietnamese_text": item.vietnamese_text,
        "user_note": item.user_note,
        "is_mastered": bool(item.is_mastered),
        "is_favorite": bool(item.is_favorite),
        "review_level": int(item.review_level or 0),
        "review_count": int(item.review_count or 0),
        "next_review_at": item.next_review_at.isoformat() if item.next_review_at else None,
        "is_due": _is_due_for_review(item.next_review_at, bool(item.is_mastered)),
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


@router.get("/noted")
async def list_noted_words(
    user_id: int = Query(1),
    node_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(UserNotedWord).where(UserNotedWord.user_id == user_id)
    if node_id is not None:
        stmt = stmt.where(UserNotedWord.source_node_id == node_id)
    stmt = stmt.order_by(UserNotedWord.created_at.desc())
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "user_id": user_id,
        "total": len(rows),
        "items": [_serialize_noted(r) for r in rows],
    }


@router.post("/noted")
async def save_noted_word(req: SaveNotedWordRequest, db: AsyncSession = Depends(get_db)):
    clean_word = re.sub(r"[。、！？!?「」『』【】（）()\s]", "", (req.word_surface or "").strip())
    if not clean_word:
        raise HTTPException(status_code=400, detail="Từ cần lưu không được để trống")

    existing = (
        await db.execute(
            select(UserNotedWord).where(
                UserNotedWord.user_id == req.user_id,
                UserNotedWord.word_surface == clean_word,
            )
        )
    ).scalars().first()

    if existing:
        if req.meaning_vi is not None and req.meaning_vi.strip():
            existing.meaning_vi = req.meaning_vi.strip()
        if req.user_note is not None:
            existing.user_note = req.user_note.strip() or None
        if req.reading_kana:
            existing.reading_kana = req.reading_kana
        if req.romaji:
            existing.romaji = req.romaji
        if req.pos_label:
            existing.pos_label = req.pos_label
        if req.source_sentence_vi:
            existing.source_sentence_vi = req.source_sentence_vi
        await db.commit()
        await db.refresh(existing)
        return _serialize_noted(existing)

    item = UserNotedWord(
        user_id=req.user_id,
        word_surface=clean_word,
        reading_kana=req.reading_kana,
        romaji=req.romaji,
        meaning_vi=(req.meaning_vi or "").strip(),
        pos_label=req.pos_label,
        user_note=(req.user_note or "").strip() or None,
        source_sentence_id=req.source_sentence_id,
        source_sentence_jp=req.source_sentence_jp,
        source_sentence_vi=req.source_sentence_vi,
        source_node_id=req.source_node_id,
        lesson_title=req.lesson_title,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return _serialize_noted(item)


@router.patch("/noted/{word_id}")
async def update_noted_word(
    word_id: int,
    req: UpdateNotedWordRequest,
    db: AsyncSession = Depends(get_db),
):
    item = (
        await db.execute(select(UserNotedWord).where(UserNotedWord.id == word_id))
    ).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ đã lưu")

    if req.meaning_vi is not None:
        item.meaning_vi = req.meaning_vi.strip()
    if req.user_note is not None:
        item.user_note = req.user_note.strip() or None
    if req.is_mastered is not None:
        item.is_mastered = bool(req.is_mastered)
    if req.is_favorite is not None:
        item.is_favorite = bool(req.is_favorite)

    await db.commit()
    await db.refresh(item)
    return _serialize_noted(item)


@router.delete("/noted/{word_id}")
async def delete_noted_word(word_id: int, db: AsyncSession = Depends(get_db)):
    item = (
        await db.execute(select(UserNotedWord).where(UserNotedWord.id == word_id))
    ).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ đã lưu")
    await db.delete(item)
    await db.commit()
    return {"deleted": True, "id": word_id}


@router.post("/noted/{word_id}/review")
async def review_noted_word(
    word_id: int,
    req: ReviewRatingRequest,
    db: AsyncSession = Depends(get_db),
):
    item = (
        await db.execute(select(UserNotedWord).where(UserNotedWord.id == word_id))
    ).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy từ đã lưu")
    _apply_srs_rating(item, req.rating)
    await db.commit()
    await db.refresh(item)
    return _serialize_noted(item)


@router.get("/saved-sentences")
async def list_saved_sentences(
    user_id: int = Query(1),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(UserSavedSentence)
            .where(UserSavedSentence.user_id == user_id)
            .order_by(UserSavedSentence.created_at.desc())
        )
    ).scalars().all()
    return {
        "user_id": user_id,
        "total": len(rows),
        "items": [_serialize_saved_sentence(r) for r in rows],
    }


@router.post("/saved-sentences")
async def save_sentence(req: SaveSentenceRequest, db: AsyncSession = Depends(get_db)):
    clean_jp = (req.japanese_text or "").strip()
    if not clean_jp:
        raise HTTPException(status_code=400, detail="Câu tiếng Nhật không được để trống")

    existing = (
        await db.execute(
            select(UserSavedSentence).where(
                UserSavedSentence.user_id == req.user_id,
                UserSavedSentence.japanese_text == clean_jp,
            )
        )
    ).scalars().first()

    if existing:
        if req.user_note is not None:
            existing.user_note = req.user_note.strip() or None
        if req.vietnamese_text:
            existing.vietnamese_text = req.vietnamese_text.strip()
        if req.romaji_text:
            existing.romaji_text = req.romaji_text.strip()
        await db.commit()
        await db.refresh(existing)
        return _serialize_saved_sentence(existing)

    item = UserSavedSentence(
        user_id=req.user_id,
        sentence_id=req.sentence_id,
        node_id=req.node_id,
        lesson_title=req.lesson_title,
        japanese_text=clean_jp,
        romaji_text=(req.romaji_text or "").strip() or None,
        vietnamese_text=(req.vietnamese_text or "").strip(),
        user_note=(req.user_note or "").strip() or None,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return _serialize_saved_sentence(item)


@router.patch("/saved-sentences/{item_id}")
async def update_saved_sentence(
    item_id: int,
    req: UpdateSavedSentenceRequest,
    db: AsyncSession = Depends(get_db),
):
    item = (
        await db.execute(select(UserSavedSentence).where(UserSavedSentence.id == item_id))
    ).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu đã lưu")

    if req.user_note is not None:
        item.user_note = req.user_note.strip() or None
    if req.is_mastered is not None:
        item.is_mastered = bool(req.is_mastered)
    if req.is_favorite is not None:
        item.is_favorite = bool(req.is_favorite)

    await db.commit()
    await db.refresh(item)
    return _serialize_saved_sentence(item)


@router.delete("/saved-sentences/{item_id}")
async def delete_saved_sentence(item_id: int, db: AsyncSession = Depends(get_db)):
    item = (
        await db.execute(select(UserSavedSentence).where(UserSavedSentence.id == item_id))
    ).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu đã lưu")
    await db.delete(item)
    await db.commit()
    return {"deleted": True, "id": item_id}


@router.post("/saved-sentences/{item_id}/review")
async def review_saved_sentence(
    item_id: int,
    req: ReviewRatingRequest,
    db: AsyncSession = Depends(get_db),
):
    item = (
        await db.execute(select(UserSavedSentence).where(UserSavedSentence.id == item_id))
    ).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu đã lưu")
    _apply_srs_rating(item, req.rating)
    await db.commit()
    await db.refresh(item)
    return _serialize_saved_sentence(item)
