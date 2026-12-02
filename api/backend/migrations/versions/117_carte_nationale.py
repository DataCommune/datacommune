"""Values and contours of the national map: ``v_carte_valeurs``, ``v_carte_contours``.

Revision ID: 117_carte_nationale
Revises: 116_copropriete_parcelles_secondaires
Create Date: 2026-11-15

Decision of Ianis of 2026-11-15 (N15 of the internal note
2026-11-15-carte-nationale-filtres, D-07 of phase 4.11): the values and the
contours of the national map live in the base, in two views of the commune
chain, so that a restored base carries them with the data they were computed
from (the public host receives the restored base and the code, never a file).
Number 117 is reserved for the national map (plans 04.11-02 and 04.11-03).

``v_carte_valeurs``, one row per code: communes and arrondissements of the
census, every code with a retained sale or a DPE document, Paris, Lyon and
Marseille whole (rule of migration 111), departements (rule of migration 112:
the sales of the arrondissements count in their departement). Per code: the
median price per square metre and the count of the retained sales over the
five closed calendar years (recomputed on the sales, the window of migration
115) and over the twelve months of ``v_commune_dvf``, for all dwellings, houses
and flats (no median under 5 sales); the share of F and G among the DPE
documents of known class and its count (no share under 30 documents, N3);
whether the code has a contour in the referential of the map; the reason a
source does not cover its departement.

``v_carte_contours``, one row per place of the same referential (departements;
communes, except Paris, Lyon and Marseille once their arrondissements are
loaded; those arrondissements): its departement, name and label point, its
contour simplified for the zooms 5 to 9 (departements only, 0.005 degree), 10
and 11, and 12 and 13 (0.0002 degree), the path of the shareable image
(Lambert-93, 400 m, rounded to 100 m, metropolitan France only), and one
fingerprint of all of it, the version of the contour tiles (D-09). The
tolerances are those plan 04.11-01 measured on the national base. A unique
index on (code, niveau) and a GIST index per simplified contour.

Both views read the tables only and are rebuilt with the chain
(``recreate_commune_synthese``), which reads no view of them. ``STATEMENTS``
freezes the whole chain at this revision for
``tests/test_commune_view_migration_snapshot.py`` (written by
``scripts/snapshot_commune_views.py``); its other views are those of migration
115, text for text, and are not rebuilt here. ``upgrade`` creates the two map
views only; its duration on the national base is not measured yet (reads of
2026-11-15: 9.3 s for five years of sales, 13.9 s for the DPE, 1 min 59 s for
six tolerances of the contours: a guess, measured by the orchestrator at the
deployment on the work base). ``downgrade`` drops them. No table changes, no
publication names a view (the journal anchors tables), so nothing is
re-anchored.

Operation: under the commune publication lock (readers of the synthesis wait
for it, then answer 503).
"""

from alembic import op

revision: str = "117_carte_nationale"
down_revision: str = "116_copropriete_parcelles_secondaires"
branch_labels: str | None = None
depends_on: str | None = None

# app.commune.dependencies.PUBLICATION_LOCK_ID, copied as a literal
# (migrations never import app code); kept equal by
# tests/test_commune_view_migration_snapshot.py.
PUBLICATION_LOCK_ID = 289093595696
LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"

# The chain, intermediates first, the synthese, the departements, the yearly
# series, then the views of the national map.
VIEW_NAMES: tuple[str, ...] = (
    "v_commune_dvf",
    "v_commune_dpe",
    "v_commune_equipements",
    "v_commune_scolaire",
    "v_commune_monuments",
    "v_commune_foncier_pm",
    "v_commune_connectivite",
    "v_commune_synthese",
    "v_departement_synthese",
    "v_commune_dvf_annuel",
    "v_carte_valeurs",
    "v_carte_contours",
)

