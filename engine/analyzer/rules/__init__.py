"""Technical SEO analysis rules collection.

Exports all built-in rules and the ALL_RULES default list.
"""

from __future__ import annotations

from typing import Final

from engine.analyzer.base import BaseRule
from engine.analyzer.rules.content import (
    H1MissingRule,
    H1MultipleRule,
    LanguageMissingRule,
    MetaDescriptionDuplicateRule,
    MetaDescriptionLengthRule,
    TitleDuplicateRule,
    TitleEmptyRule,
    TitleLengthRule,
)
from engine.analyzer.rules.images import (
    ImageEmptyAltRule,
    ImageMissingAltRule,
)
from engine.analyzer.rules.indexability import (
    CanonicalConflictingRule,
    CanonicalInvalidRule,
    CanonicalMissingRule,
    CanonicalMultipleRule,
    MetaDescriptionMissingRule,
    NoindexDirectiveRule,
    TitleMissingRule,
)
from engine.analyzer.rules.links_http import (
    BrokenInternalLinkRule,
    HttpErrorStatusRule,
    InternalLinkRedirectRule,
    RedirectChainRule,
)

ALL_RULES: Final[tuple[BaseRule, ...]] = (
    # Indexability
    TitleMissingRule(),
    MetaDescriptionMissingRule(),
    NoindexDirectiveRule(),
    CanonicalMissingRule(),
    CanonicalMultipleRule(),
    CanonicalInvalidRule(),
    CanonicalConflictingRule(),
    # Content & Headings
    H1MissingRule(),
    H1MultipleRule(),
    TitleEmptyRule(),
    TitleDuplicateRule(),
    MetaDescriptionDuplicateRule(),
    TitleLengthRule(),
    MetaDescriptionLengthRule(),
    LanguageMissingRule(),
    # Images
    ImageMissingAltRule(),
    ImageEmptyAltRule(),
    # Links & HTTP
    BrokenInternalLinkRule(),
    InternalLinkRedirectRule(),
    RedirectChainRule(),
    HttpErrorStatusRule(),
)

__all__ = [
    "ALL_RULES",
    "BaseRule",
    "BrokenInternalLinkRule",
    "CanonicalConflictingRule",
    "CanonicalInvalidRule",
    "CanonicalMissingRule",
    "CanonicalMultipleRule",
    "H1MissingRule",
    "H1MultipleRule",
    "HttpErrorStatusRule",
    "ImageEmptyAltRule",
    "ImageMissingAltRule",
    "InternalLinkRedirectRule",
    "LanguageMissingRule",
    "MetaDescriptionDuplicateRule",
    "MetaDescriptionLengthRule",
    "MetaDescriptionMissingRule",
    "NoindexDirectiveRule",
    "RedirectChainRule",
    "TitleDuplicateRule",
    "TitleEmptyRule",
    "TitleLengthRule",
    "TitleMissingRule",
]
