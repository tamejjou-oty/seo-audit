"""Near-Duplicate Content detection using 64-bit SimHash.

Zero external dependencies. Computes a locality-sensitive 64-bit SimHash
fingerprint over tokenized page text (weighted shingles) and clusters pages
whose Hamming distance is within the configured similarity threshold.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import TYPE_CHECKING, Any

from engine.storage.repositories import PageRepository, PageSeoMetadataRepository

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _tokenize(text: str) -> list[str]:
    tokens = [t.lower() for t in _TOKEN_RE.findall(text or "") if len(t) >= 2]
    return tokens


def compute_simhash(text: str, *, hash_bits: int = 64) -> int:
    """Compute a 64-bit SimHash fingerprint for the supplied text."""
    tokens = _tokenize(text)
    if not tokens:
        return 0

    # Combine unigrams and bigrams for better near-duplicate sensitivity
    features: list[str] = list(tokens)
    if len(tokens) >= 2:
        features.extend(f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1))

    counts = Counter(features)
    v = [0] * hash_bits

    for feat, weight in counts.items():
        digest = hashlib.blake2b(feat.encode("utf-8", errors="ignore"), digest_size=8).digest()
        h = int.from_bytes(digest, byteorder="big", signed=False)
        for bit in range(hash_bits):
            if (h >> bit) & 1:
                v[bit] += weight
            else:
                v[bit] -= weight

    fingerprint = 0
    for bit in range(hash_bits):
        if v[bit] > 0:
            fingerprint |= 1 << bit
    return fingerprint


def hamming_distance(a: int, b: int) -> int:
    """Return the Hamming distance between two integer fingerprints."""
    return (a ^ b).bit_count()


def similarity_from_distance(distance: int, hash_bits: int = 64) -> float:
    """Convert Hamming distance to a 0.0–100.0 percentage similarity."""
    return round(max(0.0, (1.0 - (distance / float(hash_bits))) * 100.0), 1)


def find_near_duplicate_pairs(
    pages_text: list[dict[str, str]],
    *,
    min_similarity: float = 85.0,
    min_words: int = 12,
    max_pages: int = 1500,
) -> dict[str, Any]:
    """Identify near-duplicate page pairs and clusters from text records.

    Each item in ``pages_text`` should contain ``url`` and ``text`` (optional ``title``).
    """
    candidates: list[dict[str, Any]] = []
    for item in pages_text[:max_pages]:
        url = (item.get("url") or "").strip()
        text = (item.get("text") or "").strip()
        if not url or len(_tokenize(text)) < min_words:
            continue
        fp = compute_simhash(text)
        if fp == 0:
            continue
        candidates.append({
            "url": url,
            "title": item.get("title") or "",
            "simhash": fp,
            "word_count": len(_tokenize(text)),
        })

    max_dist = int(round(64.0 * (1.0 - (max(50.0, min(99.9, min_similarity)) / 100.0))))
    pairs: list[dict[str, Any]] = []

    n = len(candidates)
    for i in range(n):
        fp_a = candidates[i]["simhash"]
        for j in range(i + 1, n):
            fp_b = candidates[j]["simhash"]
            dist = hamming_distance(fp_a, fp_b)
            if dist <= max_dist:
                sim = similarity_from_distance(dist)
                pairs.append({
                    "url_a": candidates[i]["url"],
                    "title_a": candidates[i]["title"],
                    "url_b": candidates[j]["url"],
                    "title_b": candidates[j]["title"],
                    "hamming_distance": dist,
                    "similarity_percent": sim,
                    "is_exact": dist == 0,
                })

    pairs.sort(key=lambda p: (-p["similarity_percent"], p["url_a"], p["url_b"]))

    # Union-find clusters
    parent: dict[str, str] = {}

    def find(u: str) -> str:
        parent.setdefault(u, u)
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for p in pairs:
        union(p["url_a"], p["url_b"])

    clusters_map: dict[str, set[str]] = {}
    for p in pairs:
        root = find(p["url_a"])
        clusters_map.setdefault(root, set()).update([p["url_a"], p["url_b"]])

    clusters = [
        {"cluster_id": idx + 1, "urls": sorted(urls), "size": len(urls)}
        for idx, urls in enumerate(sorted(clusters_map.values(), key=len, reverse=True))
    ]

    return {
        "pages_analyzed": len(candidates),
        "min_similarity": min_similarity,
        "max_hamming_distance": max_dist,
        "pair_count": len(pairs),
        "cluster_count": len(clusters),
        "pairs": pairs[:500],
        "clusters": clusters[:200],
    }


def detect_near_duplicates_for_audit(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    min_similarity: float = 85.0,
) -> dict[str, Any]:
    """Run SimHash near-duplicate detection against metadata stored for an audit run."""
    page_repo = PageRepository(db)
    meta_repo = PageSeoMetadataRepository(db)

    pages = page_repo.list_pages(audit_run_id, limit=2000, offset=0)
    meta_by_page = {m.page_id: m for m in meta_repo.list_metadata_for_audit(audit_run_id)}

    records: list[dict[str, str]] = []
    for p in pages:
        if (p.status_code or 0) != 200:
            continue
        meta = meta_by_page.get(p.id)
        if meta is None:
            continue
        parts = [
            getattr(meta, "title", "") or "",
            getattr(meta, "meta_description", "") or "",
            getattr(meta, "text_content", "") or "",
            getattr(meta, "text_sample", "") or "",
        ]
        combined = " ".join(x for x in parts if x).strip()
        records.append({
            "url": p.final_url or p.url,
            "title": getattr(meta, "title", "") or "",
            "text": combined,
        })

    result = find_near_duplicate_pairs(records, min_similarity=min_similarity)
    result["audit_run_id"] = audit_run_id
    return result
