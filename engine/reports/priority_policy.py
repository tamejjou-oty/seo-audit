"""Canonical Severity & Priority Mapping shared by Developer & Client PDFs.

Ensures a finding never receives conflicting priorities between the Developer
Technical Report and the Client SEO Report (e.g. ``aria_reference_missing_id``).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PrioritySpec:
    dev_priority: str  # P0, P1, P2, P3
    client_label: str  # Priority 1, Priority 2, Priority 3, Optional
    impact_basis: str  # "indexing_blocker" | "accessibility_usability" | "on_page_heuristic" | "optional_observation"


# Explicit overrides for accurate impact classification (Defect #3, #5, #6)
_RULE_OVERRIDES: dict[str, PrioritySpec] = {
    "aria_reference_missing_id": PrioritySpec("P2", "Priority 2", "accessibility_usability"),
    "form_field_without_label": PrioritySpec("P1", "Priority 1", "accessibility_usability"),
    "link_without_accessible_name": PrioritySpec("P2", "Priority 2", "accessibility_usability"),
    "title_too_long": PrioritySpec("P2", "Priority 2", "on_page_heuristic"),
    "title_too_short": PrioritySpec("P2", "Priority 2", "on_page_heuristic"),
    "meta_description_too_long": PrioritySpec("P2", "Priority 2", "on_page_heuristic"),
    "meta_description_too_short": PrioritySpec("P2", "Priority 2", "on_page_heuristic"),
    "thin_content": PrioritySpec("P2", "Priority 2", "on_page_heuristic"),
    "noindex_directive": PrioritySpec("P1", "Priority 1", "indexing_blocker"),
    "x_robots_tag_noindex": PrioritySpec("P1", "Priority 1", "indexing_blocker"),
    "broken_internal_link": PrioritySpec("P0", "Priority 1", "indexing_blocker"),
    "http_error_status": PrioritySpec("P0", "Priority 1", "indexing_blocker"),
    "canonical_points_to_error": PrioritySpec("P0", "Priority 1", "indexing_blocker"),
    "canonical_points_to_noindex": PrioritySpec("P1", "Priority 1", "indexing_blocker"),
}

_HEURISTIC_NOTES: dict[str, str] = {
    "title_too_long": "Guideline/heuristic (~60 chars display width), not a universal Google ranking penalty.",
    "title_too_short": "Guideline/heuristic (~30 chars minimum), evaluate contextually per page intent.",
    "meta_description_too_long": "Guideline/heuristic (~155–160 chars snippet width), not a ranking penalty.",
    "meta_description_too_short": "Guideline/heuristic (~70 chars minimum), evaluate contextually.",
    "thin_content": "Heuristic (<200 words), not an automatic penalty — utility/contact/login pages may legitimately be short.",
    "aria_reference_missing_id": "Accessibility/usability observation (WCAG); not a direct search indexing blocker.",
    "form_field_without_label": "Accessibility/usability issue (WCAG 4.1.2/1.3.1); not a direct search indexing blocker.",
    "link_without_accessible_name": "Accessibility/usability observation; not a direct search indexing blocker.",
}


def get_canonical_priority(code: str, severity: str) -> PrioritySpec:
    """Return consistent priority & impact basis for both Developer and Client PDFs."""
    clean_code = (code or "").strip().lower()
    if clean_code in _RULE_OVERRIDES:
        return _RULE_OVERRIDES[clean_code]
    sev = (severity or "").strip().lower()
    if "critical" in sev:
        return PrioritySpec("P0", "Priority 1", "indexing_blocker")
    if "warning" in sev:
        return PrioritySpec("P2", "Priority 2", "on_page_heuristic")
    return PrioritySpec("P3", "Optional", "optional_observation")


def get_heuristic_note(code: str) -> str:
    """Return honest guideline/evidence caveat for a rule code, if applicable."""
    return _HEURISTIC_NOTES.get((code or "").strip().lower(), "")
