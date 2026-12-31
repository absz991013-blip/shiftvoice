"""Deterministic retrieval over the station corpus.

The retriever is intentionally not a model: the same question always retrieves
the same sources, so a citation in the answer can always be traced back to a
specific document revision. Ported from the ShiftVoice 1.x JavaScript scorer,
with light token splitting ("42Nm" → "42", "nm") and Korean particle trimming.
"""
from __future__ import annotations

import re
from typing import Iterable

from .corpus import DOCS

_TOKEN_RE = re.compile(r"[a-z0-9가-힣]+(?:[.\-][a-z0-9가-힣]+)*", re.IGNORECASE)
_STOP = {"why", "what", "does", "the", "and", "not", "for", "this", "that", "with", "how", "when", "is", "are", "do", "to", "of", "in", "on", "a"}
_KO_SUFFIXES = ("에서는", "으로", "에서", "까지", "부터", "에게", "한테", "이란", "라는", "은", "는", "이", "가", "을", "를", "의", "에", "로", "와", "과", "도", "만", "야", "요")
_HANGUL_RE = re.compile(r"[가-힣]")


def _strip_ko_suffix(tok: str) -> str:
    for suf in _KO_SUFFIXES:
        if tok.endswith(suf) and len(tok) - len(suf) >= 2:
            return tok[: -len(suf)]
    return tok


def tokenize(text: str) -> list[str]:
    raw = _TOKEN_RE.findall((text or "").lower())
    tokens: list[str] = []
    for t in raw:
        t = t.strip(".-")
        if not t:
            continue
        # "42nm" / "19.4v" → split digit↔letter boundary
        parts = re.findall(r"\d+(?:\.\d+)?|[a-z]+|[가-힣]+", t)
        for p in parts:
            p = _strip_ko_suffix(p)
            if len(p) > 1 and p not in _STOP:
                tokens.append(p)
    return tokens


def _score_doc(question: str, q_tokens: list[str], doc: dict) -> float:
    hay = (doc["title"] + " " + doc["text"] + " " + " ".join(doc.get("terms", []))).lower()
    terms = {t.lower() for t in doc.get("terms", [])}
    score = 0.0
    for w in q_tokens:
        if w in terms:
            score += 1.6
        elif w in hay:
            score += 0.8
        elif _HANGUL_RE.search(w):
            # Korean particle / compound tolerance: match a term inside the token
            if any(len(t) >= 2 and _HANGUL_RE.search(t) and t in w for t in terms):
                score += 1.6
    ql = question.lower()
    if re.search(r"al-?\s*412", ql) and "AL-412" in doc["text"]:
        score += 2.4
    if re.search(r"nm\b", ql) and "Nm" in doc["text"]:
        score += 1.2
    if "42" in ql and "42" in doc["text"]:
        score += 1.0
    if "38" in ql and "38" in doc["text"]:
        score += 1.0
    return score


def retrieve(question: str, k: int = 4, docs: Iterable[dict] | None = None) -> dict:
    """Return top-k documents with raw score and a 0..0.97 normalised confidence."""
    docs = list(docs if docs is not None else DOCS)
    q_tokens = tokenize(question)
    scored = []
    for d in docs:
        s = _score_doc(question, q_tokens, d)
        scored.append({"doc": d, "score": round(s, 3)})
    scored.sort(key=lambda x: x["score"], reverse=True)
    top = scored[0] if scored else {"doc": None, "score": 0.0}
    conf = 0.0 if not top["doc"] else min(0.97, round(top["score"] / 6.5, 3))
    return {"top": top, "confidence": conf, "hits": scored[:k]}
