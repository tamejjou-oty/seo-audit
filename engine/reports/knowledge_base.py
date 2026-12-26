"""SEO Knowledge Base containing business descriptions, impacts, and repair guidance.

Decouples textual descriptions, client-facing explanations, and technical repair
instructions from PDF layout rendering.
"""

from __future__ import annotations

from typing import Any

# =============================================================================
# Category Descriptions (Client-Facing & Technical)
# =============================================================================

CATEGORY_CLIENT_INFO: dict[str, dict[str, str]] = {
    "indexability": {
        "title": "Search Visibility & Page Access",
        "description": (
            "These checks review whether search engines can find and understand your pages. "
            "Problems in this area may prevent important pages from appearing clearly in "
            "search results."
        ),
    },
    "content": {
        "title": "Page Titles, Summaries & Readability",
        "description": (
            "Clear titles, helpful summaries, and well-organized headings make it easier "
            "for visitors to recognize what each page offers before they click."
        ),
    },
    "images": {
        "title": "Images & Visual Presentation",
        "description": (
            "Well-described, properly sized images make your website more accessible to "
            "visitors using screen readers and help pages look sharper and load smoothly."
        ),
    },
    "links": {
        "title": "Links & Website Navigation",
        "description": (
            "Working links guide visitors smoothly from one page to another without dead "
            "ends or unnecessary detours."
        ),
    },
    "http": {
        "title": "Website Reliability & Page Speed",
        "description": (
            "Reliable, responsive pages give visitors a smoother experience and reduce the "
            "risk of people leaving before a page finishes loading."
        ),
    },
    "security": {
        "title": "Visitor Safety & Trust Observations",
        "description": (
            "Basic website security practices help protect visitors and preserve trust in "
            "modern browsers. Most missing security headers are best-practice observations "
            "rather than direct Google ranking factors."
        ),
    },
    "social": {
        "title": "Social Sharing Appearance",
        "description": (
            "Optional sharing details help your pages display cleaner titles, summaries, "
            "and preview images when someone shares a link on social media."
        ),
    },
    "structured_data": {
        "title": "Enhanced Search Details",
        "description": (
            "Optional structured details can help search engines understand key information "
            "such as products, reviews, or articles, which may qualify pages for enhanced "
            "search displays. Missing these details does not mean a page is broken."
        ),
    },
    "international": {
        "title": "Multiple Languages & Regions",
        "description": (
            "If your website serves different languages or countries, clear language "
            "pointers help search engines show the right version to each visitor."
        ),
    },
    "cms_ecommerce": {
        "title": "Platform & Storefront Structure",
        "description": (
            "These checks review common storefront and content-management patterns such as "
            "pagination, filter addresses, and product page organization."
        ),
    },
    "performance": {
        "title": "Loading Speed & Delivery",
        "description": (
            "These observations look at how efficiently pages are delivered over the network, "
            "including compression, caching headers, and the number of loaded scripts and styles."
        ),
    },
    "ai_search": {
        "title": "AI Search & Readiness (Optional)",
        "description": (
            "These optional, informational checks review emerging AI crawler controls, "
            "llms.txt guidance files, and whether page text is visible without running JavaScript. "
            "They never reduce your website's Health Score."
        ),
    },
    "accessibility": {
        "title": "Accessibility & Usability",
        "description": (
            "These checks detect structural barriers that affect visitors using screen readers "
            "or keyboard navigation, such as unlabeled form fields, broken ARIA references, "
            "and links without descriptive names."
        ),
    },
}


def _clean_client_fallback_name(code: str) -> str:
    """Turn a rule code like 'broken_internal_link' into readable title text."""
    return code.replace("_", " ").strip().title()


