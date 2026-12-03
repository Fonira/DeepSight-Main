"""summary_title_source — titres générés pour TikTok, Instagram, Facebook

Revision ID: 038_summary_title_source
Revises: 037_users_totp
Create Date: 2026-12-03

Ajoute à `summaries` :

- `title_source VARCHAR(20) NULL` — "platform" (titre de la plateforme gardé)
  ou "generated" (titre inventé d'après l'analyse) ; NULL pour les analyses
  d'avant, que la tâche de rattrapage renomme ; "pending" pendant le calcul,
  "failed" si le modèle n'a pas donné de titre (la légende reste).
- `original_title VARCHAR(500) NULL` — titre ou légende d'origine.

Convention DeepSight Alembic :
- Revision ID ≤ 32 chars : "038_summary_title_source" = 24 chars ✓
- Migration idempotente : add only if not exists, drop only if exists.
- Compatible PostgreSQL ET SQLite.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "038_summary_title_source"
down_revision: Union[str, None] = "037_users_totp"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_COLUMNS = (
    ("title_source", lambda: sa.Column("title_source", sa.String(20), nullable=True)),
    ("original_title", lambda: sa.Column("original_title", sa.String(500), nullable=True)),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "summaries" not in inspector.get_table_names():
        return

    existing = {col["name"] for col in inspector.get_columns("summaries")}
    for name, build in _COLUMNS:
        if name not in existing:
            op.add_column("summaries", build())


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "summaries" not in inspector.get_table_names():
        return

    existing = {col["name"] for col in inspector.get_columns("summaries")}
    for name, _build in reversed(_COLUMNS):
        if name in existing:
            op.drop_column("summaries", name)
