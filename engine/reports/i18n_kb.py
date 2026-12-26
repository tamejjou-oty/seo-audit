"""Localized plain-language and step-by-step developer knowledge base (EN / FR / AR).

Covers all major SEO audit areas and high-frequency rules with:
- Plain-language Client explanations (what / why / action) in EN, FR, and AR.
- Beginner-friendly, AI-ready Developer step-by-step repair instructions.
- Honest preservation of technical terms (HTTPS, HTML, H1, ARIA, XML, URL, GEO, AI Search).
"""

from __future__ import annotations

from typing import Final

# Localized descriptions for every website area in Client PDF.
AREA_DESCRIPTIONS: Final[dict[str, dict[str, str]]] = {
    "indexability": {
        "fr": "Ces vérifications contrôlent si les moteurs de recherche peuvent trouver et comprendre vos pages. Des blocages ici empêchent vos pages importantes d'apparaître clairement dans Google.",
        "ar": "تتحقق هذه الفحوصات من قدرة محركات البحث على العثور على صفحاتك وفهمها. أي مشكلة هنا قد تمنع ظهور صفحاتك المهمة في نتائج البحث.",
    },
    "content": {
        "fr": "Des titres clairs, des résumés uniques et des sous-titres bien organisés aident les visiteurs à comprendre immédiatement votre offre avant de cliquer.",
        "ar": "العناوين الواضحة والأوصاف الفريدة وتنظيم العناوين الفرعية تساعد الزوار على فهم محتوى كل صفحة بسرعة قبل النقر.",
    },
    "links": {
        "fr": "De bons liens internes guident les visiteurs et les moteurs de recherche facilement d'une page à l'autre, sans impasses ni détours inutiles.",
        "ar": "الروابط السليمة توجه الزوار ومحركات البحث بسهولة بين صفحات الموقع دون روابط معطلة أو تحويلات غير ضرورية.",
    },
    "http": {
        "fr": "Vérifie que votre serveur répond rapidement et sans erreur lorsque les visiteurs ouvrent vos pages.",
        "ar": "تتحقق من استجابة الخادم بشكل سليم وسريع دون أخطاء عند فتح الصفحات.",
    },
    "performance": {
        "fr": "Ces observations mesurent l'efficacité du chargement des pages (compression, cache, nombre de scripts). Un site rapide retient davantage de visiteurs.",
        "ar": "تقيس هذه الملاحظات كفاءة تحميل الصفحات (الضغط، الذاكرة المؤقتة، عدد ملفات JavaScript). السرعة الأفضل تحسّن تجربة الزوار.",
    },
    "images": {
        "fr": "Des images fonctionnelles, compressées et bien décrites renforcent la confiance, l'accessibilité et la vitesse du site.",
        "ar": "الصور السليمة والخفيفة والموصوفة بشكل جيد تعزز الثقة وسرعة التحميل وإمكانية الوصول.",
    },
    "security": {
        "fr": "Contrôles de base liés au HTTPS et à la confiance des visiteurs lors de la navigation.",
        "ar": "فحوصات أساسية متعلقة بأمان HTTPS وثقة الزوار أثناء التصفح.",
    },
    "social": {
        "fr": "Vérifie comment vos pages s'affichent lorsqu'elles sont partagées sur WhatsApp, Facebook, LinkedIn ou X.",
        "ar": "تتحقق من شكل ظهور صفحاتك عند مشاركتها على الشبكات الاجتماعية مثل WhatsApp وFacebook وLinkedIn.",
    },
    "structured_data": {
        "fr": "Les données structurées (Schema) aident Google à mieux comprendre votre entreprise, vos services et vos produits.",
        "ar": "البيانات المنظمة (Schema) تساعد محركات البحث على فهم نشاطك وخدماتك ومنتجاتك بدقة أكبر.",
    },
    "international": {
        "fr": "Si votre site propose plusieurs langues ou pays, les balises hreflang indiquent quelle version afficher à chaque visiteur.",
        "ar": "إذا كان موقعك يدعم عدة لغات أو دول، تساعد روابط hreflang محركات البحث على عرض النسخة المناسبة لكل زائر.",
    },
    "cms_ecommerce": {
        "fr": "Vérifications liées à la structure technique du CMS ou de la boutique en ligne.",
        "ar": "فحوصات مرتبطة بالبنية التقنية للمنصة أو المتجر الإلكتروني.",
    },
    "accessibility": {
        "fr": "Détecte les obstacles structurels pouvant gêner les lecteurs d'écran ou la navigation clavier (ARIA, labels, liens).",
        "ar": "ترصد العوائق البنيوية التي تؤثر على قارئات الشاشة والتنقل بلوحة المفاتيح (مثل مراجع ARIA المفقودة).",
    },
    "ai_search": {
        "fr": "Contrôles optionnels liés à la visibilité dans les assistants IA (AI Search / GEO) et au fichier llms.txt. Ils ne réduisent jamais le score.",
        "ar": "فحوصات اختيارية تتعلق بجاهزية الموقع لمحركات البحث بالذكاء الاصطناعي (AI Search / GEO) وملف llms.txt، ولا تخفّض مؤشر الصحة.",
    },
}