ISSUE_CLIENT_KNOWLEDGE: dict[str, dict[str, str]] = {
    "title_missing": {
        "name": "Missing Page Title",
        "what": "Some pages do not have a title that search engines can display in search results.",
        "why": "Without a clear title, search results may show an unhelpful or generic headline, which can make it harder for visitors to tell what the page offers.",
        "action": "Add a clear, unique title describing the main topic or service on each affected page.",
        "kind": "confirmed_issue",
    },
    "title_empty": {
        "name": "Blank Page Title",
        "what": "Some pages have a title field that is completely empty.",
        "why": "A blank title gives search engines and browser tabs nothing meaningful to display to visitors.",
        "action": "Write a concise, descriptive title for every affected page.",
        "kind": "confirmed_issue",
    },
    "title_duplicate": {
        "name": "Repeated Page Titles",
        "what": "Different pages share the same search title.",
        "why": "When multiple pages use the same title, it is harder for visitors and search engines to distinguish what each page offers.",
        "action": "Give each important page a distinct title that clearly describes its specific topic.",
        "kind": "presentation",
    },
    "title_too_short": {
        "name": "Very Short Page Title",
        "what": "Some page titles contain very few words or characters.",
        "why": "A very short title may miss useful context that helps visitors decide whether the page answers their question.",
        "action": "Expand overly brief titles so they clearly summarize the page content.",
        "kind": "presentation",
    },
    "title_too_long": {
        "name": "Long Page Title",
        "what": "Some page titles are longer than what search engines typically show in full.",
        "why": "Very long titles may be cut off in search results, hiding important words from potential visitors.",
        "action": "Trim long titles so the most important message appears near the start.",
        "kind": "presentation",
    },
    "title_length": {
        "name": "Page Title Length Opportunity",
        "what": "Some page titles fall outside the typical display length for search results.",
        "why": "Keeping titles concise and descriptive helps them read cleanly when shown to visitors.",
        "action": "Review and adjust the length of affected page titles for clarity.",
        "kind": "presentation",
    },
    "title_same_as_h1": {
        "name": "Page Title Matches Main Heading",
        "what": "The search title and the main on-page heading use the exact same wording.",
        "why": "This is not an error, though tailoring the search title slightly can sometimes make search results clearer for readers.",
        "action": "Optionally refine the search title to highlight what makes the page useful in search results.",
        "kind": "optional_enhancement",
    },
    "meta_description_missing": {
        "name": "Missing Page Summary",
        "what": "Some pages do not include a short summary intended for search result previews.",
        "why": "A summary is not a direct ranking factor, but it can influence how clearly your page is presented and whether visitors choose to click.",
        "action": "Write a brief, accurate summary for each important page describing what visitors will find there.",
        "kind": "presentation",
    },
    "meta_description_duplicate": {
        "name": "Repeated Page Summaries",
        "what": "Multiple pages reuse the same search preview summary.",
        "why": "Unique summaries help visitors tell similar pages apart in search results. Summaries influence presentation and clicks, not guaranteed rankings.",
        "action": "Customize summaries for distinct pages so each highlights its own value.",
        "kind": "presentation",
    },
    "meta_description_too_short": {
        "name": "Very Short Page Summary",
        "what": "Some page summaries are shorter than a typical search preview.",
        "why": "A brief summary may not give visitors enough information to understand the page before clicking.",
        "action": "Add a bit more helpful context to short summaries on important pages.",
        "kind": "presentation",
    },
    "meta_description_too_long": {
        "name": "Long Page Summary",
        "what": "Some page summaries are longer than what search engines typically display.",
        "why": "Excess text may be shortened in search results, cutting off the key point of the message.",
        "action": "Shorten lengthy summaries so the main takeaway stays visible.",
        "kind": "presentation",
    },
    "meta_description_length": {
        "name": "Page Summary Length Opportunity",
        "what": "Some page summaries are shorter or longer than typical search preview lengths.",
        "why": "Well-sized summaries tend to read more clearly when displayed in search results.",
        "action": "Review summary length on key pages to keep messages clear and concise.",
        "kind": "presentation",
    },
    "h1_missing": {
        "name": "Missing Main Page Heading",
        "what": "Some pages do not have a clear main heading at the top of the content.",
        "why": "Search engines can often still understand a page without one, but a clear main heading helps visitors immediately see what the page is about.",
        "action": "Add one clear main heading that reflects the purpose of each affected page.",
        "kind": "presentation",
    },
    "h1_multiple": {
        "name": "Multiple Main Headings",
        "what": "Some pages contain more than one primary heading.",
        "why": "This does not break the page, though using a single main heading usually makes the structure clearer for readers.",
        "action": "Keep one main heading for the page topic and make secondary titles subheadings.",
        "kind": "presentation",
    },
    "h1_duplicate": {
        "name": "Repeated Main Headings",
        "what": "Different pages use the exact same main heading.",
        "why": "Distinct headings help visitors and search engines tell pages apart more easily.",
        "action": "Tailor main headings so each page clearly identifies its own subject.",
        "kind": "presentation",
    },
    "h2_missing": {
        "name": "No Section Subheadings Found",
        "what": "Some longer pages do not include secondary section headings.",
        "why": "A missing subheading is not automatically an SEO error, but breaking longer text into clear sections makes it much easier for visitors to scan.",
        "action": "Optionally add clear section headings to longer pages to improve readability.",
        "kind": "optional_enhancement",
    },
    "heading_hierarchy_skipped": {
        "name": "Inconsistent Heading Order",
        "what": "Headings on some pages jump over levels (for example, from a main title straight to a small subheading).",
        "why": "Consistent heading order helps visitors and screen readers follow the structure of the page more easily.",
        "action": "Adjust heading levels so sections step down in a clear, logical order.",
        "kind": "presentation",
    },
    "empty_heading": {
        "name": "Blank Heading Found",
        "what": "Some pages contain a heading element with no visible text.",
        "why": "Empty headings add clutter to the page structure for assistive tools and visitors.",
        "action": "Remove blank headings or fill them with meaningful text.",
        "kind": "presentation",
    },
    "thin_content": {
        "name": "Limited Written Content",
        "what": "Some pages contain very little readable text.",
        "why": "Short pages do not automatically receive a penalty, but pages with very little information may not answer visitors' questions well.",
        "action": "Review whether affected pages would benefit from clearer, more helpful information.",
        "kind": "presentation",
    },
    "low_text_ratio": {
        "name": "Low Amount of Visible Text",
        "what": "On some pages, there is very little readable text compared to the overall size of the page.",
        "why": "This is an informational signal rather than an error, especially on visual or interactive pages. Where text is sparse, adding clear copy can help visitors.",
        "action": "Confirm whether affected pages need more descriptive text for visitors.",
        "kind": "optional_enhancement",
    },
    "broken_internal_link": {
        "name": "Broken Link Inside the Website",
        "what": "A link on one of your pages points to another page on the site that failed to load.",
        "why": "Broken links create dead ends for visitors and cause search engines to spend time visiting unavailable addresses.",
        "action": "Update or remove the broken link so visitors are taken to a working page.",
        "kind": "confirmed_issue",
    },
    "http_error_status": {
        "name": "Page Failed to Load",
        "what": "Some website addresses returned an error or could not be reached during the audit.",
        "why": "Unavailable pages frustrate visitors and cannot be displayed properly in search results.",
        "action": "Restore the page, redirect it to the right replacement, or remove links pointing to it.",
        "kind": "confirmed_issue",
    },
    "soft_404": {
        "name": "Missing Page Appearing as Active",
        "what": "A page looks like a 'not found' message to visitors even though the website reports it as loading normally.",
        "why": "Visitors and search engines can become confused when a missing page still appears valid.",
        "action": "Ensure missing pages return a proper 'not found' response or redirect to a relevant live page.",
        "kind": "confirmed_issue",
    },
    "internal_link_to_redirect": {
        "name": "Link Detours Through a Redirect",
        "what": "Some links point to an old address that forwards visitors to a different final page.",
        "why": "The page still loads, but removing unnecessary detours makes navigation slightly cleaner for visitors and search engines.",
        "action": "Update links so they point directly to the final destination page.",
        "kind": "presentation",
    },
    "redirect_chain": {
        "name": "Multiple Forwarding Steps",
        "what": "Some addresses forward visitors through more than one step before reaching the final page.",
        "why": "Extra forwarding steps can slow down loading slightly and make links harder to maintain.",
        "action": "Simplify forwarding rules so old addresses go straight to the final destination in one step.",
        "kind": "presentation",
    },
    "temporary_redirect": {
        "name": "Temporary Page Forwarding",
        "what": "Some addresses use a temporary forwarding setting instead of a permanent one.",
        "why": "If a page has moved permanently, a permanent forward gives search engines a clearer signal about the new address.",
        "action": "Confirm whether the move is permanent; if so, switch the forward to a permanent setting.",
        "kind": "optional_enhancement",
    },
    "orphan_page": {
        "name": "Page Not Linked From Other Pages",
        "what": "Some pages were discovered without normal navigation links pointing to them from the rest of the site.",
        "why": "Pages that are not linked inside the site are harder for visitors and search engines to find.",
        "action": "Add relevant links from menus or related pages if visitors should be able to find these pages.",
        "kind": "presentation",
    },
    "deep_click_depth": {
        "name": "Page Requires Many Clicks to Reach",
        "what": "Some pages sit many clicks away from the homepage.",
        "why": "Important pages buried deep in a site can be harder for visitors to discover.",
        "action": "Consider linking key pages closer to main navigation or category pages.",
        "kind": "optional_enhancement",
    },
    "empty_anchor_text": {
        "name": "Link Without Descriptive Text",
        "what": "Some links have no visible text explaining where they lead.",
        "why": "Links without clear labels make navigation harder for visitors and people using assistive tools.",
        "action": "Add short, meaningful wording describing the destination page.",
        "kind": "presentation",
    },
    "generic_anchor_text": {
        "name": "Vague Link Wording",
        "what": "Some links use generic phrases such as 'click here' or 'read more'.",
        "why": "Descriptive link wording helps visitors immediately know what they will see on the next page.",
        "action": "Replace generic phrases with brief text naming the destination topic.",
        "kind": "optional_enhancement",
    },
    "internal_link_nofollow": {
        "name": "Internal Link Marked Not to Follow",
        "what": "Some links to your own pages tell search engines not to follow them.",
        "why": "Usually internal links should remain open to follow so search engines can navigate your site smoothly.",
        "action": "Review whether those links intentionally restrict following and remove the restriction if not needed.",
        "kind": "optional_enhancement",
    },
    "insecure_internal_link": {
        "name": "Internal Link Using Unsecured Address",
        "what": "Some links on a secure site still point to the unsecured version of an internal address.",
        "why": "Pointing directly to the secure address avoids an extra forwarding step and keeps browsing consistent.",
        "action": "Update those links to use the secure version of the address.",
        "kind": "presentation",
    },
    "canonical_missing": {
        "name": "Preferred Page Address Not Specified",
        "what": "Some pages do not specify which version of their address is the preferred one.",
        "why": "This is often harmless when a site has no duplicate addresses, but setting a preferred address helps avoid confusion if copies exist.",
        "action": "Optionally define the preferred address for important pages.",
        "kind": "optional_enhancement",
    },
    "canonical_multiple": {
        "name": "Conflicting Preferred Addresses",
        "what": "A page declares more than one preferred address at the same time.",
        "why": "Mixed signals make it harder for search engines to know which page version should appear in search results.",
        "action": "Keep only one clear preferred address per page.",
        "kind": "confirmed_issue",
    },
    "canonical_invalid": {
        "name": "Invalid Preferred Address",
        "what": "The preferred address recorded on a page is malformed or unusable.",
        "why": "Search engines may ignore an invalid preferred address and choose a different version than intended.",
        "action": "Correct the preferred address so it points to a valid, complete page address.",
        "kind": "confirmed_issue",
    },
    "canonical_relative": {
        "name": "Incomplete Preferred Address",
        "what": "A page lists only a partial address instead of the full web address as its preferred version.",
        "why": "Using the complete address reduces ambiguity across different versions of your site.",
        "action": "Update the preferred address to use the full, exact website address.",
        "kind": "presentation",
    },
    "canonical_points_to_redirect": {
        "name": "Preferred Address Forwards Elsewhere",
        "what": "A page's preferred address points to an address that forwards visitors to another page.",
        "why": "Search engines prefer the final destination directly rather than following a forwarding step.",
        "action": "Update the preferred address so it points straight to the final working page.",
        "kind": "presentation",
    },
    "canonical_points_to_error": {
        "name": "Preferred Address Points to an Error Page",
        "what": "A page's preferred address points to a page that failed to load.",
        "why": "This sends a broken signal to search engines about which page should be featured.",
        "action": "Update the preferred address to point to a live, working page.",
        "kind": "confirmed_issue",
    },
    "canonical_points_to_homepage": {
        "name": "Inner Page Points to Homepage as Preferred",
        "what": "An interior page tells search engines that the homepage is the preferred version of itself.",
        "why": "This can cause search engines to overlook the interior page instead of showing it for relevant searches.",
        "action": "Confirm whether the interior page should stand on its own, and if so, set its preferred address to itself.",
        "kind": "presentation",
    },
    "canonical_conflicting": {
        "name": "Conflicting Preferred Address Signals",
        "what": "A page sends conflicting signals about its preferred web address.",
        "why": "Conflicting signals can cause search engines to choose an unintended version of the page.",
        "action": "Align the preferred address settings so every page points consistently to one working address.",
        "kind": "confirmed_issue",
    },
    "trailing_slash_inconsistent": {
        "name": "Duplicate Address Format",
        "what": "The same page responds at two versions of its address (one ending in a slash and one without).",
        "why": "Having two separate live versions of the same page can create duplicate pages for search engines to sort through.",
        "action": "Choose one preferred address format and consistently forward the other version to it.",
        "kind": "presentation",
    },
    "noindex_directive": {
        "name": "Page Set Not to Appear in Search",
        "what": "Some pages include a setting telling search engines not to list them in search results.",
        "why": "This is completely fine for private or utility pages, but it should be removed if the page is meant to attract visitors from search.",
        "action": "Review the affected pages and confirm each one is intentionally hidden from search.",
        "kind": "optional_enhancement",
    },
    "x_robots_noindex": {
        "name": "Page Hidden From Search by Server Setting",
        "what": "The website server instructs search engines not to list certain pages.",
        "why": "This is expected for internal or test pages, but unintended restrictions will keep real pages out of search results.",
        "action": "Verify whether each affected page should stay hidden from search results.",
        "kind": "optional_enhancement",
    },
    "image_missing_alt": {
        "name": "Images Missing Descriptions",
        "what": "Some images do not include a short written description.",
        "why": "Descriptions make your site more accessible to visitors using screen readers and help search engines understand what images show.",
        "action": "Add brief, accurate descriptions to meaningful images across affected pages.",
        "kind": "presentation",
    },
    "image_empty_alt": {
        "name": "Images With Blank Descriptions",
        "what": "Some images contain an empty description field.",
        "why": "This is acceptable for purely decorative graphics, but meaningful photos or product images should be described.",
        "action": "Confirm decorative images are intentional and describe any meaningful images.",
        "kind": "optional_enhancement",
    },
    "image_missing_dimensions": {
        "name": "Images Without Preset Size",
        "what": "Some images do not reserve their display space before loading.",
        "why": "When space is not reserved in advance, page content can shift around slightly as images finish loading.",
        "action": "Optionally define display sizes for key images to keep pages steadier while loading.",
        "kind": "optional_enhancement",
    },
    "image_oversized": {
        "name": "Very Large Images",
        "what": "Some images are displayed at very large dimensions.",
        "why": "Unnecessarily large images can take longer to load, especially on mobile connections.",
        "action": "Resize overly large images to fit the space where they are displayed.",
        "kind": "presentation",
    },
    "insecure_image": {
        "name": "Image Loaded Over Unsecured Connection",
        "what": "A secure page includes an image loaded through an unsecured address.",
        "why": "Mixing secure and unsecured items can cause browser trust warnings for visitors.",
        "action": "Switch the image address to its secure version.",
        "kind": "presentation",
    },
    "missing_favicon": {
        "name": "Website Browser Icon Not Explicitly Listed",
        "what": "Some pages do not explicitly declare a small website icon for browser tabs and bookmarks.",
        "why": "A missing icon is not automatically a search ranking problem, though showing your logo icon improves brand polish in browsers and some search displays.",
        "action": "Optionally ensure your website icon is consistently configured across all pages.",
        "kind": "optional_enhancement",
    },
    "missing_manifest": {
        "name": "Optional Mobile App File Missing",
        "what": "Pages do not reference a web app manifest file used for mobile install features.",
        "why": "This is not a universal SEO requirement and does not indicate a broken website. It is mainly useful if you want app-like mobile installation features.",
        "action": "No action is required unless you plan to offer installable mobile app features.",
        "kind": "optional_enhancement",
    },
    "mixed_content": {
        "name": "Mixed Secure and Unsecured Items",
        "what": "A secure page loads one or more resources over an unsecured connection.",
        "why": "Modern browsers may warn visitors or block unsecured items, which can affect trust and page appearance.",
        "action": "Update affected resource links so everything loads securely.",
        "kind": "confirmed_issue",
    },
    "mixed_content_active": {
        "name": "Unsecured Interactive Item on Secure Page",
        "what": "A secure page loads interactive content or styling over an unsecured connection.",
        "why": "Browsers frequently block these items, which can break page layout or features for visitors.",
        "action": "Update these items to load over a secure connection.",
        "kind": "confirmed_issue",
    },
    "mixed_content_passive": {
        "name": "Unsecured Media Item on Secure Page",
        "what": "A secure page loads media items over an unsecured connection.",
        "why": "Browsers may warn visitors that the connection is not fully secure.",
        "action": "Update affected media links to use secure addresses.",
        "kind": "presentation",
    },
    "security_headers_missing": {
        "name": "Optional Browser Security Settings Not Detected",
        "what": "Standard extra browser security headers were not observed on some pages.",
        "why": "These settings are good security best practices to protect visitors, but they are not direct Google ranking factors or SEO penalties.",
        "action": "Have your website host or technical team review standard security headers during routine maintenance.",
        "kind": "security_observation",
    },
    "open_graph_missing": {
        "name": "Social Sharing Preview Details Missing",
        "what": "Some pages do not provide dedicated preview details for social media sharing.",
        "why": "When links are shared on platforms like Facebook or LinkedIn, previews may look less polished without them.",
        "action": "Optionally add sharing titles, descriptions, and images for key marketing pages.",
        "kind": "optional_enhancement",
    },
    "twitter_card_missing": {
        "name": "X / Social Card Preview Details Missing",
        "what": "Some pages do not provide dedicated card preview settings for sharing on X.",
        "why": "Adding these details is optional and simply improves how shared links look on social platforms.",
        "action": "Optionally configure social preview cards for pages shared frequently.",
        "kind": "optional_enhancement",
    },
    "structured_data_missing": {
        "name": "Enhanced Search Details Not Found",
        "what": "Some pages do not include optional structured information for enhanced search displays.",
        "why": "Missing structured details does not automatically lower rankings. Where relevant (such as products or articles), adding them may help pages qualify for enhanced search results.",
        "action": "Optionally add relevant structured details to your most important product, article, or business pages.",
        "kind": "optional_enhancement",
    },
    "json_ld_syntax_error": {
        "name": "Malformed Enhanced Search Details",
        "what": "Some pages contain structured information that could not be read properly.",
        "why": "Search engines ignore unreadable details, so any enhanced search display intended for the page will not appear.",
        "action": "Have your technical team correct the formatting of the affected structured details.",
        "kind": "confirmed_issue",
    },
    "schema_missing_required": {
        "name": "Incomplete Enhanced Search Details",
        "what": "Existing structured details on some pages are missing key fields.",
        "why": "Incomplete details may prevent search engines from showing enhanced search results for those pages.",
        "action": "Add the missing key information for the affected pages.",
        "kind": "presentation",
    },
    "schema_duplicate_entities": {
        "name": "Repeated Structured Details",
        "what": "Some pages declare more than one copy of the same structured detail.",
        "why": "Duplicate entries can create ambiguity for search engines reading the page details.",
        "action": "Consolidate repeated entries into one clean set per page.",
        "kind": "presentation",
    },
    "hreflang_invalid": {
        "name": "Invalid Language or Region Setting",
        "what": "Some multilingual pages contain an unrecognized language or country label.",
        "why": "Search engines may ignore unrecognized labels and show the wrong language version to visitors.",
        "action": "Correct the language and region labels on affected pages.",
        "kind": "confirmed_issue",
    },
    "hreflang_missing_x_default": {
        "name": "Missing Default Language Page",
        "what": "Multilingual pages do not define a fallback version for unmatched visitors.",
        "why": "Adding a default page helps international visitors land on the most sensible version when their language is not listed.",
        "action": "Optionally designate a default fallback page for international visitors.",
        "kind": "optional_enhancement",
    },
    "hreflang_non_reciprocal": {
        "name": "One-Way Language Link",
        "what": "One language version of a page points to another, but the second page does not point back.",
        "why": "Search engines may disregard language links that do not confirm each other in both directions.",
        "action": "Ensure every language version links back to its matching counterparts.",
        "kind": "presentation",
    },
    "hreflang_target_non_indexable": {
        "name": "Language Link Points to Unavailable Page",
        "what": "A language link points to a page that redirects, fails to load, or is hidden from search.",
        "why": "International visitors may be sent to a page that cannot appear properly in search results.",
        "action": "Update language links so they point only to live, searchable pages.",
        "kind": "confirmed_issue",
    },
    "slow_response": {
        "name": "Slow Page Response",
        "what": "Some pages took longer than usual for the website server to respond.",
        "why": "Slower responses can make browsing feel sluggish and encourage visitors to leave early.",
        "action": "Ask your hosting provider or technical team to investigate slow-loading pages.",
        "kind": "presentation",
    },
    "oversized_html": {
        "name": "Very Heavy Page File",
        "what": "Some pages download an unusually large amount of underlying page data.",
        "why": "Heavier pages take longer to load and process, especially on mobile devices.",
        "action": "Review heavy pages for unnecessary content or bloated templates.",
        "kind": "optional_enhancement",
    },
    "charset_missing": {
        "name": "Character Display Setting Missing",
        "what": "Some pages do not specify how text characters should be interpreted.",
        "why": "Without this setting, accented letters or symbols can occasionally display incorrectly in some browsers.",
        "action": "Have your website team ensure standard text encoding is set on all pages.",
        "kind": "presentation",
    },
    "viewport_missing": {
        "name": "Mobile Screen Scaling Setting Missing",
        "what": "Some pages do not specify how they should scale on phone and tablet screens.",
        "why": "Pages without mobile scaling settings can appear zoomed out or difficult to read on phones.",
        "action": "Configure mobile-friendly screen scaling across all affected pages.",
        "kind": "confirmed_issue",
    },
    "language_missing": {
        "name": "Page Language Not Declared",
        "what": "Some pages do not state which language they are written in.",
        "why": "Declaring the page language helps browsers, translation tools, and screen readers serve visitors better.",
        "action": "Specify the primary language on each affected page.",
        "kind": "optional_enhancement",
    },
    "url_too_long": {
        "name": "Very Long Web Address",
        "what": "Some page addresses are unusually long.",
        "why": "Shorter, simpler web addresses are easier for visitors to read, copy, and share.",
        "action": "Keep new page addresses concise and descriptive; avoid changing working addresses without redirects.",
        "kind": "optional_enhancement",
    },
    "url_underscores": {
        "name": "Web Address Uses Underscores",
        "what": "Some page addresses separate words with underscores instead of hyphens.",
        "why": "This is a minor readability observation. Hyphens are easier for people and search engines to read.",
        "action": "Prefer hyphens for future page addresses; only rename existing pages if proper redirects are added.",
        "kind": "optional_enhancement",
    },
    "url_uppercase": {
        "name": "Web Address Contains Capital Letters",
        "what": "Some page addresses include uppercase letters.",
        "why": "Mixing uppercase and lowercase letters can occasionally create duplicate addresses on some web servers.",
        "action": "Use lowercase letters consistently for new page addresses.",
        "kind": "optional_enhancement",
    },
    # CMS & E-commerce (previously missing)
    "cms_detected": {
        "name": "Website Platform Identified",
        "what": "The audit detected the website platform powering your pages (for example WordPress, Shopify, or WooCommerce).",
        "why": "This is informational context that helps your developer apply platform-specific best practices.",
        "action": "No action is required; use this information when choosing fixes or plugins.",
        "kind": "optional_enhancement",
    },
    "category_canonical_missing": {
        "name": "Category Page Missing Preferred Address",
        "what": "Some category or collection pages do not specify a preferred web address (canonical tag).",
        "why": "Without a preferred address, filtered or paginated versions of a category can compete with each other in search results.",
        "action": "Ask your developer to add a clear self-referencing preferred address on main category pages.",
        "kind": "confirmed_issue",
    },
    "faceted_navigation_unrestricted": {
        "name": "Filter URLs Open to Search Engines",
        "what": "Filtered or sorted storefront URLs appear to be indexable without canonical or noindex guidance.",
        "why": "Many combinations of filters can create near-duplicate pages and waste search engine crawling effort.",
        "action": "Have your developer point filtered URLs back to the main category page or mark non-essential filter combinations accordingly.",
        "kind": "confirmed_issue",
    },
    "product_out_of_stock_indexable": {
        "name": "Out-of-Stock Product Page Still Indexable",
        "what": "A product page marked as out of stock is still open for search engines to index.",
        "why": "Temporary outages are normal, but permanently discontinued items can disappoint shoppers if they keep appearing in search.",
        "action": "Keep temporarily out-of-stock products live with clear restock messaging, or redirect permanently discontinued products to a relevant category.",
        "kind": "optional_enhancement",
    },
    "product_schema_missing_offers": {
        "name": "Product Listing Missing Price or Availability Details",
        "what": "Product markup was found without structured offer details such as price or availability.",
        "why": "Search engines may not display enhanced product snippets without accurate offer details.",
        "action": "Ask your developer to include valid offer information (price, currency, availability) on active product pages.",
        "kind": "confirmed_issue",
    },
    # Performance & Delivery
    "response_uncompressed": {
        "name": "Uncompressed Page Download",
        "what": "Some larger pages are delivered without standard web compression (such as gzip or Brotli).",
        "why": "Compressed pages download faster, especially for visitors on slower mobile connections.",
        "action": "Enable gzip or Brotli compression on your web server or CDN.",
        "kind": "confirmed_issue",
    },
    "missing_cache_control": {
        "name": "Missing Browser Caching Instructions",
        "what": "Some pages do not send caching instructions telling browsers or CDNs how long to reuse responses.",
        "why": "Clear caching settings help repeat visitors load pages faster and reduce server load.",
        "action": "Review caching headers with your hosting provider or developer.",
        "kind": "optional_enhancement",
    },
    "excessive_scripts": {
        "name": "Many Script Files Loaded",
        "what": "Some pages load a high number of separate JavaScript files.",
        "why": "Too many scripts can slow down page responsiveness, especially on mobile devices.",
        "action": "Ask your developer to review whether unused scripts can be removed, deferred, or combined.",
        "kind": "optional_enhancement",
    },
    "excessive_stylesheets": {
        "name": "Many Stylesheet Files Loaded",
        "what": "Some pages load a high number of separate CSS stylesheet files.",
        "why": "Multiple stylesheet requests can delay the moment a page first becomes visible.",
        "action": "Consider consolidating stylesheets where practical.",
        "kind": "optional_enhancement",
    },
    # Sitemap & Hreflang
    "sitemap_missing": {
        "name": "XML Sitemap Not Found",
        "what": "No XML sitemap file was found via robots.txt or at the standard /sitemap.xml location.",
        "why": "A sitemap gives search engines a clean list of the pages you want discovered.",
        "action": "Publish an XML sitemap and list it inside your robots.txt file.",
        "kind": "optional_enhancement",
    },
    "sitemap_contains_noindex": {
        "name": "Hidden Page Listed in Sitemap",
        "what": "Your XML sitemap includes one or more pages marked as hidden from search engines (noindex).",
        "why": "Listing a page in the sitemap while telling search engines not to index it sends mixed signals.",
        "action": "Remove noindex pages from your XML sitemap, or remove the noindex instruction if the page should appear in search.",
        "kind": "confirmed_issue",
    },
    "sitemap_contains_non_200": {
        "name": "Redirect or Error Page Listed in Sitemap",
        "what": "Your XML sitemap includes pages that redirect elsewhere or return an error.",
        "why": "Sitemaps should list only live, final destination pages.",
        "action": "Update the sitemap so it contains only working pages returning normal 200 OK status.",
        "kind": "confirmed_issue",
    },
    "hreflang_missing_self_reference": {
        "name": "Language Tag Missing Self-Link",
        "what": "A multi-language page lists other language versions but omits a link pointing back to itself.",
        "why": "Search engines recommend each language version list itself alongside its alternate versions.",
        "action": "Ask your developer to include a self-referencing hreflang link on localized pages.",
        "kind": "confirmed_issue",
    },
    # GEO / AI Search (Strictly Informational)
    "llms_txt_missing": {
        "name": "Optional llms.txt File Not Present",
        "what": "No optional /llms.txt guidance file was found on the website.",
        "why": "This is a new, optional convention for curating links for AI tools. Not having it does not hurt Google Search rankings.",
        "action": "No action is required unless you choose to publish a curated /llms.txt guide for AI assistants.",
        "kind": "optional_enhancement",
    },
    "llms_txt_format_note": {
        "name": "Optional llms.txt Structure Note",
        "what": "An /llms.txt file was found, but its Markdown formatting is missing a title heading or links.",
        "why": "Clear Markdown headings and links make the optional file easier for AI tools to parse.",
        "action": "If you maintain an /llms.txt file, add a '# Title' heading and links to key pages.",
        "kind": "optional_enhancement",
    },
    "ai_crawlers_blocked_robots": {
        "name": "AI Crawlers Explicitly Blocked",
        "what": "Your robots.txt file explicitly blocks one or more AI crawler bots.",
        "why": "Blocking AI bots is a valid privacy or content policy choice. This note simply documents your current setting.",
        "action": "No change is required unless you intentionally want those AI crawlers to access your site.",
        "kind": "optional_enhancement",
    },
    "js_rendering_dependent": {
        "name": "Page Text May Require JavaScript",
        "what": "The initial page download contained very little text alongside multiple scripts or a JavaScript-required message.",
        "why": "Some search tools and AI fetchers do not run JavaScript, so important content may be harder for them to read.",
        "action": "Verify key text is visible without JavaScript, or consider server-side rendering / pre-rendering.",
        "kind": "optional_enhancement",
    },
    "og_url_differs_canonical": {
        "name": "Social Share Address Differs From Preferred Address",
        "what": "A page's social sharing address (Open Graph URL) points to a different web address than its preferred (canonical) address.",
        "why": "Keeping both aligned avoids splitting social sharing and search signals across different addresses.",
        "action": "Ask your developer to set the social sharing URL to match the page's canonical address.",
        "kind": "confirmed_issue",
    },
    "sitemap_missing_indexable_page": {
        "name": "Important Page Missing From Sitemap",
        "what": "One or more public, searchable pages were found by crawling links but are missing from the XML sitemap.",
        "why": "Including all important public pages in your sitemap helps search engines discover updates faster.",
        "action": "Update your sitemap generator to include these live public pages.",
        "kind": "confirmed_issue",
    },
    "pinch_zoom_disabled": {
        "name": "Mobile Zoom Disabled",
        "what": "Some pages prevent mobile visitors from zooming in with two fingers.",
        "why": "Blocking zoom hurts readability and accessibility for visitors with low vision on phones.",
        "action": "Ask your developer to remove zoom restrictions from the mobile viewport tag.",
        "kind": "confirmed_issue",
    },
    "canonical_points_to_noindex": {
        "name": "Preferred Address Points to Hidden Page",
        "what": "A page declares a preferred (canonical) address that is itself marked hidden from search engines (noindex).",
        "why": "This sends conflicting signals and can cause both pages to be left out of search results.",
        "action": "Update the preferred address to point to a live, indexable page (or remove noindex from the target).",
        "kind": "confirmed_issue",
    },
    "form_field_without_label": {
        "name": "Form Field Missing Label",
        "what": "One or more input fields, dropdowns, or text areas have no accessible label attached.",
        "why": "Visitors using screen readers cannot tell what information to enter into the field.",
        "action": "Ask your developer to connect a visible label (or aria-label) to every form field and re-check the form.",
        "kind": "confirmed_issue",
    },
    "aria_reference_missing_id": {
        "name": "Broken Accessibility Label Reference",
        "what": "An accessibility attribute (ARIA reference) points to an element ID that does not exist on the page.",
        "why": "Screen readers lose the intended description or control relationship when the referenced ID is missing.",
        "action": "Ask your developer to fix or remove the broken aria-labelledby, aria-describedby, or aria-controls ID reference.",
        "kind": "confirmed_issue",
    },
    "link_without_accessible_name": {
        "name": "Empty or Unnamed Link",
        "what": "One or more links contain no visible text, aria-label, title, or image description.",
        "why": "Screen-reader users only hear a generic link announcement without knowing where the link goes.",
        "action": "Add clear link text or an aria-label describing the destination.",
        "kind": "confirmed_issue",
    },
    "broken_image": {
        "name": "Broken Image",
        "what": "One or more images failed to load (returned a 4xx or 5xx HTTP error).",
        "why": "Missing images break visual quality, hurt user trust, and make content look unfinished.",
        "action": "Fix the image file path, restore the missing file, or remove the broken image reference.",
        "kind": "confirmed_issue",
    },
    "title_duplicate_brand_suffix": {
        "name": "Repeated Brand Name in Page Title",
        "what": "One or more page titles repeat your brand name twice at the end (e.g. '| Brand | Brand').",
        "why": "Repeated text wastes valuable title space in search results and looks unpolished to visitors.",
        "action": "Update the page title template so the brand name appears only once.",
        "kind": "improvement",
    },
    "image_heavy_file": {
        "name": "Large Image Files Slowing Page Load",
        "what": "One or more image files are larger than 100 KB.",
        "why": "Heavy images slow down page loading, especially on mobile connections.",
        "action": "Compress and resize the affected images (WebP/AVIF) to match their displayed size.",
        "kind": "improvement",
    },
    "resource_blocked_by_robots": {
        "name": "Blocked Image or File (robots.txt)",
        "what": "A file referenced on a page is blocked from search engine crawling by robots.txt.",
        "why": "If this block is intentional (like a private API), no action is needed. If it is a public image, search engines may not see it.",
        "action": "Review the rule in robots.txt and confirm the block is intentional.",
        "kind": "optional",
    },
    "content_duplicate_exact": {
        "name": "Identical Content on Multiple Pages",
        "what": "Two or more indexable pages contain the exact same text.",
        "why": "Duplicate pages can confuse search engines about which version should appear in results.",
        "action": "Make each page's content unique or point duplicates to one preferred page.",
        "kind": "improvement",
    },
}


