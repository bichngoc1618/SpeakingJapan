import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple


_UNISON_CANONICAL_MAP = [
    ("宜しくお願い", "よろしくおねがい"),
    ("お願い", "おねがい"),
    ("いたします", "します"),
    ("致します", "します"),
    ("私", "わたし"),
    ("僕", "ぼく"),
    ("有難う", "ありがとう"),
    ("御座います", "ございます"),
]


def _normalize_japanese_stem(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text).strip()
    for src, dst in _UNISON_CANONICAL_MAP:
        s = s.replace(src, dst)
    # Remove punctuation, spaces, and prolonged sound marks (e.g. しまーす -> します)
    s = re.sub(r"[。、！？!?,.\s　「」『』（）()ー〜~]+", "", s)
    return s.lower()


def _is_unison_group_compatible(texts: List[str]) -> bool:
    """
    Verify that sentences sharing a main index (e.g. 4.1, 4.2, 4.3)
    actually represent the same unison expression rather than unrelated sentences.
    """
    stems = [_normalize_japanese_stem(t) for t in texts if t and t.strip()]
    if len(stems) <= 1:
        return True

    first = stems[0]
    for other in stems[1:]:
        if first == other:
            continue
        # Check substantial prefix/substring overlap (e.g. よろしくおねがいします vs よろしくおねがい)
        shorter, longer = (first, other) if len(first) <= len(other) else (other, first)
        if len(shorter) >= 4 and (shorter in longer or longer[: max(4, int(len(shorter) * 0.7))] in shorter):
            continue
        # Compute character overlap ratio
        common = sum(1 for ch in set(shorter) if ch in longer)
        ratio = common / max(1, len(set(shorter) | set(longer)))
        if ratio < 0.6:
            return False
    return True


def extract_group_key(sentence: Any) -> Tuple[int, Optional[int]]:
    """
    Extract (main_index, sub_index) from sample_audio_url (e.g. audio_4.2.mp3 -> (4, 2))
    or fallback to (order_index, None).
    """
    audio_url = getattr(sentence, "sample_audio_url", None) or ""
    m = re.search(r"audio[_\s-]*(\d+)\.(\d+)", audio_url, re.IGNORECASE)
    if m:
        return int(m.group(1)), int(m.group(2))

    # Also check if japanese_text or order_index itself wasn't dotted
    order_idx = int(getattr(sentence, "order_index", 0) or 0)
    return order_idx, None


def normalize_lesson_sentences(sentences: List[Any]) -> List[Dict[str, Any]]:
    """
    Group unison variants (.1, .2, .3...) that share the same main number AND compatible content
    into a single canonical learning sentence without modifying raw database rows.
    If records share a main number but have different content, keep them separate and flag conflict.
    """
    ordered = sorted(sentences or [], key=lambda s: (getattr(s, "order_index", 0) or 0, getattr(s, "id", 0) or 0))
    if not ordered:
        return []

    buckets: List[Tuple[Optional[int], List[Any]]] = []
    for sent in ordered:
        main_num, sub_num = extract_group_key(sent)
        if sub_num is not None and buckets and buckets[-1][0] == main_num:
            buckets[-1][1].append(sent)
        else:
            buckets.append((main_num if sub_num is not None else None, [sent]))

    result: List[Dict[str, Any]] = []
    display_idx = 1

    for main_num, group in buckets:
        if len(group) == 1 or main_num is None:
            for sent in group:
                result.append(
                    {
                        "sentence": sent,
                        "display_order": display_idx,
                        "variant_sentence_ids": [sent.id],
                        "is_unison_group": False,
                        "unison_conflict": False,
                    }
                )
                display_idx += 1
            continue

        texts = [getattr(s, "japanese_text", "") for s in group]
        if _is_unison_group_compatible(texts):
            canonical = group[0]
            result.append(
                {
                    "sentence": canonical,
                    "display_order": display_idx,
                    "variant_sentence_ids": [s.id for s in group],
                    "is_unison_group": True,
                    "unison_conflict": False,
                }
            )
            display_idx += 1
        else:
            # Different content under the same main number -> do NOT merge, mark conflict for review
            for sent in group:
                result.append(
                    {
                        "sentence": sent,
                        "display_order": display_idx,
                        "variant_sentence_ids": [sent.id],
                        "is_unison_group": False,
                        "unison_conflict": True,
                    }
                )
                display_idx += 1

    return result
