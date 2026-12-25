"""Multilingual UI string catalog for PDF reports (English, French, Arabic).

Keeps report generation 100% offline with zero external translation APIs.
All Arabic strings are automatically reshaped and reordered via
``engine.reports.bidi.shape_bidi_text`` when rendered for ReportLab.
"""

from __future__ import annotations

from typing import Final

from engine.reports.bidi import shape_bidi_text

SUPPORTED_REPORT_LANGUAGES: Final[tuple[str, ...]] = ("en", "fr", "ar")

_STRINGS: Final[dict[str, dict[str, str]]] = {
    # Document titles & headers
    "client_doc_title": {
        "en": "WEBSITE SEO AUDIT REPORT",
        "fr": "RAPPORT D'AUDIT SEO DU SITE WEB",
        "ar": "تقرير تدقيق تحسين محركات البحث (SEO)",
    },
    "dev_doc_title": {
        "en": "SEO TECHNICAL AUDIT & DEVELOPER REPORT",
        "fr": "AUDIT SEO TECHNIQUE & RAPPORT DÉVELOPPEUR",
        "ar": "التقرير التقني لتدقيق SEO للمطوّر",
    },
    "action_plan_title": {
        "en": "RECOMMENDED ACTION PLAN",
        "fr": "PLAN D'ACTION RECOMMANDÉ",
        "ar": "خطة العمل الموصى بها",
    },
    "label_client_report": {
        "en": "Client Report",
        "fr": "Rapport Client",
        "ar": "تقرير العميل",
    },
    "label_dev_report": {
        "en": "Technical Developer Report",
        "fr": "Rapport Technique Développeur",
        "ar": "التقرير التقني للمطوّر",
    },
    "target_domain": {
        "en": "Target Domain:",
        "fr": "Domaine cible :",
        "ar": "النطاق المستهدف:",
    },
    "audit_date": {
        "en": "Audit Date:",
        "fr": "Date de l'audit :",
        "ar": "تاريخ التدقيق:",
    },
    "project": {
        "en": "Project:",
        "fr": "Projet :",
        "ar": "المشروع:",
    },
    # KPI labels
    "kpi_total_pages": {
        "en": "TOTAL PAGES",
        "fr": "PAGES ANALYSÉES",
        "ar": "إجمالي الصفحات",
    },
    "kpi_pages_findings": {
        "en": "PAGES W/ FINDINGS*",
        "fr": "PAGES AVEC CONSTATS*",
        "ar": "صفحات بها ملاحظات*",
    },
    "kpi_critical": {
        "en": "CRITICAL ISSUES",
        "fr": "PROBLÈMES CRITIQUES",
        "ar": "مشاكل حرجة",
    },
    "kpi_warnings": {
        "en": "WARNINGS",
        "fr": "AVERTISSEMENTS",
        "ar": "تحذيرات",
    },
    "kpi_health_score": {
        "en": "HEALTH SCORE",
        "fr": "SCORE DE SANTÉ",
        "ar": "مؤشر الصحة",
    },
    # Badges
    "badge_critical": {
        "en": "CRITICAL",
        "fr": "CRITIQUE",
        "ar": "حرج",
    },
    "badge_warning": {
        "en": "WARNING",
        "fr": "ALERTE",
        "ar": "تحذير",
    },
    "badge_info": {
        "en": "INFO",
        "fr": "INFO",
        "ar": "معلومة",
    },
    "badge_passed": {
        "en": "PASSED",
        "fr": "VALIDÉ",
        "ar": "سليم",
    },
    # Client Report sections
    "exec_overview": {
        "en": "Executive Overview",
        "fr": "Synthèse exécutive",
        "ar": "الملخص التنفيذي",
    },
    "exec_overview_intro": {
        "en": "This report summarizes what was reviewed on your website in plain language, highlights the most important problems affecting visitors or search visibility, and outlines a clear order for improvements.",
        "fr": "Ce rapport résume en langage clair les éléments vérifiés sur votre site web, met en évidence les principaux points à améliorer pour les visiteurs et la visibilité dans les moteurs de recherche, et propose un ordre de priorité.",
        "ar": "يلخّص هذا التقرير نتائج فحص موقعك الإلكتروني بلغة واضحة وبسيطة، ويُبرز أهم المشاكل التي تؤثر على الزوار أو الظهور في محركات البحث، مع ترتيب واضح لأولويات التحسين.",
    },
    "score_footnote": {
        "en": "* 'Pages w/ Findings' counts any page with at least one recorded observation (including optional informational notices and private/non-indexable pages), not only serious errors. The Health Score is an internal diagnostic benchmark based on confirmed critical and warning findings relative to pages reviewed. Informational notices do not lower the score. It is not an official Google ranking score or guarantee.",
        "fr": "* « Pages avec constats » compte toute page comportant au moins une observation enregistrée (y compris les notes informatives optionnelles et les pages privées/non indexables), pas uniquement les erreurs graves. Le score de santé est un indicateur interne basé sur les constats critiques et avertissements confirmés. Les notes informatives ne réduisent pas le score.",
        "ar": "* يَعُدّ بند «صفحات بها ملاحظات» أي صفحة سُجّلت عليها ملاحظة واحدة على الأقل (بما في ذلك الملاحظات الاختيارية والصفحات الخاصة أو غير القابلة للفهرسة)، وليس الأخطاء الخطيرة فقط. مؤشر الصحة هو مقياس تشخيصي داخلي مبني على المشاكل الحرجة والتحذيرات المؤكدة، ولا تنقصه الملاحظات المعلوماتية.",
    },
    "findings_summary": {
        "en": "Findings Summary (Note: One page can have multiple findings)",
        "fr": "Résumé des constats (une même page peut avoir plusieurs constats)",
        "ar": "ملخص الملاحظات (يمكن للصفحة الواحدة أن تحتوي على أكثر من ملاحظة)",
    },
    "area_scorecard": {
        "en": "Area-by-Area Summary Scorecard",
        "fr": "Tableau récapitulatif par domaine",
        "ar": "بطاقة التقييم حسب كل مجال",
    },
    "what_we_found": {
        "en": "What We Found by Area",
        "fr": "Détail des constats par domaine",
        "ar": "ما وجدناه حسب كل مجال",
    },
    "what_we_found_intro": {
        "en": "Each section below explains what was found, why it matters to your business or visitors, and the recommended next step. Full technical evidence is kept separately in the Developer Report.",
        "fr": "Chaque section ci-dessous explique ce qui a été observé, pourquoi c'est important pour votre activité ou vos visiteurs, et la prochaine étape recommandée. Les preuves techniques complètes figurent dans le Rapport Développeur.",
        "ar": "يشرح كل قسم أدناه ما تم اكتشافه، ولماذا يهم نشاطك أو زوار موقعك، وما هي الخطوة التالية الموصى بها. التفاصيل التقنية الكاملة موجودة في التقرير التقني للمطوّر.",
    },
    "what_working_well": {
        "en": "What Is Working Well (Verified Results)",
        "fr": "Ce qui fonctionne bien (résultats vérifiés)",
        "ar": "الجوانب السليمة (نتائج مؤكدة)",
    },
    "scope_limitations": {
        "en": "Report Scope & Limitations",
        "fr": "Périmètre du rapport et limites",
        "ar": "نطاق التقرير والحدود",
    },
    "prioritized_next_steps": {
        "en": "Prioritized Next Steps",
        "fr": "Prochaines étapes par ordre de priorité",
        "ar": "الخطوات التالية حسب الأولوية",
    },
    "implementation_roadmap": {
        "en": "Implementation Roadmap (Top Findings)",
        "fr": "Feuille de route de mise en œuvre (principaux constats)",
        "ar": "خارطة طريق التنفيذ (أهم الملاحظات)",
    },
    "outside_audit_title": {
        "en": "Checks Outside This Automated Audit",
        "fr": "Vérifications hors de cet audit automatisé",
        "ar": "فحوصات خارج نطاق هذا التدقيق الآلي",
    },
    # Table headers
    "th_area": {"en": "Website Area", "fr": "Domaine du site", "ar": "مجال الموقع"},
    "th_status": {"en": "Status", "fr": "Statut", "ar": "الحالة"},
    "th_critical": {"en": "Critical", "fr": "Critique", "ar": "حرج"},
    "th_warnings": {"en": "Warnings", "fr": "Alertes", "ar": "تحذيرات"},
    "th_notes": {"en": "Notes", "fr": "Notes", "ar": "ملاحظات"},
    "th_module": {"en": "Module", "fr": "Module", "ar": "الوحدة"},
    "th_score": {"en": "Score", "fr": "Score", "ar": "النسبة"},
    "th_grade": {"en": "Grade", "fr": "Note", "ar": "التقييم"},
    "th_priority": {"en": "Priority", "fr": "Priorité", "ar": "الأولوية"},
    "th_focus_item": {"en": "Focus Item", "fr": "Point prioritaire", "ar": "البند"},
    "th_count": {"en": "Count", "fr": "Nb.", "ar": "العدد"},
    "th_effort": {"en": "Est. Effort", "fr": "Effort est.", "ar": "الجهد التقديري"},
    "th_impact": {"en": "Expected Impact", "fr": "Impact attendu", "ar": "الأثر المتوقع"},
    "th_url": {"en": "Affected URL", "fr": "URL concernée", "ar": "الرابط المتأثر"},
    "th_measured": {"en": "Measured", "fr": "Mesuré", "ar": "المُقاس"},
    "th_expected": {"en": "Expected", "fr": "Attendu", "ar": "المتوقع"},
    "th_context": {"en": "Technical Context / Details", "fr": "Contexte technique / Détails", "ar": "السياق التقني / التفاصيل"},
    # Finding card labels
    "card_what": {"en": "What we found:", "fr": "Constat :", "ar": "ما وجدناه:"},
    "card_why": {"en": "Why it matters:", "fr": "Pourquoi c'est important :", "ar": "لماذا هذا مهم:"},
    "card_action": {"en": "Recommended next step:", "fr": "Action recommandée :", "ar": "الخطوة الموصى بها:"},
    "card_verify": {"en": "How to verify:", "fr": "Comment vérifier :", "ar": "كيفية التحقق:"},
    "card_examples": {"en": "Example page(s):", "fr": "Exemple(s) de page :", "ar": "أمثلة لصفحات:"},
    # Developer report sections
    "dev_sec_1": {
        "en": "1. Audit Metrics & Crawl Matrix",
        "fr": "1. Indicateurs d'audit & matrice d'exploration",
        "ar": "1. مؤشرات التدقيق ومصفوفة الزحف",
    },
    "dev_sec_2": {
        "en": "2. Diagnostic Issue Inventory",
        "fr": "2. Inventaire des problèmes diagnostiqués",
        "ar": "2. جرد المشاكل التقنية المكتشفة",
    },
    "dev_sec_3": {
        "en": "3. Detailed Technical Findings & Repair Guidance",
        "fr": "3. Constats techniques détaillés & guide de correction",
        "ar": "3. التفاصيل التقنية وإرشادات الإصلاح",
    },
    "dev_sec_4": {
        "en": "4. Technical Appendices",
        "fr": "4. Annexes techniques",
        "ar": "4. الملاحق التقنية",
    },
    "dev_sec_5": {
        "en": "5. Validation, Manual Verification & Limitations",
        "fr": "5. Validation, vérification manuelle & limites",
        "ar": "5. التحقق وإعادة الاختبار والحدود",
    },
    # Area display names
    "area_indexability": {
        "en": "Search Visibility & Page Access",
        "fr": "Visibilité & accès aux pages",
        "ar": "الظهور في البحث والوصول للصفحات",
    },
    "area_content": {
        "en": "Page Titles, Summaries & Readability",
        "fr": "Titres, résumés & lisibilité",
        "ar": "العناوين والأوصاف وجودة المحتوى",
    },
    "area_links": {
        "en": "Links & Website Navigation",
        "fr": "Liens & navigation interne",
        "ar": "الروابط والتنقل داخل الموقع",
    },
    "area_http": {
        "en": "Website Reliability & Page Speed",
        "fr": "Fiabilité & réponses serveur",
        "ar": "استقرار الموقع واستجابة الخادم",
    },
    "area_performance": {
        "en": "Loading Speed & Delivery",
        "fr": "Vitesse de chargement & diffusion",
        "ar": "سرعة التحميل والأداء",
    },
    "area_images": {
        "en": "Images & Visual Presentation",
        "fr": "Images & présentation visuelle",
        "ar": "الصور والعرض المرئي",
    },
    "area_security": {
        "en": "Visitor Safety & Trust Observations",
        "fr": "Sécurité des visiteurs & confiance",
        "ar": "أمان الزوار والثقة",
    },
    "area_social": {
        "en": "Social Sharing Appearance",
        "fr": "Aperçu sur les réseaux sociaux",
        "ar": "المظهر عند المشاركة الاجتماعية",
    },
    "area_structured_data": {
        "en": "Enhanced Search Details",
        "fr": "Données structurées & résultats enrichis",
        "ar": "البيانات المنظمة (Schema)",
    },
    "area_international": {
        "en": "Multiple Languages & Regions",
        "fr": "Multilingue & ciblage régional",
        "ar": "تعدد اللغات والمناطق",
    },
    "area_cms_ecommerce": {
        "en": "Platform & Storefront Structure",
        "fr": "Structure CMS & e-commerce",
        "ar": "بنية المنصة والمتجر",
    },
    "area_accessibility": {
        "en": "Accessibility & Usability",
        "fr": "Accessibilité & utilisabilité",
        "ar": "إمكانية الوصول وسهولة الاستخدام",
    },
    "area_ai_search": {
        "en": "AI Search & Readiness (Optional)",
        "fr": "Recherche IA & préparation (optionnel)",
        "ar": "جاهزية البحث بالذكاء الاصطناعي (اختياري)",
    },
    # Priorities
    "prio_1_title": {
        "en": "Priority 1 — Fix Important Problems First",
        "fr": "Priorité 1 — Corriger d'abord les problèmes critiques",
        "ar": "الأولوية 1 — إصلاح المشاكل المهمة أولاً",
    },
    "prio_2_title": {
        "en": "Priority 2 — Improve Search Presentation and Visitor Experience",
        "fr": "Priorité 2 — Améliorer la présentation SEO et l'expérience visiteur",
        "ar": "الأولوية 2 — تحسين الظهور وتجربة الزائر",
    },
    "prio_3_title": {
        "en": "Priority 3 — Optional Improvements and Ongoing Maintenance",
        "fr": "Priorité 3 — Améliorations optionnelles et maintenance continue",
        "ar": "الأولوية 3 — تحسينات اختيارية وصيانة مستمرة",
    },
    # Keyword Intelligence sections
    "kw_client_title": {
        "en": "Content & Keyword Opportunities (Extracted from Site)",
        "fr": "Opportunités de contenu & mots-clés (extraits du site)",
        "ar": "فرص المحتوى والكلمات المفتاحية (مستخرجة من الموقع)",
    },
    "kw_client_intro": {
        "en": "Top recurring topics extracted directly from crawled pages. Search volume, CPC, and keyword difficulty require an external data provider or CSV/JSON import and are never fabricated.",
        "fr": "Principaux thèmes extraits directement des pages explorées. Le volume de recherche, le CPC et la difficulté nécessitent une source externe ou un import CSV/JSON et ne sont jamais inventés.",
        "ar": "أبرز المواضيع المستخرجة مباشرة من الصفحات المزحوف عليها. حجم البحث وتكلفة النقرة وصعوبة الكلمة تتطلب مصدراً خارجياً أو استيراد CSV/JSON ولا يتم اختلاقها أبداً.",
    },
    "kw_dev_title": {
        "en": "Keyword Intelligence & Potential Topic Overlap",
        "fr": "Intelligence sémantique & chevauchement potentiel de sujets",
        "ar": "ذكاء الكلمات المفتاحية وتداخل المواضيع المحتمل",
    },
    "kw_th_term": {"en": "Keyword / Topic", "fr": "Mot-clé / Thème", "ar": "الكلمة المفتاحية"},
    "kw_th_intent": {"en": "Intent", "fr": "Intention", "ar": "النية"},
    "kw_th_cluster": {"en": "Cluster", "fr": "Groupe", "ar": "المجموعة"},
    "kw_th_pages": {"en": "Pages", "fr": "Pages", "ar": "الصفحات"},
    "kw_th_freq": {"en": "Freq", "fr": "Fréq.", "ar": "التكرار"},
    "kw_th_score": {"en": "Relevance", "fr": "Pertinence", "ar": "الأهمية"},
    "kw_th_cannib": {"en": "Overlap", "fr": "Chevauchement", "ar": "تداخل"},
    "kw_th_lang": {"en": "Lang", "fr": "Langue", "ar": "اللغة"},
    "kw_origin_note": {
        "en": "Origin: local statistical extraction from crawled HTML only (extracted_content). External metrics (search volume, CPC, KD, live SERP rank) are unavailable unless imported.",
        "fr": "Origine : extraction statistique locale depuis le HTML exploré uniquement (extracted_content). Les métriques externes (volume, CPC, KD, positions SERP) sont indisponibles sauf import.",
        "ar": "المصدر: استخراج إحصائي محلي من محتوى HTML فقط (extracted_content). المقاييس الخارجية (حجم البحث، CPC، KD، الترتيب المباشر) غير متوفرة إلا عبر الاستيراد.",
    },
    # Executive summary & verification strings
    "outside_audit_body": {
        "en": "This automated audit reviews publicly accessible HTML pages, links, metadata, images, structured data, and site files (robots.txt, sitemaps, and optional llms.txt). It does not measure real-user Core Web Vitals (field data), Google Search Console indexation reports, external backlink authority, paid ads, or business content quality. Re-run this audit after your developer completes Priority 1 and Priority 2 items to verify measurable progress.",
        "fr": "Cet audit automatisé examine les pages HTML publiques, les liens, les métadonnées, les images, les données structurées et les fichiers du site (robots.txt, sitemaps, llms.txt optionnel). Il ne mesure pas les Core Web Vitals réels (données terrain), les rapports Google Search Console, les backlinks externes ni la publicité payante. Relancez l'audit après correction des priorités 1 et 2 pour vérifier les progrès.",
        "ar": "يفحص هذا التدقيق الآلي صفحات HTML العامة، والروابط، والبيانات الوصفية، والصور، والبيانات المنظمة، وملفات الموقع (robots.txt، خرائط الموقع، وllms.txt الاختياري). لا يقيس مؤشرات Core Web Vitals الفعلية للمستخدمين، ولا تقارير Google Search Console، ولا الروابط الخلفية الخارجية. أعد تشغيل التدقيق بعد إصلاح الأولوية 1 و2 للتأكد من التقدم.",
    },
    "verify_optional": {
        "en": "No fix required if intentional. If you choose to make a change, re-run the audit to confirm.",
        "fr": "Aucune correction requise si c'est intentionnel. Si vous modifiez ce point, relancez l'audit pour confirmer.",
        "ar": "لا حاجة للإصلاح إذا كان الأمر مقصوداً. عند إجراء أي تعديل، أعد تشغيل التدقيق للتأكيد.",
    },
    "verify_action": {
        "en": "After updating the affected page(s), re-run the audit and confirm this finding count drops to 0.",
        "fr": "Après correction des pages concernées, relancez l'audit et vérifiez que ce compteur descend à 0.",
        "ar": "بعد تحديث الصفحات المتأثرة، أعد تشغيل التدقيق وتأكد من انخفاض هذا العدد إلى 0.",
    },
    "dev_toc_contents": {
        "en": "Contents:",
        "fr": "Sommaire :",
        "ar": "المحتويات:",
    },
    "yes_label": {"en": "Yes", "fr": "Oui", "ar": "نعم"},
    "no_label": {"en": "No", "fr": "Non", "ar": "لا"},
    "roadmap_intro": {
        "en": "Actions below are grouped by urgency and based strictly on the actual findings from this audit. Addressing Priority 1 items first resolves the most important barriers for visitors and search engines.",
        "fr": "Les actions ci-dessous sont classées par urgence et reposent strictement sur les constats réels de cet audit. Traiter d'abord la Priorité 1 lève les blocages majeurs pour les visiteurs et les moteurs de recherche.",
        "ar": "تم ترتيب الإجراءات أدناه حسب الأولوية اعتماداً حصرياً على النتائج الفعلية لهذا التدقيق. البدء بالأولوية 1 يعالج أهم العوائق أمام الزوار ومحركات البحث.",
    },
    # Rankings & Competitors block (honest real-or-unavailable)
    "rank_title": {
        "en": "Search Rankings & Page-1 Competitors",
        "fr": "Positions Google & concurrents de première page",
        "ar": "الترتيب في محركات البحث والمنافسون في الصفحة الأولى",
    },
    "rank_unavailable": {
        "en": "No live Google ranking or page-1 competitor snapshots were collected for this audit yet. To include real rankings (e.g. Page 2, Page 5) and competing domains without inventing numbers, import SERP snapshots (CSV/JSON) or connect a SERP provider in Intelligence → SERP & Visibility.",
        "fr": "Aucun relevé réel de positions Google ou de concurrents en première page n'a encore été collecté pour cet audit. Pour afficher de vraies positions (ex. page 2, page 5) et des concurrents réels sans rien inventer, importez des snapshots SERP (CSV/JSON) dans Intelligence → SERP & Visibility.",
        "ar": "لم يتم بعد جمع بيانات حقيقية لترتيب الموقع في Google أو المنافسين في الصفحة الأولى لهذا التدقيق. لعرض ترتيب حقيقي (مثل الصفحة 2 أو الصفحة 5) والمنافسين الفعليين دون اختلاق أي أرقام، استورد بيانات SERP (ملف CSV أو JSON) من قسم Intelligence ← SERP & Visibility.",
    },
    "rank_th_query": {"en": "Keyword", "fr": "Mot-clé", "ar": "الكلمة المفتاحية"},
    "rank_th_pos": {"en": "Position / Page", "fr": "Position / Page", "ar": "الترتيب / الصفحة"},
    "rank_th_domain": {"en": "Ranking Domain", "fr": "Domaine classé", "ar": "النطاق المتصدر"},
    "rank_th_url": {"en": "URL", "fr": "URL", "ar": "الرابط"},
    "dev_steps_heading": {
        "en": "Step-by-Step Fix Instructions:",
        "fr": "Étapes de correction :",
        "ar": "خطوات الإصلاح بالتفصيل:",
    },
    # Executive summary templates
    "exec_title_clean": {
        "en": "Executive Summary: No Critical Problems or Warnings Found",
        "fr": "Synthèse exécutive : aucun problème critique ni alerte détecté",
        "ar": "الملخص التنفيذي: لا توجد مشاكل حرجة أو تحذيرات",
    },
    "exec_title_warn": {
        "en": "Executive Summary: No Critical Blockers — Improvements Identified",
        "fr": "Synthèse exécutive : aucun blocage critique — améliorations identifiées",
        "ar": "الملخص التنفيذي: لا توجد عوائق حرجة — هناك تحسينات مهمة موصى بها",
    },
    "exec_title_crit": {
        "en": "Executive Summary: Priority Problems Require Attention",
        "fr": "Synthèse exécutive : des problèmes prioritaires nécessitent une correction",
        "ar": "الملخص التنفيذي: توجد مشاكل ذات أولوية تحتاج إلى معالجة",
    },
    "exec_body_warn": {
        "en": "We reviewed {pages} page(s) on {domain} and found no critical blockers. {warns} warning(s) affecting search visibility or visitor experience were identified across {affected} page(s). Start with Priority 2 in the Action Plan to strengthen your site's performance.",
        "fr": "Nous avons analysé {pages} page(s) sur {domain} sans détecter de blocage critique. {warns} avertissement(s) affectant la visibilité ou l'expérience visiteur ont été relevés sur {affected} page(s). Commencez par la Priorité 2 du plan d'action.",
        "ar": "قمنا بفحص {pages} صفحة في موقع {domain} ولم نجد عوائق حرجة. تم رصد {warns} تحذيراً يؤثر على الظهور في محركات البحث أو تجربة الزوار. يُنصح بالبدء بالتحسينات الموضحة في خطة العمل (الأولوية 2) لرفع أداء الموقع.",
    },
    "exec_body_crit": {
        "en": "We reviewed {pages} page(s) on {domain} and found {crits} critical finding(s) and {warns} warning(s) across {affected} page(s). Resolve Priority 1 first in the Action Plan.",
        "fr": "Nous avons analysé {pages} page(s) sur {domain} et trouvé {crits} constat(s) critique(s) et {warns} avertissement(s) sur {affected} page(s). Traitez d'abord la Priorité 1 du plan d'action.",
        "ar": "قمنا بفحص {pages} صفحة في موقع {domain} ووجدنا {crits} مشكلة حرجة و{warns} تحذيراً. يُنصح بمعالجة الأولوية 1 أولاً في خطة العمل.",
    },
}


def normalize_report_language(lang: str | None) -> str:
    """Normalize a report language code to one of ``en``, ``fr``, ``ar``."""
    if not lang:
        return "en"
    code = str(lang).strip().lower().split("-")[0].split("_")[0]
    if code in SUPPORTED_REPORT_LANGUAGES:
        return code
    return "en"


def tr(key: str, lang: str = "en", *, shape: bool = True) -> str:
    """Look up a localized PDF string; automatically applies Arabic shaping when ``shape=True``."""
    norm = normalize_report_language(lang)
    entry = _STRINGS.get(key)
    if not entry:
        return key
    val = entry.get(norm) or entry.get("en") or key
    if shape and norm == "ar":
        return shape_bidi_text(val)
    return val
