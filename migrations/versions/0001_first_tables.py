"""Products, profiles and scans."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None

REQUIRED = ("energy_kcal", "fat_g", "saturated_fat_g", "carbohydrate_g", "sugars_g", "protein_g", "sodium_mg")
OPTIONAL = ("trans_fat_g", "added_sugars_g", "fibre_g")


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("code", sa.String(13), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("brand", sa.String(120), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        *(sa.Column(name, sa.Float, nullable=False) for name in REQUIRED),
        *(sa.Column(name, sa.Float, nullable=True) for name in OPTIONAL),
    )
    op.create_index("ix_products_category", "products", ["category"])
    op.create_table(
        "profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "scans",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("portion_g", sa.Float, nullable=False),
        sa.Column("values", sa.JSON, nullable=False),
        sa.Column("verdict", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_scans_profile_id", "scans", ["profile_id"])


def downgrade() -> None:
    op.drop_table("scans")
    op.drop_table("profiles")
    op.drop_table("products")
