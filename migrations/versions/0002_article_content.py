"""Add article content and guided profile setup fields."""

import sqlalchemy as sa
from alembic import op

revision = "0002_article_content"
down_revision = "0001_mvp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("full_text", sa.Text(), nullable=True))
    op.add_column("articles", sa.Column("image_url", sa.String(length=2048), nullable=True))
    op.add_column("articles", sa.Column("image_credit", sa.String(length=300), nullable=True))
    op.add_column("users", sa.Column("continent", sa.String(length=2), nullable=True))
    op.add_column("users", sa.Column("country_code", sa.String(length=2), nullable=True))
    op.add_column(
        "users", sa.Column("language", sa.String(length=2), server_default="ru", nullable=False)
    )
    # Preserve the saved preferences of accounts created before guided setup.
    op.add_column(
        "users",
        sa.Column("onboarding_complete", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.alter_column("users", "language", server_default=None)
    op.alter_column("users", "onboarding_complete", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "onboarding_complete")
    op.drop_column("users", "language")
    op.drop_column("users", "country_code")
    op.drop_column("users", "continent")
    op.drop_column("articles", "image_credit")
    op.drop_column("articles", "image_url")
    op.drop_column("articles", "full_text")
