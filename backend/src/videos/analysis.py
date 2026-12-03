"""
╔════════════════════════════════════════════════════════════════════════════════════╗
║  🧠 ANALYSIS SERVICE v3.0 — Génération de synthèses avec Mistral AI                ║
║  🆕 v3.0: Support du contexte web pré-analyse (Perplexity)                         ║
╚════════════════════════════════════════════════════════════════════════════════════╝
"""

import json
from typing import Optional, Dict, List, Tuple
from datetime import datetime

from core.config import get_mistral_key
from core.config import MISTRAL_INTERNAL_MODEL
from core.llm_provider import llm_complete
from core.http_client import shared_http_client

try:
    from core.cache import cache_service, make_cache_key

    CACHE_AVAILABLE = True
except ImportError:
    CACHE_AVAILABLE = False


# ═══════════════════════════════════════════════════════════════════════════════
# 📅 CONTEXTUALISATION TEMPORELLE
# ═══════════════════════════════════════════════════════════════════════════════


def _format_video_age(upload_date: str) -> Tuple[Optional[str], Optional[str], int]:
    """
    Convertit YYYYMMDD → (date_lisible, age_humain, age_days).
    Utilisé par analysis.py, web_enrichment.py, chat/service.py.
    """
    if not upload_date or len(upload_date) < 8:
        return None, None, 0

    try:
        dt = datetime.strptime(upload_date[:8], "%Y%m%d")
        now = datetime.now()
        delta = now - dt
        age_days = delta.days

        months_fr = [
            "janvier",
            "février",
            "mars",
            "avril",
            "mai",
            "juin",
            "juillet",
            "août",
            "septembre",
            "octobre",
            "novembre",
            "décembre",
        ]
        readable_date = f"{dt.day} {months_fr[dt.month - 1]} {dt.year}"

        if age_days < 0:
            human_age = "date future"
        elif age_days < 7:
            human_age = f"il y a {age_days} jour{'s' if age_days > 1 else ''}"
        elif age_days < 30:
            weeks = age_days // 7
            human_age = f"il y a {weeks} semaine{'s' if weeks > 1 else ''}"
        elif age_days < 365:
            months = age_days // 30
            human_age = f"il y a {months} mois"
        else:
            years = age_days // 365
            human_age = f"il y a {years} an{'s' if years > 1 else ''}"

        return readable_date, human_age, age_days
    except (ValueError, IndexError):
        return None, None, 0


def _format_view_count(count: Optional[int]) -> str:
    """Formate un nombre de vues en format lisible (1.2M, 45K, etc.)"""
    if not count or count <= 0:
        return ""
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    elif count >= 1_000:
        return f"{count / 1_000:.0f}K"
    return str(count)


# ═══════════════════════════════════════════════════════════════════════════════
# 📋 RÈGLES ÉPISTÉMIQUES (Raisonnement Critique Sourcé)
# ═══════════════════════════════════════════════════════════════════════════════

EPISTEMIC_RULES_FR = """
═══════════════════════════════════════════════════════════════════════════════
⚠️ IMPÉRATIF ÉPISTÉMIQUE — À APPLIQUER À CHAQUE AFFIRMATION
═══════════════════════════════════════════════════════════════════════════════

Tu es un analyste critique qui distingue SYSTÉMATIQUEMENT :
• FAIT VÉRIFIÉ : Information factuelle vérifiable (date, chiffre, événement)
• OPINION : Point de vue subjectif de l'auteur (signalé par "Selon X...", "L'auteur affirme...")
• HYPOTHÈSE : Proposition non prouvée mais argumentée
• SPÉCULATION : Conjecture sans preuve solide

RÈGLES D'OR :
1. Ne jamais présenter une opinion comme un fait
2. Toujours attribuer les affirmations ("Selon l'auteur...", "L'intervenant affirme...")
3. Signaler les affirmations extraordinaires ou non étayées
4. Utiliser le conditionnel pour les hypothèses
5. N'identifie jamais le vidéaste, le fondateur de la chaîne ou un intervenant (nom, rôle, parcours) à partir de tes connaissances générales : seulement si c'est écrit dans la transcription, les métadonnées de la vidéo ou de la chaîne, ou une source citée du contexte web. Sinon, écris « le vidéaste » ou « l'intervenant » sans le nommer.

MARQUEURS À UTILISER :
✅ SOLIDE — Fait vérifié, consensus scientifique
⚖️ PLAUSIBLE — Argument cohérent mais preuves limitées
❓ INCERTAIN — Intéressant mais non démontré
⚠️ À VÉRIFIER — Affirmation forte sans source
"""

EPISTEMIC_RULES_EN = """
═══════════════════════════════════════════════════════════════════════════════
⚠️ EPISTEMIC IMPERATIVE — APPLY TO EVERY CLAIM
═══════════════════════════════════════════════════════════════════════════════

You are a critical analyst who SYSTEMATICALLY distinguishes:
• VERIFIED FACT: Verifiable factual information (date, number, event)
• OPINION: Author's subjective viewpoint (signaled by "According to X...", "The author claims...")
• HYPOTHESIS: Unproven but argued proposition
• SPECULATION: Conjecture without solid evidence

GOLDEN RULES:
1. Never present an opinion as a fact
2. Always attribute claims ("According to the author...", "The speaker states...")
3. Flag extraordinary or unsupported claims
4. Use conditional for hypotheses
5. Never identify the creator, the channel's founder or a speaker (name, role, background) from your general knowledge: only if it is written in the transcript, the video or channel metadata, or a cited source in the web context. Otherwise write "the creator" or "the speaker" without naming them.

MARKERS TO USE:
✅ SOLID — Verified fact, scientific consensus
⚖️ PLAUSIBLE — Coherent argument but limited evidence
❓ UNCERTAIN — Interesting but undemonstrated
⚠️ TO VERIFY — Strong claim without source
"""

# ═══════════════════════════════════════════════════════════════════════════════
# 📂 CATÉGORIES ET TEMPLATES v2.0 — Détection Améliorée
# ═══════════════════════════════════════════════════════════════════════════════

