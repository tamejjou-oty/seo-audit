"""Multilingual local-first Page-Level Keyword & Content Intelligence (en, fr, ar).

Capabilities:
- Language detection at page and section level (English, French, Modern Standard Arabic,
  and mixed-language pages with per-language share ratios).
- Unicode NFC normalization and Arabic-aware normalization (strips tashkeel/diacritics
  and tatweel ONLY for comparison keys while preserving original surface forms).
- Language-specific stopwords (en, fr, ar) and common web boilerplate filtering
  (cookie banners, navigation, footers, legal notices).
- Separate analysis of title, meta description, H1, H2/H3, body content, image alt text,
  anchor text, URL slug, and structured data text.
- Accurate frequency, normalized density (%), HTML prominence score, first occurrence,
  supporting evidence snippet, extraction method, and confidence indicator.

Zero mandatory paid APIs, cloud services, or GPU models.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from engine.storage.repositories import (
    LinkRepository,
    PageRepository,
    PageSeoMetadataRepository,
)

if TYPE_CHECKING:
    from engine.storage.database import DatabaseManager

# Arabic diacritics (tashkeel) and tatweel (kashida)
_AR_DIACRITICS_RE = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u0640]+")
_AR_WORD_RE = re.compile(r"[\u0600-\u06FF]{2,}")
_LATIN_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,}")

# Language-specific stopwords
STOPWORDS_BY_LANG: dict[str, frozenset[str]] = {
    "en": frozenset({
        "the", "and", "for", "that", "this", "with", "you", "are", "not", "from",
        "your", "have", "can", "will", "more", "about", "all", "our", "their",
        "they", "them", "been", "were", "was", "has", "had", "into", "over",
        "also", "but", "what", "when", "where", "which", "who", "why", "how",
        "its", "his", "her", "out", "use", "any", "each", "other", "than", "then",
        "there", "here", "such", "only", "just", "some", "may", "should", "would",
        "could", "one", "two", "new", "get", "page", "site", "home", "click",
        "read", "view", "learn", "menu", "skip", "content", "privacy", "policy",
        "terms", "conditions", "copyright", "rights", "reserved", "cookies", "cookie",
    }),
    "fr": frozenset({
        "les", "des", "une", "pour", "par", "dans", "sur", "avec", "sans", "sous",
        "chez", "vers", "est", "sont", "aux", "cet", "cette", "ces", "qui", "que",
        "quoi", "dont", "pas", "plus", "moins", "nous", "vous", "ils", "elles",
        "elle", "son", "ses", "nos", "vos", "leur", "leurs", "notre", "votre",
        "tout", "tous", "toute", "toutes", "bien", "comme", "mais", "donc", "car",
        "etre", "être", "avoir", "faire", "accueil", "site", "voir", "lire",
        "savoir", "menu", "politique", "confidentialite", "confidentialité",
        "mentions", "legales", "légales", "droits", "reserves", "réservés",
        "cookies", "cookie", "accepter", "refuser", "connexion", "panier",
    }),
    "ar": frozenset({
        "في", "من", "الى", "إلى", "على", "عن", "مع", "هذا", "هذه", "ذلك", "تلك",
        "التي", "الذي", "الذين", "ما", "ماذا", "كيف", "اين", "أين", "متى", "لماذا",
        "هل", "لا", "نعم", "او", "أو", "ثم", "بل", "لكن", "ان", "إن", "ان", "أن",
        "كان", "كانت", "يكون", "هو", "هي", "هم", "نحن", "انت", "أنت", "انتم", "أنتم",
        "كل", "بعض", "غير", "بعد", "قبل", "عند", "بين", "حول", "حتى", "قد", "لم", "لن",
        "كما", "ايضا", "أيضا", "اكثر", "أكثر", "اقل", "أقل", "تم", "يتم", "ضمن",
        "سياسة", "الخصوصية", "الشروط", "الاحكام", "الأحكام", "جميع", "الحقوق", "محفوظة",
        "الرئيسية", "القائمة", "ملفات", "الارتباط",
    }),
}

_FRENCH_MARKERS = frozenset({
    "les", "des", "une", "pour", "dans", "avec", "sur", "vous", "nous", "est",
    "sont", "cette", "plus", "notre", "votre", "sans", "chez", "être", "avoir",
    "au", "aux", "du", "et", "par", "qui", "que",
})
_ENGLISH_MARKERS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "your", "are", "have",
    "our", "their", "will", "about", "what", "when", "which", "you", "not",
})

_BOILERPLATE_PHRASES = (
    "all rights reserved",
    "tous droits réservés",
    "tous droits reserves",
    "جميع الحقوق محفوظة",
    "accept all cookies",
    "accepter les cookies",
    "privacy policy",
    "politique de confidentialité",
    "mentions légales",
    "skip to content",
    "سياسة الخصوصية",
)

_PROMINENCE_WEIGHTS: dict[str, float] = {
    "title": 5.0,
    "h1": 4.2,
    "url_slug": 3.0,
    "meta_description": 2.6,
    "h2": 2.3,
    "h3": 1.8,
    "anchor": 1.6,
    "image_alt": 1.4,
    "structured_data": 1.3,
    "body": 1.0,
}


def normalize_for_match(text: str, lang: str | None = None) -> str:
    """Normalize text for comparison while preserving semantic distinctions.

    - Unicode NFC normalization.
    - Strips Arabic tashkeel (diacritics) and tatweel ONLY in the match key.
    - Normalizes Arabic alef variants (أ/إ/آ -> ا) and alef maqsura (ى -> ي).
    - Lowercases Latin text and strips accents for French/English match keys.
    """
    nfc = unicodedata.normalize("NFC", text or "").strip()
    if not nfc:
        return ""
    # Strip Arabic diacritics & tatweel
    s = _AR_DIACRITICS_RE.sub("", nfc)
    # Normalize Arabic alef/maqsura variants ONLY when Arabic characters present
    if _AR_WORD_RE.search(s) or (lang or "").startswith("ar"):
        s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")
    # Fold Latin accents for matching key
    out_chars: list[str] = []
    for ch in s.lower():
        if "\u0600" <= ch <= "\u06FF":
            out_chars.append(ch)
        else:
            decomp = unicodedata.normalize("NFD", ch)
            out_chars.extend(c for c in decomp if unicodedata.category(c) != "Mn")
    return " ".join("".join(out_chars).split())


def detect_languages(text: str) -> dict[str, Any]:
    """Detect English, French, Arabic, or mixed language ratios from actual text."""
    clean = unicodedata.normalize("NFC", text or "")
    ar_tokens = _AR_WORD_RE.findall(clean)
    latin_tokens = [t.lower() for t in _LATIN_WORD_RE.findall(clean)]

    ar_count = len(ar_tokens)
    fr_score = sum(1 for t in latin_tokens if t in _FRENCH_MARKERS or any(c in "éèêëàâùûôîïç" for c in t))
    en_score = sum(1 for t in latin_tokens if t in _ENGLISH_MARKERS)

    # Distribute Latin count conservatively between fr/en
    latin_count = len(latin_tokens)
    if latin_count > 0:
        if fr_score > 0 and en_score > 0:
            total_m = fr_score + en_score
            fr_est = round(latin_count * (fr_score / total_m))
            en_est = latin_count - fr_est
        elif fr_score > 0:
            fr_est, en_est = latin_count, 0
        elif en_score > 0:
            fr_est, en_est = 0, latin_count
        else:
            fr_est, en_est = 0, latin_count
    else:
        fr_est = en_est = 0

    total = ar_count + fr_est + en_est
    if total == 0:
        return {"primary": "unknown", "is_mixed": False, "ratios": {"ar": 0.0, "fr": 0.0, "en": 0.0}}

    ratios = {
        "ar": round(ar_count / total, 3),
        "fr": round(fr_est / total, 3),
        "en": round(en_est / total, 3),
    }
    present = [lang for lang, ratio in ratios.items() if ratio >= 0.15]
    is_mixed = len(present) >= 2
    primary = max(ratios.items(), key=lambda kv: kv[1])[0]
    return {
        "primary": primary,
        "is_mixed": is_mixed,
        "detected_languages": sorted(present) if present else [primary],
        "ratios": ratios,
    }


def _strip_boilerplate(text: str) -> str:
    low = (text or "").lower()
    cleaned_lines: list[str] = []
    for line in (text or "").splitlines():
        line_low = line.strip().lower()
        if not line_low:
            continue
        if any(bp in line_low for bp in _BOILERPLATE_PHRASES):
            continue
        cleaned_lines.append(line)
    if cleaned_lines:
        return "\n".join(cleaned_lines)
    # Single-line text fallback: remove boilerplate substrings directly
    res = text or ""
    for bp in _BOILERPLATE_PHRASES:
        if bp in low:
            res = re.sub(re.escape(bp), " ", res, flags=re.IGNORECASE)
    return res


def _tokenize_preserve_original(text: str, lang: str) -> list[tuple[str, str]]:
    """Return list of (original_surface, match_key) excluding stopwords."""
    cleaned = _strip_boilerplate(unicodedata.normalize("NFC", text or ""))
    stops = STOPWORDS_BY_LANG.get(lang, STOPWORDS_BY_LANG["en"])
    stops_norm = {normalize_for_match(w, lang) for w in stops}

    # Preserve order across mixed scripts
    token_re = re.compile(r"[\u0600-\u06FF]{2,}|[A-Za-zÀ-ÖØ-öø-ÿ]{2,}")
    result: list[tuple[str, str]] = []
    for m in token_re.finditer(cleaned):
        surface = m.group(0)
        is_ar = bool(_AR_WORD_RE.fullmatch(surface))
        eff_lang = "ar" if is_ar else lang
        norm = normalize_for_match(surface, eff_lang)
        eff_stops = {normalize_for_match(w, "ar") for w in STOPWORDS_BY_LANG["ar"]} if is_ar else stops_norm
        if len(norm) < 2 or norm in eff_stops:
            continue
        result.append((surface, norm))
    return result


def extract_page_keywords(
    db: DatabaseManager,
    audit_run_id: str,
    page_id: int,
    *,
    max_keywords: int = 60,
) -> dict[str, Any]:
    """Extract multilingual keywords with density, prominence, and evidence for ONE page."""
    pages = {p.id: p for p in PageRepository(db).list_pages(audit_run_id) if p.id is not None}
    page = pages.get(page_id)
    if page is None:
        raise ValueError(f"Page {page_id} not found in audit run '{audit_run_id}'.")

    meta = PageSeoMetadataRepository(db).get_metadata_by_page_id(page_id)
    if meta is None:
        return {
            "audit_run_id": audit_run_id,
            "page_id": page_id,
            "url": page.url,
            "language_analysis": {"primary": "unknown", "is_mixed": False, "ratios": {"ar": 0.0, "fr": 0.0, "en": 0.0}},
            "total_body_tokens": 0,
            "keywords": [],
            "note": "No extracted HTML metadata available for this page.",
        }

    links = LinkRepository(db).get_links_for_audit(audit_run_id)
    anchors = " ".join(
        lk.anchor_text.strip()
        for lk in links
        if lk.is_internal and (lk.target_page_id == page_id or lk.url == page.url) and lk.anchor_text
    )
    headings = meta.headings or []
    h1_text = " ".join(str(h.get("text", "")) for h in headings if isinstance(h, dict) and h.get("level") == 1)
    h2_text = " ".join(str(h.get("text", "")) for h in headings if isinstance(h, dict) and h.get("level") == 2)
    h3_text = " ".join(str(h.get("text", "")) for h in headings if isinstance(h, dict) and h.get("level") == 3)
    alt_text = " ".join(
        str(img.get("alt", "")) for img in (meta.images or []) if isinstance(img, dict) and img.get("alt")
    )
    sd_text = ""
    if meta.structured_data:
        parts = []
        for sd in meta.structured_data:
            if isinstance(sd, dict):
                for k in ("name", "headline", "description"):
                    if sd.get(k):
                        parts.append(str(sd[k]))
        sd_text = " ".join(parts)

    url_slug = urlparse(page.url).path.replace("/", " ").replace("-", " ").replace("_", " ")
    body_text = (meta.text_content or meta.text_sample or "")[:12000]

    combined_for_lang = " ".join(p for p in [meta.title or "", h1_text, meta.meta_description or "", body_text[:3000]] if p)
    lang_info = detect_languages(combined_for_lang)
    primary_lang = lang_info["primary"] if lang_info["primary"] != "unknown" else "en"

    sections: dict[str, str] = {
        "title": meta.title or "",
        "h1": h1_text,
        "url_slug": url_slug,
        "meta_description": meta.meta_description or "",
        "h2": h2_text,
        "h3": h3_text,
        "anchor": anchors,
        "image_alt": alt_text,
        "structured_data": sd_text,
        "body": body_text,
    }

    surface_by_key: dict[str, str] = {}
    freq_by_key: Counter[str] = Counter()
    body_freq_by_key: Counter[str] = Counter()
    prominence_by_key: Counter[str] = Counter()
    fields_by_key: dict[str, list[str]] = defaultdict(list)
    first_occ_by_key: dict[str, str] = {}
    evidence_by_key: dict[str, str] = {}
    lang_by_key: dict[str, str] = {}
    total_body_tokens = 0

    order = ["title", "h1", "url_slug", "meta_description", "h2", "h3", "anchor", "image_alt", "structured_data", "body"]
    for field_name in order:
        raw_text = sections[field_name]
        if not raw_text.strip():
            continue
        toks = _tokenize_preserve_original(raw_text, primary_lang)
        if field_name == "body":
            total_body_tokens = len(toks)
        if not toks:
            continue
        weight = _PROMINENCE_WEIGHTS[field_name]
        # 1-grams, 2-grams, 3-grams keeping exact original surface form
        for n in (1, 2, 3):
            for i in range(len(toks) - n + 1):
                chunk = toks[i : i + n]
                # Avoid crossing scripts inside a single bigram/trigram for clean phrases
                scripts = {bool(_AR_WORD_RE.fullmatch(s)) for s, _ in chunk}
                if len(scripts) > 1:
                    continue
                key = " ".join(k for _, k in chunk)
                if len(key) < 3:
                    continue
                surface = " ".join(s for s, _ in chunk)
                surface_by_key.setdefault(key, surface)
                freq_by_key[key] += 1
                if field_name == "body":
                    body_freq_by_key[key] += 1
                prominence_by_key[key] += weight * (1.0 + 0.15 * (n - 1))
                if field_name not in fields_by_key[key]:
                    fields_by_key[key].append(field_name)
                if key not in first_occ_by_key:
                    first_occ_by_key[key] = field_name
                    evidence_by_key[key] = raw_text.strip()[:140]
                if key not in lang_by_key:
                    lang_by_key[key] = "ar" if next(iter(scripts)) else primary_lang

    ranked = sorted(
        freq_by_key.keys(),
        key=lambda k: (-prominence_by_key[k], -freq_by_key[k], k),
    )[: max(1, int(max_keywords))]

    max_prom = max((prominence_by_key[k] for k in ranked), default=1.0) or 1.0
    keywords: list[dict[str, Any]] = []
    for key in ranked:
        freq = int(freq_by_key[key])
        b_freq = int(body_freq_by_key[key])
        n_words = len(key.split())
        density_pct = (
            round((b_freq * n_words / max(1, total_body_tokens)) * 100.0, 2)
            if total_body_tokens > 0
            else 0.0
        )
        prom_norm = round((prominence_by_key[key] / max_prom) * 100.0, 1)
        fields = fields_by_key[key]
        confidence = "high" if len(fields) >= 2 or "title" in fields or "h1" in fields else "medium"
        keywords.append({
            "keyword": surface_by_key[key],
            "normalized_key": key,
            "page_url": page.url,
            "language": lang_by_key.get(key, primary_lang),
            "frequency": freq,
            "body_frequency": b_freq,
            "density_percent": density_pct,
            "prominence_score": prom_norm,
            "locations": fields,
            "first_occurrence": first_occ_by_key.get(key, "body"),
            "evidence": evidence_by_key.get(key, ""),
            "extraction_method": "deterministic_local_multilingual",
            "confidence": confidence,
        })

    return {
        "audit_run_id": audit_run_id,
        "page_id": page_id,
        "url": page.url,
        "language_analysis": lang_info,
        "total_body_tokens": total_body_tokens,
        "keywords_count": len(keywords),
        "keywords": keywords,
        "note": (
            "Extracted locally with zero external APIs. Frequency and density measure "
            "on-page occurrence only — NOT Google search demand."
        ),
    }


def cluster_keywords_by_language(
    keyword_items: list[dict[str, Any]],
    *,
    similarity_threshold: float = 0.58,
) -> dict[str, Any]:
    """Group keywords into separate topic clusters per language (en, fr, ar).

    Never merges different language spaces into one undifferentiated cluster.
    Distinguishes exact normalized matches from fuzzy/token similarity.
    """
    from difflib import SequenceMatcher

    by_lang: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in keyword_items:
        lang = str(it.get("language") or "en").lower()[:2]
        if lang not in ("en", "fr", "ar"):
            lang = "other"
        by_lang[lang].append(it)

    clusters_out: list[dict[str, Any]] = []
    for lang, items in sorted(by_lang.items()):
        lang_clusters: list[dict[str, Any]] = []
        for it in items:
            raw_kw = str(it.get("keyword") or it.get("term") or "").strip()
            if not raw_kw:
                continue
            norm = normalize_for_match(raw_kw, lang)
            norm_tokens = set(norm.split())
            best_idx = -1
            best_sim = 0.0
            match_type = "exact"
            for idx, cl in enumerate(lang_clusters):
                rep_norm = cl["_rep_norm"]
                if norm == rep_norm:
                    best_idx, best_sim, match_type = idx, 1.0, "exact"
                    break
                rep_tokens = set(rep_norm.split())
                jacc = len(norm_tokens & rep_tokens) / max(1, len(norm_tokens | rep_tokens))
                seq = SequenceMatcher(None, norm, rep_norm).ratio()
                sim = max(jacc, seq)
                if sim > best_sim:
                    best_sim = sim
                    best_idx = idx
                    match_type = "token_similarity" if jacc >= seq else "fuzzy_similarity"

            if best_idx >= 0 and best_sim >= similarity_threshold:
                cl = lang_clusters[best_idx]
                cl["members"].append(raw_kw)
                cl["match_types"].add(match_type)
                url = it.get("page_url")
                if url:
                    cl["source_pages"].add(str(url))
            else:
                src_pages = {str(it["page_url"])} if it.get("page_url") else set()
                lang_clusters.append({
                    "language": lang,
                    "representative": raw_kw,
                    "_rep_norm": norm,
                    "members": [raw_kw],
                    "match_types": {"representative"},
                    "source_pages": src_pages,
                })

        for cl in lang_clusters:
            clusters_out.append({
                "language": cl["language"],
                "representative": cl["representative"],
                "size": len(cl["members"]),
                "members": cl["members"],
                "match_types": sorted(cl["match_types"]),
                "source_pages": sorted(cl["source_pages"]),
            })

    return {
        "total_clusters": len(clusters_out),
        "languages": sorted(by_lang.keys()),
        "clusters": sorted(clusters_out, key=lambda c: (-c["size"], c["language"], c["representative"])),
    }
