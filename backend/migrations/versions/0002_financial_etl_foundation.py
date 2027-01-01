"""Add source-scoped invoices and schema mappings."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_financial_etl_foundation"
down_revision = "0001_data_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("invoice_number", sa.String(100), nullable=False),
        sa.Column("vendor_name", sa.String(255), nullable=False),
        sa.Column("invoice_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("raw_payload", postgresql.JSONB(none_as_null=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_id", "invoice_number", name="uq_invoices_source_number"),
        sa.CheckConstraint("invoice_number ~ '[^[:space:]]'", name="ck_invoices_number_nonblank"),
        sa.CheckConstraint("vendor_name ~ '[^[:space:]]'", name="ck_invoices_vendor_nonblank"),
        sa.CheckConstraint("due_date >= invoice_date", name="ck_invoices_due_date"),
        sa.CheckConstraint("amount >= 0 AND amount <> 'NaN'::numeric", name="ck_invoices_amount"),
        sa.CheckConstraint("currency COLLATE \"C\" ~ '^[A-Z]{3}$'", name="ck_invoices_currency"),
        sa.CheckConstraint(
            "jsonb_typeof(raw_payload) = 'object'", name="ck_invoices_payload_object"
        ),
    )
    op.create_index("ix_invoices_source_date", "invoices", ["source_id", "invoice_date"])

    op.create_table(
        "schema_mappings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_field", sa.String(255), nullable=False),
        sa.Column("target_field", sa.String(100), nullable=False),
        sa.Column(
            "transformation",
            sa.Enum(
                "TRIM",
                "UPPER",
                "LOWER",
                native_enum=False,
                create_constraint=True,
                name="ck_schema_mappings_transformation",
            ),
        ),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("default_value", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_id", "source_field", name="uq_schema_mappings_source_field"),
        sa.CheckConstraint(
            "source_field ~ '[^[:space:]]'", name="ck_schema_mappings_source_nonblank"
        ),
        sa.CheckConstraint(
            "target_field ~ '[^[:space:]]'", name="ck_schema_mappings_target_nonblank"
        ),
    )
    op.create_index(
        "ix_schema_mappings_source_target", "schema_mappings", ["source_id", "target_field"]
    )


def downgrade() -> None:
    op.drop_table("schema_mappings")
    op.drop_table("invoices")