# Localized Client-facing issue explanations.
# Keys match rule codes in engine/analyzer/rules/*.
CLIENT_ISSUES_I18N: Final[dict[str, dict[str, dict[str, str]]]] = {
    "broken_image": {
        "fr": {
            "name": "Image cassée ou inaccessible",
            "what": "Une ou plusieurs images n'ont pas pu se charger (erreur HTTP 4xx ou 5xx).",
            "why": "Des images absentes nuisent à la crédibilité du site et à l'expérience visiteur. Note : un code HTTP 403 provenant d'un service externe (ex. Google Maps) peut être un blocage robot à vérifier dans le navigateur.",
            "action": "Corriger le chemin du fichier, restaurer l'image ou vérifier manuellement l'autorisation de la clé API si c'est un service tiers.",
        },
        "ar": {
            "name": "صورة معطلة أو غير قابلة للتحميل",
            "what": "صورة أو أكثر لم تُحمّل وأرجعت خطأ HTTP 4xx أو 5xx.",
            "why": "الصور المفقودة تضعف المظهر الاحترافي للموقع وثقة الزوار. ملاحظة: رمز HTTP 403 من خدمة خارجية مثل Google Maps قد يكون حظراً آلياً يحتاج تحققاً يدوياً في المتصفح.",
            "action": "تصحيح رابط الصورة أو استرجاع الملف، أو التحقق من إعدادات مفتاح API إذا كانت الصورة من طرف ثالث.",
        },
    },
    "image_heavy_file": {
        "fr": {
            "name": "Image trop lourde (> 100 Ko)",
            "what": "Une ou plusieurs images dépassent 100 Ko.",
            "why": "Les fichiers lourds ralentissent le chargement, surtout sur mobile, ce qui fait fuir une partie des visiteurs.",
            "action": "Compresser et convertir ces images en WebP/AVIF à la taille réelle d'affichage.",
        },
        "ar": {
            "name": "صورة ثقيلة تُبطئ الموقع (> 100 KB)",
            "what": "توجد صورة أو أكثر يتجاوز حجمها 100 KB.",
            "why": "الصور الكبيرة تُبطئ فتح الصفحات خصوصاً على الهواتف، مما يرفع معدل خروج الزوار.",
            "action": "ضغط الصورة وتحويلها إلى صيغة WebP أو AVIF بالأبعاد المناسبة للعرض.",
        },
    },
    "image_empty_alt": {
        "fr": {
            "name": "Images sans texte alternatif (alt='')",
            "what": "Certaines images possèdent un attribut alt vide.",
            "why": "Acceptable pour les visuels purement décoratifs, mais les photos utiles doivent être décrites pour l'accessibilité et Google Images.",
            "action": "Ajouter une courte description sur les images informatives et laisser vides uniquement les éléments décoratifs.",
        },
        "ar": {
            "name": "صور بدون وصف بديل (alt='')",
            "what": "بعض الصور تحتوي على حقل alt فارغ.",
            "why": "هذا مقبول للصور الزخرفية فقط، أما الصور المهمة فيجب وصفها لمساعدة محركات البحث وقارئات الشاشة.",
            "action": "إضافة وصف قصير وواضح للصور المهمة فقط.",
        },
    },
    "image_missing_dimensions": {
        "fr": {
            "name": "Images sans largeur/hauteur définie",
            "what": "Certaines images ne réservent pas leur espace (width / height).",
            "why": "La page peut bouger légèrement pendant le chargement, ce qui dégrade le confort visuel.",
            "action": "Définir width et height sur les balises <img> principales.",
        },
        "ar": {
            "name": "صور بدون أبعاد محددة (width / height)",
            "what": "بعض الصور لا تحجز مكانها قبل اكتمال التحميل.",
            "why": "قد يسبب ذلك تحرك المحتوى أثناء فتح الصفحة (CLS) مما يزعج الزائر.",
            "action": "تحديد عرض وارتفاع واضحين لعناصر الصور الرئيسية.",
        },
    },
    "sitemap_missing_indexable_page": {
        "fr": {
            "name": "Pages publiques absentes du Sitemap XML",
            "what": "Des pages publiques indexables existent mais ne figurent pas dans sitemap.xml.",
            "why": "Un sitemap complet aide Google à découvrir et réindexer vos pages importantes plus rapidement.",
            "action": "Mettre à jour le générateur de sitemap.xml pour inclure toutes les pages publiques.",
        },
        "ar": {
            "name": "صفحات عامة غير موجودة في خريطة الموقع (sitemap.xml)",
            "what": "توجد صفحات عامة قابلة للفهرسة لم تُدرج داخل ملف sitemap.xml.",
            "why": "وجود جميع الصفحات المهمة في sitemap.xml يساعد محركات البحث على اكتشافها وأرشفتها بسرعة أكبر.",
            "action": "تحديث ملف sitemap.xml لإضافة كافة الصفحات العامة.",
        },
    },
    "canonical_missing": {
        "fr": {
            "name": "Balise Canonical manquante",
            "what": "Certaines pages publiques ne déclarent pas leur URL canonique préférée.",
            "why": "Souvent bénin s'il n'y a pas de doublons, mais utile pour éviter toute confusion entre variantes d'URL.",
            "action": "Ajouter une balise <link rel='canonical'> auto-référencée sur les pages publiques.",
        },
        "ar": {
            "name": "غياب الرابط المرجعي (Canonical)",
            "what": "بعض الصفحات العامة لا تحدد الرابط الأصلي المفضل عبر وسم canonical.",
            "why": "قد يكون غير مؤثر إذا لم توجد نسخ مكررة، لكن إضافته تمنع أي التباس عند محركات البحث.",
            "action": "إضافة وسم canonical يشير إلى الرابط الأصلي لكل صفحة عامة.",
        },
    },
    "noindex_directive": {
        "fr": {
            "name": "Pages configurées en noindex",
            "what": "Certaines pages demandent explicitement à Google de ne pas les indexer.",
            "why": "Parfait pour les pages privées (connexion, compte, tableau de bord), mais à retirer si une page doit attirer du trafic SEO.",
            "action": "Vérifier que chaque page concernée est volontairement masquée de Google.",
        },
        "ar": {
            "name": "صفحات مخفية عن محركات البحث (noindex)",
            "what": "تحتوي بعض الصفحات على توجيه noindex يمنع ظهورها في نتائج البحث.",
            "why": "هذا طبيعي وصحيح لصفحات تسجيل الدخول والحساب الشخصي، لكنه خطأ إذا كانت الصفحة مخصصة لجلب الزوار.",
            "action": "مراجعة القائمة والتأكد أن جميع هذه الصفحات خاصة أو غير مطلوبة في Google.",
        },
    },
    "title_duplicate": {
        "fr": {
            "name": "Titres SEO dupliqués",
            "what": "Plusieurs pages publiques utilisent exactement le même titre <title>.",
            "why": "Des titres identiques compliquent la différenciation de vos pages dans Google et diluent le ciblage des mots-clés.",
            "action": "Rédiger un titre unique décrivant précisément le sujet de chaque page.",
        },
        "ar": {
            "name": "عناوين صفحات مكررة (<title>)",
            "what": "عدة صفحات عامة تستعمل نفس العنوان تماماً.",
            "why": "تكرار العناوين يصعّب على الزوار ومحركات البحث التمييز بين الصفحات ويُضعف استهداف الكلمات المفتاحية.",
            "action": "كتابة عنوان فريد وواضح لكل صفحة عامة يعبّر عن موضوعها.",
        },
    },
    "title_too_short": {
        "fr": {
            "name": "Titres SEO trop courts",
            "what": "Certains titres contiennent trop peu de caractères (< 30).",
            "why": "Ils sous-exploitent l'espace disponible dans Google et manquent des mots-clés utiles.",
            "action": "Enrichir le titre (35–58 caractères) avec le service principal et la localisation/marque.",
        },
        "ar": {
            "name": "عناوين صفحات قصيرة جداً",
            "what": "بعض العناوين تحتوي على عدد قليل من الأحرف (أقل من 30 حرفاً).",
            "why": "العنوان القصير جداً يفوّت فرصة إضافة كلمات مفتاحية واضحة تشجع الزائر على النقر.",
            "action": "توسيع العنوان ليصبح بين 35 و58 حرفاً مع ذكر الخدمة واسم الموقع.",
        },
    },
    "title_too_long": {
        "fr": {
            "name": "Titres SEO trop longs",
            "what": "Certains titres dépassent 60 caractères.",
            "why": "Google risque de les couper avec « ... », masquant des mots importants.",
            "action": "Raccourcir le titre sous 60 caractères en plaçant le mot-clé principal au début.",
        },
        "ar": {
            "name": "عناوين صفحات طويلة جداً",
            "what": "بعض العناوين تتجاوز 60 حرفاً.",
            "why": "قد تقتطع محركات البحث نهاية العنوان في نتائج البحث، مما يُخفي الكلمات المهمة.",
            "action": "اختصار العنوان لأقل من 60 حرفاً مع وضع الكلمة الأساسية في البداية.",
        },
    },
    "meta_description_duplicate": {
        "fr": {
            "name": "Descriptions SEO (meta description) dupliquées",
            "what": "Plusieurs pages publiques partagent la même description de recherche.",
            "why": "Une description unique améliore la clarté de l'aperçu Google et encourage davantage de clics.",
            "action": "Écrire une description spécifique (120–155 caractères) pour chaque page importante.",
        },
        "ar": {
            "name": "أوصاف صفحات مكررة (meta description)",
            "what": "تستعمل عدة صفحات عامة نفس الوصف الذي يظهر في نتائج البحث.",
            "why": "الوصف الفريد يجعل كل صفحة أوضح في Google ويشجّع الزوار على النقر عليها.",
            "action": "كتابة وصف فريد (120–155 حرفاً) يبرز فائدة كل صفحة.",
        },
    },
    "h1_duplicate": {
        "fr": {
            "name": "Titres principaux (H1) dupliqués",
            "what": "Plusieurs pages partagent exactement le même titre principal <h1>.",
            "why": "Chaque page publique doit avoir un H1 distinct pour clarifier son sujet principal.",
            "action": "Personnaliser le H1 de chaque page selon son contenu exact.",
        },
        "ar": {
            "name": "العنوان الرئيسي (H1) مكرر",
            "what": "تستخدم عدة صفحات نفس العنوان الرئيسي <h1>.",
            "why": "العنوان الرئيسي الفريد يساعد الزوار ومحركات البحث على معرفة موضوع كل صفحة بدقة.",
            "action": "تخصيص عنوان H1 مختلف لكل صفحة عامة يعكس محتواها.",
        },
    },
    "h1_missing": {
        "fr": {
            "name": "Titre principal (H1) manquant",
            "what": "Certaines pages n'ont pas de balise <h1> claire.",
            "why": "Le H1 aide immédiatement les visiteurs et Google à identifier le sujet central de la page.",
            "action": "Ajouter un seul <h1> clair en haut du contenu principal de chaque page concernée.",
        },
        "ar": {
            "name": "غياب العنوان الرئيسي (H1)",
            "what": "تفتقر بعض الصفحات إلى عنوان رئيسي <h1>.",
            "why": "وجود H1 واضح يساعد الزائر ومحرك البحث على فهم الموضوع الأساسي للصفحة فوراً.",
            "action": "إضافة عنوان <h1> واحد واضح في أعلى محتوى كل صفحة متأثرة.",
        },
    },
    "thin_content": {
        "fr": {
            "name": "Contenu textuel limité",
            "what": "Certaines pages publiques contiennent moins de 200 mots.",
            "why": "Un texte trop court répond moins bien aux questions des clients et peine à se positionner face aux concurrents.",
            "action": "Enrichir les pages clés avec des informations utiles (services, FAQ, avantages, zone d'intervention).",
        },
        "ar": {
            "name": "محتوى نصي قليل في الصفحة",
            "what": "بعض الصفحات العامة تحتوي على أقل من 200 كلمة.",
            "why": "الصفحات الفقيرة بالمحتوى غالباً ما تجد صعوبة في منافسة الصفحات الأولى في Google والإجابة عن أسئلة الزوار.",
            "action": "إثراء الصفحات المهمة بمحتوى مفيد (شرح الخدمة، أسئلة شائعة، مميزات، معلومات محلية).",
        },
    },
    "low_text_ratio": {
        "fr": {
            "name": "Faible proportion de texte visible",
            "what": "Le rapport texte visible / code HTML est bas sur ces pages.",
            "why": "Simple observation informative, surtout courante sur les sites modernes interactifs.",
            "action": "Vérifier si les pages publiques gagneraient à avoir un texte descriptif plus riche.",
        },
        "ar": {
            "name": "نسبة نص مرئي منخفضة مقارنة بالكود",
            "what": "حجم النص الظاهر للزائر قليل مقارنة بحجم كود HTML.",
            "why": "ملاحظة معلوماتية فقط، شائعة في التطبيقات الحديثة والتفاعلية.",
            "action": "التحقق إن كانت الصفحات العامة تحتاج نصاً توضيحياً إضافياً.",
        },
    },
    "heading_hierarchy_skipped": {
        "fr": {
            "name": "Hiérarchie des titres incohérente",
            "what": "Les niveaux de titres sautent une étape (ex. H1 directement vers H3/H4).",
            "why": "Une progression logique améliore la lecture et l'accessibilité.",
            "action": "Respecter l'ordre H1 → H2 → H3 dans le contenu.",
        },
        "ar": {
            "name": "ترتيب العناوين غير متسلسل",
            "what": "تقفز بعض الصفحات بين مستويات العناوين (مثلاً من H1 مباشرة إلى H3).",
            "why": "الترتيب المتسلسل يسهل القراءة ويساعد قارئات الشاشة.",
            "action": "تنظيم العناوين بالتسلسل: H1 ثم H2 ثم H3.",
        },
    },
    "internal_link_to_redirect": {
        "fr": {
            "name": "Lien interne pointant vers une redirection",
            "what": "Des liens internes pointent vers une ancienne URL qui redirige (301/307) vers une autre page.",
            "why": "Ajoute un détour inutile qui ralentit légèrement la navigation et l'exploration Google.",
            "action": "Mettre à jour ces liens pour pointer directement vers l'URL finale.",
        },
        "ar": {
            "name": "رابط داخلي يمر عبر تحويل (Redirect)",
            "what": "توجد روابط داخلية تشير إلى رابط قديم يُحوّل الزائر (301/307) إلى رابط آخر.",
            "why": "يسبب تحويلاً إضافياً غير ضروري يبطئ التصفح وزحف محركات البحث.",
            "action": "تحديث الرابط الداخلي ليشير مباشرة إلى الصفحة النهائية.",
        },
    },
    "generic_anchor_text": {
        "fr": {
            "name": "Texte de lien générique",
            "what": "Un lien utilise un libellé vague (ex. « Détails », « Cliquez ici »).",
            "why": "Un texte descriptif indique clairement à Google et au visiteur ce qu'il va trouver.",
            "action": "Remplacer le texte générique par une expression décrivant la page cible.",
        },
        "ar": {
            "name": "نص رابط عام وغير وصفي",
            "what": "يستخدم رابط عبارة عامة مثل «التفاصيل» أو «اضغط هنا».",
            "why": "النص الوصفي يساعد الزائر ومحرك البحث على فهم محتوى الصفحة المستهدفة.",
            "action": "استبدال العبارة العامة بنص واضح يصف موضوع الصفحة.",
        },
    },
    "excessive_scripts": {
        "fr": {
            "name": "Nombre élevé de fichiers JavaScript",
            "what": "Plusieurs pages chargent 12 fichiers JS ou plus.",
            "why": "Peut ralentir la réactivité sur mobile et consommer du CPU.",
            "action": "Demander au développeur de vérifier les scripts inutilisés, différés ou regroupés.",
        },
        "ar": {
            "name": "عدد كبير من ملفات JavaScript",
            "what": "تحمّل عدة صفحات 12 ملف JavaScript أو أكثر.",
            "why": "قد يبطئ تفاعل الصفحة خصوصاً على الهواتف المتوسطة.",
            "action": "مراجعة الملفات غير الضرورية وتأجيل تحميلها (defer) أو دمجها.",
        },
    },
    "aria_reference_missing_id": {
        "fr": {
            "name": "Référence ARIA pointant vers un ID absent",
            "what": "Un attribut d'accessibilité (aria-controls, aria-labelledby...) référence un id inexistant.",
            "why": "Les lecteurs d'écran perdent la relation entre le bouton et son contenu.",
            "action": "Corriger l'id référencé ou supprimer l'attribut ARIA obsolète.",
        },
        "ar": {
            "name": "مرجع ARIA يشير إلى معرّف (ID) غير موجود",
            "what": "أحد خصائص الوصول (مثل aria-controls) يشير إلى عنصر ID غير موجود في الصفحة.",
            "why": "يفقد قارئ الشاشة العلاقة الصحيحة بين الزر والمحتوى المرتبط به.",
            "action": "إضافة العنصر بالمعرّف المطلوب أو تصحيح/حذف المرجع الخاطئ.",
        },
    },
    "js_rendering_dependent": {
        "fr": {
            "name": "Contenu pouvant dépendre de JavaScript",
            "what": "Le HTML initial contient très peu de texte avant exécution JavaScript.",
            "why": "Certains robots ou fetchers IA ne exécutent pas JavaScript.",
            "action": "Vérifier le rendu SSR/pré-rendu si ces pages doivent être visibles sans JS.",
        },
        "ar": {
            "name": "محتوى قد يعتمد على JavaScript",
            "what": "ملف HTML الأولي يحتوي على نص قليل جداً قبل تشغيل JavaScript.",
            "why": "بعض أدوات البحث والذكاء الاصطناعي لا تنفّذ JavaScript بالكامل.",
            "action": "التأكد من توفر المحتوى الرئيسي عبر SSR أو التوليد المسبق إذا كانت الصفحة عامة.",
        },
    },
    "llms_txt_missing": {
        "fr": {
            "name": "Fichier optionnel /llms.txt absent",
            "what": "Le fichier optionnel /llms.txt n'existe pas.",
            "why": "Aucune conséquence sur Google. Utile uniquement si vous souhaitez guider des assistants IA.",
            "action": "Aucune action obligatoire.",
        },
        "ar": {
            "name": "ملف /llms.txt الاختياري غير موجود",
            "what": "لا يوجد ملف /llms.txt في جذر الموقع.",
            "why": "لا يؤثر إطلاقاً على ترتيب Google. هو مجرد خيار إضافي لمساعدة أدوات الذكاء الاصطناعي.",
            "action": "لا توجد خطوة إلزامية.",
        },
    },
    "hreflang_non_reciprocal": {
        "fr": {
            "name": "Liens de langue (hreflang) non réciproques",
            "what": "Une version linguistique indique une autre langue sans lien de retour correspondant.",
            "why": "Google peut ignorer les balises hreflang incomplètes, ce qui nuit au ciblage des visiteurs par langue.",
            "action": "S'assurer que chaque page linguistique référence ses équivalents avec un lien réciproque.",
        },
        "ar": {
            "name": "روابط اللغات (hreflang) غير متبادلة",
            "what": "تشير صفحة بلغة معينة إلى نسخة بلغة أخرى دون وجود رابط عكسي مطابق.",
            "why": "قد تتجاهل محركات البحث توجيهات اللغة غير المتبادلة، مما يعرض لغة خاطئة للزائر.",
            "action": "التأكد من أن كل نسخة لغوية تشير إلى جميع نظيراتها بشكل متبادل.",
        },
    },
    "hreflang_missing_x_default": {
        "fr": {
            "name": "Balise hreflang x-default absente",
            "what": "Le site multilingue ne définit pas de page par défaut (x-default) pour les visiteurs d'autres langues.",
            "why": "Utile pour orienter les utilisateurs dont la langue ne correspond pas exactement à FR/EN/AR.",
            "action": "Ajouter une balise hreflang='x-default' pointant vers la page d'accueil principale.",
        },
        "ar": {
            "name": "غياب وسم اللغة الافتراضية (x-default)",
            "what": "لا يحدد الموقع متعدد اللغات نسخة افتراضية للزوار بلغات غير مدعومة.",
            "why": "يساعد محركات البحث على توجيه الزائر الدولي إلى النسخة الأنسب تلقائياً.",
            "action": "إضافة وسم hreflang='x-default' يشير إلى الصفحة الرئيسية الافتراضية.",
        },
    },
    "hreflang_target_non_indexable": {
        "fr": {
            "name": "Lien hreflang pointant vers une page non indexable",
            "what": "Une balise hreflang pointe vers une URL redirigée, bloquée ou en noindex.",
            "why": "Empêche Google d'associer correctement les différentes versions linguistiques.",
            "action": "Corriger la balise hreflang pour pointer uniquement vers une URL finale indexable (200 OK).",
        },
        "ar": {
            "name": "رابط لغة (hreflang) يشير إلى صفحة غير قابلة للفهرسة",
            "what": "يشير وسم hreflang إلى رابط محوّل أو محظور أو يحمل noindex.",
            "why": "يعيق ربط النسخ اللغوية للموقع في نتائج البحث بشكل سليم.",
            "action": "تعديل الرابط ليشير فقط إلى صفحة نهائية قابلة للفهرسة (200 OK).",
        },
    },
    "meta_description_too_short": {
        "fr": {
            "name": "Description SEO trop courte",
            "what": "La meta description contient trop peu de caractères (< 70).",
            "why": "Elle n'exploite pas assez l'espace disponible dans Google pour convaincre les visiteurs de cliquer.",
            "action": "Développer la description entre 120 et 155 caractères avec un message clair.",
        },
        "ar": {
            "name": "وصف الصفحة (meta description) قصير جداً",
            "what": "يحتوي وصف الصفحة على أقل من 70 حرفاً.",
            "why": "الوصف القصير يضيّع فرصة إقناع الزائر بالنقر على نتيجتك في البحث.",
            "action": "تطوير الوصف ليصبح بين 120 و155 حرفاً يوضح فائدة الصفحة بوضوح.",
        },
    },
    "meta_description_too_long": {
        "fr": {
            "name": "Description SEO trop longue",
            "what": "La meta description dépasse 160 caractères.",
            "why": "Google risque de la tronquer, masquant la fin du message commercial.",
            "action": "Synthétiser la description sous 155 caractères en gardant l'essentiel au début.",
        },
        "ar": {
            "name": "وصف الصفحة (meta description) طويل جداً",
            "what": "يتجاوز وصف الصفحة 160 حرفاً.",
            "why": "قد تقتطع محركات البحث نهاية الوصف وتُخفي الرسالة الأساسية.",
            "action": "اختصار الوصف لأقل من 155 حرفاً مع إبقاء المعلومة الأهم في البداية.",
        },
    },
    "h1_multiple": {
        "fr": {
            "name": "Plusieurs titres principaux (H1) sur la page",
            "what": "La page contient plus d'une balise <h1>.",
            "why": "Un seul titre principal clair renforce la hiérarchie éditoriale et la lisibilité.",
            "action": "Conserver un seul <h1> principal et convertir les autres en <h2> ou <h3>.",
        },
        "ar": {
            "name": "أكثر من عنوان رئيسي (H1) في الصفحة",
            "what": "تحتوي الصفحة على أكثر من وسم <h1> واحد.",
            "why": "وجود عنوان رئيسي واحد واضح يسهّل على الزوار ومحركات البحث تحديد موضوع الصفحة.",
            "action": "الاحتفاظ بعنوان <h1> واحد رئيسي وتحويل البقية إلى <h2> أو <h3>.",
        },
    },
    "empty_anchor_text": {
        "fr": {
            "name": "Lien sans texte descriptif",
            "what": "Un lien cliquable ne contient ni texte ni attribut d'accessibilité clair.",
            "why": "Les visiteurs utilisant un lecteur d'écran et Google ne comprennent pas sa destination.",
            "action": "Ajouter un texte visible court ou un aria-label explicite sur le lien.",
        },
        "ar": {
            "name": "رابط بدون نص وصفي",
            "what": "يوجد رابط قابل للنقر بدون نص ظاهر أو وصف وصول واضح.",
            "why": "يصعب على قارئات الشاشة ومحركات البحث معرفة الوجهة التي يؤدي إليها الرابط.",
            "action": "إضافة نص واضح أو سمة aria-label تصف وجهة الرابط.",
        },
    },
    "form_field_without_label": {
        "fr": {
            "name": "Champ de formulaire sans libellé",
            "what": "Un champ de saisie ne possède pas d'étiquette <label> associée.",
            "why": "Réduit l'accessibilité et gêne les utilisateurs sur mobile ou clavier.",
            "action": "Associer un <label> clair (ou aria-label) à chaque champ du formulaire.",
        },
        "ar": {
            "name": "حقل نموذج بدون تسمية واضحة",
            "what": "حقل إدخال لا يرتبط بوسم <label> واضح.",
            "why": "يضعف سهولة الاستخدام وإمكانية الوصول عبر لوحة المفاتيح وقارئات الشاشة.",
            "action": "ربط كل حقل بتسمية <label> أو aria-label واضحة.",
        },
    },
    "orphan_page": {
        "fr": {
            "name": "Page orpheline (sans lien interne)",
            "what": "Une page publique n'est reliée depuis aucune autre page explorée.",
            "why": "Les visiteurs et Google risquent de ne jamais la trouver facilement.",
            "action": "Ajouter des liens internes pertinents depuis le menu ou des pages liées.",
        },
        "ar": {
            "name": "صفحة معزولة (بدون روابط داخلية)",
            "what": "لا توجد روابط داخلية تشير إلى هذه الصفحة من بقية صفحات الموقع.",
            "why": "يصعب على الزوار ومحركات البحث اكتشافها وتقييم أهميتها.",
            "action": "إضافة روابط داخلية مناسبة تشير إليها من القائمة أو الصفحات ذات الصلة.",
        },
    },
    "slow_response": {
        "fr": {
            "name": "Temps de réponse serveur lent",
            "what": "La page a mis plus longtemps que recommandé à répondre.",
            "why": "Un délai serveur élevé ralentit tout l'affichage et peut décourager les visiteurs mobiles.",
            "action": "Optimiser le cache serveur, la base de données ou l'hébergement pour accélérer la réponse.",
        },
        "ar": {
            "name": "استجابة الخادم بطيئة",
            "what": "استغرقت الصفحة وقتاً أطول من المعدل الموصى به قبل بدء الاستجابة.",
            "why": "بطء الخادم يبطئ فتح الموقع بالكامل ويؤثر سلباً على تجربة الزوار.",
            "action": "تفعيل التخزين المؤقت وتحسين أداء الخادم أو قاعدة البيانات.",
        },
    },
    "resource_blocked_by_robots": {
        "fr": {
            "name": "Ressource bloquée par robots.txt",
            "what": "Un fichier (CSS, JS ou image) est bloqué par robots.txt.",
            "why": "Si Google ne peut pas charger les ressources nécessaires, il risque de mal interpréter la mise en page.",
            "action": "Vérifier la règle dans robots.txt et autoriser les ressources CSS/JS/images publiques.",
        },
        "ar": {
            "name": "مورد محظور عبر ملف robots.txt",
            "what": "يمنع ملف robots.txt الوصول إلى ملف CSS أو JS أو صورة.",
            "why": "قد يصعّب ذلك على محركات البحث عرض الصفحة وفهم تصميمها بشكل صحيح.",
            "action": "مراجعة قواعد robots.txt والسماح للموارد العامة المطلوبة لعرض الصفحة.",
        },
    },
    "missing_manifest": {
        "fr": {
            "name": "Fichier Web App Manifest absent",
            "what": "Le site ne déclare pas de fichier manifest.json.",
            "why": "Élément optionnel uniquement utile pour l'installation mobile type application (PWA).",
            "action": "Optionnel : ajouter un manifest.json si vous souhaitez proposer une expérience installable.",
        },
        "ar": {
            "name": "ملف Web App Manifest غير موجود",
            "what": "لا يوجد ملف manifest.json في الموقع.",
            "why": "عنصر اختياري مخصص لتثبيت الموقع كتطبيق على الهاتف (PWA) ولا يؤثر على الترتيب.",
            "action": "اختياري: إضافة الملف فقط إذا أردت دعم تثبيت الموقع كتطبيق.",
        },
    },
    "open_graph_missing": {
        "fr": {
            "name": "Balises de partage social (Open Graph) absentes",
            "what": "Certaines balises Open Graph (titre, description ou image de partage) manquent.",
            "why": "Les liens partagés sur WhatsApp, Facebook ou LinkedIn s'affichent moins bien sans aperçu structuré.",
            "action": "Ajouter og:title, og:description et og:image sur les pages publiques principales.",
        },
        "ar": {
            "name": "غياب وسوم المشاركة الاجتماعية (Open Graph)",
            "what": "تنقص الصفحة وسوم المشاركة مثل العنوان أو الوصف أو الصورة.",
            "why": "عند مشاركة الرابط على WhatsApp أو Facebook أو LinkedIn يظهر المعاينة بشكل أقل احترافية.",
            "action": "إضافة og:title وog:description وog:image على الصفحات العامة الأساسية.",
        },
    },
    "og_url_differs_canonical": {
        "fr": {
            "name": "URL de partage social différente de l'URL canonique",
            "what": "La balise og:url ne correspond pas à l'URL canonique de la page.",
            "why": "Peut envoyer des signaux contradictoires lors du partage sur les réseaux sociaux.",
            "action": "Aligner og:url avec l'URL canonique finale de chaque page.",
        },
        "ar": {
            "name": "رابط المشاركة الاجتماعية مختلف عن Canonical",
            "what": "قيمة og:url لا تطابق الرابط المرجعي Canonical للصفحة.",
            "why": "قد يربك المنصات الاجتماعية عند تجميع المشاركات وإظهار الرابط الصحيح.",
            "action": "توحيد og:url ليطابق الرابط المرجعي النهائي للصفحة.",
        },
    },
    "structured_data_missing": {
        "fr": {
            "name": "Données structurées (Schema) absentes",
            "what": "Aucune donnée structurée n'a été détectée sur cette page.",
            "why": "Optionnel mais utile pour aider Google à mieux présenter votre entreprise et vos services.",
            "action": "Ajouter les données structurées adaptées (Organization, LocalBusiness, Service, FAQ).",
        },
        "ar": {
            "name": "غياب البيانات المنظمة (Schema)",
            "what": "لم يتم العثور على بيانات منظمة في هذه الصفحة.",
            "why": "عنصر إضافي يساعد محركات البحث على فهم نشاطك وإظهار نتائج أغنى.",
            "action": "إضافة البيانات المنظمة المناسبة (Organization أو Service أو FAQ).",
        },
    },
    "title_duplicate_brand_suffix": {
        "fr": {
            "name": "Nom de marque répété dans le titre",
            "what": "Le nom de l'entreprise apparaît deux fois dans le même titre SEO.",
            "why": "Gaspille des caractères précieux dans les résultats Google et nuit à la lisibilité.",
            "action": "Conserver le nom de la marque une seule fois à la fin du titre.",
        },
        "ar": {
            "name": "تكرار اسم الموقع داخل العنوان",
            "what": "يظهر اسم العلامة التجارية مرتين داخل نفس عنوان الصفحة.",
            "why": "يستهلك حروفاً مهمة في نتيجة البحث ويقلل من وضوح العنوان.",
            "action": "إبقاء اسم الموقع مرة واحدة فقط في نهاية العنوان.",
        },
    },
}

