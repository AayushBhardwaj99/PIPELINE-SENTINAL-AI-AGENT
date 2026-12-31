"""Create the data source registry."""

import sqlalchemy as sa
from alembic import op

revision = "0001_data_sources"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column(
            "source_type",
            sa.Enum(
                "CSV",
                "EXCEL",
                "JSON",
                "XML",
                "REST_API",
                name="ck_data_sources_type",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("description", sa.Text()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_data_sources_name_nonblank"),
        sa.UniqueConstraint("name", name="uq_data_sources_name"),
    )
    op.create_index("ix_data_sources_type_active", "data_sources", ["source_type", "is_active"])


def downgrade() -> None:
    op.drop_table("data_sources")
