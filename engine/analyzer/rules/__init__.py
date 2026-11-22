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
    OversizedHtmlRule,
    TitleDuplicateRule,
    TitleEmptyRule,
    TitleLengthRule,
)
from engine.analyzer.rules.http import SlowResponseRule
from engine.analyzer.rules.images import (
    ImageEmptyAltRule,
    ImageMissingAltRule,
    InsecureImageRule,
)
from engine.analyzer.rules.indexability import (
    CanonicalConflictingRule,
    CanonicalInvalidRule,
    CanonicalMissingRule,
    CanonicalMultipleRule,
    MetaDescriptionMissingRule,
    NoindexDirectiveRule,
    TitleMissingRule,
    XRobotsTagNoindexRule,
)
from engine.analyzer.rules.links_http import (
    BrokenInternalLinkRule,
    HttpErrorStatusRule,
    InsecureInternalLinkRule,
    InternalLinkRedirectRule,
    RedirectChainRule,
)

ALL_RULES: Final[tuple[BaseRule, ...]] = (
    # Indexability
    TitleMissingRule(),
    MetaDescriptionMissingRule(),
    NoindexDirectiveRule(),
    XRobotsTagNoindexRule(),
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
    OversizedHtmlRule(),
    # Images
    ImageMissingAltRule(),
    ImageEmptyAltRule(),
    InsecureImageRule(),
    # Links & HTTP
    BrokenInternalLinkRule(),
    InternalLinkRedirectRule(),
    InsecureInternalLinkRule(),
    RedirectChainRule(),
    HttpErrorStatusRule(),
    SlowResponseRule(),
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
    "InsecureImageRule",
    "InsecureInternalLinkRule",
    "InternalLinkRedirectRule",
    "LanguageMissingRule",
    "MetaDescriptionDuplicateRule",
    "MetaDescriptionLengthRule",
    "MetaDescriptionMissingRule",
    "NoindexDirectiveRule",
    "OversizedHtmlRule",
    "RedirectChainRule",
    "SlowResponseRule",
    "TitleDuplicateRule",
    "TitleEmptyRule",
    "TitleLengthRule",
    "TitleMissingRule",
    "XRobotsTagNoindexRule",
]
