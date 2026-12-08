"""Index the successor link of a DPE (finding R-11 of the 2026-11-10 review).

Revision ID: 121_dpe_remplacant_index
Revises: 120_synthese_cog_courant
Create Date: 2026-12-08

``GET /v1/dpe/{numero}`` of a replaced document looks for its successor with
``numero_dpe_remplace = :numero`` (``app.dpe.document_public._REMPLACANTS``).
No index covered that column: on the national table (about 16.7 M rows) each
such read scanned the table, up to the statement timeout. First noted as WR-07
of ``04-REVIEW-D15-API.md``, deferred and then lost.

The index is partial: the lookup is an equality, so a NULL never matches, and
most documents replace nothing. Its counterpart in
``DpePipeline._create_staging_indexes`` keeps it across the swap of a DPE
refresh (``tests/etl/test_dpe_swap_preserves_migration_indexes.py``).

diagnostics_dpe is not partitioned: one plain index build, under a SHARE lock
that lets reads through and holds writes (the DPE import swaps a candidate
table and does not write the served one). Downgrade drops the index.
"""

from alembic import op

revision: str = "121_dpe_remplacant_index"
down_revision: str = "120_synthese_cog_courant"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_dpe_numero_dpe_remplace "
        "ON diagnostics_dpe (numero_dpe_remplace) "
        "WHERE numero_dpe_remplace IS NOT NULL;"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_dpe_numero_dpe_remplace;")
