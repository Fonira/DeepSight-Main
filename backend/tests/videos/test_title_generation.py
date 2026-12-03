"""Titres des vidéos analysées (2026-12-03).

YouTube garde son titre ; TikTok, Instagram et Facebook (une légende, pas un
titre) reçoivent un titre inventé d'après l'analyse. Les analyses d'avant sont
renommées par une tâche planifiée, une seule fois chacune.
"""

import inspect
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-minimum-32-characters-long!")
os.environ.setdefault("MISTRAL_API_KEY", "test-key")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from videos import title_generation  # noqa: E402
from videos.title_generation import (  # noqa: E402
    backfill_generated_titles,
    clean_caption,
    clean_generated_title,
    generate_video_title,
    needs_generated_title,
)


def _llm(content):
    from core.llm_provider import LLMResult

    return LLMResult(
        content=content,
        model_used="mistral-small-2603",
        provider="mistral",
        tokens_input=200,
        tokens_output=12,
        tokens_total=212,
        fallback_used=False,
        attempts=1,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Quand inventer un titre
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "platform, title, expected",
    [
        ("youtube", "Pourquoi les abeilles disparaissent", False),
        ("youtube", "", True),
        ("youtube", None, True),
        ("youtube", "Unknown", True),
        (None, "Un vrai titre", False),
        ("tiktok", "#fyp #science la lune 🌕", True),
        ("tiktok", "TikTok Video", True),
        ("instagram", "Vidéo Instagram", True),
        ("facebook", "Une légende assez longue pour ressembler à un titre", True),
    ],
)
def test_needs_generated_title(platform, title, expected):
    assert needs_generated_title(platform, title) is expected


def test_clean_caption_drops_links_hashtags_and_mentions():
    caption = "La lune s'éloigne ! 🌕 #fyp #science @nasa https://t.co/abc  chaque année"
    assert clean_caption(caption) == "La lune s'éloigne ! 🌕 chaque année"
    assert clean_caption(None) == ""


@pytest.mark.parametrize(
    "raw, expected",
    [
        ('"La Lune s\'éloigne de la Terre chaque année"', "La Lune s'éloigne de la Terre chaque année"),
        ("Titre : Les abeilles et le climat.", "Les abeilles et le climat"),
        ("« Le cerveau des pieuvres »\nExplication : …", "Le cerveau des pieuvres"),
        ("**Inflation et taux d'intérêt**", "Inflation et taux d'intérêt"),
        ("ok", None),
        ("", None),
        (None, None),
    ],
)
def test_clean_generated_title(raw, expected):
    assert clean_generated_title(raw) == expected


def test_clean_generated_title_caps_the_length_on_a_word():
    title = clean_generated_title(" ".join(["mot"] * 60))
    assert len(title) <= 120
    assert title.endswith("…")
    assert "mo…" not in title


# ═══════════════════════════════════════════════════════════════════════════════
# Génération
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_generate_video_title_uses_the_analysis_and_cleans_the_answer():
    with patch.object(
        title_generation, "llm_complete", new=AsyncMock(return_value=_llm('"Pourquoi la Lune s\'éloigne de nous"'))
    ) as llm:
        title = await generate_video_title(
            platform="tiktok",
            caption="omg 🌕 #fyp #space",
            channel="astro.fr",
            analysis="## Synthèse\nLa Lune s'éloigne de la Terre de 3,8 cm par an à cause des marées.",
            lang="fr",
        )

    assert title == "Pourquoi la Lune s'éloigne de nous"
    kwargs = llm.await_args.kwargs
    assert kwargs["max_tokens"] == 40
    assert kwargs["temperature"] == 0.3
    system, user = kwargs["messages"]
    assert "français" in system["content"]
    assert "3,8 cm par an" in user["content"]
    assert "#fyp" not in user["content"]


@pytest.mark.asyncio
async def test_generate_video_title_follows_the_analysis_language():
    with patch.object(
        title_generation, "llm_complete", new=AsyncMock(return_value=_llm("Why the Moon drifts away"))
    ) as llm:
        await generate_video_title(platform="instagram", caption="", channel=None, analysis="Summary", lang="en")
    assert "anglais" in llm.await_args.kwargs["messages"][0]["content"]


@pytest.mark.asyncio
async def test_generate_video_title_returns_none_when_the_model_fails():
    with patch.object(title_generation, "llm_complete", new=AsyncMock(side_effect=RuntimeError("down"))):
        assert await generate_video_title(platform="tiktok", caption="x", channel=None, analysis="abc") is None
    with patch.object(title_generation, "llm_complete", new=AsyncMock(return_value=None)):
        assert await generate_video_title(platform="tiktok", caption="x", channel=None, analysis="abc") is None


@pytest.mark.asyncio
async def test_generate_video_title_needs_something_to_read():
    with patch.object(title_generation, "llm_complete", new=AsyncMock()) as llm:
        assert await generate_video_title(platform="tiktok", caption="#fyp", channel=None, analysis="  ") is None
    llm.assert_not_awaited()


# ═══════════════════════════════════════════════════════════════════════════════
# Chaîne d'analyse v6 et enregistrement
# ═══════════════════════════════════════════════════════════════════════════════


