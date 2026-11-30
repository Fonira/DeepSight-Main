"""users_facebook_id — colonne unique pour Facebook Login

Revision ID: 035_users_facebook_id
Revises: 033_user_sessions
Create Date: 2026-11-30

Ajoute `users.facebook_id VARCHAR(64) UNIQUE NULL` : l'identifiant « app-scoped »
que la Graph API renvoie pour l'utilisateur (/me → id), stable pour l'app Meta
DeepSight. Indexé pour les lookups OAuth, nullable pour ne pas casser les comptes
email-only / Google / Apple.

Convention DeepSight Alembic :
- Revision ID ≤ 32 chars : "035_users_facebook_id" = 21 chars ✓
- Migration idempotente : add only if not exists, drop only if exists.
- Compatible PostgreSQL ET SQLite.

L'entrypoint Docker exécute `alembic upgrade heads` à chaque démarrage du
container : la migration doit rester sans effet si elle a déjà tourné.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "035_users_facebook_id"
down_revision: Union[str, None] = "033_user_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "users" not in inspector.get_table_names():
        return

    columns = {col["name"] for col in inspector.get_columns("users")}
    if "facebook_id" not in columns:
        op.add_column(
            "users",
            sa.Column("facebook_id", sa.String(length=64), nullable=True),
        )

    indexes = {ix["name"] for ix in inspector.get_indexes("users")}
    if "ix_users_facebook_id" not in indexes:
        op.create_index(
            "ix_users_facebook_id",
            "users",
            ["facebook_id"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "users" not in inspector.get_table_names():
        return

    indexes = {ix["name"] for ix in inspector.get_indexes("users")}
    if "ix_users_facebook_id" in indexes:
        op.drop_index("ix_users_facebook_id", table_name="users")

    columns = {col["name"] for col in inspector.get_columns("users")}
    if "facebook_id" in columns:
        op.drop_column("users", "facebook_id")