# Frozen copy of commune_synthese_statements() at this revision.
STATEMENTS: tuple[str, ...] = (
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_synthese CASCADE",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_dvf CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_dvf AS
        WITH plm(code, commune_code) AS (VALUES ('75101', '75056'), ('75102', '75056'), ('75103', '75056'), ('75104', '75056'), ('75105', '75056'), ('75106', '75056'), ('75107', '75056'), ('75108', '75056'), ('75109', '75056'), ('75110', '75056'), ('75111', '75056'), ('75112', '75056'), ('75113', '75056'), ('75114', '75056'), ('75115', '75056'), ('75116', '75056'), ('75117', '75056'), ('75118', '75056'), ('75119', '75056'), ('75120', '75056'), ('69381', '69123'), ('69382', '69123'), ('69383', '69123'), ('69384', '69123'), ('69385', '69123'), ('69386', '69123'), ('69387', '69123'), ('69388', '69123'), ('69389', '69123'), ('13201', '13055'), ('13202', '13055'), ('13203', '13055'), ('13204', '13055'), ('13205', '13055'), ('13206', '13055'), ('13207', '13055'), ('13208', '13055'), ('13209', '13055'), ('13210', '13055'), ('13211', '13055'), ('13212', '13055'), ('13213', '13055'), ('13214', '13055'), ('13215', '13055'), ('13216', '13055'), ('75056', '75056'), ('69123', '69123'), ('13055', '13055'))
        SELECT
            code_commune AS code_insee,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
        FROM mutations_grain
        -- PLM communes are the second select below, never a group of this one.
        -- ``code_commune`` is a deterministic technical representative (MIN
        -- during reconstruction), not evidence that a multi-commune mutation
        -- belongs to that commune: keep those mutations in the history, but
        -- exclude them from commune statistics (nb_communes = 1).
        WHERE date_mutation >= (
                  SELECT max(date_mutation) FROM mutations_grain
              ) - INTERVAL '12 months'
          AND classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND (code_commune IS NULL OR code_commune NOT IN ('75056', '69123', '13055'))
          AND est_vente = true
          AND hors_stats_vefa = false
          AND nb_communes = 1
          AND surface_bati_totale > 0
          AND valeur_fonciere > 0
        GROUP BY code_commune
        UNION ALL
        -- Paris, Lyon, Marseille: the commune row reads every sale of its
        -- arrondissements, one row of ``mutations_grain`` being one mutation, so
        -- a sale on two arrondissements counts once. The arrondissement rows
        -- above are unchanged.
        SELECT
            plm.commune_code AS code_insee,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
        FROM mutations_grain g
        JOIN plm ON plm.code = g.code_commune
        WHERE g.date_mutation >= (
                  SELECT max(date_mutation) FROM mutations_grain
              ) - INTERVAL '12 months'
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          )
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
        GROUP BY plm.commune_code
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_dvf_code_insee ON v_commune_dvf (code_insee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_dpe CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_dpe AS
        WITH plm(code, commune_code) AS (VALUES ('75101', '75056'), ('75102', '75056'), ('75103', '75056'), ('75104', '75056'), ('75105', '75056'), ('75106', '75056'), ('75107', '75056'), ('75108', '75056'), ('75109', '75056'), ('75110', '75056'), ('75111', '75056'), ('75112', '75056'), ('75113', '75056'), ('75114', '75056'), ('75115', '75056'), ('75116', '75056'), ('75117', '75056'), ('75118', '75056'), ('75119', '75056'), ('75120', '75056'), ('69381', '69123'), ('69382', '69123'), ('69383', '69123'), ('69384', '69123'), ('69385', '69123'), ('69386', '69123'), ('69387', '69123'), ('69388', '69123'), ('69389', '69123'), ('13201', '13055'), ('13202', '13055'), ('13203', '13055'), ('13204', '13055'), ('13205', '13055'), ('13206', '13055'), ('13207', '13055'), ('13208', '13055'), ('13209', '13055'), ('13210', '13055'), ('13211', '13055'), ('13212', '13055'), ('13213', '13055'), ('13214', '13055'), ('13215', '13055'), ('13216', '13055'), ('75056', '75056'), ('69123', '69123'), ('13055', '13055'))
        SELECT
            code_insee,
            ROUND(
                count(*) FILTER (WHERE etiquette_dpe IN ('F', 'G')) * 100.0
                / NULLIF(count(*) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                  ), 0),
                1
            ) AS dpe_passoires_pct,
            (ARRAY['A','B','C','D','E','F','G'])[
                (percentile_disc(0.5) WITHIN GROUP (
                    ORDER BY position(etiquette_dpe IN 'ABCDEFG')
                ) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                ))
            ] AS dpe_median,
            (percentile_disc(0.5) WITHIN GROUP (
                ORDER BY annee_construction
            ))::int AS annee_construction_mediane
        FROM diagnostics_dpe
        WHERE NOT is_tombstone
          AND source_state NOT IN (
              'absent_from_complete_scope', 'explicitly_deactivated'
          )
          -- PLM communes are the second select below, never a group of this one.
          AND (code_insee IS NULL OR code_insee NOT IN ('75056', '69123', '13055'))
        GROUP BY code_insee
        UNION ALL
        SELECT
            plm.commune_code AS code_insee,
            ROUND(
                count(*) FILTER (WHERE etiquette_dpe IN ('F', 'G')) * 100.0
                / NULLIF(count(*) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                  ), 0),
                1
            ) AS dpe_passoires_pct,
            (ARRAY['A','B','C','D','E','F','G'])[
                (percentile_disc(0.5) WITHIN GROUP (
                    ORDER BY position(etiquette_dpe IN 'ABCDEFG')
                ) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                ))
            ] AS dpe_median,
            (percentile_disc(0.5) WITHIN GROUP (
                ORDER BY annee_construction
            ))::int AS annee_construction_mediane
        FROM diagnostics_dpe
        JOIN plm ON plm.code = diagnostics_dpe.code_insee
        WHERE NOT is_tombstone
          AND source_state NOT IN (
              'absent_from_complete_scope', 'explicitly_deactivated'
          )
        GROUP BY plm.commune_code
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_dpe_code_insee ON v_commune_dpe (code_insee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_equipements CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_equipements AS
        WITH latest AS (
            SELECT code_commune, MAX(annee) AS annee
            FROM equipements GROUP BY code_commune
        )
        SELECT
            e.code_commune AS code_insee,
            -- Source-row weights, not distinct physical establishments. An
            -- incomplete/negative weight population cannot attest a total.
            CASE WHEN count(*) = count(e.nb_equipements)
                AND MIN(e.nb_equipements) >= 0
                THEN SUM(e.nb_equipements)::int END AS nb_equipements,
            MAX(e.annee) AS annee_equipements
        FROM equipements e
        JOIN latest y ON y.code_commune = e.code_commune AND y.annee = e.annee
        GROUP BY e.code_commune
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_equipements_code_insee ON v_commune_equipements (code_insee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_scolaire CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_scolaire AS
        SELECT
            code_insee,
            -- RNE references in the loaded sector map, not all schools in
            -- the commune. Missing identities are not evidence of zero.
            CASE WHEN count(*) = count(NULLIF(TRIM(code_rne), ''))
                THEN count(DISTINCT TRIM(code_rne))::int
            END AS nb_etablissements_scolaires
        FROM carte_scolaire
        GROUP BY code_insee
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_scolaire_code_insee ON v_commune_scolaire (code_insee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_monuments CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_monuments AS
        SELECT
            code_insee,
            -- Merimee notice reference, not geometry or physical monuments.
            CASE WHEN count(*) = count(NULLIF(TRIM(reference), ''))
                THEN count(DISTINCT TRIM(reference))::int END AS nb_monuments
        FROM monuments_historiques
        GROUP BY code_insee
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_monuments_code_insee ON v_commune_monuments (code_insee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_foncier_pm CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_foncier_pm AS
        WITH proprietaires AS (
            SELECT code_commune,
                CASE WHEN count(*) = count(NULLIF(TRIM(numero_siren), ''))
                    THEN count(DISTINCT TRIM(numero_siren))::int
                END AS nb_proprietaires_pm
            FROM foncier_pm
            GROUP BY code_commune
        ), parcelles_uniques AS (
            SELECT code_commune, code_parcelle,
                -- Repeated owners/rights describe the same parcel area.
                -- Conflicting or entirely missing areas remain unknown.
                CASE WHEN NULLIF(TRIM(code_parcelle), '') IS NOT NULL
                    AND count(*) = count(contenance_parcelle)
                    AND MIN(contenance_parcelle) >= 0
                    AND MIN(contenance_parcelle) = MAX(contenance_parcelle)
                    THEN MIN(contenance_parcelle)
                END AS contenance_parcelle
            FROM foncier_pm
            GROUP BY code_commune, code_parcelle
        )
        SELECT
            p.code_commune AS code_insee,
            p.nb_proprietaires_pm,
            -- Do not label a partial sum as the commune's total parcel area.
            CASE WHEN count(*) = count(u.contenance_parcelle) THEN
                ROUND(SUM(u.contenance_parcelle)::numeric / 10000, 1)
            END AS surface_pm_ha
        FROM proprietaires p
        JOIN parcelles_uniques u ON u.code_commune = p.code_commune
        GROUP BY p.code_commune, p.nb_proprietaires_pm
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_foncier_pm_code_insee ON v_commune_foncier_pm (code_insee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_connectivite CASCADE",
    """
        CREATE MATERIALIZED VIEW v_commune_connectivite AS
        -- One row per building and its offers (plan 04.1-16): the offer rows
        -- of the source are read back by unnest, the definition is unchanged.
        WITH offres AS (
            SELECT e.code_insee, e.id_imb, o.technologie
            FROM eligibilite_fixe e
            CROSS JOIN LATERAL unnest(e.offres) AS u(code)
            JOIN eligibilite_offres o ON o.code = u.code
        )
        SELECT
            code_insee,
            -- A percentage needs an identified source population and a known
            -- technology for every loaded record; missing collection is NULL.
            CASE WHEN count(*) = count(NULLIF(TRIM(id_imb), ''))
                AND count(*) = count(NULLIF(TRIM(technologie), '')) THEN ROUND(
                count(DISTINCT TRIM(id_imb)) FILTER (
                    WHERE technologie = 'FO') * 100.0
                / NULLIF(count(DISTINCT TRIM(id_imb)), 0),
                1
            ) END AS fibre_pct
        FROM offres
        GROUP BY code_insee
        WITH DATA
        """,
    "CREATE UNIQUE INDEX idx_v_commune_connectivite_code_insee ON v_commune_connectivite (code_insee)",
    """
CREATE MATERIALIZED VIEW v_commune_synthese AS
-- Annual tables are unique on commune/year (rent: commune/type/year).
-- Select the latest available vintage at that grain, never another commune's
-- newest year. Do not fill missing fields from an older row.
WITH demographie_latest AS (
    SELECT DISTINCT ON (code_insee) * FROM demographie
    ORDER BY code_insee, annee DESC NULLS LAST
), revenus_latest AS (
    SELECT DISTINCT ON (code_insee) * FROM revenus
    ORDER BY code_insee, annee DESC NULLS LAST
), vacance_latest AS (
    SELECT DISTINCT ON (code_commune) * FROM vacance
    ORDER BY code_commune, annee DESC NULLS LAST
), fiscalite_latest AS (
    SELECT DISTINCT ON (code_insee) * FROM fiscalite_locale
    ORDER BY code_insee, annee DESC NULLS LAST
), loyers_latest AS (
    SELECT DISTINCT ON (code_insee, type_habitat) * FROM indicateurs_loyers
    ORDER BY code_insee, type_habitat, annee DESC NULLS LAST
)
SELECT
    d.code_insee,
    d.nom_commune,
    d.code_departement,
    COALESCE(r.nom_departement, f.nom_departement, v.nom_departement)
        AS nom_departement,
    d.code_region,
    COALESCE(r.nom_region, f.nom_region, v.nom_region) AS nom_region,
    d.population,
    d.nb_menages,
    d.nb_logements,
    d.nb_logements_vacants AS nb_logements_vacants_recensement,
    d.densite,
    d.superficie,
    d.annee AS annee_demographie,
    r.revenu_median,
    r.taux_pauvrete,
    r.indice_gini,
    r.part_imposee,
    r.annee AS annee_revenus,
    z.zone AS zone_abc,
    z.reclassement AS zone_abc_reclassement,
    CASE WHEN v.nb_logements_prives > 0 AND v.nb_logements_vacants >= 0
        THEN v.taux_vacance END AS taux_vacance,
    v.nb_vacants_plus_2ans,
    v.annee AS annee_vacance,
    f.taux_tfpb,
    f.taux_th_rs,
    f.taux_teom,
    f.nom_epci,
    f.annee AS annee_fiscalite,
    MAX(CASE WHEN l.type_habitat = 'appartement' THEN l.loyer_m2 END)
        AS loyer_m2_appartement,
    MAX(CASE WHEN l.type_habitat = 'maison' THEN l.loyer_m2 END)
        AS loyer_m2_maison,
    -- A single year would mislabel one rent when the types have different
    -- vintages. Each nested prediction always carries its own source year.
    CASE WHEN count(DISTINCT l.annee) FILTER (
        WHERE l.type_habitat IN ('appartement', 'maison')) = 1
        THEN MAX(l.annee) FILTER (
            WHERE l.type_habitat IN ('appartement', 'maison'))
    END AS annee_loyers,
    (jsonb_agg(DISTINCT to_jsonb(l)) FILTER (
        WHERE l.type_habitat = 'appartement')) -> 0 AS loyers_appartement,
    (jsonb_agg(DISTINCT to_jsonb(l)) FILTER (
        WHERE l.type_habitat = 'maison')) -> 0 AS loyers_maison,
    dvf.prix_m2_median,
    dvf.nb_mutations_12m::int AS nb_mutations_12m,
    dvf.prix_m2_median_maison,
    dvf.nb_mutations_12m_maison::int AS nb_mutations_12m_maison,
    dvf.prix_m2_median_appartement,
    dvf.nb_mutations_12m_appartement::int
        AS nb_mutations_12m_appartement,
    dpe.dpe_passoires_pct,
    dpe.dpe_median,
    dpe.annee_construction_mediane,
    eq.nb_equipements::int AS nb_equipements,
    eq.annee_equipements,
    sc.nb_etablissements_scolaires::int
        AS nb_etablissements_scolaires,
    mon.nb_monuments::int AS nb_monuments,
    fpm.nb_proprietaires_pm::int AS nb_proprietaires_pm,
    fpm.surface_pm_ha,
    con.fibre_pct
FROM demographie_latest d
LEFT JOIN revenus_latest r ON r.code_insee = d.code_insee
LEFT JOIN zonage_abc z ON z.code_insee = d.code_insee
LEFT JOIN vacance_latest v ON v.code_commune = d.code_insee
LEFT JOIN fiscalite_latest f ON f.code_insee = d.code_insee
LEFT JOIN loyers_latest l ON l.code_insee = d.code_insee
LEFT JOIN v_commune_dvf dvf ON dvf.code_insee = d.code_insee
LEFT JOIN v_commune_dpe dpe ON dpe.code_insee = d.code_insee
LEFT JOIN v_commune_equipements eq ON eq.code_insee = d.code_insee
LEFT JOIN v_commune_scolaire sc ON sc.code_insee = d.code_insee
LEFT JOIN v_commune_monuments mon ON mon.code_insee = d.code_insee
LEFT JOIN v_commune_foncier_pm fpm ON fpm.code_insee = d.code_insee
LEFT JOIN v_commune_connectivite con ON con.code_insee = d.code_insee
GROUP BY
    d.code_insee, d.nom_commune, d.code_departement, d.code_region,
    d.population, d.nb_menages, d.nb_logements, d.nb_logements_vacants,
    d.densite, d.superficie, d.annee,
    r.nom_departement, r.nom_region,
    r.revenu_median, r.taux_pauvrete, r.indice_gini, r.part_imposee, r.annee,
    z.zone, z.reclassement,
    v.nom_departement, v.nom_region,
    v.taux_vacance, v.nb_vacants_plus_2ans, v.annee,
    v.nb_logements_prives, v.nb_logements_vacants,
    f.nom_departement, f.nom_region,
    f.taux_tfpb, f.taux_th_rs, f.taux_teom, f.nom_epci, f.annee,
    dvf.prix_m2_median, dvf.nb_mutations_12m,
    dvf.prix_m2_median_maison, dvf.nb_mutations_12m_maison,
    dvf.prix_m2_median_appartement, dvf.nb_mutations_12m_appartement,
    dpe.dpe_passoires_pct, dpe.dpe_median, dpe.annee_construction_mediane,
    eq.nb_equipements, eq.annee_equipements,
    sc.nb_etablissements_scolaires, mon.nb_monuments,
    fpm.nb_proprietaires_pm, fpm.surface_pm_ha, con.fibre_pct
WITH DATA
""",
    "CREATE UNIQUE INDEX idx_commune_synthese_code_insee ON v_commune_synthese (code_insee)",
    "CREATE INDEX idx_commune_synthese_dept ON v_commune_synthese (code_departement)",
    "DROP MATERIALIZED VIEW IF EXISTS v_departement_synthese",
    """
CREATE MATERIALIZED VIEW v_departement_synthese AS
WITH plm(code, commune_code) AS (VALUES ('75101', '75056'), ('75102', '75056'), ('75103', '75056'), ('75104', '75056'), ('75105', '75056'), ('75106', '75056'), ('75107', '75056'), ('75108', '75056'), ('75109', '75056'), ('75110', '75056'), ('75111', '75056'), ('75112', '75056'), ('75113', '75056'), ('75114', '75056'), ('75115', '75056'), ('75116', '75056'), ('75117', '75056'), ('75118', '75056'), ('75119', '75056'), ('75120', '75056'), ('69381', '69123'), ('69382', '69123'), ('69383', '69123'), ('69384', '69123'), ('69385', '69123'), ('69386', '69123'), ('69387', '69123'), ('69388', '69123'), ('69389', '69123'), ('13201', '13055'), ('13202', '13055'), ('13203', '13055'), ('13204', '13055'), ('13205', '13055'), ('13206', '13055'), ('13207', '13055'), ('13208', '13055'), ('13209', '13055'), ('13210', '13055'), ('13211', '13055'), ('13212', '13055'), ('13213', '13055'), ('13214', '13055'), ('13215', '13055'), ('13216', '13055'), ('75056', '75056'), ('69123', '69123'), ('13055', '13055')),
-- The departement of a code is the one of its commune in geo_communes. An
-- arrondissement of Paris, Lyon or Marseille takes the one of its commune
-- through the fixed list ``plm``, the list the commune pages read, so a sale
-- they count is counted here even when geo_arrondissements is not loaded for
-- the departement. A code absent from both (orphan) belongs to no departement.
referentiel(code, departement) AS (
    SELECT code, departement_code FROM geo_communes
    UNION
    SELECT plm.code, c.departement_code
    FROM plm JOIN geo_communes c ON c.code = plm.commune_code
), ventes AS (
    -- A sale of an ordinary commune counts when its page retains it (one
    -- commune), a sale of Paris, Lyon or Marseille by the rule of its commune
    -- page; one row of mutations_grain is one mutation, hence counted once.
    SELECT
        r.departement,
        ((SELECT max(date_mutation) FROM mutations_grain)
            - INTERVAL '12 months')::date AS fenetre_debut,
        (SELECT max(date_mutation) FROM mutations_grain)
            AS fenetre_fin,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain g
    JOIN referentiel r ON r.code = g.code_commune
    LEFT JOIN plm ON plm.code = g.code_commune
    WHERE g.date_mutation >= (
                  SELECT max(date_mutation) FROM mutations_grain
              ) - INTERVAL '12 months'
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND CASE WHEN plm.code IS NULL THEN g.nb_communes = 1
          ELSE (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          ) END
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
    GROUP BY r.departement
), documents AS (
    SELECT
        r.departement,
        count(*) FILTER (WHERE etiquette_dpe = 'A')::int AS dpe_a,
        count(*) FILTER (WHERE etiquette_dpe = 'B')::int AS dpe_b,
        count(*) FILTER (WHERE etiquette_dpe = 'C')::int AS dpe_c,
        count(*) FILTER (WHERE etiquette_dpe = 'D')::int AS dpe_d,
        count(*) FILTER (WHERE etiquette_dpe = 'E')::int AS dpe_e,
        count(*) FILTER (WHERE etiquette_dpe = 'F')::int AS dpe_f,
        count(*) FILTER (WHERE etiquette_dpe = 'G')::int AS dpe_g,
        count(*) FILTER (
            WHERE etiquette_dpe IS NULL
               OR etiquette_dpe NOT IN ('A','B','C','D','E','F','G')
        )::int AS dpe_inconnue,
        count(*)::int AS dpe_total,
        count(*) FILTER (
            WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
        )::int AS dpe_classes_connues,
        ROUND(
                count(*) FILTER (WHERE etiquette_dpe IN ('F', 'G')) * 100.0
                / NULLIF(count(*) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                  ), 0),
                1
            ) AS dpe_part_fg_pct,
        min(date_etablissement_dpe) AS dpe_date_min,
        max(date_etablissement_dpe) AS dpe_date_max
    FROM diagnostics_dpe d
    JOIN referentiel r ON r.code = d.code_insee
    WHERE NOT is_tombstone
          AND source_state NOT IN (
              'absent_from_complete_scope', 'explicitly_deactivated'
          )
    GROUP BY r.departement
), habitants AS (
    -- The communes only: Paris once (75056), never its arrondissements. The
    -- vintage is the commune's own; a single one for the whole sum, or none.
    SELECT
        c.departement_code AS departement,
        sum(d.population)::bigint AS population,
        count(*)::int AS population_communes,
        CASE WHEN count(DISTINCT d.annee) = 1 THEN max(d.annee) END
            AS annee_population
    FROM (SELECT DISTINCT ON (code_insee) * FROM demographie
    ORDER BY code_insee, annee DESC NULLS LAST) d
    JOIN geo_communes c ON c.code = d.code_insee
    WHERE d.population IS NOT NULL
    GROUP BY c.departement_code
)
SELECT
    COALESCE(v.departement, doc.departement, h.departement) AS code_departement,
    v.fenetre_debut,
    v.fenetre_fin,
    v.prix_m2_median_maison,
    v.nb_mutations_12m_maison,
    v.prix_m2_median_appartement,
    v.nb_mutations_12m_appartement,
    doc.dpe_a, doc.dpe_b, doc.dpe_c, doc.dpe_d, doc.dpe_e, doc.dpe_f, doc.dpe_g,
    doc.dpe_inconnue,
    doc.dpe_total,
    doc.dpe_classes_connues,
    doc.dpe_part_fg_pct,
    doc.dpe_date_min,
    doc.dpe_date_max,
    h.population,
    h.population_communes,
    h.annee_population
FROM ventes v
FULL JOIN documents doc ON doc.departement = v.departement
FULL JOIN habitants h ON h.departement = COALESCE(v.departement, doc.departement)
WITH DATA
""",
    "CREATE UNIQUE INDEX idx_departement_synthese_code_departement ON v_departement_synthese (code_departement)",
    "DROP MATERIALIZED VIEW IF EXISTS v_commune_dvf_annuel",
    """
CREATE MATERIALIZED VIEW v_commune_dvf_annuel AS
WITH plm(code, commune_code) AS (VALUES ('75101', '75056'), ('75102', '75056'), ('75103', '75056'), ('75104', '75056'), ('75105', '75056'), ('75106', '75056'), ('75107', '75056'), ('75108', '75056'), ('75109', '75056'), ('75110', '75056'), ('75111', '75056'), ('75112', '75056'), ('75113', '75056'), ('75114', '75056'), ('75115', '75056'), ('75116', '75056'), ('75117', '75056'), ('75118', '75056'), ('75119', '75056'), ('75120', '75056'), ('69381', '69123'), ('69382', '69123'), ('69383', '69123'), ('69384', '69123'), ('69385', '69123'), ('69386', '69123'), ('69387', '69123'), ('69388', '69123'), ('69389', '69123'), ('13201', '13055'), ('13202', '13055'), ('13203', '13055'), ('13204', '13055'), ('13205', '13055'), ('13206', '13055'), ('13207', '13055'), ('13208', '13055'), ('13209', '13055'), ('13210', '13055'), ('13211', '13055'), ('13212', '13055'), ('13213', '13055'), ('13214', '13055'), ('13215', '13055'), ('13216', '13055'), ('75056', '75056'), ('69123', '69123'), ('13055', '13055')),
annees(debut, fin) AS (
    SELECT make_date(derniere.annee - 4, 1, 1),
           make_date(derniere.annee + 1, 1, 1)
    FROM (
        SELECT date_part('year', max(date_mutation) + 1)::int - 1 AS annee
        FROM mutations_grain
    ) derniere
)
SELECT
    code_commune AS code_insee,
    classe_mutation,
    date_part('year', date_mutation)::int AS annee,
    CASE WHEN count(*) >= 5 THEN
        ROUND((percentile_cont(0.5) WITHIN GROUP (
            ORDER BY valeur_fonciere / surface_bati_totale
        ))::numeric, 0)::int
    END AS prix_m2_median,
    count(*)::int AS nb_ventes
FROM mutations_grain
-- PLM communes are the second select below, never a group of this one.
WHERE date_mutation >= (SELECT debut FROM annees)
          AND date_mutation < (SELECT fin FROM annees)
          AND classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND (code_commune IS NULL OR code_commune NOT IN ('75056', '69123', '13055'))
          AND est_vente = true
          AND hors_stats_vefa = false
          AND nb_communes = 1
          AND surface_bati_totale > 0
          AND valeur_fonciere > 0
GROUP BY code_commune, classe_mutation, date_part('year', date_mutation)
UNION ALL
-- Paris, Lyon, Marseille: the rule of the commune row of ``v_commune_dvf``.
SELECT
    plm.commune_code AS code_insee,
    g.classe_mutation,
    date_part('year', date_mutation)::int AS annee,
    CASE WHEN count(*) >= 5 THEN
        ROUND((percentile_cont(0.5) WITHIN GROUP (
            ORDER BY valeur_fonciere / surface_bati_totale
        ))::numeric, 0)::int
    END AS prix_m2_median,
    count(*)::int AS nb_ventes
FROM mutations_grain g
JOIN plm ON plm.code = g.code_commune
WHERE g.date_mutation >= (SELECT debut FROM annees)
          AND g.date_mutation < (SELECT fin FROM annees)
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          )
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
GROUP BY plm.commune_code, g.classe_mutation, date_part('year', date_mutation)
WITH DATA
""",
    "CREATE UNIQUE INDEX idx_commune_dvf_annuel_code_classe_annee ON v_commune_dvf_annuel (code_insee, classe_mutation, annee)",
    "DROP MATERIALIZED VIEW IF EXISTS v_carte_valeurs",
    """
CREATE MATERIALIZED VIEW v_carte_valeurs AS
WITH plm(code, commune_code) AS (VALUES ('75101', '75056'), ('75102', '75056'), ('75103', '75056'), ('75104', '75056'), ('75105', '75056'), ('75106', '75056'), ('75107', '75056'), ('75108', '75056'), ('75109', '75056'), ('75110', '75056'), ('75111', '75056'), ('75112', '75056'), ('75113', '75056'), ('75114', '75056'), ('75115', '75056'), ('75116', '75056'), ('75117', '75056'), ('75118', '75056'), ('75119', '75056'), ('75120', '75056'), ('69381', '69123'), ('69382', '69123'), ('69383', '69123'), ('69384', '69123'), ('69385', '69123'), ('69386', '69123'), ('69387', '69123'), ('69388', '69123'), ('69389', '69123'), ('13201', '13055'), ('13202', '13055'), ('13203', '13055'), ('13204', '13055'), ('13205', '13055'), ('13206', '13055'), ('13207', '13055'), ('13208', '13055'), ('13209', '13055'), ('13210', '13055'), ('13211', '13055'), ('13212', '13055'), ('13213', '13055'), ('13214', '13055'), ('13215', '13055'), ('13216', '13055'), ('75056', '75056'), ('69123', '69123'), ('13055', '13055')),
annees(debut, fin) AS (
    SELECT make_date(derniere.annee - 4, 1, 1),
           make_date(derniere.annee + 1, 1, 1)
    FROM (
        SELECT date_part('year', max(date_mutation) + 1)::int - 1 AS annee
        FROM mutations_grain
    ) derniere
),
referentiel(code, departement) AS (
    SELECT code, departement_code FROM geo_communes
    UNION
    SELECT plm.code, c.departement_code
    FROM plm JOIN geo_communes c ON c.code = plm.commune_code
),
carte_referentiel(code, niveau, departement, nom, geometry) AS (
    SELECT d.code, 'departement'::text, d.code, d.nom, d.geometry
    FROM geo_departements d
    UNION ALL
    SELECT c.code, 'commune'::text, c.departement_code, c.nom, c.geometry
    FROM geo_communes c
    WHERE NOT EXISTS (
        SELECT 1 FROM geo_arrondissements a WHERE a.commune_code = c.code
    )
    UNION ALL
    SELECT a.code, 'arrondissement'::text, a.departement_code, a.nom, a.geometry
    FROM geo_arrondissements a
),
demographie_latest AS (
    SELECT DISTINCT ON (code_insee) * FROM demographie
    ORDER BY code_insee, annee DESC NULLS LAST
),
-- The sales of the closed years and of the twelve months: per commune and
-- arrondissement, per commune of Paris, Lyon and Marseille, per departement,
-- by the rules of v_commune_dvf_annuel, v_commune_dvf and
-- v_departement_synthese (the sales of an arrondissement count in its
-- departement, never through geo_communes alone).
ventes_5ans AS (
    SELECT code_commune AS code, 'commune'::text AS echelle,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain
    WHERE date_mutation >= (SELECT debut FROM annees)
          AND date_mutation < (SELECT fin FROM annees)
          AND classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND (code_commune IS NULL OR code_commune NOT IN ('75056', '69123', '13055'))
          AND est_vente = true
          AND hors_stats_vefa = false
          AND nb_communes = 1
          AND surface_bati_totale > 0
          AND valeur_fonciere > 0
    GROUP BY code_commune
    UNION ALL
    SELECT plm.commune_code, 'commune'::text,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain g
    JOIN plm ON plm.code = g.code_commune
    WHERE g.date_mutation >= (SELECT debut FROM annees)
          AND g.date_mutation < (SELECT fin FROM annees)
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          )
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
    GROUP BY plm.commune_code
    UNION ALL
    SELECT r.departement, 'departement'::text,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain g
    JOIN referentiel r ON r.code = g.code_commune
    LEFT JOIN plm ON plm.code = g.code_commune
    WHERE g.date_mutation >= (SELECT debut FROM annees)
          AND g.date_mutation < (SELECT fin FROM annees)
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND CASE WHEN plm.code IS NULL THEN g.nb_communes = 1
          ELSE (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          ) END
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
    GROUP BY r.departement
), ventes_12m AS (
    SELECT code_commune AS code, 'commune'::text AS echelle,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain
    WHERE date_mutation >= (
                  SELECT max(date_mutation) FROM mutations_grain
              ) - INTERVAL '12 months'
          AND classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND (code_commune IS NULL OR code_commune NOT IN ('75056', '69123', '13055'))
          AND est_vente = true
          AND hors_stats_vefa = false
          AND nb_communes = 1
          AND surface_bati_totale > 0
          AND valeur_fonciere > 0
    GROUP BY code_commune
    UNION ALL
    SELECT plm.commune_code, 'commune'::text,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain g
    JOIN plm ON plm.code = g.code_commune
    WHERE g.date_mutation >= (
                  SELECT max(date_mutation) FROM mutations_grain
              ) - INTERVAL '12 months'
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          )
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
    GROUP BY plm.commune_code
    UNION ALL
    SELECT r.departement, 'departement'::text,
            CASE WHEN count(*) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ))::numeric, 0)::int
            END AS prix_m2_median,
            count(*)::int AS nb_mutations_12m,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_maison'
                ))::numeric, 0)::int
            END AS prix_m2_median_maison,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_maison'
            )::int AS nb_mutations_12m_maison,
            CASE WHEN count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            ) >= 5 THEN
                ROUND((percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY valeur_fonciere / surface_bati_totale
                ) FILTER (
                    WHERE classe_mutation = 'residentiel_appartement'
                ))::numeric, 0)::int
            END AS prix_m2_median_appartement,
            count(*) FILTER (
                WHERE classe_mutation = 'residentiel_appartement'
            )::int AS nb_mutations_12m_appartement
    FROM mutations_grain g
    JOIN referentiel r ON r.code = g.code_commune
    LEFT JOIN plm ON plm.code = g.code_commune
    WHERE g.date_mutation >= (
                  SELECT max(date_mutation) FROM mutations_grain
              ) - INTERVAL '12 months'
          AND g.classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
          AND g.est_vente = true
          AND g.hors_stats_vefa = false
          AND CASE WHEN plm.code IS NULL THEN g.nb_communes = 1
          ELSE (
              g.nb_communes = 1
              OR (
                  g.nb_communes > 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM mutations m
                      LEFT JOIN plm other ON other.code = m.code_commune
                      WHERE m.code_departement = g.code_departement
                        AND m.id_mutation = g.id_mutation
                        AND m.code_commune IS NOT NULL
                        AND other.commune_code IS DISTINCT FROM plm.commune_code
                  )
              )
          ) END
          AND g.surface_bati_totale > 0
          AND g.valeur_fonciere > 0
    GROUP BY r.departement
), documents AS (
    -- The documentary population of v_commune_dpe and v_departement_synthese.
    SELECT code_insee AS code, 'commune'::text AS echelle,
            count(*) FILTER (WHERE etiquette_dpe IN ('A','B','C','D','E','F','G'))::int AS nb_dpe,
            CASE WHEN count(*) FILTER (
                WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
            ) >= 30 THEN ROUND(
                count(*) FILTER (WHERE etiquette_dpe IN ('F', 'G')) * 100.0
                / NULLIF(count(*) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                  ), 0),
                1
            ) END AS part_fg,
            min(date_etablissement_dpe) AS dpe_debut,
            max(date_etablissement_dpe) AS dpe_fin
    FROM diagnostics_dpe
    WHERE NOT is_tombstone
          AND source_state NOT IN (
              'absent_from_complete_scope', 'explicitly_deactivated'
          )
      AND (code_insee IS NULL OR code_insee NOT IN ('75056', '69123', '13055'))
    GROUP BY code_insee
    UNION ALL
    SELECT plm.commune_code, 'commune'::text,
            count(*) FILTER (WHERE etiquette_dpe IN ('A','B','C','D','E','F','G'))::int AS nb_dpe,
            CASE WHEN count(*) FILTER (
                WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
            ) >= 30 THEN ROUND(
                count(*) FILTER (WHERE etiquette_dpe IN ('F', 'G')) * 100.0
                / NULLIF(count(*) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                  ), 0),
                1
            ) END AS part_fg,
            min(date_etablissement_dpe) AS dpe_debut,
            max(date_etablissement_dpe) AS dpe_fin
    FROM diagnostics_dpe
    JOIN plm ON plm.code = diagnostics_dpe.code_insee
    WHERE NOT is_tombstone
          AND source_state NOT IN (
              'absent_from_complete_scope', 'explicitly_deactivated'
          )
    GROUP BY plm.commune_code
    UNION ALL
    SELECT r.departement, 'departement'::text,
            count(*) FILTER (WHERE etiquette_dpe IN ('A','B','C','D','E','F','G'))::int AS nb_dpe,
            CASE WHEN count(*) FILTER (
                WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
            ) >= 30 THEN ROUND(
                count(*) FILTER (WHERE etiquette_dpe IN ('F', 'G')) * 100.0
                / NULLIF(count(*) FILTER (
                    WHERE etiquette_dpe IN ('A','B','C','D','E','F','G')
                  ), 0),
                1
            ) END AS part_fg,
            min(date_etablissement_dpe) AS dpe_debut,
            max(date_etablissement_dpe) AS dpe_fin
    FROM diagnostics_dpe d
    JOIN referentiel r ON r.code = d.code_insee
    WHERE NOT is_tombstone
          AND source_state NOT IN (
              'absent_from_complete_scope', 'explicitly_deactivated'
          )
    GROUP BY r.departement
), codes AS (
    -- The universe: the census, every code with a sale or a document, every
    -- departement of the referential.
    SELECT code_insee AS code, 'commune'::text AS echelle FROM demographie_latest
    UNION SELECT code, echelle FROM ventes_5ans
    UNION SELECT code, echelle FROM ventes_12m
    UNION SELECT code, echelle FROM documents
    UNION SELECT code, 'departement'::text FROM geo_departements
    UNION SELECT departement, 'departement'::text FROM referentiel
), lieux AS (
    -- The departement of a commune code is its INSEE prefix (three characters
    -- overseas): an orphan code keeps its coverage. No percent sign in this
    -- statement: the migration sends it through a driver that formats it.
    SELECT
        c.code,
        c.echelle,
        CASE
            WHEN c.echelle = 'departement' THEN c.code
            WHEN left(c.code, 2) = '97' THEN left(c.code, 3)
            ELSE left(c.code, 2)
        END AS departement
    FROM codes c
    WHERE c.code IS NOT NULL
)
SELECT
    l.code,
    CASE
        WHEN l.echelle = 'departement' THEN 'departement'
        WHEN p.code IS NULL THEN 'commune'
        WHEN p.code = p.commune_code THEN 'commune_plm'
        ELSE 'arrondissement'
    END AS niveau,
    l.departement,
    k.code IS NOT NULL AS a_contour,
    -- A name read in a table, the referential first; never made up.
    COALESCE(k.nom, dl.nom_commune) AS nom,
    CASE l.departement
        WHEN '57' THEN 'livre_foncier'
        WHEN '67' THEN 'livre_foncier'
        WHEN '68' THEN 'livre_foncier'
        WHEN '976' THEN 'mayotte'
    END AS motif_dvf,
    NULL::text AS motif_dpe,
    COALESCE(v5.nb_mutations_12m, 0) AS n_5ans,
    v5.prix_m2_median AS prix_5ans,
    COALESCE(v5.nb_mutations_12m_maison, 0) AS n_5ans_maison,
    v5.prix_m2_median_maison AS prix_5ans_maison,
    COALESCE(v5.nb_mutations_12m_appartement, 0) AS n_5ans_appartement,
    v5.prix_m2_median_appartement AS prix_5ans_appartement,
    COALESCE(v12.nb_mutations_12m, 0) AS n_12m,
    v12.prix_m2_median AS prix_12m,
    COALESCE(v12.nb_mutations_12m_maison, 0) AS n_12m_maison,
    v12.prix_m2_median_maison AS prix_12m_maison,
    COALESCE(v12.nb_mutations_12m_appartement, 0) AS n_12m_appartement,
    v12.prix_m2_median_appartement AS prix_12m_appartement,
    COALESCE(doc.nb_dpe, 0) AS n_dpe,
    doc.part_fg,
    (SELECT debut FROM annees) AS debut_5ans,
    (SELECT fin FROM annees) - 1 AS fin_5ans,
    ((SELECT max(date_mutation) FROM mutations_grain)
        - INTERVAL '12 months')::date AS debut_12m,
    (SELECT max(date_mutation) FROM mutations_grain) AS fin_12m,
    min(doc.dpe_debut) OVER () AS debut_dpe,
    max(doc.dpe_fin) OVER () AS fin_dpe
FROM lieux l
LEFT JOIN plm p ON p.code = l.code AND l.echelle = 'commune'
LEFT JOIN LATERAL (
    SELECT kr.code, kr.nom
    FROM carte_referentiel kr
    WHERE kr.code = l.code
      AND (kr.niveau = 'departement') = (l.echelle = 'departement')
    LIMIT 1
) k ON true
LEFT JOIN demographie_latest dl
    ON dl.code_insee = l.code AND l.echelle = 'commune'
LEFT JOIN ventes_5ans v5 ON v5.code = l.code AND v5.echelle = l.echelle
LEFT JOIN ventes_12m v12 ON v12.code = l.code AND v12.echelle = l.echelle
LEFT JOIN documents doc ON doc.code = l.code AND doc.echelle = l.echelle
WITH DATA
""",
    "CREATE UNIQUE INDEX idx_carte_valeurs_code_niveau ON v_carte_valeurs (code, niveau)",
    "DROP MATERIALIZED VIEW IF EXISTS v_carte_contours",
    """
CREATE MATERIALIZED VIEW v_carte_contours AS
WITH carte_referentiel(code, niveau, departement, nom, geometry) AS (
    SELECT d.code, 'departement'::text, d.code, d.nom, d.geometry
    FROM geo_departements d
    UNION ALL
    SELECT c.code, 'commune'::text, c.departement_code, c.nom, c.geometry
    FROM geo_communes c
    WHERE NOT EXISTS (
        SELECT 1 FROM geo_arrondissements a WHERE a.commune_code = c.code
    )
    UNION ALL
    SELECT a.code, 'arrondissement'::text, a.departement_code, a.nom, a.geometry
    FROM geo_arrondissements a
),
lieux AS (
    SELECT
        k.code,
        k.niveau,
        k.departement,
        k.nom,
        ST_PointOnSurface(k.geometry) AS point,
        CASE WHEN k.niveau = 'departement'
            THEN ST_Multi(ST_SimplifyPreserveTopology(k.geometry, 0.005)) END AS geom_z5_9,
        ST_Multi(ST_SimplifyPreserveTopology(k.geometry, 0.0002)) AS geom_z10_11,
        ST_Multi(ST_SimplifyPreserveTopology(k.geometry, 0.0002)) AS geom_z12_13,
        -- Metropolitan France: a departement code of two characters.
        CASE WHEN char_length(k.departement) = 2 THEN ST_AsSVG(
            ST_SnapToGrid(
                ST_SimplifyPreserveTopology(
                    ST_Transform(k.geometry, 2154), 400
                ),
                100
            ),
            0,
            0
        ) END AS svg_metropole
    FROM carte_referentiel k
), empreintes AS (
    -- What a tile or the image serves of each place, as it serves it: a new
    -- referential, tolerance or number of decimals is a new version (D-09).
    SELECT
        l.*,
        md5(concat_ws(
            '|',
            l.code,
            l.niveau,
            COALESCE(l.departement, ''),
            COALESCE(l.nom, ''),
            COALESCE(ST_AsGeoJSON(l.point, 5), ''),
            COALESCE(md5(ST_AsGeoJSON(l.geom_z5_9, 4)), ''),
            COALESCE(md5(ST_AsGeoJSON(l.geom_z10_11, 5)), ''),
            COALESCE(md5(ST_AsGeoJSON(l.geom_z12_13, 5)), ''),
            COALESCE(md5(l.svg_metropole), '')
        )) AS empreinte
    FROM lieux l
)
SELECT
    e.code,
    e.niveau,
    e.departement,
    e.nom,
    e.point,
    e.geom_z5_9,
    e.geom_z10_11,
    e.geom_z12_13,
    e.svg_metropole,
    -- One fingerprint of the whole referential, the same on every row.
    (
        SELECT md5(string_agg(t.empreinte, '' ORDER BY t.niveau, t.code))
        FROM empreintes t
    ) AS version
FROM empreintes e
WITH DATA
""",
    "CREATE UNIQUE INDEX idx_carte_contours_code_niveau ON v_carte_contours (code, niveau)",
    "CREATE INDEX idx_carte_contours_geom_z5_9 ON v_carte_contours USING GIST (geom_z5_9)",
    "CREATE INDEX idx_carte_contours_geom_z10_11 ON v_carte_contours USING GIST (geom_z10_11)",
    "CREATE INDEX idx_carte_contours_geom_z12_13 ON v_carte_contours USING GIST (geom_z12_13)",
)

# What the upgrade runs: the views of the map, their DROP, CREATE and indexes.
# Every statement of the chain after the yearly series is one of the map.
CARTE_STATEMENTS: tuple[str, ...] = STATEMENTS[
    STATEMENTS.index(
        "CREATE UNIQUE INDEX idx_commune_dvf_annuel_code_classe_annee "
        "ON v_commune_dvf_annuel (code_insee, classe_mutation, annee)"
    )
    + 1 :
]
# The views of the map, in the order they are created.
CARTE_VIEWS: tuple[str, ...] = VIEW_NAMES[
    VIEW_NAMES.index("v_commune_dvf_annuel") + 1 :
]


def _locked(statements: tuple[str, ...]) -> None:
    bind = op.get_bind()
    op.execute(LOCK_TIMEOUT)
    bind.exec_driver_sql(f"SELECT pg_advisory_xact_lock({PUBLICATION_LOCK_ID})")
    for statement in statements:
        bind.exec_driver_sql(statement)


def upgrade() -> None:
    _locked(CARTE_STATEMENTS)


def downgrade() -> None:
    _locked(
        tuple(
            f"DROP MATERIALIZED VIEW IF EXISTS {view}" for view in reversed(CARTE_VIEWS)
        )
    )
