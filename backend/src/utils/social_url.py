"""
Analyse stricte des URL Instagram et Facebook (partage mobile, copier-coller).

Même principe que ``utils/tiktok_url.py`` : seul le nom d'hôte compte, après
un vrai découpage de l'URL (``https://evil.example/?instagram.com/reel/x`` est
refusée). La forme canonique ne garde ni query ni fragment : les liens de
partage Meta portent des identifiants de suivi (``igsh``, ``mibextid``,
``rdid``, ``share_url``…) qui peuvent désigner la personne qui partage. Seul
``?v=`` est gardé pour ``facebook.com/watch``.

DeepSight ne suit aucune redirection vers Meta : Supadata reçoit le lien (y
compris un lien de partage court) et le résout de son côté.

L'identifiant stocké (``Summary.video_id``, clés de cache) est préfixé pour ne
jamais rencontrer un identifiant YouTube de même alphabet :
  - Instagram : ``ig_<shortcode>`` (``igs_<code>`` pour un lien /share/) ;
  - Facebook  : ``fb_<id numérique>`` ; ``fbs_<code>`` pour un lien de
    partage (``fb.watch/…``, ``facebook.com/share/r|v/…``) dont l'identifiant
    n'est connu qu'après résolution.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Optional
from urllib.parse import parse_qs, urlsplit

from voice.url_validator import normalize_url

SocialPlatform = Literal["instagram", "facebook"]
SOCIAL_PLATFORMS: frozenset[str] = frozenset({"instagram", "facebook"})

INSTAGRAM_HOSTS = frozenset({"instagram.com", "www.instagram.com", "m.instagram.com"})
FACEBOOK_HOSTS = frozenset(
    {
        "facebook.com",
        "www.facebook.com",
        "m.facebook.com",
        "web.facebook.com",
        "mbasic.facebook.com",
    }
)
FB_WATCH_HOSTS = frozenset({"fb.watch", "www.fb.watch"})

_MAX_URL_LENGTH = 2048

_IG_CODE = r"([A-Za-z0-9_-]{5,64})"
# /reel/<code>, /reels/<code>, /p/<code>, /tv/<code> ; aussi précédés d'un pseudo.
_IG_POST_RE = re.compile(rf"^/(?:[A-Za-z0-9._]{{1,30}}/)?(reels?|p|tv)/{_IG_CODE}/?$")
# Liens de partage : /share/reel/<code>, /share/p/<code>, /share/<code>
_IG_SHARE_RE = re.compile(rf"^/share/(?:(?:reel|p)/)?{_IG_CODE}/?$")

_FB_ID = r"(\d{5,25})"
_FB_REEL_RE = re.compile(rf"^/reel/{_FB_ID}/?$")
# /<page>/videos/<id> ou /<page>/videos/<titre>/<id>
_FB_PAGE_VIDEO_RE = re.compile(rf"^/([A-Za-z0-9.\-_]{{1,80}})/videos/(?:[^/]{{1,200}}/)?{_FB_ID}/?$")
_FB_SHARE_RE = re.compile(r"^/share/(r|v)/([A-Za-z0-9_-]{4,40})/?$")
_FB_WATCH_SHORT_RE = re.compile(r"^/([A-Za-z0-9_-]{4,40})/?$")
_FB_ID_ONLY_RE = re.compile(rf"^{_FB_ID}$")


@dataclass(frozen=True)
class SocialVideoUrl:
    """URL Instagram / Facebook validée."""

    platform: SocialPlatform
    video_id: str
    canonical_url: str
    is_share_link: bool = False


def _split(url: Optional[str]):
    """Découpe une URL http(s) sans identifiants ni port exotique, ou None."""
    if not url or not isinstance(url, str):
        return None
    raw = normalize_url(url.strip())
    if not raw or len(raw) > _MAX_URL_LENGTH:
        return None
    if "://" not in raw:
        # Copier-coller sans schéma : « instagram.com/reel/abc ».
        raw = f"https://{raw}"
    try:
        parts = urlsplit(raw)
        port = parts.port  # lève ValueError sur un port invalide
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if parts.username or parts.password or port not in (None, 80, 443):
        return None
    return parts


def _parse_instagram(path: str) -> Optional[SocialVideoUrl]:
    m = _IG_SHARE_RE.match(path)
    if m:
        code = m.group(1)
        return SocialVideoUrl(
            platform="instagram",
            video_id=f"igs_{code}",
            canonical_url=f"https://www.instagram.com{path.rstrip('/')}/",
            is_share_link=True,
        )
    m = _IG_POST_RE.match(path)
    if m:
        kind, code = m.groups()
        kind = "reel" if kind == "reels" else kind
        return SocialVideoUrl(
            platform="instagram",
            video_id=f"ig_{code}",
            canonical_url=f"https://www.instagram.com/{kind}/{code}/",
        )
    return None


def _parse_facebook(path: str, query: str) -> Optional[SocialVideoUrl]:
    if path.rstrip("/") in ("/watch", "/video.php"):
        values = parse_qs(query).get("v", [])
        vid = values[0] if values else ""
        if _FB_ID_ONLY_RE.match(vid):
            return SocialVideoUrl(
                platform="facebook",
                video_id=f"fb_{vid}",
                canonical_url=f"https://www.facebook.com/watch/?v={vid}",
            )
        return None
    m = _FB_REEL_RE.match(path)
    if m:
        vid = m.group(1)
        return SocialVideoUrl(
            platform="facebook",
            video_id=f"fb_{vid}",
            canonical_url=f"https://www.facebook.com/reel/{vid}",
        )
    m = _FB_PAGE_VIDEO_RE.match(path)
    if m:
        page, vid = m.groups()
        return SocialVideoUrl(
            platform="facebook",
            video_id=f"fb_{vid}",
            canonical_url=f"https://www.facebook.com/{page}/videos/{vid}",
        )
    m = _FB_SHARE_RE.match(path)
    if m:
        kind, code = m.groups()
        return SocialVideoUrl(
            platform="facebook",
            video_id=f"fbs_{code}",
            canonical_url=f"https://www.facebook.com/share/{kind}/{code}/",
            is_share_link=True,
        )
    return None


def parse_social_url(url: Optional[str]) -> Optional[SocialVideoUrl]:
    """Valide une URL de vidéo Instagram ou Facebook et renvoie sa forme canonique."""
    parts = _split(url)
    if parts is None:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    path = parts.path or "/"

    if host in INSTAGRAM_HOSTS:
        return _parse_instagram(path)
    if host in FACEBOOK_HOSTS:
        return _parse_facebook(path, parts.query)
    if host in FB_WATCH_HOSTS:
        m = _FB_WATCH_SHORT_RE.match(path)
        if not m:
            return None
        code = m.group(1)
        return SocialVideoUrl(
            platform="facebook",
            video_id=f"fbs_{code}",
            canonical_url=f"https://fb.watch/{code}/",
            is_share_link=True,
        )
    return None


def is_social_video_url(url: Optional[str]) -> bool:
    """Vrai si l'URL désigne une vidéo Instagram ou Facebook (hôte vérifié)."""
    return parse_social_url(url) is not None
