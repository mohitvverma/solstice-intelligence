import hashlib
from typing import Mapping


def normalize_by_max(scores: Mapping[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    highest = max(scores.values()) or 1.0
    return {doc_id: score / highest for doc_id, score in scores.items()}


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