def test_v6_pipeline_generates_the_title_before_saving():
    import importlib

    # `videos.router` : le module (le paquet exporte aussi un APIRouter nommé router).
    videos_router = importlib.import_module("videos.router")
    source = inspect.getsource(videos_router._analyze_video_background_v6)
    generate_at = source.index("needs_generated_title(platform")
    save_at = source.index("summary_id = await save_summary(")
    assert generate_at < save_at
    assert "title_source=_title_source_v6" in source
    assert '"title_source": _title_source_v6' in source  # cache partagé


@pytest.fixture
async def maker(tmp_path):
    from db.database import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'titles.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def _add_user(maker):
    from db.database import User

    async with maker() as session:
        user = User(username="u", email="u@example.com", password_hash="x", plan="pro")
        session.add(user)
        await session.commit()
        return user.id


async def _add_summary(maker, user_id, **fields):
    from db.database import Summary

    values = {
        "user_id": user_id,
        "video_id": "v1",
        "video_title": "#fyp",
        "platform": "tiktok",
        "summary_content": "La Lune s'éloigne de la Terre.",
        "lang": "fr",
    }
    values.update(fields)
    async with maker() as session:
        summary = Summary(**values)
        session.add(summary)
        await session.commit()
        return summary.id


async def _get(maker, summary_id):
    from db.database import Summary

    async with maker() as session:
        return (await session.execute(select(Summary).where(Summary.id == summary_id))).scalar_one()


@pytest.mark.asyncio
async def test_save_summary_records_the_title_source(maker):
    from videos.service import save_summary

    user_id = await _add_user(maker)
    async with maker() as session:
        with patch("search.embedding_service.embed_summary", new=AsyncMock()):
            summary_id = await save_summary(
                session=session,
                user_id=user_id,
                video_id="7300000000000000000",
                video_title="Pourquoi la Lune s'éloigne de nous",
                video_channel="astro.fr",
                video_duration=42,
                video_url="https://www.tiktok.com/@astro.fr/video/7300000000000000000",
                thumbnail_url="",
                category="science",
                category_confidence=0.9,
                lang="fr",
                mode="standard",
                model_used="mistral-small-2603",
                summary_content="Synthèse",
                platform="tiktok",
                title_source="generated",
                original_title="omg 🌕 #fyp",
            )

    row = await _get(maker, summary_id)
    assert row.title_source == "generated"
    assert row.original_title == "omg 🌕 #fyp"


# ═══════════════════════════════════════════════════════════════════════════════
# Rattrapage des analyses d'avant
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_backfill_renames_old_caption_titles_once(maker):
    user_id = await _add_user(maker)
    tiktok = await _add_summary(maker, user_id, video_title="omg 🌕 #fyp")
    youtube = await _add_summary(maker, user_id, platform="youtube", video_title="Un vrai titre YouTube")
    empty_youtube = await _add_summary(maker, user_id, platform="youtube", video_title="")
    done = await _add_summary(maker, user_id, title_source="generated", video_title="Déjà renommée")

    llm = AsyncMock(return_value=_llm("La Lune s'éloigne de la Terre"))
    with patch.object(title_generation, "llm_complete", new=llm):
        assert await backfill_generated_titles(maker) == 2
        assert await backfill_generated_titles(maker) == 0

    assert llm.await_count == 2
    renamed = await _get(maker, tiktok)
    assert renamed.video_title == "La Lune s'éloigne de la Terre"
    assert renamed.original_title == "omg 🌕 #fyp"
    assert renamed.title_source == "generated"
    assert (await _get(maker, empty_youtube)).title_source == "generated"
    assert (await _get(maker, youtube)).title_source is None
    assert (await _get(maker, youtube)).video_title == "Un vrai titre YouTube"
    assert (await _get(maker, done)).video_title == "Déjà renommée"


@pytest.mark.asyncio
async def test_backfill_skips_rows_already_claimed_by_another_worker(maker):
    user_id = await _add_user(maker)
    claimed = await _add_summary(maker, user_id, title_source="pending")

    llm = AsyncMock(return_value=_llm("Titre"))
    with patch.object(title_generation, "llm_complete", new=llm):
        assert await backfill_generated_titles(maker) == 0
    llm.assert_not_awaited()
    assert (await _get(maker, claimed)).title_source == "pending"


@pytest.mark.asyncio
async def test_backfill_keeps_the_caption_and_stops_when_the_model_fails(maker):
    user_id = await _add_user(maker)
    older = await _add_summary(maker, user_id, video_title="ancienne légende")
    newer = await _add_summary(maker, user_id, video_title="nouvelle légende")

    llm = AsyncMock(return_value=None)
    with patch.object(title_generation, "llm_complete", new=llm):
        assert await backfill_generated_titles(maker) == 0

    assert llm.await_count == 1  # arrêt au premier échec
    failed = await _get(maker, newer)
    assert failed.title_source == "failed"
    assert failed.video_title == "nouvelle légende"
    assert (await _get(maker, older)).title_source is None  # repris au prochain passage


@pytest.mark.asyncio
async def test_backfill_keeps_the_platform_title_when_there_is_nothing_to_read(maker):
    user_id = await _add_user(maker)
    bare = await _add_summary(maker, user_id, video_title="#fyp #viral", summary_content="")

    llm = AsyncMock()
    with patch.object(title_generation, "llm_complete", new=llm):
        assert await backfill_generated_titles(maker) == 0
    llm.assert_not_awaited()
    assert (await _get(maker, bare)).title_source == "platform"
