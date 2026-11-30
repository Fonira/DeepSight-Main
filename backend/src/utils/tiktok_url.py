"""
Analyse stricte des URL TikTok (partage mobile, copier-coller, recherche).

Pourquoi un module dédié : les anciennes regex cherchaient « tiktok.com/t/... »
n'importe où dans la chaîne. Une URL comme ``http://10.0.0.5/?vm.tiktok.com``
passait pour TikTok et le serveur lui envoyait une requête HEAD (SSRF aveugle).
Ici, seul le nom d'hôte compte, après un vrai découpage de l'URL.

L'URL canonique renvoyée ne garde ni query ni fragment : les liens de partage
TikTok y mettent des identifiants de suivi (``_t``, ``_r``, ``u_code``,
``share_app_id``…) qui peuvent désigner le compte de la personne qui partage.
On ne les transmet ni à Supadata ni à TikTok, et on ne les stocke pas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from voice.url_validator import normalize_url

# Seuls hôtes vers lesquels le serveur accepte d'envoyer une requête TikTok.
TIKTOK_HOSTS = frozenset({"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"})
# Hôtes de liens courts (redirection vers la vraie vidéo).
TIKTOK_SHORT_HOSTS = frozenset({"vm.tiktok.com", "vt.tiktok.com"})

_MAX_URL_LENGTH = 2048

# /@pseudo/video/<id> et /@pseudo/photo/<id> (carrousel d'images)
_LONG_PATH_RE = re.compile(r"^/@([\w.\-]{1,64})/(video|photo)/(\d{6,25})/?$")
# Formats sans pseudo : /video/<id>, /v/<id>.html (m.tiktok.com), /embed/v2/<id>, /player/v1/<id>
_ID_PATH_RE = re.compile(r"^/(?:video|v|embed|embed/v2|player/v1)/(\d{6,25})(?:\.html)?/?$")
# Lien court sur www : /t/<code>
_T_PATH_RE = re.compile(r"^/t/([A-Za-z0-9]{4,24})/?$")
# Lien court vm./vt. : /<code>
_SHORT_PATH_RE = re.compile(r"^/([A-Za-z0-9]{4,24})/?$")


@dataclass(frozen=True)
class TikTokUrl:
    """URL TikTok validée.

    ``video_id`` est l'identifiant numérique, ou le code du lien court quand
    ``is_short`` est vrai (il faut alors résoudre la redirection pour obtenir
    l'identifiant numérique).
    """

    video_id: str
    canonical_url: str
    is_short: bool
    username: Optional[str] = None
    is_photo: bool = False


def parse_tiktok_url(url: Optional[str]) -> Optional[TikTokUrl]:
    """Valide une URL TikTok et renvoie sa forme canonique, ou None.

    Accepte aussi les schémas natifs (``snssdk1233://``, ``tiktok://``) et les
    liens ``intent://`` Android via :func:`voice.url_validator.normalize_url`.
    """
    if not url or not isinstance(url, str):
        return None
    raw = normalize_url(url.strip())
    if not raw or len(raw) > _MAX_URL_LENGTH:
        return None
    if "://" not in raw:
        # Copier-coller sans schéma : « vm.tiktok.com/ZMabc/ ».
        raw = f"https://{raw}"
    try:
        parts = urlsplit(raw)
        port = parts.port  # lève ValueError sur un port invalide
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    # « https://user@evil.com » ou « https://www.tiktok.com:8443 » : refusés.
    if parts.username or parts.password or port not in (None, 80, 443):
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if host not in TIKTOK_HOSTS:
        return None
    path = parts.path or "/"

    if host in TIKTOK_SHORT_HOSTS:
        m = _SHORT_PATH_RE.match(path)
        if not m:
            return None
        code = m.group(1)
        return TikTokUrl(video_id=code, canonical_url=f"https://{host}/{code}/", is_short=True)

    m = _T_PATH_RE.match(path)
    if m:
        code = m.group(1)
        return TikTokUrl(video_id=code, canonical_url=f"https://www.tiktok.com/t/{code}/", is_short=True)

    m = _LONG_PATH_RE.match(path)
    if m:
        username, kind, video_id = m.groups()
        return TikTokUrl(
            video_id=video_id,
            canonical_url=f"https://www.tiktok.com/@{username}/{kind}/{video_id}",
            is_short=False,
            username=username,
            is_photo=kind == "photo",
        )

    m = _ID_PATH_RE.match(path)
    if m:
        # Pas de pseudo dans l'URL : on garde l'hôte et le chemin d'origine, sans query.
        return TikTokUrl(
            video_id=m.group(1),
            canonical_url=f"https://{host}{path.rstrip('/')}",
            is_short=False,
        )

    return None


def is_tiktok_host_url(url: Optional[str]) -> bool:
    """Vrai si l'URL désigne une vidéo ou un carrousel TikTok (hôte vérifié)."""
    return parse_tiktok_url(url) is not None
