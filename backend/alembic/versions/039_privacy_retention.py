"""privacy_retention — préavis des comptes inactifs, statistiques sans IP

Revision ID: 039_privacy_retention
Revises: 038_summary_title_source
Create Date: 2026-12-03

- `users.inactivity_notice_sent_at DATETIME NULL` : date du préavis envoyé avant
  la suppression d'un compte inactif depuis 3 ans (privacy/retention.py).
- `analytics_events` : les événements de l'app mobile, collectés sans
  consentement, sont effacés ; l'IP n'est plus conservée (mise à NULL).
  L'app n'envoie plus de statistiques et l'API n'enregistre plus l'IP.

Convention DeepSight Alembic :
- Revision ID ≤ 32 chars : "039_privacy_retention" = 21 chars ✓
- Migration idempotente, compatible PostgreSQL et SQLite.
- La suppression des données n'est pas réversible : downgrade ne retire que
  la colonne.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "039_privacy_retention"
down_revision: Union[str, None] = "038_summary_title_source"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "users" in tables:
        existing = {col["name"] for col in inspector.get_columns("users")}
        if "inactivity_notice_sent_at" not in existing:
            op.add_column("users", sa.Column("inactivity_notice_sent_at", sa.DateTime(), nullable=True))

    if "analytics_events" in tables:
        op.execute(sa.text("DELETE FROM analytics_events WHERE platform = 'mobile'"))
        op.execute(sa.text("UPDATE analytics_events SET client_ip = NULL WHERE client_ip IS NOT NULL"))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "users" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("users")}
    if "inactivity_notice_sent_at" in existing:
        op.drop_column("users", "inactivity_notice_sent_at")
