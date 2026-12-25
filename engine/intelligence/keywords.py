"""Phase 06 (Keyword Discovery) & Phase 07 (Keyword Metrics).

Architecture:
- Zero mandatory external packages: ships with a built-in statistical n-gram,
  position, and SEO-field-weighted extractor inspired by YAKE!.
- Optional open-source adapters (used automatically if installed):
  - YAKE! (INESCTEC/yake) — unsupervised statistical keyword extraction
  - KeyBERT (MaartenGr/KeyBERT) — semantic embeddings (requires local model)
  - RapidFuzz (rapidfuzz/RapidFuzz) — fuzzy clustering similarity
- Strict provenance: extracted phrases are labeled 'extracted_content' and
  external metrics (search volume, KD, CPC, trends) default to 'unavailable'
  until imported from a dataset or supplied by an external provider adapter.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from engine.storage.paths import DEFAULT_EXPORTS_DIR
from engine.storage.repositories import (
    AuditRunRepository,
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
)

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

# Compact multilingual stopwords (English, French, Arabic translit/common)
_STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset({
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
        "have", "he", "in", "is", "it", "its", "of", "on", "or", "that", "the",
        "to", "was", "were", "will", "with", "this", "these", "those", "your",
        "our", "their", "you", "we", "they", "not", "but", "can", "all", "more",
        "about", "into", "over", "after", "before", "between", "under", "again",
        "how", "what", "when", "where", "which", "who", "why", "also", "just",
        "than", "then", "there", "here", "such", "some", "any", "each", "other",
        "home", "page", "site", "website", "click", "read", "learn", "view",
    }),
    "fr": frozenset({
        "le", "la", "les", "un", "une", "des", "du", "de", "d", "l", "et", "ou",
        "en", "dans", "pour", "par", "sur", "avec", "sans", "sous", "chez",
        "vers", "est", "sont", "a", "au", "aux", "ce", "cet", "cette", "ces",
        "qui", "que", "quoi", "dont", "ne", "pas", "plus", "moins", "nous",
        "vous", "ils", "elles", "il", "elle", "on", "se", "sa", "son", "ses",
        "nos", "vos", "leur", "leurs", "notre", "votre", "mon", "ton", "ma",
        "ta", "mes", "tes", "tout", "tous", "toute", "toutes", "bien", "très",
        "comme", "mais", "donc", "car", "ni", "si", "y", "être", "avoir",
        "faire", "accueil", "site", "voir", "lire", "savoir",
    }),
    "ar": frozenset({
        "في", "من", "إلى", "على", "عن", "مع", "هذا", "هذه", "ذلك", "تلك",
        "التي", "الذي", "الذين", "ما", "ماذا", "كيف", "أين", "متى", "لماذا",
        "هل", "لا", "نعم", "و", "أو", "ثم", "بل", "لكن", "إن", "أن", "كان",
        "كانت", "يكون", "هو", "هي", "هم", "نحن", "أنت", "أنتم", "كل", "بعض",
        "غير", "بعد", "قبل", "عند", "بين", "حول", "حتى", "قد", "لم", "لن",
    }),
}

_ALL_STOPWORDS: frozenset[str] = frozenset().union(*_STOPWORDS.values())

_TRANSACTIONAL_TERMS = frozenset({
    "buy", "price", "pricing", "order", "shop", "store", "cart", "checkout",
    "discount", "coupon", "deal", "sale", "hire", "book", "quote", "demo",
    "acheter", "prix", "tarif", "commander", "boutique", "devis", "réserver",
    "promo", "soldes", "شراء", "سعر", "أسعار", "طلب", "متجر",
})
_COMMERCIAL_TERMS = frozenset({
    "best", "top", "review", "reviews", "compare", "comparison", "vs",
    "alternative", "alternatives", "solution", "service", "services", "agency",
    "company", "software", "tool", "platform", "meilleur", "avis", "comparatif",
    "agence", "entreprise", "logiciel", "outil", "أفضل", "مقارنة", "خدمات",
})
_LOCAL_TERMS = frozenset({
    "near", "city", "casablanca", "rabat", "marrakech", "tanger", "paris",
    "lyon", "london", "maroc", "morocco", "france", "usa", "delivery",
    "livraison", "adresse", "contact", "local", "المغرب", "الدار البيضاء",
})
_NAVIGATIONAL_TERMS = frozenset({
    "login", "signin", "signup", "register", "account", "dashboard", "portal",
    "connexion", "inscription", "compte", "support", "help", "faq", "about",
})

_FIELD_WEIGHTS: dict[str, float] = {
    "title": 4.0,
    "h1": 3.5,
    "url_slug": 2.5,
    "meta_description": 2.2,
    "h2": 2.0,
    "h3": 1.5,
    "anchor": 1.4,
    "body": 1.0,
}

_TOKEN_RE = re.compile(r"[^\W\d_]{2,}|[\u0600-\u06FF]{2,}", re.UNICODE)


def detect_extractor_capabilities() -> dict[str, Any]:
    """Report which optional open-source NLP/extraction libraries are installed."""
    def _has(mod: str) -> bool:
        try:
            return importlib.util.find_spec(mod) is not None
        except Exception:
            return False

    return {
        "builtin_statistical": True,
        "yake": _has("yake"),
        "keybert": _has("keybert"),
        "rapidfuzz": _has("rapidfuzz"),
        "trafilatura": _has("trafilatura"),
        "textstat": _has("textstat"),
    }


def _normalize_term(text: str) -> str:
    return " ".join((text or "").lower().strip().split())


def _tokenize(text: str, language: str | None = None) -> list[str]:
    stops = _STOPWORDS.get((language or "").lower()[:2], _ALL_STOPWORDS)
    tokens = [t.lower() for t in _TOKEN_RE.findall(text or "")]
    return [t for t in tokens if len(t) >= 2 and t not in stops and t not in _ALL_STOPWORDS]


def _extract_ngrams(tokens: list[str], max_n: int = 3) -> list[str]:
    phrases: list[str] = []
    n_tok = len(tokens)
    for n in range(1, max_n + 1):
        for i in range(n_tok - n + 1):
            phrases.append(" ".join(tokens[i : i + n]))
    return phrases


def classify_intent(term: str) -> str:
    """Classify search intent conservatively using multilingual lexical markers."""
    words = set(_normalize_term(term).split())
    if words & _TRANSACTIONAL_TERMS:
        return "transactional"
    if words & _NAVIGATIONAL_TERMS:
        return "navigational"
    if words & _LOCAL_TERMS:
        return "local"
    if words & _COMMERCIAL_TERMS:
        return "commercial"
    return "informational"


def _similarity(a: str, b: str) -> float:
    """Use RapidFuzz if installed, otherwise Jaccard + SequenceMatcher fallback."""
    try:
        from rapidfuzz import fuzz  # type: ignore[import-not-found]
        return float(fuzz.token_set_ratio(a, b)) / 100.0
    except Exception:
        sa, sb = set(a.split()), set(b.split())
        if not sa or not sb:
            return 0.0
        jaccard = len(sa & sb) / len(sa | sb)
        seq = SequenceMatcher(None, a, b).ratio()
        return max(jaccard, seq)


def _cluster_terms(terms: list[str]) -> dict[str, str]:
    """Group keywords into readable topic clusters using shared head terms & similarity."""
    clusters: dict[str, str] = {}
    representatives: list[str] = []
    for term in terms:
        assigned = None
        for rep in representatives:
            if _similarity(term, rep) >= 0.62:
                assigned = rep
                break
        if assigned is None:
            # Prefer a 1-2 word representative name
            rep_name = " ".join(term.split()[:2]) if len(term.split()) > 2 else term
            representatives.append(rep_name)
            assigned = rep_name
        clusters[term] = assigned
    return clusters


def _extract_with_optional_yake(text: str, language: str | None, top_k: int) -> list[tuple[str, float]]:
    """Optional YAKE! adapter (returns empty list if package unavailable)."""
    try:
        import yake  # type: ignore[import-not-found]
        lang = (language or "en").lower()[:2]
        extractor = yake.KeywordExtractor(lan=lang, n=3, dedupLim=0.85, top=top_k)
        raw = extractor.extract_keywords(text)
        # In YAKE, lower score = better; invert into positive weight
        return [(_normalize_term(kw), round(1.0 / (1.0 + float(sc)), 4)) for kw, sc in raw if kw.strip()]
    except Exception:
        return []


def discover_keywords(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    seed_keywords: list[str] | None = None,
    country: str | None = None,
    language: str | None = None,
    max_keywords: int = 200,
    persist: bool = True,
) -> dict[str, Any]:
    """Discover, score, cluster, and optionally persist keywords from crawled pages."""
    audit_run = AuditRunRepository(db).get_audit_run_by_id(audit_run_id)
    if audit_run is None:
        raise ValueError(f"Audit run '{audit_run_id}' not found.")

    cfg = audit_run.config
    cfg_country = cfg.get("target_country") if isinstance(cfg, dict) else getattr(cfg, "target_country", None)
    cfg_language = cfg.get("target_language") if isinstance(cfg, dict) else getattr(cfg, "target_language", None)
    resolved_country = (country or cfg_country or None)
    if resolved_country:
        resolved_country = str(resolved_country).strip().upper() or None
    resolved_language = (language or cfg_language or None)
    if resolved_language:
        resolved_language = str(resolved_language).strip().lower() or None

    pages = [p for p in PageRepository(db).list_pages(audit_run_id) if p.is_html and p.success]
    metas = {m.page_id: m for m in PageSeoMetadataRepository(db).list_metadata_for_audit(audit_run_id)}
    links = LinkRepository(db).get_links_for_audit(audit_run_id)

    anchors_by_target: dict[str, list[str]] = defaultdict(list)
    for lk in links:
        if lk.is_internal and lk.anchor_text and lk.anchor_text.strip():
            anchors_by_target[lk.url].append(lk.anchor_text.strip())

    caps = detect_extractor_capabilities()
    term_score: Counter[str] = Counter()
    term_freq: Counter[str] = Counter()
    term_pages: dict[str, set[str]] = defaultdict(set)
    term_fields: dict[str, set[str]] = defaultdict(set)
    term_primary_pages: dict[str, set[str]] = defaultdict(set)

    corpus_parts: list[str] = []

    for page in pages:
        meta = metas.get(page.id) if page.id is not None else None
        if meta is None:
            continue

        # Collect structured field texts
        path_text = urlparse(page.url).path.replace("/", " ").replace("-", " ").replace("_", " ")
        headings = meta.headings or []
        h1_text = " ".join(str(h.get("text", "")) for h in headings if isinstance(h, dict) and h.get("level") == 1)
        h2_text = " ".join(str(h.get("text", "")) for h in headings if isinstance(h, dict) and h.get("level") == 2)
        h3_text = " ".join(str(h.get("text", "")) for h in headings if isinstance(h, dict) and h.get("level") == 3)
        anchor_text = " ".join(anchors_by_target.get(page.url, []))
        body_text = (meta.text_content or meta.text_sample or "")[:6000]

        field_map = {
            "title": meta.title or "",
            "h1": h1_text,
            "url_slug": path_text,
            "meta_description": meta.meta_description or "",
            "h2": h2_text,
            "h3": h3_text,
            "anchor": anchor_text,
            "body": body_text,
        }
        if meta.title:
            corpus_parts.append(meta.title)
        if h1_text:
            corpus_parts.append(h1_text)

        for field_name, ftext in field_map.items():
            if not ftext.strip():
                continue
            tokens = _tokenize(ftext, resolved_language)
            if not tokens:
                continue
            weight = _FIELD_WEIGHTS[field_name]
            ngrams = _extract_ngrams(tokens, max_n=3)
            # Cap per-page body repetitions so one noisy page doesn't dominate
            counts = Counter(ngrams)
            for phrase, cnt in counts.items():
                if len(phrase) < 3:
                    continue
                eff_cnt = min(cnt, 5)
                term_freq[phrase] += cnt
                term_score[phrase] += weight * (1.0 + math.log1p(eff_cnt))
                term_pages[phrase].add(page.url)
                term_fields[phrase].add(field_name)
                if field_name in ("title", "h1"):
                    term_primary_pages[phrase].add(page.url)

    # Optional YAKE! boost when installed
    extractor_name = "builtin_statistical"
    if caps["yake"] and corpus_parts:
        yake_items = _extract_with_optional_yake(" . ".join(corpus_parts)[:20000], resolved_language, 80)
        if yake_items:
            extractor_name = "builtin_statistical+yake"
            for kw, boost in yake_items:
                if kw in term_score:
                    term_score[kw] += boost * 5.0

    # Filter out low-signal terms and sort deterministically
    min_score = 3.0 if pages else 0.0
    ranked = [
        (term, score)
        for term, score in term_score.items()
        if score >= min_score and (len(term.split()) >= 2 or term_pages[term])
    ]
    ranked.sort(key=lambda x: (-x[1], -len(term_pages[x[0]]), x[0]))
    top_terms = ranked[: max(10, int(max_keywords))]

    clusters = _cluster_terms([t for t, _ in top_terms])
    max_sc = max((sc for _, sc in top_terms), default=1.0) or 1.0
    now_iso = datetime.now(timezone.utc).isoformat()

    items: list[dict[str, Any]] = []
    for term, score in top_terms:
        norm = _normalize_term(term)
        p_urls = sorted(term_pages[term])
        primary_urls = sorted(term_primary_pages[term])
        # Cannibalization: 2+ distinct pages target the exact same phrase in title/H1
        is_cannibalized = len(primary_urls) >= 2 and len(norm.split()) >= 2
        items.append({
            "term": term,
            "normalized_term": norm,
            "origin": "extracted_content",
            "extractor": extractor_name,
            "source_fields": sorted(term_fields[term]),
            "page_urls": p_urls[:50],
            "page_count": len(p_urls),
            "frequency": int(term_freq[term]),
            "relevance_score": round((score / max_sc) * 100.0, 1),
            "cluster": clusters.get(term, "general"),
            "intent": classify_intent(term),
            "country": resolved_country,
            "language": resolved_language,
            "is_cannibalized": is_cannibalized,
            "metrics": {
                "search_volume": None,
                "keyword_difficulty": None,
                "competition": None,
                "cpc": None,
                "trend": [],
                "source": "none",
                "availability_status": "unavailable",
                "confidence": "none",
                "fetched_at": None,
            },
            "created_at": now_iso,
        })

    # Seed keywords & missing coverage detection
    seed_results: list[dict[str, Any]] = []
    for raw_seed in (seed_keywords or []):
        s_norm = _normalize_term(raw_seed)
        if not s_norm:
            continue
        matched_pages = sorted(term_pages.get(s_norm, set()))
        origin = "seed" if matched_pages else "opportunity_suggested"
        entry = {
            "term": raw_seed.strip(),
            "normalized_term": s_norm,
            "origin": origin,
            "extractor": "user_seed",
            "source_fields": sorted(term_fields.get(s_norm, set())),
            "page_urls": matched_pages[:50],
            "page_count": len(matched_pages),
            "frequency": int(term_freq.get(s_norm, 0)),
            "relevance_score": 100.0 if matched_pages else 0.0,
            "cluster": clusters.get(s_norm, s_norm),
            "intent": classify_intent(s_norm),
            "country": resolved_country,
            "language": resolved_language,
            "is_cannibalized": len(term_primary_pages.get(s_norm, set())) >= 2,
            "metrics": {
                "search_volume": None,
                "keyword_difficulty": None,
                "competition": None,
                "cpc": None,
                "trend": [],
                "source": "none",
                "availability_status": "unavailable",
                "confidence": "none",
                "fetched_at": None,
            },
            "created_at": now_iso,
        }
        seed_results.append(entry)
        items.append(entry)

    if persist:
        with db.transaction() as conn:
            conn.execute(
                "DELETE FROM keywords WHERE audit_run_id = ? AND origin IN ('extracted_content', 'seed', 'opportunity_suggested')",
                (audit_run_id,),
            )
            for item in items:
                cur = conn.execute(
                    """
                    INSERT INTO keywords (
                        audit_run_id, term, normalized_term, origin, extractor,
                        source_fields_json, page_urls_json, page_count, frequency,
                        relevance_score, cluster, intent, country, language,
                        is_cannibalized, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(audit_run_id, normalized_term, origin) DO UPDATE SET
                        extractor=excluded.extractor,
                        source_fields_json=excluded.source_fields_json,
                        page_urls_json=excluded.page_urls_json,
                        page_count=excluded.page_count,
                        frequency=excluded.frequency,
                        relevance_score=excluded.relevance_score,
                        cluster=excluded.cluster,
                        intent=excluded.intent,
                        country=excluded.country,
                        language=excluded.language,
                        is_cannibalized=excluded.is_cannibalized
                    """,
                    (
                        audit_run_id,
                        item["term"],
                        item["normalized_term"],
                        item["origin"],
                        item["extractor"],
                        json.dumps(item["source_fields"], ensure_ascii=False),
                        json.dumps(item["page_urls"], ensure_ascii=False),
                        item["page_count"],
                        item["frequency"],
                        item["relevance_score"],
                        item["cluster"],
                        item["intent"],
                        item["country"],
                        item["language"],
                        1 if item["is_cannibalized"] else 0,
                        item["created_at"],
                    ),
                )
                kw_id = cur.lastrowid
                if kw_id:
                    existing_m = conn.execute(
                        "SELECT id FROM keyword_metrics WHERE keyword_id = ? LIMIT 1",
                        (kw_id,),
                    ).fetchone()
                    if not existing_m:
                        conn.execute(
                            """
                            INSERT INTO keyword_metrics (
                                keyword_id, audit_run_id, search_volume, keyword_difficulty,
                                competition, cpc, trend_json, source, availability_status,
                                confidence, country, language, fetched_at
                            ) VALUES (?, ?, NULL, NULL, NULL, NULL, '[]', 'none', 'unavailable', 'none', ?, ?, ?)
                            """,
                            (kw_id, audit_run_id, item["country"], item["language"], now_iso),
                        )

    return {
        "audit_run_id": audit_run_id,
        "country": resolved_country,
        "language": resolved_language,
        "extractor": extractor_name,
        "capabilities": caps,
        "pages_analyzed": len(pages),
        "total_keywords": len(items),
        "cannibalized_count": sum(1 for i in items if i["is_cannibalized"]),
        "missing_seed_count": sum(1 for s in seed_results if s["page_count"] == 0),
        "intent_distribution": dict(Counter(i["intent"] for i in items)),
        "clusters_count": len({i["cluster"] for i in items}),
        "provenance_note": (
            "Keywords extracted locally from crawled HTML content (not verified Google queries). "
            "External metrics (search volume, KD, CPC, trends) are marked 'unavailable' until "
            "imported from a dataset or supplied by a configured provider."
        ),
        "items": items,
    }


def list_keywords(
    db: DatabaseManager,
    audit_run_id: str,
    *,
    search: str | None = None,
    intent: str | None = None,
    origin: str | None = None,
    cluster: str | None = None,
    cannibalized_only: bool = False,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """Query persisted keywords with latest attached metrics (Phase 06 + 07)."""
    clauses = ["k.audit_run_id = ?"]
    params: list[Any] = [audit_run_id]
    if search and search.strip():
        clauses.append("k.normalized_term LIKE ?")
        params.append(f"%{search.strip().lower()}%")
    if intent and intent.strip() and intent != "all":
        clauses.append("k.intent = ?")
        params.append(intent.strip().lower())
    if origin and origin.strip() and origin != "all":
        clauses.append("k.origin = ?")
        params.append(origin.strip().lower())
    if cluster and cluster.strip() and cluster != "all":
        clauses.append("k.cluster = ?")
        params.append(cluster.strip())
    if cannibalized_only:
        clauses.append("k.is_cannibalized = 1")

    where_sql = " AND ".join(clauses)
    with db.get_connection() as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM keywords k WHERE {where_sql}", params).fetchone()[0])
        rows = conn.execute(
            f"""
            SELECT k.id, k.term, k.normalized_term, k.origin, k.extractor,
                   k.source_fields_json, k.page_urls_json, k.page_count, k.frequency,
                   k.relevance_score, k.cluster, k.intent, k.country, k.language,
                   k.is_cannibalized, k.created_at,
                   m.search_volume, m.keyword_difficulty, m.competition, m.cpc,
                   m.trend_json, m.source, m.availability_status, m.confidence, m.fetched_at
            FROM keywords k
            LEFT JOIN keyword_metrics m ON m.id = (
                SELECT m2.id FROM keyword_metrics m2
                WHERE m2.keyword_id = k.id
                ORDER BY m2.fetched_at DESC, m2.id DESC LIMIT 1
            )
            WHERE {where_sql}
            ORDER BY k.relevance_score DESC, k.page_count DESC, k.term ASC
            LIMIT ? OFFSET ?
            """,
            [*params, max(1, int(limit)), max(0, int(offset))],
        ).fetchall()

    items = []
    for r in rows:
        items.append({
            "id": r[0],
            "term": r[1],
            "normalized_term": r[2],
            "origin": r[3],
            "extractor": r[4],
            "source_fields": json.loads(r[5] or "[]"),
            "page_urls": json.loads(r[6] or "[]"),
            "page_count": r[7],
            "frequency": r[8],
            "relevance_score": r[9],
            "cluster": r[10],
            "intent": r[11],
            "country": r[12],
            "language": r[13],
            "is_cannibalized": bool(r[14]),
            "created_at": r[15],
            "metrics": {
                "search_volume": r[16],
                "keyword_difficulty": r[17],
                "competition": r[18],
                "cpc": r[19],
                "trend": json.loads(r[20] or "[]"),
                "source": r[21] or "none",
                "availability_status": r[22] or "unavailable",
                "confidence": r[23] or "none",
                "fetched_at": r[24],
            },
        })
    return {"audit_run_id": audit_run_id, "total": total, "items": items}


def import_keyword_metrics(
    db: DatabaseManager,
    audit_run_id: str,
    records: list[dict[str, Any]],
    *,
    source: str = "imported_csv",
    country: str | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    """Import externally obtained keyword metrics (Phase 07) with explicit provenance."""
    now_iso = datetime.now(timezone.utc).isoformat()
    imported = 0
    created_keywords = 0
    with db.transaction() as conn:
        for rec in records:
            raw_term = str(rec.get("keyword") or rec.get("term") or "").strip()
            if not raw_term:
                continue
            norm = _normalize_term(raw_term)
            cc = (rec.get("country") or country or None)
            lc = (rec.get("language") or language or None)
            existing = conn.execute(
                "SELECT id FROM keywords WHERE audit_run_id = ? AND normalized_term = ? ORDER BY id ASC LIMIT 1",
                (audit_run_id, norm),
            ).fetchone()
            if existing:
                kw_id = existing[0]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO keywords (
                        audit_run_id, term, normalized_term, origin, extractor,
                        source_fields_json, page_urls_json, page_count, frequency,
                        relevance_score, cluster, intent, country, language,
                        is_cannibalized, created_at
                    ) VALUES (?, ?, ?, 'imported_provider', ?, '[]', '[]', 0, 0, 0.0, 'imported', ?, ?, ?, 0, ?)
                    """,
                    (audit_run_id, raw_term, norm, source, classify_intent(raw_term), cc, lc, now_iso),
                )
                kw_id = cur.lastrowid
                created_keywords += 1

            vol = rec.get("search_volume")
            kd = rec.get("keyword_difficulty")
            comp = rec.get("competition")
            cpc = rec.get("cpc")
            trend = rec.get("trend") or []
            status = str(rec.get("availability_status") or "imported_provider")
            if status not in ("verified_external", "imported_provider", "local_estimate", "unavailable"):
                status = "imported_provider"
            conf = str(rec.get("confidence") or ("high" if status == "verified_external" else "medium"))
            if conf not in ("high", "medium", "low", "none"):
                conf = "medium"

            conn.execute(
                """
                INSERT INTO keyword_metrics (
                    keyword_id, audit_run_id, search_volume, keyword_difficulty,
                    competition, cpc, trend_json, source, availability_status,
                    confidence, country, language, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kw_id,
                    audit_run_id,
                    int(vol) if vol is not None and str(vol).strip() != "" else None,
                    float(kd) if kd is not None and str(kd).strip() != "" else None,
                    float(comp) if comp is not None and str(comp).strip() != "" else None,
                    float(cpc) if cpc is not None and str(cpc).strip() != "" else None,
                    json.dumps(trend, ensure_ascii=False),
                    str(rec.get("source") or source),
                    status,
                    conf,
                    cc,
                    lc,
                    str(rec.get("fetched_at") or now_iso),
                ),
            )
            imported += 1

    return {
        "audit_run_id": audit_run_id,
        "imported_metrics": imported,
        "created_keywords": created_keywords,
        "source": source,
    }


def export_keywords(
    db: DatabaseManager,
    audit_run_id: str,
    fmt: str = "csv",
    output_path: str | Path | None = None,
) -> Path:
    """Export discovered keywords + metrics to CSV, JSON, or XLSX."""
    norm_fmt = (fmt or "csv").strip().lower()
    if norm_fmt not in ("csv", "json", "xlsx"):
        raise ValueError(f"Unsupported keyword export format '{fmt}'. Expected csv, json, or xlsx.")
    data = list_keywords(db, audit_run_id, limit=10000, offset=0)
    out_dir = Path(DEFAULT_EXPORTS_DIR) / "keywords"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = Path(output_path) if output_path else out_dir / f"seo_keywords_{audit_run_id[:8]}_{ts}.{norm_fmt}"
    dest.parent.mkdir(parents=True, exist_ok=True)

    if norm_fmt == "json":
        dest.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return dest

    headers = [
        "term", "origin", "extractor", "intent", "cluster", "relevance_score",
        "page_count", "frequency", "is_cannibalized", "country", "language",
        "search_volume", "keyword_difficulty", "cpc", "metrics_status", "metrics_source",
        "source_fields", "page_urls",
    ]
    rows = [
        [
            it["term"], it["origin"], it["extractor"], it["intent"], it["cluster"],
            it["relevance_score"], it["page_count"], it["frequency"], it["is_cannibalized"],
            it["country"] or "", it["language"] or "",
            it["metrics"]["search_volume"] if it["metrics"]["search_volume"] is not None else "",
            it["metrics"]["keyword_difficulty"] if it["metrics"]["keyword_difficulty"] is not None else "",
            it["metrics"]["cpc"] if it["metrics"]["cpc"] is not None else "",
            it["metrics"]["availability_status"], it["metrics"]["source"],
            "; ".join(it["source_fields"]), "; ".join(it["page_urls"][:10]),
        ]
        for it in data["items"]
    ]

    if norm_fmt == "csv":
        with dest.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(headers)
            w.writerows(rows)
        return dest

    # Pure-Python OpenXML XLSX export (zero external dependencies)
    import zipfile
    from xml.sax.saxutils import escape as _xml_escape

    def _safe_text(val: Any) -> str:
        text = "" if val is None else str(val)
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    def _col_letter(idx: int) -> str:
        s = ""
        n = idx + 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            s = chr(65 + rem) + s
        return s

    def _cell_xml(row_i: int, col_i: int, val: Any) -> str:
        ref = f"{_col_letter(col_i)}{row_i}"
        if isinstance(val, bool):
            return f'<c r="{ref}" t="inlineStr"><is><t>{ "TRUE" if val else "FALSE" }</t></is></c>'
        if isinstance(val, (int, float)):
            return f'<c r="{ref}"><v>{val}</v></c>'
        safe = _xml_escape(_safe_text(val))
        return f'<c r="{ref}" t="inlineStr"><is><t>{safe}</t></is></c>'

    sheet_rows = [
        '<row r="1">' + "".join(_cell_xml(1, ci, h) for ci, h in enumerate(headers)) + "</row>"
    ]
    for ri, rvals in enumerate(rows, start=2):
        sheet_rows.append(
            f'<row r="{ri}">' + "".join(_cell_xml(ri, ci, v) for ci, v in enumerate(rvals)) + "</row>"
        )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(sheet_rows) + "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Keywords" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return dest