def get_client_issue_knowledge(code: str, fallback_message: str = "") -> dict[str, str]:
    """Retrieve plain-language, non-technical client explanations for a rule code."""
    if code in ISSUE_CLIENT_KNOWLEDGE:
        return ISSUE_CLIENT_KNOWLEDGE[code]
    return {
        "name": _clean_client_fallback_name(code),
        "what": (
            "An item requiring review was detected during the website audit."
            if not fallback_message
            else fallback_message
        ),
        "why": (
            "Reviewing this item helps keep your website clear, reliable, and easy for "
            "visitors to use."
        ),
        "action": "Have your website manager review the affected pages listed for this item.",
        "kind": "presentation",
    }


# =============================================================================
# Technical SEO Issue Knowledge (Impact & Developer Repair Guidance)
# =============================================================================

ISSUE_TECHNICAL_KNOWLEDGE: dict[str, dict[str, str]] = {
    "title_missing": {
        "name": "Missing Title Tag",
        "impact": (
            "Search engines cannot determine page relevance and may display autogenerated or "
            "blank search snippets."
        ),
        "guidance": (
            "Add a descriptive, keyword-rich <title> tag inside the <head> section between "
            "30 and 60 characters."
        ),
        "expected": "Unique <title> tag present (30 - 60 chars)",
    },
    "title_empty": {
        "name": "Empty Title Tag",
        "impact": (
            "An empty <title> tag is treated as missing by search engines, resulting in generic "
            "algorithmic headlines."
        ),
        "guidance": (
            "Populate the <title> tag with unique, descriptive text reflecting the primary "
            "topic of the page."
        ),
        "expected": "Non-empty title text",
    },
    "title_duplicate": {
        "name": "Duplicate Title Tag",
        "impact": (
            "Multiple pages competing for identical titles causes keyword cannibalization and "
            "splits ranking equity."
        ),
        "guidance": (
            "Assign a distinct, customized title tag to each page that accurately highlights "
            "its specific content."
        ),
        "expected": "Unique title per URL across site",
    },
    "title_too_short": {
        "name": "Title Too Short",
        "impact": (
            "Titles under 30 characters underutilize available SERP headline space and miss "
            "valuable ranking opportunities."
        ),
        "guidance": (
            "Expand the title to at least 30 characters by including secondary search keywords "
            "or brand name."
        ),
        "expected": "Length >= 30 characters",
    },
    "title_too_long": {
        "name": "Title Too Long",
        "impact": (
            "Titles exceeding 60 characters are truncated with ellipses in search results, "
            "obscuring critical messaging."
        ),
        "guidance": (
            "Condense the title to under 60 characters while placing the most important keywords "
            "near the beginning."
        ),
        "expected": "Length <= 60 characters",
    },
    "meta_description_missing": {
        "name": "Missing Meta Description",
        "impact": (
            "Without a meta description, search engines pull arbitrary page text, resulting in "
            "lower click-through rates."
        ),
        "guidance": (
            "Add <meta name='description' content='...'> inside <head>, concisely summarizing "
            "the page in 70-160 chars."
        ),
        "expected": "Meta description tag present (70 - 160 chars)",
    },
    "meta_description_duplicate": {
        "name": "Duplicate Meta Description",
        "impact": (
            "Identical descriptions across multiple pages reduce snippet differentiation in search "
            "engine results pages."
        ),
        "guidance": (
            "Craft unique meta descriptions for each affected URL highlighting its specific "
            "value proposition."
        ),
        "expected": "Unique meta description per URL",
    },
    "meta_description_too_short": {
        "name": "Meta Description Too Short",
        "impact": (
            "Descriptions under 70 characters fail to provide sufficient context or compelling "
            "reasons for users to click."
        ),
        "guidance": (
            "Expand the description to 70-160 characters with informative copy and a clear call "
            "to action."
        ),
        "expected": "Length >= 70 characters",
    },
    "meta_description_too_long": {
        "name": "Meta Description Too Long",
        "impact": (
            "Descriptions exceeding 160 characters are cut off with ellipses in Google desktop and "
            "mobile search snippets."
        ),
        "guidance": (
            "Shorten the meta description to 160 characters or fewer while retaining the primary "
            "call to action."
        ),
        "expected": "Length <= 160 characters",
    },
    "noindex_directive": {
        "name": "Noindex Directive Present",
        "impact": (
            "The 'noindex' directive explicitly commands search engines not to display the page "
            "in search results."
        ),
        "guidance": (
            "If this page is intended for public search, remove 'noindex' from meta robots tags "
            "and X-Robots-Tag headers."
        ),
        "expected": "Indexable ('index, follow') for public landing pages",
    },
    "canonical_missing": {
        "name": "Missing Canonical Tag",
        "impact": (
            "Search engines must guess the authoritative URL among duplicate or parameterized "
            "URL variations."
        ),
        "guidance": (
            "Add a self-referential or designated <link rel='canonical' href='https://...'> tag "
            "in the <head>."
        ),
        "expected": "Canonical URL tag declared",
    },
    "canonical_multiple": {
        "name": "Multiple Canonical Tags",
        "impact": (
            "Declaring multiple canonical tags violates RFC standards and causes search engines "
            "to ignore all of them."
        ),
        "guidance": (
            "Ensure exactly one <link rel='canonical'> tag exists in the HTML document head."
        ),
        "expected": "Exactly 1 canonical tag per document",
    },
    "canonical_invalid": {
        "name": "Invalid Canonical URL",
        "impact": (
            "Relative or malformed canonical URLs cannot be resolved by crawlers, causing "
            "canonicalization to fail."
        ),
        "guidance": (
            "Specify a fully qualified, absolute URL including 'https://' scheme and valid domain."
        ),
        "expected": "Valid absolute HTTP/HTTPS URL",
    },
    "canonical_conflicting": {
        "name": "Conflicting Canonical Target",
        "impact": (
            "Pointing canonical tags to 4xx error pages or redirects confuses search crawlers and "
            "impedes indexing."
        ),
        "guidance": (
            "Update the canonical URL to point directly to a live, status-200 canonical "
            "destination."
        ),
        "expected": "Canonical points to a live 200 OK page",
    },
    "h1_missing": {
        "name": "Missing H1 Heading",
        "impact": (
            "The H1 tag defines the core topic. Pages without an H1 lack clear hierarchical "
            "structure for crawlers."
        ),
        "guidance": (
            "Add a single, clear <h1> tag near the top of the body content that encapsulates "
            "the main page topic."
        ),
        "expected": "Exactly 1 H1 heading per page",
    },
    "h1_multiple": {
        "name": "Multiple H1 Headings",
        "impact": (
            "Multiple H1 headings can dilute topical focus and create ambiguity in the document "
            "outline."
        ),
        "guidance": (
            "Retain one primary <h1> heading for the main title and convert secondary headings "
            "to <h2> elements."
        ),
        "expected": "1 H1 heading per page",
    },
    "language_missing": {
        "name": "Missing HTML Language Attribute",
        "impact": (
            "Screen readers and search engines cannot determine the page language, impairing "
            "accessibility and geotargeting."
        ),
        "guidance": (
            "Add a valid lang attribute to the root element, e.g., <html lang='en'> or "
            "<html lang='es'>."
        ),
        "expected": "Valid lang attribute on <html> element",
    },
    "image_missing_alt": {
        "name": "Images Missing Alt Attribute",
        "impact": (
            "Images without alt text fail WCAG accessibility standards and miss image search "
            "ranking opportunities."
        ),
        "guidance": (
            "Add descriptive alt='...' text to all informative <img> tags describing the image "
            "content."
        ),
        "expected": "Descriptive alt attribute on all informative images",
    },
    "image_empty_alt": {
        "name": "Images With Empty Alt (alt='')",
        "impact": (
            "Empty alt attributes instruct screen readers to ignore the image. If the image is "
            "informative, context is lost."
        ),
        "guidance": (
            "Verify whether the image is purely decorative. If informative, provide concise "
            "descriptive alt text."
        ),
        "expected": "Descriptive alt text for informative images; alt='' only for decorative icons",
    },
    "broken_internal_link": {
        "name": "Broken Internal Link",
        "impact": (
            "Broken links result in dead-end 404 errors, squander crawl budget, and frustrate "
            "prospective visitors."
        ),
        "guidance": (
            "Update the href attribute on the source page to point to the correct live URL, or "
            "restore the target page."
        ),
        "expected": "Internal links resolve to live 200 OK pages",
    },
    "internal_link_to_redirect": {
        "name": "Internal Link to Redirect",
        "impact": (
            "Linking to redirects adds unnecessary HTTP round trips, delays page load times, and "
            "drains crawl capacity."
        ),
        "guidance": (
            "Update internal hyperlinks directly to the final destination URL, bypassing 301/302 "
            "redirects."
        ),
        "expected": "Internal links point directly to destination URL",
    },
    "redirect_chain": {
        "name": "Redirect Chain (2+ Hops)",
        "impact": (
            "Multi-hop redirect chains cause noticeable latency, increase bounce rates, and risk "
            "dropped link equity."
        ),
        "guidance": (
            "Configure web server or redirect rules to redirect the initial URL directly to the "
            "final destination in 1 hop."
        ),
        "expected": "Maximum 1 redirect hop to destination",
    },
    "http_error_status": {
        "name": "HTTP Error Status (4xx/5xx)",
        "impact": (
            "Pages returning error status codes cannot be indexed by search engines and represent "
            "a broken user journey."
        ),
        "guidance": (
            "Investigate web server logs, restore missing content, or configure permanent 301 "
            "redirects to relevant pages."
        ),
        "expected": "HTTP 200 OK response status",
    },
    "mixed_content_active": {
        "name": "Active Mixed Content",
        "impact": (
            "Browsers block insecure active scripts and stylesheets on HTTPS pages, breaking page functionality and security."
        ),
        "guidance": (
            "Update all script, stylesheet, and iframe URLs to use HTTPS schemes."
        ),
        "expected": "All active subresources loaded over HTTPS",
    },
    "mixed_content_passive": {
        "name": "Passive Mixed Content",
        "impact": (
            "Browsers display security warnings when images or media load over unencrypted HTTP on HTTPS pages."
        ),
        "guidance": (
            "Update all image and media references to secure HTTPS URLs."
        ),
        "expected": "All image and media assets loaded over HTTPS",
    },
    "security_headers_missing": {
        "name": "Missing Security Headers",
        "impact": (
            "Missing HSTS and framing headers can weaken transport and clickjacking defenses. "
            "These headers are security best practices, not direct Google ranking factors."
        ),
        "guidance": (
            "Configure Strict-Transport-Security, X-Content-Type-Options, and X-Frame-Options on your web server."
        ),
        "expected": "HSTS, nosniff, and frame protection headers present",
    },
    "open_graph_missing": {
        "name": "Missing Open Graph Tags",
        "impact": (
            "Shared links on social networks will lack rich cards, titles, or preview images, reducing click-through rates."
        ),
        "guidance": (
            "Add og:title, og:description, and og:image meta tags inside the <head> element."
        ),
        "expected": "og:title, og:description, and og:image present",
    },
    "twitter_card_missing": {
        "name": "Missing Twitter Card Metadata",
        "impact": (
            "Posts on X/Twitter will display as bare URLs without an interactive preview card."
        ),
        "guidance": (
            "Add <meta name='twitter:card' content='summary_large_image'> to the page <head>."
        ),
        "expected": "twitter:card tag present",
    },
    "heading_hierarchy_skipped": {
        "name": "Skipped Heading Level",
        "impact": (
            "Non-sequential heading hierarchy impairs screen readers and obscures document outline for search engines."
        ),
        "guidance": (
            "Structure heading tags sequentially without skipping levels (e.g. H1 followed by H2, then H3)."
        ),
        "expected": "Sequential heading structure (H1 -> H2 -> H3)",
    },
    "thin_content": {
        "name": "Thin Content",
        "impact": (
            "Pages with very low word counts offer little value to visitors and may trigger search engine thin-content demotions."
        ),
        "guidance": (
            "Expand the page with comprehensive, informative copy relevant to the primary topic."
        ),
        "expected": "Substantial body content (>= 200 words)",
    },
    "charset_missing": {
        "name": "Missing Character Encoding",
        "impact": (
            "Browsers may misinterpret text encoding, causing garbled character display and indexation issues."
        ),
        "guidance": (
            "Add <meta charset='utf-8'> as the first element inside the <head> section."
        ),
        "expected": "<meta charset='utf-8'> declared",
    },
    "viewport_missing": {
        "name": "Missing Viewport Tag",
        "impact": (
            "Mobile devices render desktop-width views, failing Google Mobile-Friendly ranking criteria."
        ),
        "guidance": (
            "Add <meta name='viewport' content='width=device-width, initial-scale=1'> to the <head>."
        ),
        "expected": "Mobile-responsive viewport meta tag present",
    },
    "internal_link_nofollow": {
        "name": "Nofollow Internal Link",
        "impact": (
            "Internal nofollow links restrict PageRank equity from flowing naturally across your website's pages."
        ),
        "guidance": (
            "Remove rel='nofollow' from internal navigation links unless intentionally isolating private routes."
        ),
        "expected": "Standard follow internal links",
    },
    "orphan_page": {
        "name": "Orphan Page",
        "impact": (
            "Pages without internal inlinks are difficult for search engines to crawl and rarely accumulate ranking authority."
        ),
        "guidance": (
            "Add contextual internal links from relevant parent or related pages pointing to this URL."
        ),
        "expected": "At least 1 internal inlink from a crawled page",
    },
    "title_same_as_h1": {
        "name": "Page Title Same as H1",
        "impact": (
            "Using identical text misses opportunities to target secondary search queries and brand keywords in SERPs."
        ),
        "guidance": (
            "Customize the title tag for CTR and branding while keeping the H1 focused on on-page context."
        ),
        "expected": "Distinct title tag and H1 heading",
    },
    "h1_duplicate": {
        "name": "Duplicate H1 Heading",
        "impact": (
            "Identical H1 headings across multiple pages confuse topical uniqueness and dilute page authority."
        ),
        "guidance": (
            "Assign a unique, topic-specific H1 heading to each page on the website."
        ),
        "expected": "Unique H1 heading per page",
    },
    "h2_missing": {
        "name": "Missing H2 Subheadings",
        "impact": (
            "Long-form content without H2 subheadings is difficult for users to scan and lacks subtopical structure."
        ),
        "guidance": (
            "Break up long copy with descriptive <h2> subheadings covering key subtopics."
        ),
        "expected": "At least one H2 subheading in long content",
    },
    "url_too_long": {
        "name": "URL Too Long",
        "impact": (
            "Excessively long URLs are harder to share, truncate in search snippets, and can create tracking issues."
        ),
        "guidance": (
            "Shorten URL slug to concise, descriptive keywords under 115 characters."
        ),
        "expected": "URL length <= 115 characters",
    },
    "url_uppercase": {
        "name": "Uppercase Characters in URL",
        "impact": (
            "Case-sensitive web servers can serve duplicate content or 404 errors when URLs have mixed casing."
        ),
        "guidance": (
            "Normalize URL paths to lowercase and configure 301 redirects for uppercase variants."
        ),
        "expected": "All lowercase URL path",
    },
    "url_underscores": {
        "name": "Underscores in URL",
        "impact": (
            "Search engines recommend hyphens instead of underscores as word separators in URL paths."
        ),
        "guidance": (
            "Use hyphens (-) instead of underscores (_) to separate words in URL paths."
        ),
        "expected": "Hyphen-separated URL path",
    },
    "empty_anchor_text": {
        "name": "Empty Anchor Text",
        "impact": (
            "Links without text or image alt text provide zero context for search engines or assistive screen readers."
        ),
        "guidance": (
            "Add descriptive text or an image alt attribute inside the anchor tag."
        ),
        "expected": "Descriptive anchor text or image alt",
    },
    "temporary_redirect": {
        "name": "Temporary Redirect (302/307)",
        "impact": (
            "Search engines do not pass full ranking equity or update canonical indexed URLs on temporary redirects."
        ),
        "guidance": (
            "Change HTTP 302/307 redirects to permanent 301 redirects for canonical routing."
        ),
        "expected": "Permanent HTTP 301 redirect",
    },
    "image_missing_dimensions": {
        "name": "Images Missing Dimensions",
        "impact": (
            "Images without explicit width and height cause Cumulative Layout Shift (CLS), degrading Core Web Vitals."
        ),
        "guidance": (
            "Add explicit width and height attributes to all <img> tags."
        ),
        "expected": "width and height attributes on <img> tags",
    },
    "x_robots_noindex": {
        "name": "X-Robots-Tag Noindex Header",
        "impact": "HTTP header instructs search engines not to index this page, preventing it from appearing in search results.",
        "guidance": "Remove 'noindex' from the X-Robots-Tag HTTP response header if this page should be indexed.",
        "expected": "No 'noindex' in X-Robots-Tag response header",
    },
    "canonical_relative": {
        "name": "Relative Canonical URL",
        "impact": "Relative canonical URLs can be misinterpreted by crawlers when protocols, hostnames, or paths vary.",
        "guidance": "Convert relative canonical links to absolute URLs including protocol and domain.",
        "expected": "Absolute canonical URL with scheme and host",
    },
    "canonical_points_to_redirect": {
        "name": "Canonical Points to Redirect",
        "impact": "Canonical links pointing to redirecting URLs cause crawl inefficiencies and delayed indexing signals.",
        "guidance": "Update the canonical link to point directly to the final 200 OK destination URL.",
        "expected": "Direct canonical link to 200 OK destination",
    },
    "canonical_points_to_error": {
        "name": "Canonical Points to Error Page",
        "impact": "Canonical link points to a 4xx client or 5xx server error, preventing search engines from establishing canonical authority.",
        "guidance": "Correct the canonical URL to point to a valid, live 200 OK page or remove it if no canonical version exists.",
        "expected": "Canonical URL pointing to a 200 OK response",
    },
    "canonical_points_to_homepage": {
        "name": "Deep Page Canonical Points to Homepage",
        "impact": "Deep subpages pointing their canonical tag to the homepage tell search engines to de-index the subpage and treat the homepage as duplicate.",
        "guidance": "Set self-referential canonical tags on deep pages or point them to true duplicate equivalents, not the root homepage.",
        "expected": "Self-referencing canonical or valid duplicate target",
    },
    "soft_404": {
        "name": "Soft 404 (Missing Content with 200 OK)",
        "impact": "Page displays 'page not found' or error indicators but returns HTTP 200 OK, confusing search crawlers and wasting crawl budget.",
        "guidance": "Configure the web server to return true HTTP 404 Not Found or 410 Gone status codes for non-existent pages.",
        "expected": "HTTP 404 / 410 response for missing content",
    },
    "trailing_slash_inconsistent": {
        "name": "Inconsistent Trailing Slash in Canonical",
        "impact": "URL paths differing only by trailing slashes create duplicate content versions and dilute internal link equity.",
        "guidance": "Standardize all site URLs and canonical tags to consistently include or omit trailing slashes.",
        "expected": "Consistent trailing slash pattern across URL and canonical",
    },
    "empty_heading": {
        "name": "Empty Heading Tag",
        "impact": "Empty heading tags (<h1-h6>) clutter semantic DOM structure without providing search engines or screen readers any topical context.",
        "guidance": "Provide descriptive text within all heading elements or remove empty heading tags.",
        "expected": "Non-empty text content inside heading tags",
    },
    "low_text_ratio": {
        "name": "Low Text-to-HTML Ratio",
        "impact": "Pages with excessive HTML markup relative to visible body text can indicate thin content, heavy code bloat, or poor indexable substance.",
        "guidance": "Streamline inline scripts, styles, and redundant DOM wrappers, and enhance valuable textual content.",
        "expected": "Text-to-HTML ratio >= 10%",
    },
    "title_length": {
        "name": "Title Tag Length Out of Bounds",
        "impact": "Titles outside 30 to 60 characters risk truncation in search results or underutilize available SERP headline width.",
        "guidance": "Craft title tags between 30 and 60 characters for optimal SERP presentation.",
        "expected": "Title tag length between 30 and 60 characters",
    },
    "meta_description_length": {
        "name": "Meta Description Length Out of Bounds",
        "impact": "Descriptions shorter than 70 or longer than 160 characters may be truncated or replaced algorithmically by search engines.",
        "guidance": "Write concise, compelling meta descriptions between 70 and 160 characters with clear calls to action.",
        "expected": "Meta description length between 70 and 160 characters",
    },
    "oversized_html": {
        "name": "Oversized HTML Document",
        "impact": "HTML documents exceeding 2MB slow down browser rendering, increase bandwidth costs, and risk truncation by search engine crawlers.",
        "guidance": "Minimize DOM node count, remove inline Base64 data, and separate heavy scripts and CSS into cached external files.",
        "expected": "HTML document size under 2MB",
    },
    "insecure_image": {
        "name": "Insecure HTTP Image on HTTPS Page",
        "impact": "Serving images over insecure HTTP on an HTTPS page creates mixed content warnings and degrades visitor trust.",
        "guidance": "Update image source URLs to use HTTPS or relative paths.",
        "expected": "All image src URLs served over HTTPS",
    },
    "image_oversized": {
        "name": "Oversized Image Asset",
        "impact": "Images exceeding 1MB significantly inflate page weight and delay Largest Contentful Paint (LCP).",
        "guidance": "Compress images using modern formats (WebP, AVIF) and resize images to display dimensions.",
        "expected": "Image file size under 1MB",
    },
    "missing_favicon": {
        "name": "Missing Favicon",
        "impact": "Missing favicons result in default browser globes in search results and browser tabs, weakening brand recognition.",
        "guidance": "Add a <link rel='icon' href='/favicon.ico'> or apple-touch-icon in the document <head>.",
        "expected": "Favicon declared via <link rel='icon'>",
    },
    "missing_manifest": {
        "name": "Missing Web App Manifest",
        "impact": (
            "Optional enhancement: a web app manifest (<link rel='manifest'>) enables PWA "
            "installability features, but it is not a universal SEO requirement."
        ),
        "guidance": "Provide a valid web manifest.json declaring site name, icons, and display modes.",
        "expected": "Web app manifest link in document <head>",
    },
    "insecure_internal_link": {
        "name": "Insecure Internal Link (HTTP)",
        "impact": "Linking to HTTP versions of internal pages triggers unnecessary redirects, risks mixed content warnings, and leaks referrer data.",
        "guidance": "Update internal href links to use explicit HTTPS protocols.",
        "expected": "Internal links using HTTPS protocol",
    },
    "generic_anchor_text": {
        "name": "Generic or Non-Descriptive Anchor Text",
        "impact": "Anchor text like 'click here', 'read more', or 'link' provides zero keyword context to search engines about target page relevance.",
        "guidance": "Replace generic phrases with descriptive anchor text summarizing the destination topic.",
        "expected": "Descriptive anchor text conveying destination relevance",
    },
    "deep_click_depth": {
        "name": "Excessive Click Depth (> 3 Clicks)",
        "impact": "Pages buried more than 3 clicks from the homepage receive lower PageRank distribution and are crawled less frequently.",
        "guidance": "Improve site architecture with category landing pages, breadcrumbs, and cross-linking to bring deep pages within 3 clicks.",
        "expected": "Click depth <= 3 from seed / homepage",
    },
    "slow_response": {
        "name": "Slow Server Response Time (> 2.0s)",
        "impact": "High Time to First Byte (TTFB) directly degrades user experience, increases bounce rates, and lowers crawl frequency.",
        "guidance": "Optimize server-side caching, database queries, and CDN edge delivery to reduce response times below 500ms.",
        "expected": "Server response time under 2000ms",
    },
    "mixed_content": {
        "name": "Mixed Content (Insecure Passive/Active Assets)",
        "impact": "Modern browsers block insecure scripts/stylesheets or flag pages with security warnings when loaded over HTTP on HTTPS sites.",
        "guidance": "Ensure all subresources (scripts, styles, fonts, iframes) are requested over HTTPS.",
        "expected": "All resources requested via secure HTTPS",
    },
    "json_ld_syntax_error": {
        "name": "JSON-LD Structured Data Syntax Error",
        "impact": "Syntax errors in <script type='application/ld+json'> blocks cause search engines to completely discard structured data and rich snippets.",
        "guidance": "Validate JSON-LD syntax using a JSON validator and Google's Rich Results Test tool to fix syntax errors.",
        "expected": "Valid, parseable JSON-LD syntax",
    },
    "structured_data_missing": {
        "name": "Missing Structured Data on Key Page",
        "impact": "Key pages (homepage, products, articles) without structured data miss rich snippet opportunities (prices, reviews, breadcrumbs).",
        "guidance": "Implement appropriate Schema.org types (e.g. Organization, Product, Article) via JSON-LD in the page <head>.",
        "expected": "Valid Schema.org structured data on key landing pages",
    },
    "schema_missing_required": {
        "name": "Schema Missing Required Properties",
        "impact": "Structured data missing required properties is rejected for Google Rich Results.",
        "guidance": "Add all required Schema.org properties per Google Search Central documentation for the declared entity type.",
        "expected": "All required Schema.org properties present",
    },
    "schema_duplicate_entities": {
        "name": "Duplicate Primary Schema Entities",
        "impact": "Declaring multiple conflicting primary entities creates ambiguity for search parsers.",
        "guidance": "Consolidate multiple entity declarations into a unified schema or use nested @graph notation with unique @id identifiers.",
        "expected": "Single unambiguous primary entity declaration per type",
    },
    "hreflang_invalid": {
        "name": "Invalid Hreflang Language/Region Code",
        "impact": "Invalid language or country codes cause search engines to ignore international targeting.",
        "guidance": "Use valid BCP 47 language codes (e.g., 'en', 'fr', 'es-MX', or 'x-default').",
        "expected": "Valid BCP 47 / ISO language and region codes",
    },
    "hreflang_missing_x_default": {
        "name": "Missing hreflang='x-default' Annotation",
        "impact": "Without an x-default hreflang tag, search engines lack a fallback destination for unmatched user languages and international visitors.",
        "guidance": "Add a <link rel='alternate' hreflang='x-default' href='...'> pointing to the global or language selector landing page.",
        "expected": "Presence of hreflang='x-default' alternate link",
    },
    "hreflang_non_reciprocal": {
        "name": "Non-Reciprocal (Missing Return) Hreflang Link",
        "impact": "If page A links to page B via hreflang, but page B does not link back to page A, search engines may discard the relationship.",
        "guidance": "Ensure bidirectional reciprocity between localized versions.",
        "expected": "Bidirectional reciprocal hreflang links between localized versions",
    },
    "hreflang_target_non_indexable": {
        "name": "Hreflang Points to Non-Indexable or Error Page",
        "impact": "Directing international users to broken (4xx/5xx), redirected (3xx), or noindexed URLs causes severe user experience and indexing failures.",
        "guidance": "Update all hreflang URLs to point directly to canonical, indexable 200 OK localized pages.",
        "expected": "All hreflang targets return 200 OK and are indexable",
    },
    # CMS & E-commerce (previously missing)
    "cms_detected": {
        "name": "CMS / E-Commerce Platform Detected",
        "impact": "Informational fingerprint identifying the underlying CMS or storefront platform for tailored technical SEO guidance.",
        "guidance": "No remediation required. Use the detected platform context when configuring SEO plugins, templates, and caching.",
        "expected": "Informational platform fingerprint",
    },
    "category_canonical_missing": {
        "name": "Category Page Missing Canonical Tag",
        "impact": "Un-canonicalized category/collection pages risk duplicate URL proliferation when sorted, filtered, or paginated.",
        "guidance": "Emit an absolute self-referencing <link rel='canonical'> on primary category pages and point parameterized views to the base URL.",
        "expected": "Valid absolute canonical tag on category/collection pages",
    },
    "faceted_navigation_unrestricted": {
        "name": "Unrestricted Faceted Navigation URLs",
        "impact": "Indexable multi-parameter filter/sort URLs can generate crawl traps, thin duplicates, and wasted crawl budget.",
        "guidance": "Canonicalize filtered URLs to their parent category, apply noindex where appropriate, or block low-value parameters.",
        "expected": "Faceted parameter URLs canonicalized, noindexed, or controlled",
    },
    "product_out_of_stock_indexable": {
        "name": "Out-of-Stock Product Page Indexable",
        "impact": "Out-of-stock product pages remain indexable; if permanently discontinued this degrades UX and wastes crawl budget.",
        "guidance": "Keep temporarily out-of-stock pages live with clear restock status; 301-redirect or return 410 for permanently discontinued SKUs.",
        "expected": "Clear lifecycle handling for OutOfStock Product entities",
    },
    "product_schema_missing_offers": {
        "name": "Product Schema Missing Offers",
        "impact": "Product JSON-LD without offers/price/availability disqualifies the page from Google Product rich result snippets.",
        "guidance": "Add a valid 'offers' object containing price, priceCurrency, and availability matching visible page data.",
        "expected": "Product schema contains valid 'offers' object",
    },
    # Performance & Delivery
    "response_uncompressed": {
        "name": "Uncompressed HTML Response (>10 KB)",
        "impact": "Large HTML documents transferred without gzip, Brotli, or zstd compression increase TTFB/download latency and bandwidth usage.",
        "guidance": "Enable gzip or Brotli (br) compression at the origin server, reverse proxy, or CDN for text/html responses.",
        "expected": "Content-Encoding: gzip, br, zstd, or deflate",
    },
    "missing_cache_control": {
        "name": "Missing Cache-Control / Expires Header",
        "impact": "Without explicit cache directives, browsers and intermediaries cannot deterministically reuse responses.",
        "guidance": "Configure appropriate Cache-Control headers (e.g., max-age / s-maxage / stale-while-revalidate) per page cacheability.",
        "expected": "Explicit Cache-Control or Expires response header",
    },
    "excessive_scripts": {
        "name": "High Script Resource Count (>=12)",
        "impact": "Loading many separate script assets increases network contention and main-thread parsing/execution overhead.",
        "guidance": "Audit third-party tags, remove unused scripts, defer non-critical JS, and bundle where appropriate.",
        "expected": "Fewer than 12 external script resources per page",
    },
    "excessive_stylesheets": {
        "name": "High Stylesheet Resource Count (>=8)",
        "impact": "Numerous external stylesheets can delay First Contentful Paint due to render-blocking CSS requests.",
        "guidance": "Consolidate CSS bundles, inline critical CSS, and defer non-critical stylesheets.",
        "expected": "Fewer than 8 external stylesheet resources per page",
    },
    # Sitemap & Hreflang
    "sitemap_missing": {
        "name": "XML Sitemap Not Discovered",
        "impact": "Search engines lose an explicit index of canonical URLs, which can slow discovery on large or deeply nested sites.",
        "guidance": "Generate a valid XML sitemap listing only canonical 200 OK indexable URLs and declare it via Sitemap: in robots.txt.",
        "expected": "Accessible XML sitemap declared in robots.txt or /sitemap.xml",
    },
    "sitemap_contains_noindex": {
        "name": "Sitemap Contains Noindex URL",
        "impact": "Including noindex URLs in an XML sitemap creates contradictory crawl and indexation signals.",
        "guidance": "Remove noindex URLs from sitemap generation or remove the noindex directive if the URL should be indexed.",
        "expected": "All sitemap URLs are indexable (no meta robots or X-Robots-Tag noindex)",
    },
    "sitemap_contains_non_200": {
        "name": "Sitemap Contains Non-200 URL",
        "impact": "Redirecting (3xx) or failing (4xx/5xx) URLs in XML sitemaps waste crawl budget and weaken sitemap hygiene.",
        "guidance": "Ensure XML sitemaps contain strictly final canonical URLs returning HTTP 200 OK.",
        "expected": "All sitemap URLs return HTTP 200 OK directly",
    },
    "hreflang_missing_self_reference": {
        "name": "Hreflang Missing Self-Reference",
        "impact": "Google recommends every page in an hreflang cluster include a self-referencing alternate tag matching its canonical URL.",
        "guidance": "Add a <link rel='alternate' hreflang='<lang>' href='<self-canonical>'> entry on each localized page.",
        "expected": "Self-referencing hreflang tag present on all localized pages",
    },
    # GEO / AI Search (Informational Only)
    "llms_txt_missing": {
        "name": "Optional /llms.txt Not Found",
        "impact": "Informational only. /llms.txt is an emerging optional convention and does not affect Google Search rankings.",
        "guidance": "Optionally publish a concise Markdown /llms.txt listing authoritative documentation and key pages.",
        "expected": "Optional /llms.txt (not required for SEO)",
    },
    "llms_txt_format_note": {
        "name": "Optional /llms.txt Format Note",
        "impact": "Informational only. Adding a top-level '# Title' heading and Markdown links improves readability for LLM parsers.",
        "guidance": "Structure /llms.txt with an H1 heading, short summary, and categorized Markdown links.",
        "expected": "Valid Markdown H1 and links if /llms.txt is used",
    },
    "ai_crawlers_blocked_robots": {
        "name": "AI Crawlers Explicitly Blocked in robots.txt",
        "impact": "Informational governance note. Explicitly blocking AI user-agents restricts access for those crawlers by site policy.",
        "guidance": "Review robots.txt rules against your intended AI visibility policy; no change is required if blocking is intentional.",
        "expected": "Intentional robots.txt policy for AI user-agents",
    },
    "js_rendering_dependent": {
        "name": "Content May Depend on JavaScript Rendering",
        "impact": "Pages with minimal static HTML text may be partially invisible to non-JS crawlers and AI fetchers.",
        "guidance": "Verify rendered content with SSR/SSG/pre-rendering or enable local headless browser rendering during QA.",
        "expected": "Primary content accessible in static HTML response",
    },
    "og_url_differs_canonical": {
        "name": "og:url Differs From Canonical URL",
        "impact": "Mismatched og:url and rel=canonical values split Open Graph share signals from search canonicalization.",
        "guidance": "Update <meta property='og:url'> to match the page's exact canonical URL.",
        "expected": "og:url equals rel=canonical",
    },
    "sitemap_missing_indexable_page": {
        "name": "Indexable Page Missing From XML Sitemap",
        "impact": "Crawled canonical 200 OK pages omitted from the sitemap rely solely on link discovery.",
        "guidance": "Add canonical indexable 200 OK pages to your XML sitemap generation pipeline.",
        "expected": "All primary indexable pages included in sitemap.xml",
    },
    "pinch_zoom_disabled": {
        "name": "Pinch-to-Zoom Disabled in Viewport",
        "impact": "Setting user-scalable=no or maximum-scale=1 prevents users from zooming on mobile, failing WCAG 2.1 resize criteria.",
        "guidance": "Use <meta name='viewport' content='width=device-width, initial-scale=1'> without zoom restrictions.",
        "expected": "Mobile viewport allows user scaling/zooming",
    },
    "canonical_points_to_noindex": {
        "name": "Canonical Points to Noindex Page",
        "impact": "Canonicalizing to a noindexed URL sends contradictory signals and risks dropping the source page from search indexing.",
        "guidance": "Point rel='canonical' exclusively to an indexable, canonical 200 OK URL.",
        "expected": "Canonical target is indexable (no noindex directive)",
    },
    "form_field_without_label": {
        "name": "Form Field Without Accessible Label",
        "impact": "Unlabeled form inputs violate WCAG 4.1.2 / 1.3.1, preventing assistive technologies from identifying field purpose.",
        "guidance": "Associate a <label for='id'> element with every input/select/textarea, or provide a descriptive aria-label/aria-labelledby.",
        "expected": "Every visible form control has an accessible name",
    },
    "aria_reference_missing_id": {
        "name": "ARIA Reference Points to Missing ID",
        "impact": "Broken aria-labelledby/aria-describedby/aria-controls ID references cause missing accessible names or broken relationships (WCAG 4.1.2).",
        "guidance": "Ensure every referenced ID exists on the same page, or update/remove the stale ARIA reference.",
        "expected": "All ARIA ID references resolve to existing element IDs",
    },
    "link_without_accessible_name": {
        "name": "Link Without Accessible Name",
        "impact": "Hyperlinks lacking text, aria-label, title, or descriptive image alt violate WCAG 2.4.4 / 4.1.2.",
        "guidance": "Add visible descriptive text, aria-label, or non-empty alt text on wrapped images.",
        "expected": "All <a> links expose an accessible name",
    },
    "broken_image": {
        "name": "Broken Image Resource (4xx/5xx)",
        "impact": "Verified broken image URLs fail to render for users and degrade page quality and trust.",
        "guidance": "Verify the image URL path, restore the missing asset on the server/CDN, or remove the broken <img> tag.",
        "expected": "All referenced image URLs return HTTP 200 OK",
    },
    "title_duplicate_brand_suffix": {
        "name": "Duplicate Brand Suffix in Title",
        "impact": "Repeated trailing brand segments (e.g. '| Brand | Brand') waste SERP pixel width and indicate a double title template.",
        "guidance": "Fix the framework/CMS title template (e.g. Next.js metadata `title.template`) or remove the manual suffix from page-level titles.",
        "expected": "Brand name appears at most once in <title>",
    },
    "image_heavy_file": {
        "name": "Heavy Image File (> 100 KB)",
        "impact": "Large image payloads slow LCP, consume mobile bandwidth, and can waste bytes when intrinsic dimensions are small.",
        "guidance": "Re-encode as optimized WebP/AVIF, resize to displayed dimensions, and ensure Next.js/CDN image optimization is active.",
        "expected": "Image payload <= 100 KB",
    },
    "resource_blocked_by_robots": {
        "name": "Subresource Blocked by robots.txt",
        "impact": "Crawlers cannot fetch blocked subresources during rendering. Intentional private API blocks are normal; blocked public assets can impair indexing.",
        "guidance": "Verify the matched Disallow line in robots.txt and add an Allow rule if the asset must be rendered by search engines.",
        "expected": "Public rendering assets allowed by robots.txt",
    },
    "content_duplicate_exact": {
        "name": "Exact Duplicate Page Content (MD5)",
        "impact": "Multiple indexable URLs returning identical normalized body text dilute ranking signals and risk canonical confusion.",
        "guidance": "Consolidate duplicates via 301 redirect, rel='canonical', or unique page copy.",
        "expected": "Unique body content hash per indexable URL",
    },
}