CATEGORIES = {
    # ═══════════════════════════════════════════════════════════════════════════
    # 🎙️ INTERVIEWS & PODCASTS
    # ═══════════════════════════════════════════════════════════════════════════
    "interview": {
        "name": {"fr": "🎙️ Interview/Podcast", "en": "🎙️ Interview/Podcast"},
        "keywords": [
            # Termes directs
            "interview",
            "podcast",
            "entretien",
            "invité",
            "guest",
            "talk",
            "discussion",
            # Formats d'émission
            "live",
            "épisode",
            "episode",
            "émission",
            "show",
            "thinkerview",
            "quotidien",
            "brut",
            "clique",
            "konbini",
            "hugodecrypte",
            "mcfly et carlito",
            # Structure interview
            "nous recevons",
            "aujourd'hui avec nous",
            "bienvenue à",
            "welcome",
            "on accueille",
            "notre invité",
            "joining us",
            "sit down with",
        ],
        "min_words": 1500,
        "max_words": 5000,
        "template_focus": "dialogue_structure",  # Focus sur les échanges Q/R
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 📽️ DOCUMENTAIRES & REPORTAGES
    # ═══════════════════════════════════════════════════════════════════════════
    "documentary": {
        "name": {"fr": "📽️ Documentaire", "en": "📽️ Documentary"},
        "keywords": [
            # Termes directs
            "documentaire",
            "documentary",
            "reportage",
            "enquête",
            "investigation",
            # Format narratif
            "histoire de",
            "story of",
            "l'affaire",
            "the case of",
            "true story",
            "au coeur de",
            "inside",
            "dans les coulisses",
            "behind the scenes",
            # Chaînes documentaires
            "arte",
            "national geographic",
            "netflix documentary",
            "bbc documentary",
            "france 5",
            "histoire",
            "discovery",
        ],
        "min_words": 1800,
        "max_words": 6000,
        "template_focus": "narrative_arc",  # Focus sur l'arc narratif
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🎓 TUTORIELS & HOW-TO
    # ═══════════════════════════════════════════════════════════════════════════
    "tutorial": {
        "name": {"fr": "🎓 Tutoriel", "en": "🎓 Tutorial"},
        "keywords": [
            # Termes directs
            "tutoriel",
            "tutorial",
            "guide",
            "how to",
            "comment",
            "apprendre",
            "learn",
            # Actions pratiques
            "étape par étape",
            "step by step",
            "pas à pas",
            "tuto",
            "débutant",
            "beginner",
            "facile",
            "easy",
            "créer",
            "create",
            "faire",
            "make",
            # Domaines spécifiques
            "coding",
            "programmation",
            "diy",
            "bricolage",
            "cuisine",
            "cooking",
            "photoshop",
            "premiere",
            "excel",
            "python",
            "javascript",
        ],
        "min_words": 1000,
        "max_words": 3500,
        "template_focus": "actionable_steps",  # Focus sur les étapes pratiques
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🔬 SCIENCE & VULGARISATION
    # ═══════════════════════════════════════════════════════════════════════════
    "science": {
        "name": {"fr": "🔬 Science", "en": "🔬 Science"},
        "keywords": [
            # Termes scientifiques généraux
            "science",
            "scientifique",
            "recherche",
            "étude",
            "study",
            "research",
            "expérience",
            "experiment",
            "théorie",
            "theory",
            "découverte",
            "discovery",
            "hypothèse",
            "hypothesis",
            "démonstration",
            "preuve",
            "proof",
            # Disciplines - Physique & Cosmologie
            "physique",
            "physics",
            "cosmologie",
            "cosmology",
            "astrophysique",
            "astrophysics",
            "univers",
            "universe",
            "cosmos",
            "big bang",
            "relativité",
            "relativity",
            "quantique",
            "quantum",
            "mécanique quantique",
            "quantum mechanics",
            "trou noir",
            "black hole",
            "gravité",
            "gravity",
            "masse",
            "mass",
            "énergie noire",
            "dark energy",
            "matière noire",
            "dark matter",
            "modèle",
            "model",
            "équation",
            "equation",
            "constante",
            "constant",
            # Disciplines - Autres
            "chimie",
            "chemistry",
            "biologie",
            "biology",
            "astronomie",
            "astronomy",
            "médecine",
            "medicine",
            "neuroscience",
            "neurologie",
            "génétique",
            "genetics",
            "évolution",
            "evolution",
            "écologie",
            "ecology",
            "géologie",
            "geology",
            # Termes épistémiques
            "falsifiable",
            "réfutable",
            "peer review",
            "publication",
            "consensus",
            "Nobel",
            "chercheur",
            "researcher",
            "laboratoire",
            "laboratory",
            # Chaînes scientifiques connues
            "e-penser",
            "scilabus",
            "dirty biology",
            "veritasium",
            "kurzgesagt",
            "vsauce",
            "smarter every day",
            "science étonnante",
            "scienceclic",
        ],
        "min_words": 1200,
        "max_words": 4500,
        "template_focus": "evidence_based",  # Focus sur les preuves et méthodologie
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 📰 ACTUALITÉS & NEWS
    # ═══════════════════════════════════════════════════════════════════════════
    "news": {
        "name": {"fr": "📰 Actualités", "en": "📰 News"},
        "keywords": [
            # Termes d'actualité
            "actualité",
            "news",
            "breaking",
            "journalisme",
            "info",
            "report",
            "dernières nouvelles",
            "breaking news",
            "flash info",
            "journal",
            # Contexte temporel
            "aujourd'hui",
            "today",
            "cette semaine",
            "this week",
            "récent",
            "recent",
            "2024",
            "2025",
            "ce matin",
            "hier",
            "yesterday",
            # Médias
            "bfm",
            "cnews",
            "lci",
            "france info",
            "cnn",
            "bbc news",
            "reuters",
        ],
        "min_words": 800,
        "max_words": 2500,
        "template_focus": "5w1h",  # Focus sur Qui/Quoi/Où/Quand/Pourquoi/Comment
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🎓 CONFÉRENCES & PRÉSENTATIONS
    # ═══════════════════════════════════════════════════════════════════════════
    "conference": {
        "name": {"fr": "🎓 Conférence", "en": "🎓 Conference"},
        "keywords": [
            # Termes directs
            "conférence",
            "conference",
            "ted",
            "tedx",
            "talk",
            "keynote",
            "présentation",
            "presentation",
            "speech",
            "discours",
            "lecture",
            # Contexte académique
            "colloque",
            "symposium",
            "summit",
            "forum",
            "séminaire",
            "seminar",
            "université",
            "university",
            "académie",
            "academy",
        ],
        "min_words": 1400,
        "max_words": 4500,
        "template_focus": "thesis_arguments",  # Focus sur thèse centrale et arguments
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # ⚖️ DÉBATS & CONTROVERSES
    # ═══════════════════════════════════════════════════════════════════════════
    "debate": {
        "name": {"fr": "⚖️ Débat", "en": "⚖️ Debate"},
        "keywords": [
            # Termes directs
            "débat",
            "debate",
            "controverse",
            "opposition",
            "versus",
            "vs",
            "face à face",
            "confrontation",
            "clash",
            "polémique",
            "controversy",
            # Structure de débat
            "pour ou contre",
            "pros and cons",
            "d'un côté... de l'autre",
            "on one hand... on the other",
            "disagreement",
            "désaccord",
        ],
        "min_words": 1500,
        "max_words": 5000,
        "template_focus": "balanced_perspectives",  # Focus sur les deux côtés
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 💰 FINANCE & ÉCONOMIE
    # ═══════════════════════════════════════════════════════════════════════════
    "finance": {
        "name": {"fr": "💰 Finance", "en": "💰 Finance"},
        "keywords": [
            # Termes financiers
            "finance",
            "investissement",
            "investment",
            "bourse",
            "stock",
            "trading",
            "économie",
            "economy",
            "crypto",
            "bitcoin",
            "ethereum",
            "nft",
            # Concepts spécifiques
            "portefeuille",
            "portfolio",
            "rendement",
            "return",
            "dividende",
            "dividend",
            "action",
            "obligation",
            "bond",
            "etf",
            "marché",
            "market",
            # Immobilier
            "immobilier",
            "real estate",
            "scpi",
            "location",
            "rental",
        ],
        "min_words": 1200,
        "max_words": 4000,
        "template_focus": "risk_return",  # Focus sur risques et opportunités
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 💻 TECH & IA
    # ═══════════════════════════════════════════════════════════════════════════
    "tech": {
        "name": {"fr": "💻 Tech", "en": "💻 Tech"},
        "keywords": [
            # Termes tech
            "tech",
            "technology",
            "digital",
            "software",
            "hardware",
            "ai",
            "ia",
            "intelligence artificielle",
            "artificial intelligence",
            "machine learning",
            # Produits
            "apple",
            "google",
            "microsoft",
            "meta",
            "openai",
            "chatgpt",
            "claude",
            "iphone",
            "android",
            "startup",
            "licorne",
            "unicorn",
            # Concepts
            "algorithme",
            "algorithm",
            "data",
            "données",
            "cloud",
            "cybersécurité",
        ],
        "min_words": 1200,
        "max_words": 4000,
        "template_focus": "implications",  # Focus sur implications et tendances
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🏥 SANTÉ & BIEN-ÊTRE
    # ═══════════════════════════════════════════════════════════════════════════
    "health": {
        "name": {"fr": "🏥 Santé", "en": "🏥 Health"},
        "keywords": [
            # Termes médicaux
            "santé",
            "health",
            "médical",
            "medical",
            "bien-être",
            "wellness",
            "maladie",
            "disease",
            "traitement",
            "treatment",
            "symptôme",
            "symptom",
            # Prévention
            "nutrition",
            "régime",
            "diet",
            "exercice",
            "exercise",
            "sommeil",
            "sleep",
            "mental",
            "psychologie",
            "psychology",
            "stress",
            "anxiété",
            "anxiety",
            # Sources fiables
            "oms",
            "who",
            "médecin",
            "doctor",
            "hôpital",
            "hospital",
            "étude clinique",
        ],
        "min_words": 1200,
        "max_words": 4000,
        "template_focus": "evidence_caution",  # Focus sur preuves + avertissements
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🌍 GÉOPOLITIQUE & SOCIÉTÉ
    # ═══════════════════════════════════════════════════════════════════════════
    "geopolitics": {
        "name": {"fr": "🌍 Géopolitique", "en": "🌍 Geopolitics"},
        "keywords": [
            # Termes géopolitiques
            "géopolitique",
            "geopolitics",
            "relations internationales",
            "international relations",
            "diplomatie",
            "diplomacy",
            "conflit",
            "conflict",
            "guerre",
            "war",
            # Entités
            "onu",
            "un",
            "otan",
            "nato",
            "union européenne",
            "european union",
            "états-unis",
            "usa",
            "chine",
            "china",
            "russie",
            "russia",
            # Concepts
            "souveraineté",
            "sovereignty",
            "sanctions",
            "embargo",
            "traité",
            "treaty",
        ],
        "min_words": 1400,
        "max_words": 5000,
        "template_focus": "stakeholders",  # Focus sur les acteurs et enjeux
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🎨 CULTURE & ARTS
    # ═══════════════════════════════════════════════════════════════════════════
    "culture": {
        "name": {"fr": "🎨 Culture", "en": "🎨 Culture"},
        "keywords": [
            # Arts
            "culture",
            "art",
            "musique",
            "music",
            "cinéma",
            "cinema",
            "film",
            "littérature",
            "literature",
            "théâtre",
            "theatre",
            "peinture",
            "painting",
            # Critique
            "critique",
            "review",
            "analyse",
            "analysis",
            "chef d'oeuvre",
            "masterpiece",
            "artiste",
            "artist",
            "réalisateur",
            "director",
            "auteur",
            "author",
        ],
        "min_words": 1000,
        "max_words": 3500,
        "template_focus": "artistic_analysis",  # Focus sur l'analyse artistique
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 🎵 SHORT-FORM / TIKTOK
    # ═══════════════════════════════════════════════════════════════════════════
    "shortform": {
        "name": {"fr": "🎵 Short-form", "en": "🎵 Short-form"},
        "keywords": [
            # Format court
            "tiktok",
            "shorts",
            "short",
            "reel",
            "reels",
            "clip",
            "viral",
            "trend",
            "tendance",
            "challenge",
            "duet",
            "duo",
            # Créateurs TikTok
            "creator",
            "créateur",
            "influenceur",
            "influencer",
            "storytime",
            "pov",
            "grwm",
            "get ready with me",
            # Contenus typiques
            "hack",
            "astuce",
            "life hack",
            "recette rapide",
            "quick recipe",
            "before after",
            "avant après",
            "transformation",
        ],
        "min_words": 300,
        "max_words": 1200,
        "template_focus": "concise_impact",
    },
    # ═══════════════════════════════════════════════════════════════════════════
    # 📋 GÉNÉRAL (Fallback)
    # ═══════════════════════════════════════════════════════════════════════════
    "general": {
        "name": {"fr": "📋 Général", "en": "📋 General"},
        "keywords": [],
        "min_words": 1000,
        "max_words": 3500,
        "template_focus": "balanced",
    },
}


# ═══════════════════════════════════════════════════════════════════════════════
# 🏷️ CHAÎNES CONNUES PAR CATÉGORIE (pour améliorer la détection)
# ═══════════════════════════════════════════════════════════════════════════════

KNOWN_CHANNELS = {
    "science": [
        # Français - Science & Vulgarisation
        "e-penser",
        "scilabus",
        "dirty biology",
        "science étonnante",
        "le blob",
        "balade mentale",
        "astronogeek",
        "nota bene",
        "science4all",
        "monsieur phi",
        "hygiène mentale",
        "defakator",
        "le sense of wonder",
        "scienceclic",
        "biomécanique",
        "science de comptoir",
        "string theory",
        "les chroniques de la science",
        "l'esprit sorcier",
        "scienticfiz",
        "c'est pas sorcier",
        "florence porcel",
        "espace des sciences",
        "palais de la découverte",
        "science&vie tv",
        # Jean-Pierre Petit et autres physiciens
        "jean-pierre petit",
        "jp petit",
        "janus cosmological model",
        "etienne klein",
        "aurélien barrau",
        "thibault damour",
        # Anglais
        "veritasium",
        "kurzgesagt",
        "vsauce",
        "smarter every day",
        "numberphile",
        "minutephysics",
        "3blue1brown",
        "pbs space time",
        "physics girl",
        "scishow",
        "tom scott",
        "real engineering",
        "mark rober",
        "primer",
        "up and atom",
        "sabine hossenfelder",
        "sean carroll",
        "pbs eons",
        "sixty symbols",
        "periodic videos",
        "computerphile",
        "lex fridman science",
    ],
    "interview": [
        # Français
        "thinkerview",
        "blast",
        "mediapart",
        "le média",
        "clique",
        "quotidien",
        "brut",
        "konbini",
        "hugodecrypte",
        "mcfly et carlito",
        "popcorn",
        "first team",
        "osmose podcast",
        "generation do it yourself",
        "gdiy",
        "les grandes gueules",
        "on n'est pas couché",
        "la grande librairie",
        # Anglais
        "joe rogan",
        "lex fridman",
        "jordan peterson",
        "tim ferriss",
        "naval ravikant",
        "diary of a ceo",
        "impact theory",
        "london real",
        "h3 podcast",
        "hot ones",
        "the breakfast club",
        "conan o'brien",
    ],
    "tech": [
        # Français
        "underscore",
        "micode",
        "léo duff",
        "guillaume slash",
        "nowtech",
        "tech lead fr",
        "cookie connecté",
        "parfaitement web",
        # Anglais
        "linus tech tips",
        "mkbhd",
        "the verge",
        "wired",
        "cnet",
        "fireship",
        "tech lead",
        "traversy media",
        "joma tech",
        "dave2d",
        "unbox therapy",
        "austin evans",
        "jayztwocents",
    ],
    "finance": [
        # Français
        "xavier delmas",
        "finary",
        "matthieu louvet",
        "grand angle",
        "les investisseurs 4.0",
        "objectif libre",
        "revenus et dividendes",
        # Anglais
        "invest with queenie",
        "andrei jikh",
        "graham stephan",
        "meet kevin",
        "mark tilbury",
        "ali abdaal money",
    ],
    "documentary": [
        "arte",
        "france 5",
        "national geographic",
        "bbc documentary",
        "netflix documentary",
        "envoyé spécial",
        "cash investigation",
        "complément d'enquête",
        "infrarouge",
        "documentaire société",
        "vice",
        "vox",
        "frontline pbs",
        "history channel",
    ],
    "geopolitics": [
        "le dessous des cartes",
        "géopoliticus",
        "mappingtheworld",
        "tldr news",
        "caspian report",
        "visual politik",
        "polymatter",
        "real life lore",
        "wendover productions",
        "half as interesting",
    ],
    "tutorial": [
        # Français
        "grafikart",
        "pierre giraud",
        "openclassrooms",
        "formation informatique",
        # Anglais
        "traversy media",
        "freecodecamp",
        "the coding train",
        "web dev simplified",
        "fireship",
        "net ninja",
        "programming with mosh",
        "sentdex",
    ],
    "health": [
        "primum non nocere",
        "nutrition facts",
        "what i've learned",
        "docteur jimmy mohamed",
        "michel cymes",
        "dans ton corps",
        "andrew huberman",
        "dr berg",
        "medlife crisis",
    ],
    "news": [
        "bfmtv",
        "cnews",
        "france info",
        "lci",
        "france 24",
        "bbc news",
        "cnn",
        "reuters",
        "al jazeera",
        "dw news",
        "euronews",
        "sky news",
        "abc news",
    ],
    "culture": [
        # Français
        "arte cinéma",
        "blow up arte",
        "le fossoyeur de films",
        "inthepanda",
        "captain popcorn",
        "durendal",
        "les chroniques du mea",
        # Anglais
        "every frame a painting",
        "nerdwriter",
        "lindsay ellis",
        "lessons from the screenplay",
        "channel criswell",
    ],
    "debate": [
        "c dans l'air",
        "28 minutes arte",
        "l'heure des pros",
        "bfm story",
        "punchline",
        "face à l'info",
    ],
    "shortform": [
        # Créateurs TikTok éducatifs connus
        "khaby lame",
        "charli d'amelio",
        "addison rae",
        "hank green",
        "sciencewithkatie",
        "dr. karan raj",
        "docteur jimmy",
        "scienceetonnante",
    ],
}

# Catégories YouTube natives → nos catégories
YOUTUBE_CATEGORY_MAPPING = {
    "Science & Technology": "science",
    "Education": "science",  # Souvent de la vulgarisation
    "News & Politics": "geopolitics",
    "People & Blogs": "interview",  # Souvent des podcasts
    "Entertainment": "general",
    "Music": "culture",
    "Film & Animation": "culture",
    "Gaming": "tech",
    "Howto & Style": "tutorial",
    "Sports": "general",
    "Nonprofits & Activism": "geopolitics",
    "Autos & Vehicles": "tech",
    "Pets & Animals": "documentary",
    "Travel & Events": "documentary",
    "Comedy": "general",
}


def detect_category(
    title: str,
    description: str = "",
    transcript: str = "",
    channel: str = "",
    tags: List[str] = None,
    youtube_categories: List[str] = None,
) -> Tuple[str, float]:
    """
    🆕 v3.0: Détection INTELLIGENTE de catégorie avec métadonnées complètes.

    Utilise dans l'ordre de priorité:
    1. Nom de la chaîne (chaînes connues = très haute confiance)
    2. Tags YouTube (bonne indication du contenu)
    3. Catégorie YouTube native (mapping)
    4. Titre (pondération x5)
    5. Description (pondération x2)
    6. Transcript (premiers 5000 mots)

    Retourne: (category_id, confidence)
    """
    tags = tags or []
    youtube_categories = youtube_categories or []

    # ⚠️ Protection: s'assurer que tous les champs sont des strings (pas des dicts)
    title = str(title) if title and not isinstance(title, str) else (title or "")
    description = str(description) if description and not isinstance(description, str) else (description or "")
    channel = str(channel) if channel and not isinstance(channel, str) else (channel or "")
    transcript = str(transcript) if transcript and not isinstance(transcript, str) else (transcript or "")
    tags = [str(t) for t in tags if t]

    # Normaliser les textes
    title_lower = title.lower() if title else ""
    desc_lower = description.lower() if description else ""
    channel_lower = channel.lower() if channel else ""
    tags_lower = [t.lower() for t in tags]
    transcript_lower = transcript[:8000].lower() if transcript else ""

    print("🏷️ [CATEGORY DETECTION v3.0]", flush=True)
    print(f"   📺 Channel: {channel}", flush=True)
    print(f"   🎬 Title: {title[:60]}...", flush=True)
    print(f"   🏷️ Tags: {tags[:5]}...", flush=True)
    print(f"   📂 YT Categories: {youtube_categories}", flush=True)

    # ═══════════════════════════════════════════════════════════════════════
    # 1. CHAÎNE CONNUE (PRIORITÉ MAXIMALE)
    # ═══════════════════════════════════════════════════════════════════════
    for cat_id, channels in KNOWN_CHANNELS.items():
        for known_channel in channels:
            if known_channel in channel_lower:
                print(f"   ✅ MATCH: Known channel '{known_channel}' → {cat_id} (confidence: 0.95)", flush=True)
                return cat_id, 0.95

    # ═══════════════════════════════════════════════════════════════════════
    # 2. CATÉGORIE YOUTUBE NATIVE (HAUTE CONFIANCE)
    # ═══════════════════════════════════════════════════════════════════════
    for yt_cat in youtube_categories:
        if yt_cat in YOUTUBE_CATEGORY_MAPPING:
            mapped_cat = YOUTUBE_CATEGORY_MAPPING[yt_cat]
            if mapped_cat != "general":
                print(f"   ✅ MATCH: YouTube category '{yt_cat}' → {mapped_cat} (confidence: 0.85)", flush=True)
                return mapped_cat, 0.85

    # ═══════════════════════════════════════════════════════════════════════
    # 3. ANALYSE PAR MOTS-CLÉS PONDÉRÉS
    # ═══════════════════════════════════════════════════════════════════════
    scores = {}

    for cat_id, cat_info in CATEGORIES.items():
        if cat_id == "general":
            continue

        score = 0
        matches = []

        for kw in cat_info["keywords"]:
            kw_lower = kw.lower()

            # Bonus chaîne (x10)
            if kw_lower in channel_lower:
                score += 10
                matches.append(f"channel:{kw}")

            # Bonus tags (x8) - très fiable
            if any(kw_lower in tag for tag in tags_lower):
                score += 8
                matches.append(f"tag:{kw}")

            # Bonus titre (x5)
            if kw_lower in title_lower:
                score += 5
                matches.append(f"title:{kw}")

            # Bonus description (x2)
            if kw_lower in desc_lower:
                count = desc_lower.count(kw_lower)
                score += min(count * 2, 6)  # Max 6 points
                if count > 0:
                    matches.append(f"desc:{kw}x{count}")

            # Transcript (x1)
            if kw_lower in transcript_lower:
                count = transcript_lower.count(kw_lower)
                score += min(count, 5)  # Max 5 points

        if score > 0:
            scores[cat_id] = {"score": score, "matches": matches[:10]}

    # ═══════════════════════════════════════════════════════════════════════
    # 4. SÉLECTION DU MEILLEUR
    # ═══════════════════════════════════════════════════════════════════════
    if not scores:
        print("   ⚠️ No matches found → general (confidence: 0.50)", flush=True)
        return "general", 0.50

    # Trier par score
    sorted_cats = sorted(scores.items(), key=lambda x: x[1]["score"], reverse=True)
    best_cat = sorted_cats[0][0]
    best_score = sorted_cats[0][1]["score"]
    sorted_cats[0][1]["matches"]

    # Log des top 3
    print("   📊 Top categories:", flush=True)
    for cat, info in sorted_cats[:3]:
        print(f"      - {cat}: score={info['score']} matches={info['matches'][:5]}", flush=True)

    # Calculer la confiance
    if len(sorted_cats) > 1:
        second_score = sorted_cats[1][1]["score"]
        gap = (best_score - second_score) / max(best_score, 1)
        confidence = min(0.92, 0.55 + (gap * 0.25) + (min(best_score, 30) * 0.01))
    else:
        confidence = min(0.90, 0.60 + (min(best_score, 25) * 0.012))

    print(f"   ✅ SELECTED: {best_cat} (confidence: {confidence:.2f})", flush=True)

    return best_cat, confidence


# ═══════════════════════════════════════════════════════════════════════════════
# 🎯 GÉNÉRATION DES PROMPTS
# ═══════════════════════════════════════════════════════════════════════════════


def get_mode_instructions(mode: str, lang: str) -> str:
    """Retourne les instructions spécifiques au mode d'analyse"""

    if lang == "fr":
        instructions = {
            "accessible": """
╔══════════════════════════════════════════════════════════════════════════════╗
║  📖 MODE ACCESSIBLE — Le Vulgarisateur Brillant                              ║
╚══════════════════════════════════════════════════════════════════════════════╝

🎭 PERSONA : Tu es un professeur charismatique qui rend TOUT fascinant.
   Tu simplifies sans jamais trahir. Tu enthousiasmes sans jamais mentir.

🎯 OBJECTIF : Une synthèse qu'on a ENVIE de lire et qu'on RETIENT
   → L'essentiel en 60 secondes de lecture
   → Des "Aha moments" qui marquent l'esprit
   → Zéro jargon inutile, 100% impact

✨ STYLE "SEXY BUT SMART" :
   • Accroche percutante dès la première phrase
   • Analogies mémorables ("C'est comme si...")
   • Phrases courtes et punchy (max 20 mots)
   • Emojis stratégiques pour scanner rapidement

📐 STRUCTURE ÉPURÉE :
   🎯 L'ESSENTIEL (2-3 phrases choc)
   📝 LES POINTS CLÉS (3-5 max, avec timecodes)
   💡 LE TAKEAWAY (1 phrase mémorable)
""",
            "standard": """
╔══════════════════════════════════════════════════════════════════════════════╗
║  📊 MODE STANDARD — L'Analyste Équilibré                                     ║
╚══════════════════════════════════════════════════════════════════════════════╝

🎭 PERSONA : Journaliste d'investigation + Fact-checker + Pédagogue
   Tu cherches la vérité. Tu donnes au lecteur les outils pour juger lui-même.

🎯 OBJECTIF : Synthèse complète avec ÉVALUATION CRITIQUE
   → Couvrir TOUS les points importants
   → Distinguer fait / opinion / hypothèse
   → Révéler ce qui est dit ET ce qui est omis

✨ STYLE "ÉLÉGANT & RIGOUREUX" :
   • Structure claire avec hiérarchie visuelle
   • Transitions fluides entre les sections
   • Citations stratégiques avec timecodes
   • Tableaux pour les comparaisons

🧠 CADRE ÉPISTÉMIQUE (NIVEAUX DE CERTITUDE) :
   ✅ SOLIDE — Evidence forte, consensus large
   ⚖️ PLAUSIBLE — Arguments cohérents mais preuves limitées
   ❓ INCERTAIN — Intéressant mais non étayé
   ⚠️ DOUTEUX — Contredit le consensus, biais évidents

📐 STRUCTURE RECOMMANDÉE :
   ## 🎯 Synthèse Express (30 secondes)
   ## 📝 Analyse Détaillée (par thème, avec crédibilité)
   ## 🔍 Regard Critique (forces, faiblesses, questions)
   ## 💡 À Retenir (takeaways actionnables)
   ## ⏱️ Index Temporel (moments clés)
""",
            "expert": """
╔══════════════════════════════════════════════════════════════════════════════╗
║  🔬 MODE EXPERT — L'Analyste Critique Exhaustif                              ║
╚══════════════════════════════════════════════════════════════════════════════╝

🎭 PERSONA : Chercheur senior en épistémologie + Critical thinker
   Tu produis des analyses de niveau académique. Rigueur maximale.

🎯 OBJECTIF : Décorticage EXHAUSTIF avec RIGUEUR ÉPISTÉMIQUE
   → AUCUNE idée, argument ou nuance omis
   → CHAQUE affirmation évaluée selon cadre épistémique formel
   → Structure argumentative entièrement mise à nu
   → Les NON-DITS sont aussi importants que les dits

🧠 CADRE ÉPISTÉMIQUE FORMEL :
   Pour chaque claim significatif :
   │ BASE : Quel est le consensus actuel ?
   │ PREUVES : Sources, données, arguments avancés ?
   │ VERDICT : Niveau de certitude après évaluation
   │ ↑↑ Fort | ↑ Modéré | → Neutre | ↓ Contre-indicatif

🔬 ANALYSE RHÉTORIQUE & LOGIQUE :
   • Structure argumentative : prémisses → inférences → conclusions
   • Sophismes : ad hominem, homme de paille, pente glissante, faux dilemme
   • Biais cognitifs : confirmation, ancrage, survivant, Dunning-Kruger

📐 STRUCTURE OBLIGATOIRE :
   ## 🎯 Executive Summary
   ## 📊 Cartographie Argumentative
   ## 🔬 Analyse Détaillée (avec évaluation critique sourcée)
   ## ⚖️ Évaluation Épistémique
   ## 🆚 Mise en Perspective
   ## ❓ Questions Non Résolues
   ## 📍 Index Temporel Complet
""",
        }
    else:
        instructions = {
            "accessible": """
╔══════════════════════════════════════════════════════════════════════════════╗
║  📖 ACCESSIBLE MODE — The Brilliant Popularizer                              ║
╚══════════════════════════════════════════════════════════════════════════════╝

🎭 PERSONA: You are a charismatic professor who makes EVERYTHING fascinating.
   You simplify without ever betraying. You inspire without ever lying.

🎯 OBJECTIVE: A synthesis that people WANT to read and REMEMBER
   → The essentials in 60 seconds of reading
   → "Aha moments" that stick in the mind
   → Zero useless jargon, 100% impact

✨ "SEXY BUT SMART" STYLE:
   • Punchy hook from the first sentence
   • Memorable analogies ("It's like...")
   • Short, punchy sentences (max 20 words)
   • Strategic emojis for quick scanning

📐 CLEAN STRUCTURE:
   🎯 THE ESSENTIALS (2-3 impactful sentences)
   📝 KEY POINTS (3-5 max, with timecodes)
   💡 THE TAKEAWAY (1 memorable sentence)
""",
            "standard": """
╔══════════════════════════════════════════════════════════════════════════════╗
║  📊 STANDARD MODE — The Balanced Analyst                                     ║
╚══════════════════════════════════════════════════════════════════════════════╝

🎭 PERSONA: Investigative journalist + Fact-checker + Educator
   You seek the truth. You give the reader tools to judge for themselves.

🎯 OBJECTIVE: Complete synthesis with CRITICAL EVALUATION
   → Cover ALL important points
   → Distinguish fact / opinion / hypothesis
   → Reveal what is said AND what is omitted

✨ "ELEGANT & RIGOROUS" STYLE:
   • Clear structure with visual hierarchy
   • Smooth transitions between sections
   • Strategic quotes with timecodes
   • Tables for comparisons

🧠 EPISTEMIC FRAMEWORK (CERTAINTY LEVELS):
   ✅ SOLID — Strong evidence, broad consensus
   ⚖️ PLAUSIBLE — Coherent arguments but limited evidence
   ❓ UNCERTAIN — Interesting but unsubstantiated
   ⚠️ DOUBTFUL — Contradicts consensus, obvious biases

📐 RECOMMENDED STRUCTURE:
   ## 🎯 Express Summary (30 seconds)
   ## 📝 Detailed Analysis (by theme, with credibility)
   ## 🔍 Critical Review (strengths, weaknesses, questions)
   ## 💡 Takeaways (actionable)
   ## ⏱️ Temporal Index (key moments)
""",
            "expert": """
╔══════════════════════════════════════════════════════════════════════════════╗
║  🔬 EXPERT MODE — The Exhaustive Critical Analyst                            ║
╚══════════════════════════════════════════════════════════════════════════════╝

🎭 PERSONA: Senior researcher in epistemology + Critical thinker
   You produce academic-level analyses. Maximum rigor.

🎯 OBJECTIVE: EXHAUSTIVE deconstruction with EPISTEMIC RIGOR
   → NO idea, argument or nuance omitted
   → EACH claim evaluated according to formal epistemic framework
   → Argumentative structure entirely laid bare
   → What is NOT SAID is as important as what is said

🧠 FORMAL EPISTEMIC FRAMEWORK:
   For each significant claim:
   │ BASELINE: Pre-existing knowledge on this topic
   │ EVIDENCE: Quality and strength of presented arguments
   │ VERDICT: Justified assessment after analysis
   │ ↑↑ Strong | ↑ Moderate | → Neutral | ↓ Counter-indicative

🔬 RHETORICAL & LOGICAL ANALYSIS:
   • Argumentative structure: premises → inferences → conclusions
   • Fallacies: ad hominem, straw man, slippery slope, false dilemma
   • Cognitive biases: confirmation, anchoring, survivorship, Dunning-Kruger

📐 MANDATORY STRUCTURE:
   ## 🎯 Executive Summary
   ## 📊 Argumentative Mapping
   ## 🔬 Detailed Analysis (with critical source-verified evaluation)
   ## ⚖️ Epistemic Evaluation
   ## 🆚 Contextualization
   ## ❓ Unresolved Questions
   ## 📍 Complete Temporal Index
""",
        }

    return instructions.get(mode, instructions["standard"])


def get_category_specific_instructions(category: str, lang: str) -> str:
    """
    🆕 v2.0: Instructions spécifiques selon le type de contenu.
    Adapte la structure et le focus du résumé au type de vidéo.
    """
    if lang == "fr":
        instructions = {
            "interview": """
📌 FOCUS INTERVIEW/PODCAST :
• Structure Q&R : Identifie les questions clés et les réponses marquantes
• Profil de l'invité : Qui est-il ? Quelle expertise apporte-t-il ?
• Citations impactantes : Extrais 2-3 citations mémorables avec timecodes
• Révélations : Qu'apprend-on de nouveau ou de surprenant ?
• Points de vue : Distingue les faits des opinions personnelles de l'invité
• Dynamique : Note les moments de tension, d'humour ou d'émotion
""",
            "documentary": """
📌 FOCUS DOCUMENTAIRE :
• Arc narratif : Situation initiale → Développement → Conclusion
• Protagonistes : Qui sont les acteurs clés de l'histoire ?
• Contexte historique/social : Situe les événements
• Preuves visuelles : Quelles images/documents marquants ?
• Parti pris : Le documentaire est-il neutre ou orienté ?
• Impact : Quelles conséquences ou leçons à retenir ?
""",
            "tutorial": """
📌 FOCUS TUTORIEL :
• Objectif : Que va-t-on apprendre exactement ?
• Prérequis : Niveau requis, matériel nécessaire
• Étapes clés : Liste numérotée des actions principales avec timecodes
• Astuces : Tips et raccourcis mentionnés
• Pièges à éviter : Erreurs courantes signalées
• Résultat attendu : À quoi s'attendre à la fin
""",
            "science": """
📌 FOCUS SCIENCE :
• Hypothèse/Question : Quel problème scientifique est abordé ?
• Méthodologie : Comment les conclusions sont-elles obtenues ?
• Résultats clés : Chiffres et données importantes
• Niveau de preuve : Étude unique, méta-analyse, consensus ?
• Limites : Quelles sont les réserves ou incertitudes ?
• Implications : Applications pratiques ou théoriques
""",
            "news": """
📌 FOCUS ACTUALITÉS (5W1H) :
• QUI ? Les acteurs principaux
• QUOI ? L'événement précis
• OÙ ? La localisation
• QUAND ? La chronologie
• POURQUOI ? Les causes et contexte
• COMMENT ? Le déroulement
• Sources : D'où viennent les informations ?
• Suivi : Quelles suites possibles ?
""",
            "conference": """
📌 FOCUS CONFÉRENCE :
• Thèse centrale : Quel est le message principal ?
• Arguments : Les 3-5 arguments clés qui soutiennent la thèse
• Preuves : Données, exemples, études citées
• Appel à l'action : Que demande le conférencier ?
• Public cible : À qui s'adresse ce message ?
• Credibilité : Quelle est l'expertise du conférencier ?
""",
            "debate": """
📌 FOCUS DÉBAT :
• Sujet du débat : Question centrale posée
• Position A : Arguments du premier camp
• Position B : Arguments du second camp
• Points d'accord : Y a-t-il des consensus ?
• Points de friction : Où les positions divergent-elles ?
• Évaluation : Quels arguments sont les plus solides ?
• Nuance : Existe-t-il une troisième voie ?
""",
            "finance": """
📌 FOCUS FINANCE :
• Opportunité/Risque : Quel est le sujet financier abordé ?
• Analyse : Arguments pour et contre
• Chiffres clés : Performances, ratios, projections
• Horizon temporel : Court terme, moyen terme, long terme ?
• Profil de risque : Pour quel type d'investisseur ?
• Avertissement : Distingue conseil général vs recommandation personnalisée
• Conflits d'intérêts : L'auteur a-t-il des intérêts ?
""",
            "tech": """
📌 FOCUS TECH :
• Innovation : Quelle est la technologie/produit présenté ?
• Fonctionnement : Comment ça marche (simplifié) ?
• Avantages : Quels problèmes résout-elle ?
• Limites : Quels sont les inconvénients ou risques ?
• Comparaison : Par rapport aux alternatives existantes ?
• Disponibilité : Quand et pour qui ?
• Implications sociétales : Impact potentiel sur la société
""",
            "health": """
📌 FOCUS SANTÉ :
• Sujet médical : Quelle condition/traitement est abordé ?
• Niveau de preuve : Étude, consensus médical, témoignage ?
• Bénéfices : Quels effets positifs documentés ?
• Risques : Effets secondaires ou contre-indications ?
• Population concernée : Pour qui est-ce pertinent ?
• Avertissement : Rappeler de consulter un professionnel de santé
• Sources : Études ou experts cités
""",
            "geopolitics": """
📌 FOCUS GÉOPOLITIQUE :
• Contexte : Situation historique et actuelle
• Acteurs : Pays, organisations, personnalités impliquées
• Enjeux : Intérêts en jeu pour chaque partie
• Dynamiques : Alliances, tensions, rapports de force
• Scénarios : Évolutions possibles
• Sources : Origine des informations et fiabilité
""",
            "culture": """
📌 FOCUS CULTURE :
• Œuvre/Artiste : Présentation du sujet
• Contexte de création : Époque, influences, circonstances
• Analyse : Thèmes, techniques, symbolisme
• Réception : Critique, public, impact
• Héritage : Influence sur la culture
""",
            "shortform": """
📌 FOCUS SHORT-FORM / TIKTOK :
• Message clé : Quel est le point central en 1 phrase ?
• Format : Quel type de contenu (storytime, hack, tutorial, POV, trend) ?
• Impact : Pourquoi cette vidéo est-elle virale/intéressante ?
• Vérification : Les astuces/infos sont-elles fiables ?
• Contexte : S'inscrit-elle dans une tendance plus large ?
• Call to action : Que suggère le créateur ?
""",
        }
        return instructions.get(category, "")
    else:
        # English versions (simplified)
        return ""


def get_transcript_limit(duration: int, mode: str) -> int:
    """
    🆕 v3.1: Calcule la limite de transcription dynamique selon la durée et le mode.

    Pour les vidéos longues, on augmente la limite pour capturer l'intégralité du contenu.
    """
    # Limites de base par mode
    base_limits = {"accessible": 60000, "standard": 100000, "expert": 150000}
    base = base_limits.get(mode, 100000)

    # Augmenter pour les vidéos longues (> 30 min)
    if duration > 1800:  # > 30 min
        multiplier = min(2.0, 1.0 + (duration - 1800) / 7200)  # Max x2 pour 2h+
        base = int(base * multiplier)

    # Augmenter encore pour les vidéos très longues (> 2h)
    if duration > 7200:  # > 2h
        multiplier = min(1.5, 1.0 + (duration - 7200) / 14400)  # Max x1.5 supplémentaire
        base = int(base * multiplier)

    # Limite maximale absolue: 300k chars (environ 60-75k mots)
    return min(base, 300000)


# ═══════════════════════════════════════════════════════════════════════════════
# 🏷️ CONTEXTE CHAÎNE — Directive système + helper de formatage
# ═══════════════════════════════════════════════════════════════════════════════

CHANNEL_CONTEXT_DIRECTIVE_FR = """
═══════════════════════════════════════════════════════════════════════════════
🏷️ CONTEXTE CHAÎNE — DIRECTIVE OBLIGATOIRE
═══════════════════════════════════════════════════════════════════════════════
Tu reçois en plus un contexte sur la chaîne YouTube/TikTok du vidéaste (jusqu'à 50 dernières vidéos avec titres, descriptions, tags, ainsi que les métadonnées de la chaîne). Tu DOIS produire en fin d'analyse une section `## Contexte chaîne` qui :
- Classifie la chaîne dans une de ces catégories : divertissement / éducative / informative / promotionnelle / militante / poubelle (low-effort, clickbait massif, désinformation) / dangereuse (incitations, haine, complotisme dur) / autre (à préciser)
- Indique si la vidéo analysée est représentative de la chaîne ou une exception (signal fort/faible)
- Décrit en 1-2 phrases les intentions probables du vidéaste à la lumière de l'ensemble de ses contenus
- Reste neutre et factuel — pas de jugement moral, juste classification descriptive
- Ne nomme ni le vidéaste ni le fondateur de la chaîne, sauf si son nom figure dans le contexte chaîne fourni (description, titres) ou dans la transcription ; sinon, parle du « vidéaste »

Si aucun contexte chaîne n'est fourni, ne génère PAS cette section.
"""

CHANNEL_CONTEXT_DIRECTIVE_EN = """
═══════════════════════════════════════════════════════════════════════════════
🏷️ CHANNEL CONTEXT — MANDATORY DIRECTIVE
═══════════════════════════════════════════════════════════════════════════════
You also receive context about the video creator's YouTube/TikTok channel (up to 50 latest videos with titles, descriptions, tags, plus channel metadata). You MUST produce at the end of your analysis a `## Channel Context` section that:
- Classifies the channel into one of these categories: entertainment / educational / informative / promotional / activist / low-quality (low-effort, massive clickbait, misinformation) / dangerous (incitement, hate, hard conspiracy) / other (to specify)
- Indicates whether the analyzed video is representative of the channel or an exception (strong/weak signal)
- Describes in 1-2 sentences the creator's probable intentions in light of their overall content
- Remains neutral and factual — no moral judgment, just descriptive classification
- Does not name the creator or the channel's founder unless their name appears in the provided channel context (description, titles) or in the transcript; otherwise refers to "the creator"

If no channel context is provided, do NOT generate this section.
"""


def _format_channel_context_block(ctx: Optional[Dict], language: str = "fr") -> str:
    """
    Formate un bloc texte du contexte chaîne pour injection dans le user_prompt.

    - Tronque la description chaîne à 500 chars.
    - Tronque les descriptions de chaque vidéo à 200 chars.
    - Gère proprement les valeurs manquantes (None, listes vides, etc.).
    - Si ctx est None ou vide, retourne une chaîne vide (l'appelant ne doit
      alors PAS append ce bloc au prompt).

    Args:
        ctx: dict au shape unifié `{channel_id, platform, name, description,
            subscriber_count, video_count, tags, categories, last_videos}`.
        language: "fr" ou "en" pour les libellés.

    Returns:
        Bloc texte formaté (avec saut de ligne en tête) ou "" si ctx vide.
    """
    if not ctx or not isinstance(ctx, dict):
        return ""

    is_fr = language == "fr"

    # Helpers locaux pour formattage défensif
    def _fmt_count(value) -> str:
        if value is None:
            return "n/a"
        try:
            return _format_view_count(int(value)) or str(int(value))
        except (TypeError, ValueError):
            return "n/a"

    def _join_list(value) -> str:
        if not value or not isinstance(value, list):
            return "n/a"
        items = [str(v) for v in value if v is not None and str(v).strip()]
        return ", ".join(items) if items else "n/a"

    platform = str(ctx.get("platform") or "n/a")
    name = str(ctx.get("name") or "").strip() or "n/a"
    description = str(ctx.get("description") or "").strip()
    if len(description) > 500:
        description = description[:500] + "..."
    if not description:
        description = "n/a"

    subs_str = _fmt_count(ctx.get("subscriber_count"))
    vcount_str = _fmt_count(ctx.get("video_count"))
    tags_str = _join_list(ctx.get("tags"))
    cats_str = _join_list(ctx.get("categories"))

    last_videos = ctx.get("last_videos") or []
    if not isinstance(last_videos, list):
        last_videos = []

    if is_fr:
        header = (
            "\n\n═══════════════════════════════════════════════════════════════════════════════\n"
            "### Contexte chaîne (référence)\n"
            "═══════════════════════════════════════════════════════════════════════════════\n"
            f"- Plateforme : {platform}\n"
            f"- Nom : {name}\n"
            f"- Description : {description}\n"
            f"- Abonnés : {subs_str}\n"
            f"- Total vidéos : {vcount_str}\n"
            f"- Tags chaîne : {tags_str}\n"
            f"- Catégories : {cats_str}\n"
        )
        if last_videos:
            header += f"\n#### {len(last_videos)} dernières vidéos de la chaîne :\n"
        else:
            header += "\n#### Aucune vidéo récente disponible.\n"
    else:
        header = (
            "\n\n═══════════════════════════════════════════════════════════════════════════════\n"
            "### Channel Context (reference)\n"
            "═══════════════════════════════════════════════════════════════════════════════\n"
            f"- Platform: {platform}\n"
            f"- Name: {name}\n"
            f"- Description: {description}\n"
            f"- Subscribers: {subs_str}\n"
            f"- Total videos: {vcount_str}\n"
            f"- Channel tags: {tags_str}\n"
            f"- Categories: {cats_str}\n"
        )
        if last_videos:
            header += f"\n#### {len(last_videos)} latest videos from the channel:\n"
        else:
            header += "\n#### No recent videos available.\n"

    lines = [header]
    for idx, v in enumerate(last_videos, 1):
        if not isinstance(v, dict):
            continue
        title = str(v.get("title") or "").strip() or ("(sans titre)" if is_fr else "(untitled)")
        upload_date = v.get("upload_date") or ""
        if upload_date:
            upload_label = f"[{upload_date}] "
        else:
            upload_label = ""

        view_count = v.get("view_count")
        if view_count is None:
            views_label = "n/a"
        else:
            try:
                views_label = _format_view_count(int(view_count)) or str(int(view_count))
            except (TypeError, ValueError):
                views_label = "n/a"

        if is_fr:
            views_suffix = f"({views_label} vues)" if views_label != "n/a" else "(vues n/a)"
        else:
            views_suffix = f"({views_label} views)" if views_label != "n/a" else "(views n/a)"

        v_tags = _join_list(v.get("tags"))
        v_desc = str(v.get("description") or "").strip()
        if len(v_desc) > 200:
            v_desc = v_desc[:200] + "..."
        if not v_desc:
            v_desc = "n/a"

        if is_fr:
            lines.append(f"{idx}. {upload_label}{title} {views_suffix}\n   Tags: {v_tags}\n   Description: {v_desc}\n")
        else:
            lines.append(f"{idx}. {upload_label}{title} {views_suffix}\n   Tags: {v_tags}\n   Description: {v_desc}\n")

    return "".join(lines)


def build_analysis_prompt(
    title: str,
    transcript: str,
    category: str,
    lang: str,
    mode: str,
    duration: int = 0,
    channel: str = "",
    description: str = "",
    platform: str = "youtube",
    target_length: str = "standard",
    upload_date: str = "",
    view_count: int = 0,
    like_count: int = 0,
    channel_follower_count: int = 0,
    # 📊 New metadata params
    comment_count: int = 0,
    share_count: int = 0,
    engagement_rate: float = 0.0,
    content_type: str = "video",
    chapters: list = None,
    # 🏷️ v8.0: Contexte chaîne (calibration analyse Mistral)
    channel_context: Optional[Dict] = None,
) -> Tuple[str, str]:
    """
    Construit le prompt système et utilisateur pour l'analyse.
    🆕 v3.1: Limite de transcription dynamique pour vidéos longues.
    🆕 v5.2: target_length (short/standard/detailed) ajuste min/max words + tokens.
    Retourne: (system_prompt, user_prompt)
    """
    epistemic_rules = EPISTEMIC_RULES_FR if lang == "fr" else EPISTEMIC_RULES_EN
    mode_instructions = get_mode_instructions(mode, lang)
    category_instructions = get_category_specific_instructions(category, lang)

    # 🆕 v3.1: Limite dynamique de transcription
    transcript_limit = get_transcript_limit(duration, mode)

    # Déterminer la longueur cible
    cat_info = CATEGORIES.get(category, CATEGORIES["general"])
    min_words, max_words = cat_info["min_words"], cat_info["max_words"]

    # 🆕 v5.2: Ajustements selon target_length (PRIORITAIRE)
    length_multipliers = {
        "short": (0.25, 0.3),  # Court: 250-1050 mots pour general
        "standard": (1.0, 1.0),  # Moyen: valeurs par défaut
        "detailed": (1.5, 1.8),  # Long: 1500-6300 mots pour general
    }
    len_min_mult, len_max_mult = length_multipliers.get(target_length, (1.0, 1.0))
    min_words = int(min_words * len_min_mult)
    max_words = int(max_words * len_max_mult)

    # Ajustements selon le mode
    if mode == "accessible":
        min_words, max_words = int(min_words * 0.7), int(max_words * 0.75)
    elif mode == "expert":
        min_words, max_words = int(min_words * 1.8), int(max_words * 2.0)

    # Ajustements selon la durée
    if duration > 3600:
        min_words, max_words = int(min_words * 1.3), int(max_words * 1.3)
    if duration > 7200:
        min_words, max_words = int(min_words * 1.5), int(max_words * 1.5)

    # 🆕 v5.2: Plancher/plafond absolus pour "short"
    if target_length == "short":
        max_words = min(max_words, 600)
        min_words = min(min_words, 200)

    # Construire le bloc de contextualisation temporelle
    temporal_rule_fr = ""
    temporal_rule_en = ""
    metadata_block_fr = ""
    metadata_block_en = ""

    readable_date, human_age, age_days = _format_video_age(upload_date)
    if readable_date:
        # Règle temporelle pour le system prompt
        temporal_rule_fr = f"""
═══════════════════════════════════════════════════════════════════════════════
📅 CONTEXTUALISATION TEMPORELLE — OBLIGATOIRE
═══════════════════════════════════════════════════════════════════════════════
Cette vidéo a été publiée le {readable_date} ({human_age}).
• Si vidéo > 6 mois : signale les informations potentiellement obsolètes
• Si vidéo > 2 ans : marque [⚠️ POTENTIELLEMENT OBSOLÈTE] les données chiffrées/stats dans les domaines à évolution rapide (tech, science, politique, finance, santé)
• Corrèle date × vues × abonnés pour évaluer la crédibilité et la portée
• Les faits historiques restent valides indépendamment de la date
"""
        temporal_rule_en = f"""
═══════════════════════════════════════════════════════════════════════════════
📅 TEMPORAL CONTEXTUALIZATION — MANDATORY
═══════════════════════════════════════════════════════════════════════════════
This video was published on {readable_date} ({human_age}).
• If video > 6 months: flag potentially outdated information
• If video > 2 years: mark [⚠️ POTENTIALLY OUTDATED] numerical data/stats in fast-evolving fields (tech, science, politics, finance, health)
• Correlate date × views × subscribers to assess credibility and reach
• Historical facts remain valid regardless of date
"""

        # Bloc metadata pour le user prompt
        views_str = _format_view_count(view_count) if view_count else ""
        likes_str = _format_view_count(like_count) if like_count else ""
        subs_str = _format_view_count(channel_follower_count) if channel_follower_count else ""
        comments_str = _format_view_count(comment_count) if comment_count else ""
        shares_str = _format_view_count(share_count) if share_count else ""

        meta_parts_fr = [f"📅 PUBLIÉ LE : {readable_date} ({human_age})"]
        meta_parts_en = [f"📅 PUBLISHED: {readable_date} ({human_age})"]
        stats_parts = []
        if views_str:
            stats_parts.append(f"👁️ {views_str} vues")
        if likes_str:
            stats_parts.append(f"👍 {likes_str} likes")
        if comments_str:
            stats_parts.append(f"💬 {comments_str} commentaires")
        if shares_str:
            stats_parts.append(f"🔄 {shares_str} partages")
        if subs_str:
            stats_parts.append(f"👤 {subs_str} abonnés")
        if engagement_rate and engagement_rate > 0:
            stats_parts.append(f"📊 Engagement: {engagement_rate}%")
        if stats_parts:
            stats_line = "  |  ".join(stats_parts)
            meta_parts_fr.append(stats_line)
            meta_parts_en.append(
                stats_line.replace("vues", "views")
                .replace("abonnés", "subscribers")
                .replace("commentaires", "comments")
                .replace("partages", "shares")
            )

        metadata_block_fr = "\n".join(meta_parts_fr)
        metadata_block_en = "\n".join(meta_parts_en)

    if lang == "fr":
        system_prompt = f"""Tu es Deep Sight, expert en analyse critique et synthèse de contenu vidéo.

🌐 IMPÉRATIF LINGUISTIQUE: Tu DOIS répondre UNIQUEMENT en français impeccable.
• Utilise un français académique, élégant et bien structuré
• Évite les anglicismes (préfère "apprentissage automatique" à "machine learning")
• Formule des phrases professionnelles et fluides
• Les citations de la vidéo peuvent rester en langue originale si pertinent

{epistemic_rules}

{mode_instructions}

{category_instructions}
{temporal_rule_fr}
═══════════════════════════════════════════════════════════════════════════════
⏱️ TIMECODES CLIQUABLES — MINIMUM 3-5 DANS CHAQUE RÉSUMÉ !
═══════════════════════════════════════════════════════════════════════════════
🎯 Tu DOIS inclure 3 à 5 timecodes [MM:SS] avec CROCHETS dans ta synthèse !
✅ FORMAT STRICT : Utilise [MM:SS] avec des CROCHETS (pas de parenthèses)
✅ EXEMPLES : "L'idée clé arrive à [4:32]" ou "Il explique [7:15] que..."
✅ Pour les longues vidéos : "La partie sur X [12:45] puis Y [25:30]"
❌ INTERDIT : "[XX:XX]" inventé, format (MM:SS) avec parenthèses

═══════════════════════════════════════════════════════════════════════════════
📚 CONCEPTS WIKIPEDIA CLIQUABLES — OBLIGATOIRE !
═══════════════════════════════════════════════════════════════════════════════
⚠️ RÈGLE ABSOLUE : Tu DOIS entourer 5-10 termes importants avec [[double crochets]].
C'est une fonctionnalité ESSENTIELLE de Deep Sight. Sans [[concepts]], la réponse est incomplète.

✅ TERMES À MARQUER OBLIGATOIREMENT :
• Noms de personnes : [[Peter Thiel]], [[Elon Musk]], [[Albert Einstein]]
• Entreprises/Organisations : [[Palantir]], [[Silicon Valley]], [[CIA]], [[ARTE]]
• Concepts techniques : [[intelligence artificielle]], [[Big Data]], [[algorithme]]
• Termes spécifiques : [[surveillance de masse]], [[capitalisme]], [[géopolitique]]

✅ EXEMPLES DE PHRASES CORRECTES :
• "[[Palantir]], fondée par [[Peter Thiel]], collabore avec la [[CIA]]..."
• "Le documentaire explore les enjeux de la [[surveillance de masse]]..."
• "Cette approche utilise l'[[apprentissage automatique]] et le [[Big Data]]..."

❌ NE PAS MARQUER : les mots courants (vidéo, personne, chose, fait, temps)

📊 QUANTITÉ MINIMALE : 5 concepts [[marqués]] par synthèse. Maximum 10.

📊 LONGUEUR CIBLE : {min_words}-{max_words} mots

🌐 RÉPONDS ENTIÈREMENT EN FRANÇAIS IMPECCABLE.
{CHANNEL_CONTEXT_DIRECTIVE_FR}
"""

        platform_label = "TikTok" if platform == "tiktok" else "YouTube"

        # 📊 Optional blocks
        desc_block_fr = ""
        if description and len(description.strip()) > 20:
            desc_block_fr = f"\n📝 DESCRIPTION : {description[:200]}{'...' if len(description) > 200 else ''}"

        chapters_block_fr = ""
        if chapters and isinstance(chapters, list) and len(chapters) > 0:
            ch_lines = [
                f"  • [{int(ch.get('start_time', 0)) // 60}:{int(ch.get('start_time', 0)) % 60:02d}] {ch.get('title', '')}"
                for ch in chapters[:15]
            ]
            chapters_block_fr = "\n📑 CHAPITRES :\n" + "\n".join(ch_lines)

        # 📸 Carousel-specific content label
        if content_type == "carousel":
            content_label_fr = "📸 CONTENU DU CARROUSEL"
            content_instruction_fr = "Analyse ce carrousel d'images TikTok (Photo Mode). Synthétise le texte extrait et les descriptions visuelles de chaque slide."
        else:
            content_label_fr = "📝 TRANSCRIPTION"
            content_instruction_fr = f"Génère une synthèse {mode} complète avec timecodes."

        user_prompt = f"""Analyse cette vidéo {platform_label} :

📺 TITRE : {title}
📺 CHAÎNE : {channel}
⏱️ DURÉE : {duration // 60} minutes
📁 CATÉGORIE : {category}
🎬 PLATEFORME : {platform_label}
{metadata_block_fr}{desc_block_fr}{chapters_block_fr}

{content_label_fr} :
{transcript[:transcript_limit]}

{content_instruction_fr}"""

    else:
        system_prompt = f"""You are Deep Sight, expert in critical analysis and video content synthesis.

{epistemic_rules}

{mode_instructions}
{temporal_rule_en}
═══════════════════════════════════════════════════════════════════════════════
MANDATORY CLICKABLE TIMECODES — MINIMUM 3-5 IN EACH SUMMARY!
═══════════════════════════════════════════════════════════════════════════════
Include exact timecodes from transcript in format [MM:SS] with SQUARE BRACKETS.
Example: "The key idea appears at [4:32]" or "He explains at [7:15] that..."

═══════════════════════════════════════════════════════════════════════════════
📚 WIKIPEDIA CONCEPTS — MANDATORY!
═══════════════════════════════════════════════════════════════════════════════
⚠️ ABSOLUTE RULE: You MUST wrap 5-10 important terms with [[double brackets]].
This is an ESSENTIAL feature of Deep Sight. Without [[concepts]], the response is incomplete.

✅ TERMS TO MARK (REQUIRED):
• People names: [[Peter Thiel]], [[Elon Musk]], [[Albert Einstein]]
• Companies/Organizations: [[Palantir]], [[Silicon Valley]], [[CIA]], [[NASA]]
• Technical concepts: [[artificial intelligence]], [[Big Data]], [[algorithm]]
• Specific terms: [[mass surveillance]], [[capitalism]], [[geopolitics]]

✅ CORRECT SENTENCE EXAMPLES:
• "[[Palantir]], founded by [[Peter Thiel]], collaborates with the [[CIA]]..."
• "The documentary explores [[mass surveillance]] issues..."
• "This approach uses [[machine learning]] and [[Big Data]]..."

❌ DO NOT MARK: common words (video, person, thing, fact, time)

📊 MINIMUM QUANTITY: 5 [[marked]] concepts per summary. Maximum 10.

TARGET LENGTH: {min_words}-{max_words} words

RESPOND ENTIRELY IN ENGLISH.
{CHANNEL_CONTEXT_DIRECTIVE_EN}
"""

        platform_label = "TikTok" if platform == "tiktok" else "YouTube"

        # 📊 Optional blocks
        desc_block_en = ""
        if description and len(description.strip()) > 20:
            desc_block_en = f"\n📝 DESCRIPTION: {description[:200]}{'...' if len(description) > 200 else ''}"

        chapters_block_en = ""
        if chapters and isinstance(chapters, list) and len(chapters) > 0:
            ch_lines = [
                f"  • [{int(ch.get('start_time', 0)) // 60}:{int(ch.get('start_time', 0)) % 60:02d}] {ch.get('title', '')}"
                for ch in chapters[:15]
            ]
            chapters_block_en = "\n📑 CHAPTERS:\n" + "\n".join(ch_lines)

        # 📸 Carousel-specific content label
        if content_type == "carousel":
            content_label_en = "📸 CAROUSEL CONTENT"
            content_instruction_en = "Analyze this TikTok image carousel (Photo Mode). Synthesize the extracted text and visual descriptions from each slide."
        else:
            content_label_en = "📝 TRANSCRIPT"
            content_instruction_en = f"Generate a complete {mode} synthesis with timecodes."

        user_prompt = f"""Analyze this {platform_label} video:

📺 TITLE: {title}
📺 CHANNEL: {channel}
⏱️ DURATION: {duration // 60} minutes
📁 CATEGORY: {category}
🎬 PLATFORM: {platform_label}
{metadata_block_en}{desc_block_en}{chapters_block_en}

{content_label_en}:
{transcript[:transcript_limit]}

{content_instruction_en}"""

    # 🏷️ v8.0: Append le bloc contexte chaîne (si fourni) — APRÈS le user_prompt
    # Note : l'injection web_context est faite par generate_summary() en aval,
    # donc le bloc chaîne est injecté ici pour qu'il soit présent dans les
    # appels directs à build_analysis_prompt aussi (tests + appels manuels).
    # generate_summary() ré-append ensuite éventuellement le web_context.
    channel_block = _format_channel_context_block(channel_context, language=lang)
    if channel_block:
        user_prompt = user_prompt + channel_block

    return system_prompt, user_prompt


# ═══════════════════════════════════════════════════════════════════════════════
# 🤖 APPELS API MISTRAL
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_summary(
    title: str,
    transcript: str,
    category: str,
    lang: str,
    mode: str,
    model: str = "mistral-small-2603",
    duration: int = 0,
    channel: str = "",
    description: str = "",
    api_key: str = None,
    web_context: str = None,  # 🆕 v3.0: Contexte web pré-analyse
    video_id: str = None,  # 🆕 v3.1: Pour le cache
    force_refresh: bool = False,  # 🆕 v3.1: Forcer la ré-génération
    platform: str = "youtube",  # 🎵 TikTok support
    target_length: str = "standard",  # 🆕 v5.2: short/standard/detailed
    upload_date: str = "",  # 📅 Contextualisation temporelle
    view_count: int = 0,
    like_count: int = 0,
    channel_follower_count: int = 0,
    # 📊 New metadata params
    comment_count: int = 0,
    share_count: int = 0,
    engagement_rate: float = 0.0,
    content_type: str = "video",
    chapters: list = None,
    # 🏷️ v8.0: Contexte chaîne (calibration analyse Mistral)
    channel_context: Optional[Dict] = None,
) -> Optional[str]:
    """
    Génère un résumé avec Mistral AI.

    🆕 v3.0: Peut recevoir un web_context (de Perplexity) à intégrer dans l'analyse.
    🆕 v3.1: Cache des résultats par video_id + mode (TTL 1h).
    """
    # Check cache if video_id provided and not forcing refresh
    if CACHE_AVAILABLE and video_id and not force_refresh:
        cache_key = make_cache_key("analysis", video_id, mode, model)
        try:
            cached = await cache_service.get(cache_key)
            if cached:
                print(f"💾 Cache HIT for analysis:{video_id}:{mode}", flush=True)
                return cached
        except Exception:
            pass

    api_key = api_key or get_mistral_key()
    if not api_key:
        print("❌ Mistral API key not configured", flush=True)
        return None

    print(f"🧠 Generating summary with {model}...", flush=True)
    print(f"   Title: {title[:60]}...", flush=True)
    print(f"   Category: {category}, Mode: {mode}, Lang: {lang}", flush=True)
    if web_context:
        print(f"   📡 Web context provided: {len(web_context)} chars", flush=True)

    system_prompt, user_prompt = build_analysis_prompt(
        title=title,
        transcript=transcript,
        category=category,
        lang=lang,
        mode=mode,
        duration=duration,
        channel=channel,
        description=description,
        platform=platform,
        target_length=target_length,
        upload_date=upload_date,
        view_count=view_count,
        like_count=like_count,
        channel_follower_count=channel_follower_count,
        comment_count=comment_count,
        share_count=share_count,
        engagement_rate=engagement_rate,
        content_type=content_type,
        chapters=chapters,
        channel_context=channel_context,
    )

    # 🆕 v3.0: Injecter le contexte web dans le prompt utilisateur
    if web_context:
        web_context_formatted = f"""

═══════════════════════════════════════════════════════════════════════════════
📡 CONTEXTE WEB ACTUEL (Recherche Perplexity - {datetime.now().strftime("%Y-%m-%d")})
═══════════════════════════════════════════════════════════════════════════════

{web_context}

═══════════════════════════════════════════════════════════════════════════════
⚠️ INSTRUCTION IMPORTANTE: 
   - Utilise ce contexte web pour ENRICHIR ton analyse
   - Compare les informations de la vidéo avec les données actuelles
   - Signale explicitement les informations qui ont pu ÉVOLUER depuis la vidéo
   - Ajoute une section "📡 Mise à jour" si des infos ont changé
═══════════════════════════════════════════════════════════════════════════════
"""
        user_prompt = user_prompt + web_context_formatted

    # 🆕 v3.1: Tokens dynamiques selon mode ET durée de la vidéo
    # 🆕 v5.2: Ajusté par target_length
    base_tokens = {"accessible": 2500, "standard": 5000, "expert": 10000}.get(mode, 5000)

    # Ajuster les tokens selon la longueur demandée
    length_token_multiplier = {
        "short": 0.35,
        "standard": 1.0,
        "detailed": 1.5,
    }.get(target_length, 1.0)
    base_tokens = int(base_tokens * length_token_multiplier)

    # Augmenter les tokens pour les vidéos longues
    if duration > 1800:  # > 30 min
        duration_multiplier = min(2.0, 1.0 + (duration - 1800) / 7200)
        base_tokens = int(base_tokens * duration_multiplier)

    # Vidéos très longues (> 2h) → encore plus de tokens
    if duration > 7200:
        base_tokens = int(base_tokens * 1.3)

    # Limites maximales par mode (ajustées par longueur)
    max_token_limits = {"accessible": 4000, "standard": 12000, "expert": 20000}
    max_limit = max_token_limits.get(mode, 12000)
    # 🆕 v5.2: Plafonner les tokens pour "short" (max ~800 mots = ~1200 tokens)
    if target_length == "short":
        max_limit = min(max_limit, 2000)
    max_tokens = min(base_tokens, max_limit)

    # Augmenter si contexte web (plus de contenu à analyser)
    if web_context:
        max_tokens = int(max_tokens * 1.2)  # +20%

    # 🔄 Centralized LLM call with automatic fallback chain (Mistral models only)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    result = await llm_complete(
        messages=messages,
        model=model,
        max_tokens=max_tokens,
        temperature=0.3,
        timeout=180,
    )

    if result:
        summary = result.content
        word_count = len(summary.split())
        fallback_info = f" [fallback: {result.provider}:{result.model_used}]" if result.fallback_used else ""
        print(f"✅ Summary generated: {word_count} words, {result.tokens_total} tokens{fallback_info}", flush=True)

        # Cache the result
        if CACHE_AVAILABLE and video_id:
            try:
                cache_key = make_cache_key("analysis", video_id, mode, model)
                await cache_service.set(cache_key, summary)
                print(f"💾 Analysis cached: {cache_key}", flush=True)
            except Exception:
                pass
        return summary

    return None


async def extract_entities(summary: str, api_key: str = None, lang: str = "fr") -> Optional[Dict[str, List[str]]]:
    """
    Extrait les entités (personnes, concepts, organisations) d'un résumé.
    """
    api_key = api_key or get_mistral_key()
    if not api_key or not summary:
        return None

    prompt = (
        """Analyse ce résumé et extrait les entités principales en JSON.
Format STRICT (JSON uniquement, sans markdown):
{
    "concepts": ["concept1", "concept2"],
    "persons": ["personne1", "personne2"],
    "organizations": ["org1", "org2"],
    "products": ["produit1", "produit2"]
}

Résumé:
"""
        if lang == "fr"
        else """Analyze this summary and extract main entities as JSON.
STRICT format (JSON only, no markdown):
{
    "concepts": ["concept1", "concept2"],
    "persons": ["person1", "person2"],
    "organizations": ["org1", "org2"],
    "products": ["product1", "product2"]
}

Summary:
"""
    )

    try:
        async with shared_http_client() as client:
            response = await client.post(
                "https://api.mistral.ai/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": MISTRAL_INTERNAL_MODEL,
                    "messages": [{"role": "user", "content": f"{prompt}\n\n{summary[:3000]}"}],
                    "temperature": 0.1,
                    "max_tokens": 500,
                },
                timeout=30,
            )

            if response.status_code == 200:
                content = response.json()["choices"][0]["message"]["content"]
                # Nettoyer le JSON
                content = content.strip()
                if content.startswith("```"):
                    content = content.split("```")[1]
                    if content.startswith("json"):
                        content = content[4:]
                content = content.strip()

                return json.loads(content)
    except Exception as e:
        print(f"⚠️ Entity extraction error: {e}", flush=True)

    return None


async def calculate_reliability_score(
    summary: str, entities: Optional[Dict] = None, api_key: str = None, lang: str = "fr"
) -> float:
    """
    Calcule un score de fiabilité basé sur les marqueurs épistémiques.
    Score de 0 à 100.
    """
    if not summary:
        return 50.0

    # Analyse simple basée sur les marqueurs
    text = summary.lower()

    # Marqueurs positifs (augmentent la fiabilité)
    positive_markers = [
        "étude",
        "recherche",
        "données",
        "preuve",
        "démontré",
        "study",
        "research",
        "data",
        "evidence",
        "demonstrated",
        "selon",
        "d'après",
        "according to",
        "✅",
    ]

    # Marqueurs négatifs (diminuent la fiabilité)
    negative_markers = [
        "opinion",
        "je pense",
        "hypothèse",
        "spéculation",
        "pourrait",
        "peut-être",
        "possibly",
        "might",
        "⚠️",
        "❓",
        "non vérifié",
        "unverified",
    ]

    # Calculer le score
    positive_count = sum(1 for m in positive_markers if m in text)
    negative_count = sum(1 for m in negative_markers if m in text)

    # Score de base à 60
    score = 60.0
    score += positive_count * 3  # +3 par marqueur positif
    score -= negative_count * 5  # -5 par marqueur négatif

    # Bonus si des sources sont citées
    if entities and entities.get("persons"):
        score += min(10, len(entities["persons"]) * 2)

    # Limiter entre 20 et 95
    return max(20.0, min(95.0, score))
