"""Technical SEO analysis rules collection.

Exports all built-in rules and the ALL_RULES default list.
"""

from __future__ import annotations

from typing import Final

from engine.analyzer.base import BaseRule
from engine.analyzer.rules.content import (
    CharsetMissingRule,
    DuplicateH1Rule,
    H1MissingRule,
    H1MultipleRule,
    H2MissingRule,
    HeadingHierarchyRule,
    LanguageMissingRule,
    MetaDescriptionDuplicateRule,
    MetaDescriptionLengthRule,
    OversizedHtmlRule,
    ThinContentRule,
    TitleDuplicateRule,
    TitleEmptyRule,
    TitleLengthRule,
    TitleSameAsH1Rule,
    ViewportMissingRule,
)
from engine.analyzer.rules.http import SlowResponseRule
from engine.analyzer.rules.images import (
    ImageEmptyAltRule,
    ImageMissingAltRule,
    ImageMissingDimensionsRule,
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
    UrlContainsUnderscoresRule,
    UrlContainsUppercaseRule,
    UrlTooLongRule,
    XRobotsTagNoindexRule,
)
from engine.analyzer.rules.links_http import (
    BrokenInternalLinkRule,
    EmptyAnchorTextRule,
    HttpErrorStatusRule,
    InsecureInternalLinkRule,
    InternalLinkRedirectRule,
    NofollowInternalLinkRule,
    OrphanPageRule,
    RedirectChainRule,
    TemporaryRedirectRule,
)
from engine.analyzer.rules.security import (
    MixedContentRule,
    SecurityHeadersRule,
)
from engine.analyzer.rules.social import (
    OpenGraphMissingRule,
    TwitterCardMissingRule,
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
    UrlTooLongRule(),
    UrlContainsUppercaseRule(),
    UrlContainsUnderscoresRule(),
    # Content & Headings
    H1MissingRule(),
    H1MultipleRule(),
    TitleSameAsH1Rule(),
    DuplicateH1Rule(),
    H2MissingRule(),
    TitleEmptyRule(),
    TitleDuplicateRule(),
    MetaDescriptionDuplicateRule(),
    TitleLengthRule(),
    MetaDescriptionLengthRule(),
    LanguageMissingRule(),
    OversizedHtmlRule(),
    HeadingHierarchyRule(),
    ThinContentRule(),
    CharsetMissingRule(),
    ViewportMissingRule(),
    # Images
    ImageMissingAltRule(),
    ImageEmptyAltRule(),
    InsecureImageRule(),
    ImageMissingDimensionsRule(),
    # Links & HTTP
    BrokenInternalLinkRule(),
    InternalLinkRedirectRule(),
    InsecureInternalLinkRule(),
    NofollowInternalLinkRule(),
    EmptyAnchorTextRule(),
    OrphanPageRule(),
    RedirectChainRule(),
    HttpErrorStatusRule(),
    SlowResponseRule(),
    TemporaryRedirectRule(),
    # Security
    MixedContentRule(),
    SecurityHeadersRule(),
    # Social
    OpenGraphMissingRule(),
    TwitterCardMissingRule(),
)

__all__ = [
    "ALL_RULES",
    "BaseRule",
    "BrokenInternalLinkRule",
    "CanonicalConflictingRule",
    "CanonicalInvalidRule",
    "CanonicalMissingRule",
    "CanonicalMultipleRule",
    "CharsetMissingRule",
    "DuplicateH1Rule",
    "EmptyAnchorTextRule",
    "H1MissingRule",
    "H1MultipleRule",
    "H2MissingRule",
    "HeadingHierarchyRule",
    "HttpErrorStatusRule",
    "ImageEmptyAltRule",
    "ImageMissingAltRule",
    "ImageMissingDimensionsRule",
    "InsecureImageRule",
    "InsecureInternalLinkRule",
    "InternalLinkRedirectRule",
    "LanguageMissingRule",
    "MetaDescriptionDuplicateRule",
    "MetaDescriptionLengthRule",
    "MetaDescriptionMissingRule",
    "MixedContentRule",
    "NofollowInternalLinkRule",
    "NoindexDirectiveRule",
    "OpenGraphMissingRule",
    "OrphanPageRule",
    "OversizedHtmlRule",
    "RedirectChainRule",
    "SecurityHeadersRule",
    "SlowResponseRule",
    "TemporaryRedirectRule",
    "ThinContentRule",
    "TitleDuplicateRule",
    "TitleEmptyRule",
    "TitleLengthRule",
    "TitleMissingRule",
    "TitleSameAsH1Rule",
    "TwitterCardMissingRule",
    "UrlContainsUnderscoresRule",
    "UrlContainsUppercaseRule",
    "UrlTooLongRule",
    "ViewportMissingRule",
    "XRobotsTagNoindexRule",
]