def get_issue_knowledge(code: str) -> dict[str, str]:
    """Retrieve technical knowledge for a given issue code with safe fallbacks."""
    if code in ISSUE_TECHNICAL_KNOWLEDGE:
        return ISSUE_TECHNICAL_KNOWLEDGE[code]

    # Clean fallback for future or unknown rule codes
    clean_name = code.replace("_", " ").title()
    return {
        "name": clean_name,
        "impact": (
            "Identified technical condition requires review to ensure optimal search engine "
            "crawling and ranking."
        ),
        "guidance": (
            "Inspect the affected page markup and server headers to resolve the diagnostic "
            "finding."
        ),
        "expected": "Standard technical SEO configuration",
    }


def extract_evidence(details: dict[str, Any]) -> tuple[str, str, str]:
    """Extract measured value, expected value, and technical context from issue details.

    Returns:
        (measured_value, expected_value, context_summary)
    """
    measured = "-"
    expected = "-"
    context = ""

    # Status / HTTP errors
    if "status_code" in details:
        measured = f"HTTP {details['status_code']}"
        expected = "HTTP 200"
    elif "target_status" in details:
        measured = f"Target HTTP {details['target_status']}"
        expected = "HTTP 200"

    # Length thresholds
    if "length" in details:
        measured = f"{details['length']} chars"
        if "min_length" in details:
            expected = f">={details['min_length']} chars"
        elif "max_length" in details:
            expected = f"<={details['max_length']} chars"

    # Headings count
    if "h1_count" in details:
        measured = f"{details['h1_count']} H1 tags"
        expected = "1 H1 tag"

    # Open Graph URL vs canonical URL mismatch
    if "og_url" in details and "canonical_url" in details and details.get("og_url"):
        measured = str(details["og_url"])
        expected = str(details["canonical_url"])
        context = f"og:url '{measured}' differs from canonical '{expected}'"
    # Canonical URLs
    elif "canonical_url" in details:
        c_url = str(details["canonical_url"])
        redirect_status = details.get("redirect_status")
        final_status = details.get("final_status")
        target_status = details.get("target_status")
        if redirect_status is not None:
            if final_status is not None:
                measured = f"HTTP {redirect_status} -> HTTP {final_status}"
            else:
                measured = f"HTTP {redirect_status} redirect"
            expected = "Direct 200 OK canonical URL (no redirect)"
        elif isinstance(target_status, int) and 300 <= target_status < 400:
            if final_status is not None:
                measured = f"HTTP {target_status} -> HTTP {final_status}"
            else:
                measured = f"HTTP {target_status} redirect"
            expected = "Direct 200 OK canonical URL (no redirect)"
        elif target_status is not None:
            measured = f"Target HTTP {target_status}"
            expected = "Direct 200 OK canonical URL"
        else:
            measured = c_url
            expected = "Direct 200 OK canonical URL"

    # Images
    if "missing_alt_count" in details:
        measured = f"{details['missing_alt_count']} images missing alt"
        expected = "alt attribute on all images"
    elif "empty_alt_count" in details:
        measured = f"{details['empty_alt_count']} images with alt=''"
        expected = "Descriptive alt text"
    elif "missing_dimensions_count" in details:
        measured = f"{details['missing_dimensions_count']} images missing dimensions"
        expected = "Explicit width and height on all images"

    # URL & Content metrics
    if "url_length" in details:
        measured = f"{details['url_length']} chars"
        expected = f"<={details.get('max_length', 115)} chars"
    elif "word_count" in details:
        measured = f"{details['word_count']} words"
        expected = ">= 200 words"

    # Redirects
    if "hops_count" in details:
        measured = f"{details['hops_count']} hops"
        expected = "1 direct hop"

    # Internal links to redirect
    if measured == "-" and details.get("redirect_status") is not None:
        r_stat = details["redirect_status"]
        f_stat = details.get("final_status")
        measured = f"HTTP {r_stat} -> {f_stat}" if f_stat is not None else f"HTTP {r_stat}"
        expected = "Direct HTTP 200 URL"

    # Duplicate content evidence (titles, meta descriptions, H1s)
    if "duplicate_count" in details:
        measured = f"{details['duplicate_count']} pages share"
    if "meta_description" in details and details["meta_description"]:
        desc_preview = str(details["meta_description"]).strip()
        if len(desc_preview) > 140:
            desc_preview = desc_preview[:137] + "..."
        expected = expected if expected != "-" else "Unique meta description"
    else:
        desc_preview = ""

    # ARIA missing ID references
    aria_refs_ctx = ""
    missing_refs = details.get("missing_refs")
    if isinstance(missing_refs, list) and missing_refs:
        measured = f"{len(missing_refs)} missing ID(s)"
        expected = "Valid in-page element IDs"
        formatted_refs = []
        for ref in missing_refs[:5]:
            if isinstance(ref, dict):
                attr = ref.get("attribute") or "aria-*"
                mid = ref.get("missing_id") or "?"
                formatted_refs.append(f'{attr}="{mid}"')
        if formatted_refs:
            aria_refs_ctx = "Missing ARIA ref: " + ", ".join(formatted_refs)

    # Non-reciprocal hreflang evidence
    hreflang_ctx = ""
    non_recip = details.get("non_reciprocal_targets")
    if isinstance(non_recip, list) and non_recip:
        measured = f"{len(non_recip)} missing return"
        expected = "Bidirectional hreflang links"
        sample_targets = ", ".join(str(t) for t in non_recip[:3])
        extra = f" (+{len(non_recip) - 3} more)" if len(non_recip) > 3 else ""
        hreflang_ctx = f"No return link from: {sample_targets}{extra}"

    # Screaming Frog parity evidence
    if "size_kb" in details:
        dims_str = f" ({details['dimensions']})" if details.get("dimensions") else ""
        measured = f"{details['size_kb']} KB{dims_str}"
        expected = f"<= {details.get('max_kb', 100.0)} KB"
    elif "matched_robots_line" in details:
        measured = str(details.get("matched_robots_line") or "Disallowed")
        expected = "Allowed (if public asset)"
    elif "content_hash" in details:
        measured = f"MD5 {str(details['content_hash'])[:10]}..."
        expected = "Unique MD5 hash"
    elif "duplicate_segment" in details:
        measured = f"Repeated '{details['duplicate_segment']}'"
        expected = "Single brand suffix"

    # Additional context
    context_parts: list[str] = []
    if desc_preview:
        context_parts.append(f"Meta description: '{desc_preview}'")
    if "title" in details and details["title"] and "duplicate_count" in details:
        t_prev = str(details["title"]).strip()
        if len(t_prev) > 120:
            t_prev = t_prev[:117] + "..."
        context_parts.append(f"Title: '{t_prev}'")
    if "h1" in details and details["h1"] and "duplicate_count" in details:
        h_prev = str(details["h1"]).strip()
        if len(h_prev) > 120:
            h_prev = h_prev[:117] + "..."
        context_parts.append(f"H1: '{h_prev}'")
    if aria_refs_ctx:
        context_parts.append(aria_refs_ctx)
    if hreflang_ctx:
        context_parts.append(hreflang_ctx)
    if "canonical_url" in details and details["canonical_url"]:
        context_parts.append(f"Canonical: {details['canonical_url']}")
    if details.get("redirect_status") is not None:
        redir_note = f"Initial response: HTTP {details['redirect_status']}"
        if details.get("final_status") is not None:
            redir_note += f" (final: HTTP {details['final_status']})"
        context_parts.append(redir_note)
    if "target_url" in details:
        context_parts.append(f"Target: {details['target_url']}")
    if "final_url" in details and details["final_url"]:
        context_parts.append(f"Final destination: {details['final_url']}")
    err_val = details.get("error") or details.get("target_error")
    if err_val:
        context_parts.append(f"Error: {err_val}")
    if "anchor_text" in details and details["anchor_text"]:
        context_parts.append(f"Anchor: '{details['anchor_text']}'")
    if details.get("image_url"):
        img_u = str(details["image_url"])
        context_parts.append(f"Image: {img_u}")
        if details.get("status_code") == 403 and (
            details.get("is_third_party") or "googleapis.com" in img_u.lower()
        ):
            context_parts.append(
                "Note: HTTP 403 from third-party host — may be API-key/Referer or bot restriction; verify manually in browser"
            )
    if details.get("resource_url"):
        context_parts.append(f"Resource: {details['resource_url']}")
    if details.get("content_type"):
        context_parts.append(f"Type: {details['content_type']}")
    if details.get("small_dimension_bloat"):
        context_parts.append("Oversized bytes for small dimensions")

    context = " | ".join(context_parts)
    return measured, expected, context