# Step-by-step developer fix recipes (for beginner devs & Claude AI).
DEV_STEP_BY_STEP: Final[dict[str, list[str]]] = {
    "broken_image": [
        "1. Open the affected page URL in Chrome/Edge and open DevTools (F12) → Network → Img.",
        "2. Check whether the flagged image actually fails visually for visitors or returns HTTP 403/404.",
        "3. If HTTP 404/410: restore the missing asset on the server/CDN or update the <img src='...'> path.",
        "4. If HTTP 403 from a third-party API (e.g. Google Maps Static API): verify API key HTTP Referer restrictions include your production domain.",
        "5. Re-run the audit to verify the issue is resolved.",
    ],
    "image_heavy_file": [
        "1. Download or locate the flagged image asset (see exact URL & byte size in the table).",
        "2. Resize it to the maximum displayed width on the page (avoid serving w=3840 for a small hero/card).",
        "3. Compress and convert to WebP or AVIF (target <= 100 KB when visually acceptable).",
        "4. Update the image source or Next.js <Image> sizes attribute, deploy, and re-run the audit.",
    ],
    "title_duplicate": [
        "1. Identify all public indexable URLs sharing the identical <title> shown in the table.",
        "2. Define a unique title template per route/entity (e.g. '<Page Topic> | <Brand>').",
        "3. In Next.js App Router, export route-specific `metadata` or `generateMetadata()` in each page.tsx.",
        "4. Deploy and re-run the audit to confirm duplicate_count drops to 0.",
    ],
    "title_too_short": [
        "1. Open the route generating the short <title> (measured length shown in the table).",
        "2. Expand it to 35–58 characters by adding the core service/topic and brand name.",
        "3. Example: 'About' → 'About <Brand> — Core Services & Location'.",
        "4. Deploy and re-run the audit.",
    ],
    "title_too_long": [
        "1. Open the route generating the long <title> (> 60 chars).",
        "2. Trim redundant suffixes/words while keeping the primary keyword near the beginning.",
        "3. Target <= 60 characters (~580px SERP width). Re-run the audit to verify.",
    ],
    "meta_description_duplicate": [
        "1. Inspect the shared meta description text printed in the Context column.",
        "2. Write a unique 120–155 character summary per public indexable page describing what makes that page distinct.",
        "3. Remove any hardcoded global fallback description that overrides individual service/article pages.",
        "4. Deploy and re-run the audit.",
    ],
    "h1_missing": [
        "1. Inspect the page HTML and verify there is no <h1> heading inside the main content area.",
        "2. Add exactly one clear <h1> heading matching the page's primary topic (avoid using logo <span> or styled <div> as the main heading).",
        "3. Keep secondary section headings as <h2>, <h3>. Re-run the audit.",
    ],
    "h1_duplicate": [
        "1. Review the shared H1 text shown in the Context column across the listed pages.",
        "2. Update each distinct page's template so its <h1> reflects the specific doctor, hospital, clinic, or service.",
        "3. Re-run the audit to confirm each public page has a unique H1.",
    ],
    "thin_content": [
        "1. Open the flagged URL and review the measured word count in the table (< 200 words).",
        "2. If it is a real public landing/service page, add clear helpful copy: overview, key benefits, FAQ, coverage/city details.",
        "3. If it is a utility/private page not meant for Google, add `<meta name=\"robots\" content=\"noindex, follow\">` instead.",
        "4. Re-run the audit to verify.",
    ],
    "sitemap_missing_indexable_page": [
        "1. Check your sitemap generator (e.g. `app/sitemap.ts` in Next.js or CMS plugin).",
        "2. Add every canonical 200 OK public page listed in the table to sitemap.xml.",
        "3. Verify `/sitemap.xml` returns HTTP 200 with valid XML and excludes noindex/redirect/error URLs.",
        "4. Re-run the audit to confirm 0 missing indexable pages.",
    ],
    "internal_link_to_redirect": [
        "1. Locate the `<a href=\"...\">` link on each Source URL using the exact Anchor text printed in Context.",
        "2. Replace the redirecting href (e.g. `/login`) with the direct final URL (e.g. `/fr/login`, `/ar/login`, `/en/login` matching the page language!).",
        "3. Deploy and re-run the audit.",
    ],
    "aria_reference_missing_id": [
        "1. Open the affected URL and search the DOM/source for the exact missing ARIA attribute and target ID listed in the Context column (e.g. `aria-controls=\"<target-id>\"`).",
        "2. Either add the matching `id=\"<target-id>\"` to the controlled target element or remove/update the stale `aria-*` attribute.",
        "3. Test keyboard/screen-reader focus and re-run the audit.",
    ],
}


def get_localized_area_desc(cat: str, lang: str, fallback: str) -> str:
    if lang in ("fr", "ar"):
        entry = AREA_DESCRIPTIONS.get(cat, {})
        if lang in entry:
            return entry[lang]
    return fallback


def get_localized_client_issue(code: str, lang: str, fallback: dict[str, str]) -> dict[str, str]:
    if lang in ("fr", "ar"):
        entry = CLIENT_ISSUES_I18N.get(code, {})
        if lang in entry:
            merged = dict(fallback)
            merged.update(entry[lang])
            return merged
    return fallback


def get_dev_steps(code: str) -> list[str]:
    return list(DEV_STEP_BY_STEP.get(code, []))
