"""Columns the list of confirmed documents narrows by (processing_jobs.listing_*).

listing_template_id and listing_search_text copy, from each confirmed result, the template
the document was read with and its folded document name and identity values, so the list can
filter, order and limit in SQL instead of projecting every confirmed document. The
application keeps them in step (app.structured.listing.refresh_listing); there is no
constraint or trigger. The documents confirmed before this revision are filled here with the
same projection the list uses.

The columns are added and dropped with ALTER TABLE on both databases (SQLite 3.35+ drops a
column in place), so processing_jobs, which other tables refer to, is never rebuilt.
"""

import sqlalchemy as sa

from alembic import op

revision = "processing_jobs_listing_columns"
down_revision = "foreign_keys_without_on_delete"
branch_labels = None
depends_on = None

INDEX = "ix_processing_jobs_listing_template_id"


def upgrade() -> None:
    op.add_column(
        "processing_jobs", sa.Column("listing_template_id", sa.String(36), nullable=True)
    )
    op.add_column("processing_jobs", sa.Column("listing_search_text", sa.Text(), nullable=True))
    op.create_index(INDEX, "processing_jobs", ["listing_template_id"])

    from app.structured.listing import fill_listings

    fill_listings(op.get_bind())


def downgrade() -> None:
    op.drop_index(INDEX, table_name="processing_jobs")
    op.drop_column("processing_jobs", "listing_search_text")
    op.drop_column("processing_jobs", "listing_template_id")
