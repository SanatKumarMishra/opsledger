"""Hybrid policy retriever combining BM25 keyword search, TF-IDF cosine vector
similarity, and Reciprocal Rank Fusion (RRF).

Pure Python, zero external ML runtime dependencies, fast startup on Render free tier.
Supports `mode='hybrid'` (default) and `mode='keyword'` for ablation studies.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from knowledge_base.loader import PolicyChunk, PolicyDocument, load_policy_documents

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "do", "does",
    "for", "from", "get", "how", "i", "if", "in", "is", "it", "its", "me", "my",
    "of", "on", "or", "our", "should", "so", "that", "the", "their", "them",
    "then", "there", "this", "to", "us", "was", "we", "were", "what", "when",
    "where", "which", "who", "will", "with", "would", "you", "your", "about",
    "please", "tell", "policy", "rule", "rules", "say", "says", "under", "order",
})


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    tokens = _TOKEN_RE.findall(text.lower())
    # Also split hyphenated doc IDs like "pol-10" into tokens + keep whole
    expanded: list[str] = []
    for tok in tokens:
        if drop_stopwords and tok in _STOPWORDS:
            continue
        expanded.append(tok)
        if tok.endswith("s") and len(tok) > 4 and not tok.startswith("pol-"):
            expanded.append(tok[:-1])
    return expanded


@dataclass
class RetrievedChunk:
    chunk: PolicyChunk
    bm25_score: float
    vector_score: float
    rrf_score: float
    combined_rank: int
    overlap_terms: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk.chunk_id,
            "doc_id": self.chunk.doc_id,
            "doc_title": self.chunk.doc_title,
            "section_num": self.chunk.section_num,
            "section_title": self.chunk.section_title,
            "citation": self.chunk.citation,
            "effective_date": self.chunk.effective_date,
            "status": self.chunk.status,
            "supersedes": self.chunk.supersedes,
            "has_conflict_note": self.chunk.has_conflict_note,
            "text": self.chunk.text,
            "bm25_score": round(self.bm25_score, 4),
            "vector_score": round(self.vector_score, 4),
            "rrf_score": round(self.rrf_score, 6),
            "combined_rank": self.combined_rank,
            "overlap_terms": self.overlap_terms,
        }


# Domain vocabulary for detecting clearly out-of-scope queries (honest abstention)
OUT_OF_SCOPE_SIGNALS = (
    "payroll", "salary", "equity", "vesting", "stock option", "401k", "vacation",
    "pto", "parental leave", "maternity", "hiring", "interview", "cryptocurrency",
    "bitcoin", "ethereum", "nft", "drone", "office rent", "cafeteria", "parking",
    "health insurance", "dental", "vpn password", "wifi password", "recipe",
    "weather", "sports score", "president", "capital of", "stock price",
    "employee bonus", "commission", "severance", "nda", "patent",
)


class PolicyRetriever:
    """In-memory BM25 + TF-IDF cosine + RRF retriever over policy section chunks."""

    def __init__(self, docs_dir: Path | None = None) -> None:
        self.docs_dir = docs_dir
        self.documents: list[PolicyDocument] = []
        self.chunks: list[PolicyChunk] = []
        self._doc_tokens: list[list[str]] = []
        self._doc_tf: list[Counter[str]] = []
        self._doc_len: list[int] = []
        self._avgdl: float = 1.0
        self._df: Counter[str] = Counter()
        self._idf: dict[str, float] = {}
        self._tfidf_vectors: list[dict[str, float]] = []
        self._tfidf_norms: list[float] = []
        self.reload()

    def reload(self) -> None:
        self.documents, self.chunks = load_policy_documents(self.docs_dir)
        n = len(self.chunks)
        if n == 0:
            return

        self._doc_tokens = []
        self._doc_tf = []
        self._doc_len = []
        self._df = Counter()

        for chunk in self.chunks:
            # Weight doc_id, title, and section title higher for precise section matching
            searchable = (
                f"{chunk.doc_id} {chunk.doc_id} {chunk.doc_title} "
                f"{chunk.section_title} {chunk.section_title} {chunk.category} {chunk.text}"
            )
            toks = tokenize(searchable)
            tf = Counter(toks)
            self._doc_tokens.append(toks)
            self._doc_tf.append(tf)
            self._doc_len.append(len(toks))
            for term in tf.keys():
                self._df[term] += 1

        self._avgdl = sum(self._doc_len) / max(n, 1)
        self._idf = {
            term: math.log((n - df + 0.5) / (df + 0.5) + 1.0)
            for term, df in self._df.items()
        }

        # Build L2-normalized TF-IDF vectors for cosine similarity
        self._tfidf_vectors = []
        self._tfidf_norms = []
        for tf in self._doc_tf:
            vec: dict[str, float] = {}
            sq = 0.0
            for term, count in tf.items():
                weight = (1.0 + math.log(count)) * math.log((n + 1.0) / (self._df[term] + 1.0)) + 1.0
                vec[term] = weight
                sq += weight * weight
            norm = math.sqrt(sq) if sq > 0 else 1.0
            self._tfidf_vectors.append(vec)
            self._tfidf_norms.append(norm)

    def _bm25_scores(self, query_tokens: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
        scores: list[float] = []
        for idx, tf in enumerate(self._doc_tf):
            dl = self._doc_len[idx]
            score = 0.0
            for term in query_tokens:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                idf = self._idf.get(term, 0.0)
                denom = f + k1 * (1.0 - b + b * dl / max(self._avgdl, 1.0))
                score += idf * (f * (k1 + 1.0)) / denom
            scores.append(score)
        return scores

    def _cosine_scores(self, query_tokens: list[str]) -> list[float]:
        n = len(self.chunks)
        q_tf = Counter(query_tokens)
        q_vec: dict[str, float] = {}
        q_sq = 0.0
        for term, count in q_tf.items():
            if term not in self._df:
                continue
            w = (1.0 + math.log(count)) * math.log((n + 1.0) / (self._df[term] + 1.0)) + 1.0
            q_vec[term] = w
            q_sq += w * w
        if q_sq == 0.0:
            return [0.0] * n
        q_norm = math.sqrt(q_sq)

        scores: list[float] = []
        for idx, d_vec in enumerate(self._tfidf_vectors):
            dot = sum(w * d_vec.get(term, 0.0) for term, w in q_vec.items())
            scores.append(dot / (q_norm * self._tfidf_norms[idx]))
        return scores

    def is_out_of_scope(self, query: str) -> bool:
        q_low = query.lower()
        return any(sig in q_low for sig in OUT_OF_SCOPE_SIGNALS)

    def search(
        self,
        query: str,
        top_k: int = 5,
        mode: str = "hybrid",
        rrf_k: int = 60,
    ) -> list[RetrievedChunk]:
        if not self.chunks:
            return []

        q_tokens = tokenize(query)
        if not q_tokens:
            return []

        bm25 = self._bm25_scores(q_tokens)
        cosine = self._cosine_scores(q_tokens) if mode == "hybrid" else [0.0] * len(self.chunks)

        bm25_ranked = sorted(range(len(self.chunks)), key=lambda i: bm25[i], reverse=True)
        vec_ranked = sorted(range(len(self.chunks)), key=lambda i: cosine[i], reverse=True)

        bm25_pos = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked)}
        vec_pos = {idx: rank + 1 for rank, idx in enumerate(vec_ranked)}

        scored_indices: list[tuple[int, float]] = []
        q_unique = set(q_tokens)

        for idx in range(len(self.chunks)):
            if mode == "keyword":
                # Pure keyword ranking
                if bm25[idx] <= 0.0:
                    continue
                score = bm25[idx]
            else:
                if bm25[idx] <= 0.0 and cosine[idx] <= 0.0:
                    continue
                # Reciprocal Rank Fusion (RRF) with tiny tie-breaker from raw scores
                rrf = 0.0
                if bm25[idx] > 0.0:
                    rrf += 1.0 / (rrf_k + bm25_pos[idx])
                if cosine[idx] > 0.0:
                    rrf += 1.0 / (rrf_k + vec_pos[idx])
                # Slight recency boost for dated addendums when both compete on same topic
                if self.chunks[idx].supersedes != "none" and bm25[idx] > 0.5:
                    rrf += 0.002
                score = rrf
            scored_indices.append((idx, score))

        scored_indices.sort(key=lambda item: item[1], reverse=True)
        results: list[RetrievedChunk] = []
        for rank, (idx, rrf_score) in enumerate(scored_indices[:top_k], start=1):
            chunk = self.chunks[idx]
            overlap = sorted(q_unique.intersection(self._doc_tf[idx].keys()))
            results.append(
                RetrievedChunk(
                    chunk=chunk,
                    bm25_score=bm25[idx],
                    vector_score=cosine[idx],
                    rrf_score=rrf_score,
                    combined_rank=rank,
                    overlap_terms=overlap,
                )
            )
        return results

    def has_sufficient_evidence(self, query: str, results: list[RetrievedChunk], mode: str = "hybrid") -> bool:
        """Honest abstention gate: returns False when evidence doesn't answer query."""
        if self.is_out_of_scope(query):
            return False
        if not results:
            return False
        top = results[0]
        if mode == "keyword":
            return top.bm25_score >= 2.2 and len(top.overlap_terms) >= 1
        return (top.bm25_score >= 2.2 or top.vector_score >= 0.16) and len(top.overlap_terms) >= 1

    def get_document(self, doc_id: str) -> PolicyDocument | None:
        target = doc_id.upper()
        for doc in self.documents:
            if doc.doc_id.upper() == target:
                return doc
        return None


_retriever_singleton: PolicyRetriever | None = None


def get_retriever() -> PolicyRetriever:
    global _retriever_singleton
    if _retriever_singleton is None:
        _retriever_singleton = PolicyRetriever()
    return _retriever_singleton
