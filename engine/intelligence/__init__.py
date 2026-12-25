"""SEO Intelligence Engine (Phases 06-14) for SEO TOP AUDIT.

Provides local-first, zero-mandatory-API-key modules with optional adapters for
mature open-source libraries (YAKE, KeyBERT, RapidFuzz, Trafilatura, Textstat,
and local Ollama). Never fabricates external SEO metrics, rankings, or backlinks.
"""

from engine.intelligence.backlinks_strategy_content import (
    analyze_backlinks,
    build_seo_strategy,
    check_ollama_status,
    import_backlinks,
    optimize_page_content,
    suggest_with_ollama,
)
from engine.intelligence.keywords import (
    detect_extractor_capabilities,
    discover_keywords,
    export_keywords,
    import_keyword_metrics,
    list_keywords,
)
from engine.intelligence.multilingual import (
    cluster_keywords_by_language,
    detect_languages,
    extract_page_keywords,
    normalize_for_match,
)
from engine.intelligence.serp_visibility import (
    add_competitor,
    analyze_competitors,
    analyze_keyword_gap,
    analyze_serp,
    compute_organic_visibility,
    import_serp_snapshots,
    list_competitors,
)

__all__ = [
    "add_competitor",
    "analyze_backlinks",
    "analyze_competitors",
    "analyze_keyword_gap",
    "analyze_serp",
    "build_seo_strategy",
    "check_ollama_status",
    "cluster_keywords_by_language",
    "compute_organic_visibility",
    "detect_extractor_capabilities",
    "detect_languages",
    "discover_keywords",
    "export_keywords",
    "extract_page_keywords",
    "import_backlinks",
    "import_keyword_metrics",
    "import_serp_snapshots",
    "list_competitors",
    "list_keywords",
    "normalize_for_match",
    "optimize_page_content",
    "suggest_with_ollama",
]
