"""Règles anti-abus sur les adresses e-mail : adresses jetables et alias.

Un compte gratuit donne 5 analyses par mois, un essai vocal de 3 minutes et
un essai Pro/Expert de 7 jours sans carte bancaire (jusqu'à 120 min de voix
ElevenLabs). Sans contrôle, une seule boîte Gmail suffit à créer des comptes
à l'infini : ``nom+1@gmail.com``, ``n.om@gmail.com``… arrivent tous dans la
même boîte et passent la vérification d'e-mail.

- ``is_disposable_email`` : domaine d'une liste de services d'adresses
  jetables (``data/disposable_email_domains.txt``).
- ``canonical_email`` : la boîte réelle derrière une adresse (suffixe +tag
  retiré, points ignorés chez Gmail).
- ``find_accounts_sharing_inbox`` : comptes existants qui partagent cette
  boîte, sans colonne dédiée en base (une migration sur ``users`` qui
  échoue rendrait toute l'API indisponible).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_BLOCKLIST_PATH = Path(__file__).resolve().parent / "data" / "disposable_email_domains.txt"

# Fournisseurs courants : jamais refusés, même si la liste externe les
# incluait un jour par erreur.
_NEVER_DISPOSABLE = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "outlook.fr",
        "hotmail.com",
        "hotmail.fr",
        "live.com",
        "live.fr",
        "msn.com",
        "yahoo.com",
        "yahoo.fr",
        "icloud.com",
        "me.com",
        "mac.com",
        "proton.me",
        "protonmail.com",
        "pm.me",
        "gmx.com",
        "gmx.fr",
        "gmx.de",
        "orange.fr",
        "wanadoo.fr",
        "free.fr",
        "sfr.fr",
        "neuf.fr",
        "laposte.net",
        "bbox.fr",
        "aol.com",
        "mail.com",
        "yandex.com",
        "zoho.com",
        "tutanota.com",
        "duck.com",
        "privaterelay.appleid.com",
    }
)

GMAIL_DOMAINS = frozenset({"gmail.com", "googlemail.com"})

DISPOSABLE_EMAIL_MESSAGE = "❌ Les adresses e-mail jetables ne sont pas acceptées. Utilisez votre adresse habituelle."
INBOX_ALREADY_USED_MESSAGE = (
    "❌ Un compte existe déjà pour cette boîte e-mail (adresse avec + ou points). "
    "Connectez-vous avec l'adresse d'origine ou réinitialisez son mot de passe."
)


@lru_cache(maxsize=1)
def _disposable_domains() -> frozenset[str]:
    try:
        lines = _BLOCKLIST_PATH.read_text(encoding="utf-8").splitlines()
    except OSError as exc:  # pragma: no cover - fichier livré avec le code
        logger.error("Disposable email blocklist unreadable: %s", exc)
        return frozenset()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.lstrip().startswith("#"))


def split_email(email: str) -> tuple[str, str]:
    """(partie locale, domaine) en minuscules ; domaine vide si l'adresse est invalide."""
    value = (email or "").strip().lower()
    local, sep, domain = value.rpartition("@")
    if not sep:
        return value, ""
    return local, domain.strip(".")


def is_disposable_email(email: str) -> bool:
    """Vrai si le domaine (ou un domaine parent) est un service d'adresses jetables."""
    _, domain = split_email(email)
    if not domain or domain in _NEVER_DISPOSABLE:
        return False
    blocklist = _disposable_domains()
    labels = domain.split(".")
    # sous.domaine.mailinator.com → teste aussi domaine.mailinator.com et mailinator.com
    return any(".".join(labels[i:]) in blocklist for i in range(len(labels) - 1))


def canonical_email(email: str) -> str:
    """Adresse de la boîte réelle : suffixe +tag retiré, points ignorés chez Gmail."""
    local, domain = split_email(email)
    if not domain:
        return local
    local = local.split("+", 1)[0]
    if domain in GMAIL_DOMAINS:
        return f"{local.replace('.', '')}@gmail.com"
    return f"{local}@{domain}"


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _candidate_patterns(canonical: str) -> list[str]:
    """Motifs LIKE qui couvrent toutes les adresses de la même boîte (et un peu plus).

    Le filtrage exact se fait ensuite en Python avec ``canonical_email``.
    """
    local, domain = split_email(canonical)
    if not local or not domain:
        return []
    if domain in GMAIL_DOMAINS:
        # Les points peuvent être n'importe où et un +tag peut suivre :
        # « j%o%h%n% » couvre j.ohn, jo.hn+promo…
        spread = "%".join(_like_escape(char) for char in local)
        return [f"{spread}%@{gmail}" for gmail in sorted(GMAIL_DOMAINS)]
    escaped = _like_escape(local)
    return [f"{escaped}@{_like_escape(domain)}", f"{escaped}+%@{_like_escape(domain)}"]


async def find_accounts_sharing_inbox(
    session: AsyncSession,
    email: str,
    *,
    exclude_user_id: Optional[int] = None,
) -> list[int]:
    """Identifiants des comptes dont l'adresse arrive dans la même boîte que ``email``."""
    from db.database import User

    canonical = canonical_email(email)
    patterns = _candidate_patterns(canonical)
    if not patterns:
        return []
    query = select(User.id, User.email).where(or_(*(User.email.like(p, escape="\\") for p in patterns)))
    if exclude_user_id is not None:
        query = query.where(User.id != exclude_user_id)
    result = await session.execute(query)
    return [user_id for user_id, address in result.all() if canonical_email(address or "") == canonical]
