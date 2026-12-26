"""Local Semantic Similarity & Content Clustering (TF-IDF + Cosine Similarity).

Zero mandatory external dependencies or model downloads. Computes normalized
TF-IDF vectors over page metadata/content (EN/FR/AR Unicode-aware), detects
semantically similar page pairs, and groups pages into topical clusters.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from engine.storage.repositories import PageRepository, PageSeoMetadataRepository

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "this", "that", "from", "are", "was", "were",
    "your", "our", "you", "not", "but", "have", "has", "will", "can", "all",
    "les", "des", "une", "pour", "par", "sur", "avec", "sans", "dans", "est",
    "sont", "plus", "vous", "nous", "qui", "que", "aux", "ces", "cet", "cette",
    "في", "من", "إلى", "على", "عن", "مع", "هذا", "هذه", "التي", "الذي", "و",
})


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "") if len(t) >= 3 and t.lower() not in _STOPWORDS]


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    if len(vec_a) > len(vec_b):
        vec_a, vec_b = vec_b, vec_a
    dot = sum(val * vec_b.get(tok, 0.0) for tok, val in vec_a.items())
    return max(0.0, min(1.0, dot))


def cluster_pages_semantically(
    pages_text: list[dict[str, str]],
    *,
    min_similarity: float = 0.35,
    max_pages: int = 500,
) -> dict[str, Any]:
    """Build TF-IDF cosine similarity pairs and topical clusters."""
    docs: list[dict[str, Any]] = []
    df: Counter[str] = Counter()

    for item in pages_text[:max_pages]:
        url = (item.get("url") or "").strip()
        tokens = _tokenize(item.get("text") or "")
        if not url or len(tokens) < 3:
            continue
        tf = Counter(tokens)
        for tok in tf:
            df[tok] += 1
        docs.append({
            "url": url,
            "title": item.get("title") or "",
            "tf": tf,
            "total": float(len(tokens)),
        })

    n = len(docs)
    if n == 0:
        return {
            "pages_analyzed": 0,
            "min_similarity": min_similarity,
            "pair_count": 0,
            "cluster_count": 0,
            "similar_pairs": [],
            "clusters": [],
        }

    # Build L2-normalized TF-IDF vectors
    vectors: list[dict[str, float]] = []
    top_terms_per_doc: list[list[str]] = []
    for d in docs:
        raw: dict[str, float] = {}
        for tok, cnt in d["tf"].items():
            idf = math.log((n + 1.0) / (df[tok] + 1.0)) + 1.0
            raw[tok] = (cnt / d["total"]) * idf
        norm = math.sqrt(sum(v * v for v in raw.values())) or 1.0
        normed = {k: v / norm for k, v in raw.items()}
        vectors.append(normed)
        top_terms = [k for k, _ in sorted(normed.items(), key=lambda kv: -kv[1])[:5]]
        top_terms_per_doc.append(top_terms)

    pairs: list[dict[str, Any]] = []
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        for j in range(i + 1, n):
            sim = _cosine_similarity(vectors[i], vectors[j])
            if sim >= min_similarity:
                union(i, j)
                pairs.append({
                    "url_a": docs[i]["url"],
                    "title_a": docs[i]["title"],
                    "url_b": docs[j]["url"],
                    "title_b": docs[j]["title"],
                    "similarity": round(sim * 100.0, 1),
                    "shared_terms": sorted(set(top_terms_per_doc[i]) & set(top_terms_per_doc[j]))[:5],
                })

    pairs.sort(key=lambda p: (-p["similarity"], p["url_a"]))

    grouped: dict[int, list[int]] = {}
    for i in range(n):
        grouped.setdefault(find(i), []).append(i)

    clusters: list[dict[str, Any]] = []
    for members in sorted(grouped.values(), key=len, reverse=True):
        term_counts: Counter[str] = Counter()
        for idx in members:
            for t in top_terms_per_doc[idx]:
                term_counts[t] += 1
        top_topic_terms = [t for t, _ in term_counts.most_common(4)]
        label = ", ".join(top_topic_terms).title() if top_topic_terms else "General Content"
        clusters.append({
            "cluster_id": len(clusters) + 1,
            "topic_label": label,
            "top_terms": top_topic_terms,
            "size": len(members),
            "urls": [docs[i]["url"] for i in members[:100]],
        })

    return {
        "pages_analyzed": n,
        "min_similarity": min_similarity,
        "pair_count": len(pairs),
        "cluster_count": len(clusters),
        "similar_pairs": pairs[:300],
        "clusters": clusters[:100],
    }


def analyze_semantic_clustering_for_audit(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    min_similarity: float = 0.35,
) -> dict[str, Any]:
    """Run local TF-IDF semantic clustering on an existing SQLite audit run."""
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)
    pages = page_repo.list_pages(audit_run_id, limit=1000, offset=0)
    meta_by_page = {m.page_id: m for m in meta_repo.list_metadata_for_audit(audit_run_id)}

    records: list[dict[str, str]] = []
    for p in pages:
        if (p.status_code or 0) != 200:
            continue
        meta = meta_by_page.get(p.id)
        if meta is None:
            continue
        text = " ".join(
            x
            for x in [
                getattr(meta, "title", "") or "",
                getattr(meta, "meta_description", "") or "",
                getattr(meta, "text_content", "") or "",
                getattr(meta, "text_sample", "") or "",
            ]
            if x
        ).strip()
        records.append({
            "url": p.final_url or p.url,
            "title": getattr(meta, "title", "") or "",
            "text": text,
        })

    result = cluster_pages_semantically(records, min_similarity=min_similarity)
    result["audit_run_id"] = audit_run_id
    return result
