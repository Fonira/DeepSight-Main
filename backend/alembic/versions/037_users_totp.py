"""users_totp — double authentification TOTP

Revision ID: 037_users_totp
Revises: 036_merge_facebook_heads
Create Date: 2026-12-01

Ajoute à `users` les colonnes de la double authentification (auth/two_factor.py) :

- `totp_enabled BOOLEAN NOT NULL DEFAULT false`
- `totp_secret_enc TEXT NULL`      — secret TOTP chiffré (Fernet)
- `totp_last_step BIGINT NULL`     — dernier pas de temps accepté (anti-rejeu)
- `totp_recovery_codes TEXT NULL`  — codes de secours en HMAC (liste JSON)

Convention DeepSight Alembic :
- Revision ID ≤ 32 chars : "037_users_totp" = 14 chars ✓
- Migration idempotente : add only if not exists, drop only if exists.
- Compatible PostgreSQL ET SQLite.

L'entrypoint Docker exécute `alembic upgrade heads` à chaque démarrage du
container : la migration doit rester sans effet si elle a déjà tourné.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "037_users_totp"
down_revision: Union[str, None] = "036_merge_facebook_heads"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_COLUMNS = (
    ("totp_enabled", lambda: sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("totp_secret_enc", lambda: sa.Column("totp_secret_enc", sa.Text(), nullable=True)),
    ("totp_last_step", lambda: sa.Column("totp_last_step", sa.BigInteger(), nullable=True)),
    ("totp_recovery_codes", lambda: sa.Column("totp_recovery_codes", sa.Text(), nullable=True)),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "users" not in inspector.get_table_names():
        return

    existing = {col["name"] for col in inspector.get_columns("users")}
    for name, build in _COLUMNS:
        if name not in existing:
            op.add_column("users", build())


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "users" not in inspector.get_table_names():
        return

    existing = {col["name"] for col in inspector.get_columns("users")}
    for name, _build in reversed(_COLUMNS):
        if name in existing:
            op.drop_column("users", name)
