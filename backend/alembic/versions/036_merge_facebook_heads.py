"""merge 034_video_cache_tables + 035_users_facebook_id

Revision ID: 036_merge_facebook_heads
Revises: 034_video_cache_tables, 035_users_facebook_id
Create Date: 2026-11-30

035 a été rattachée à 033_user_sessions alors que 034 fusionnait déjà les
deux branches 033 : l'historique avait de nouveau deux têtes. L'entrypoint
(`alembic upgrade heads`) fonctionnait, mais `alembic upgrade head` échouait
(cible ambiguë). Cette révision de fusion, sans opération, rétablit une seule
tête. En production, 034 et 035 sont déjà appliquées : seule la ligne de
version change.
"""

from typing import Sequence, Union

revision: str = "036_merge_facebook_heads"
down_revision: Union[str, Sequence[str], None] = ("034_video_cache_tables", "035_users_facebook_id")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
