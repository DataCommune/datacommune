"""Index of the point of each commune, for the search within a radius.

Revision ID: 119_recherche_rayon
Revises: 118_carte_passage_cog
Create Date: 2026-11-29

Decision of Ianis of 2026-11-29 ([VI-4] of phase 4.14, « Oui, borné à 50
km »): ``GET /v1/communes/recherche`` takes ``rayon=<code_insee>.<km>``, the
communes whose point lies within *km* (1 to 50) of the point of the named
commune, in geodesic distance.

The point is ``ST_PointOnSurface(geometry)`` of ``geo_communes``, the label
point of the national map (``v_carte_contours.point``, migrations 117-118),
computed on the same geometry. Plan 04.14-03 proposed a view of points rebuilt
with the commune chain; an expression index on the referential serves the
same need without a second copy of the points and without touching the chain:
``geo_communes`` is replaced in place by ``scripts/import_geo_boundaries.py``
(DELETE then INSERT), which keeps its indexes, and it carries Paris, Lyon and
Marseille whole, which the map's view replaces by their arrondissements. The
search writes the same expression, so the planner reads this index.

Upgrade: one GIST index on about 35 000 rows (a few seconds; writers of
``geo_communes`` wait for it, readers do not). Downgrade drops it.
"""

from alembic import op

revision: str = "119_recherche_rayon"
down_revision: str = "118_carte_passage_cog"
branch_labels: str | None = None
depends_on: str | None = None

INDEX = "idx_geo_communes_point_geog"


def upgrade() -> None:
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {INDEX} ON geo_communes "
        "USING GIST ((ST_PointOnSurface(geometry)::geography))"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX}")
