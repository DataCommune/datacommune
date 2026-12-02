-- Contours, densest view, shareable image and orphan codes of the national map (plan 04.11-01).
--
-- What it measures. Four facts the map is designed on, read before any of its
-- views or routes exists:
--   TUILE   the contour tiles of each zoom from 5 to 13 that hold the most
--           objects or vertices, and what each weighs at each candidate
--           tolerance: objects touching the tile, bytes of their simplified
--           GeoJSON geometry;
--   VUE     the densest 1440 x 900 view at zoom 10, the first zoom of the
--           communes: communes it touches and their vertices once simplified,
--           per tolerance;
--   IMAGE   the metropolitan communes as Lambert-93 SVG paths, simplified to
--           200, 400 and 800 m and rounded to 100 m: bytes and paths;
--   ORPHELIN_VALEUR, CONTOUR_SANS_VALEUR, COMPTE
--           codes of a value source without a contour, contours without any
--           value, per level, and their counts (a count line exists even at 0).
--
-- Why. The tolerances of the contour view, SVG or canvas rendering and the
-- memory of the image are decided on these figures, never on a guess; a value
-- without a contour would vanish from the map without a trace.
--
-- How. Zooms 5 to 9 read the departements, 10 to 13 the communes of the
-- provisional referential (R-01, D-22 of 04.11-CONTEXT.md): the communes as stored, except a commune whose
-- arrondissements are loaded, replaced by those arrondissements (never counted
-- twice). Each contour is simplified once per tolerance (materialized CTE),
-- never per tile. Dense tiles are spotted by the point on surface of each
-- contour, arithmetic on one pass: for each zoom, the five tiles with the most
-- points and the five whose points carry the most vertices. Those are then
-- read through the spatial index, with the tile envelope brought to 4326: a
-- contour across several tiles counts in each. The densest view is spotted the
-- same way, on windows whose corner lies on a 128 px grid of zoom 10. Tolerances
-- are in degrees (geometry in 4326), with the decimals of their GeoJSON:
-- 1e-2 -> 3, 5e-3 and 2e-3 -> 4, 1e-3, 5e-4 and 2e-4 -> 5. 2e-4 is the only
-- candidate within one pixel of zoom 12 (3.4e-4).
--
-- Value sources and the rows they count, as the statistics retain them:
--   demographie       every row;
--   mutations_grain   retained sales of the five closed calendar years up to
--                     the latest sale (residential classes, a real sale outside
--                     VEFA, one commune, positive surface and price);
--   diagnostics_dpe   the documentary population of the DPE figures.
-- A code is an orphan when the referential of its level does not hold it: a
-- PLM commune code carried by a source is one, since its arrondissements
-- replace its contour.
--
-- What octets is not. It is the geometry alone: the code, the properties and
-- the feature wrapping of a served tile, or the attributes of an SVG path,
-- come on top of it.
--
-- Read-only: a timeout, then one SELECT, no parameter. Heavy: played by the
-- orchestrator outside an import, never by a test against a real base.
--
-- Orchestrator, from Git Bash at the repository root (work base, reader role):
--   infra/pve02/wb-psql.sh "$(cat api/backend/scripts/carte_mesure.sql)" \
--     > contours.txt
-- Output of psql -At, one line per row, fields separated by ';':
--   TUILE;z;tolerance;x;y;objets;octets
--   VUE;10;tolerance;communes;sommets;ouest;sud;est;nord
--   IMAGE;metres;octets;chemins
--   ORPHELIN_VALEUR;code;source;niveau
--   CONTOUR_SANS_VALEUR;code;niveau
--   COMPTE;famille;niveau;source;nombre
SET statement_timeout = 1800000; -- 30 minutes, in milliseconds
WITH tolerances(tolerance, decimales) AS (
    VALUES (1e-2, 3), (5e-3, 4), (2e-3, 4), (1e-3, 5), (5e-4, 5), (2e-4, 5)
),
communes AS NOT MATERIALIZED (
    SELECT c.code, c.departement_code, c.geometry
    FROM geo_communes c
    WHERE NOT EXISTS (
        SELECT 1 FROM geo_arrondissements a WHERE a.commune_code = c.code
    )
    UNION ALL
    SELECT a.code, a.departement_code, a.geometry
    FROM geo_arrondissements a
),
contours AS NOT MATERIALIZED (
    SELECT 'departement'::text AS niveau, d.code, d.geometry
    FROM geo_departements d
    UNION ALL
    SELECT 'commune'::text, c.code, c.geometry
    FROM communes c
),
simplifies AS MATERIALIZED (
    SELECT k.niveau,
           k.code,
           t.tolerance,
           octet_length(ST_AsGeoJSON(s.geometrie, t.decimales)) AS octets,
           ST_NPoints(s.geometrie) AS sommets
    FROM contours k
    CROSS JOIN tolerances t
    -- OFFSET 0 keeps the subquery whole: one simplification per row. ST_Multi:
    -- GEOS returns a one-part multipolygon as a polygon; a contour keeps the
    -- type of its column.
    CROSS JOIN LATERAL (
        SELECT ST_Multi(ST_SimplifyPreserveTopology(k.geometry, t.tolerance::float8))
                   AS geometrie
        OFFSET 0
    ) s
),
positions AS MATERIALIZED (
    -- Share of the Web Mercator world west and north of the point on surface.
    SELECT p.niveau,
           p.code,
           p.sommets,
           (p.lon + 180.0) / 360.0 AS fx,
           (1.0 - ln(tan(radians(p.lat)) + 1.0 / cos(radians(p.lat))) / pi()) / 2.0
               AS fy
    FROM (
        SELECT k.niveau,
               k.code,
               ST_NPoints(k.geometry) AS sommets,
               ST_X(s.point) AS lon,
               ST_Y(s.point) AS lat
        FROM contours k
        CROSS JOIN LATERAL (
            SELECT ST_PointOnSurface(k.geometry) AS point OFFSET 0
        ) s
        WHERE NOT ST_IsEmpty(k.geometry)
    ) p
    -- The bounds keep a broken geometry from failing the logarithm or naming
    -- a tile off the grid.
    WHERE p.lon >= -180.0 AND p.lon < 180.0 AND p.lat > -85.0 AND p.lat < 85.0
),
zooms(z, niveau) AS (
    SELECT z, CASE WHEN z <= 9 THEN 'departement' ELSE 'commune' END
    FROM generate_series(5, 13) AS z
),
reperage AS (
    SELECT g.z,
           g.niveau,
           floor(p.fx * 2 ^ g.z)::integer AS x,
           floor(p.fy * 2 ^ g.z)::integer AS y,
           count(*) AS points,
           sum(p.sommets) AS sommets
    FROM zooms g
    JOIN positions p ON p.niveau = g.niveau
    GROUP BY 1, 2, 3, 4
),
denses AS (
    SELECT r.z, r.niveau, r.x, r.y
    FROM (
        SELECT reperage.*,
               row_number() OVER (
                   PARTITION BY z ORDER BY points DESC, sommets DESC, x, y
               ) AS rang_points,
               row_number() OVER (
                   PARTITION BY z ORDER BY sommets DESC, points DESC, x, y
               ) AS rang_sommets
        FROM reperage
    ) r
    WHERE r.rang_points <= 5 OR r.rang_sommets <= 5
),
tuiles AS (
    SELECT d.z, s.tolerance, d.x, d.y, count(*) AS objets, sum(s.octets) AS octets
    FROM denses d
    CROSS JOIN LATERAL (
        SELECT k.code
        FROM contours k
        WHERE k.niveau = d.niveau
          AND ST_Intersects(
              k.geometry,
              ST_Transform(ST_TileEnvelope(d.z, d.x, d.y), 4326)
          )
    ) dedans
    JOIN simplifies s ON s.niveau = d.niveau AND s.code = dedans.code
    GROUP BY d.z, s.tolerance, d.x, d.y
),
fenetres AS (
    -- A zoom-10 world is 256 * 2^10 = 262144 px wide. Each point counts in every
    -- 1440 x 900 window, corner on the 128 px grid, that holds it.
    SELECT i, j
    FROM positions p
    CROSS JOIN LATERAL generate_series(
        floor((p.fx * 262144.0 - 1440.0) / 128.0)::integer + 1,
        floor(p.fx * 262144.0 / 128.0)::integer
    ) AS i
    CROSS JOIN LATERAL generate_series(
        floor((p.fy * 262144.0 - 900.0) / 128.0)::integer + 1,
        floor(p.fy * 262144.0 / 128.0)::integer
    ) AS j
    WHERE p.niveau = 'commune'
    GROUP BY i, j
    ORDER BY count(*) DESC, i, j
    LIMIT 1
),
vue AS (
    SELECT ST_Transform(
               ST_MakeEnvelope(
                   ST_XMin(m.monde) + f.i * 128.0 / 262144.0 * m.cote,
                   ST_YMax(m.monde) - (f.j * 128.0 + 900.0) / 262144.0 * m.cote,
                   ST_XMin(m.monde) + (f.i * 128.0 + 1440.0) / 262144.0 * m.cote,
                   ST_YMax(m.monde) - f.j * 128.0 / 262144.0 * m.cote,
                   3857
               ),
               4326
           ) AS enveloppe
    FROM fenetres f
    CROSS JOIN (
        SELECT monde, ST_XMax(monde) - ST_XMin(monde) AS cote
        FROM ST_TileEnvelope(0, 0, 0) AS monde
    ) m
),
vues AS (
    SELECT s.tolerance,
           count(*) AS communes,
           sum(s.sommets) AS sommets,
           round(ST_XMin(v.enveloppe)::numeric, 4) AS ouest,
           round(ST_YMin(v.enveloppe)::numeric, 4) AS sud,
           round(ST_XMax(v.enveloppe)::numeric, 4) AS est,
           round(ST_YMax(v.enveloppe)::numeric, 4) AS nord
    FROM vue v
    JOIN communes c ON ST_Intersects(c.geometry, v.enveloppe)
    JOIN simplifies s ON s.niveau = 'commune' AND s.code = c.code
    GROUP BY s.tolerance, 4, 5, 6, 7
),
lambert AS MATERIALIZED (
    -- Metropolitan France: departement codes of two characters.
    SELECT ST_Transform(c.geometry, 2154) AS geometrie
    FROM communes c
    WHERE char_length(c.departement_code) = 2
),
images AS (
    SELECT m.metres,
           count(*) AS chemins,
           sum(
               octet_length(
                   ST_AsSVG(ST_SimplifyPreserveTopology(l.geometrie, m.metres), 0, -2)
               )
           ) AS octets
    FROM lambert l
    CROSS JOIN (VALUES (200), (400), (800)) AS m(metres)
    GROUP BY m.metres
),
annees(debut, fin) AS (
    -- Five closed calendar years up to the latest sale (v_commune_dvf_annuel).
    SELECT make_date(derniere.annee - 4, 1, 1), make_date(derniere.annee + 1, 1, 1)
    FROM (
        SELECT date_part('year', max(date_mutation) + 1)::integer - 1 AS annee
        FROM mutations_grain
    ) derniere
),
valeurs AS MATERIALIZED (
    SELECT 'demographie'::text AS source,
           code_insee AS code,
           code_departement AS departement
    FROM demographie
    GROUP BY 2, 3
    UNION ALL
    SELECT 'mutations_grain', code_commune, code_departement
    FROM mutations_grain
    WHERE date_mutation >= (SELECT debut FROM annees)
      AND date_mutation < (SELECT fin FROM annees)
      AND classe_mutation IN ('residentiel_maison', 'residentiel_appartement')
      AND est_vente = true
      AND hors_stats_vefa = false
      AND nb_communes = 1
      AND surface_bati_totale > 0
      AND valeur_fonciere > 0
    GROUP BY 2, 3
    UNION ALL
    SELECT 'diagnostics_dpe', code_insee, code_departement
    FROM diagnostics_dpe
    WHERE NOT is_tombstone
      AND source_state NOT IN (
          'absent_from_complete_scope', 'explicitly_deactivated'
      )
    GROUP BY 2, 3
),
orphelins AS (
    SELECT DISTINCT v.code, v.source, 'commune'::text AS niveau
    FROM valeurs v
    WHERE v.code IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM communes c WHERE c.code = v.code)
    UNION ALL
    SELECT DISTINCT v.departement, v.source, 'departement'::text
    FROM valeurs v
    WHERE v.departement IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM geo_departements d WHERE d.code = v.departement)
),
sans_valeur AS (
    SELECT c.code, 'commune'::text AS niveau
    FROM communes c
    WHERE NOT EXISTS (SELECT 1 FROM valeurs v WHERE v.code = c.code)
    UNION ALL
    SELECT d.code, 'departement'::text
    FROM geo_departements d
    WHERE NOT EXISTS (SELECT 1 FROM valeurs v WHERE v.departement = d.code)
),
niveaux(niveau) AS (VALUES ('commune'), ('departement')),
sources(source) AS (
    VALUES ('demographie'), ('mutations_grain'), ('diagnostics_dpe')
),
comptes AS (
    SELECT 'ORPHELIN_VALEUR' AS famille,
           n.niveau,
           s.source,
           (
               SELECT count(*) FROM orphelins o
               WHERE o.niveau = n.niveau AND o.source = s.source
           ) AS nombre
    FROM niveaux n
    CROSS JOIN sources s
    UNION ALL
    SELECT 'CONTOUR_SANS_VALEUR', n.niveau, 'toutes',
           (SELECT count(*) FROM sans_valeur w WHERE w.niveau = n.niveau)
    FROM niveaux n
    UNION ALL
    SELECT 'CONTOUR', n.niveau, 'referentiel',
           (SELECT count(*) FROM contours k WHERE k.niveau = n.niveau)
    FROM niveaux n
),
lignes(famille, a, b, c, d, e, ligne) AS (
    SELECT 1, z, -tolerance, -objets, -octets, x * 100000.0 + y,
           format('TUILE;%s;%s;%s;%s;%s;%s', z, tolerance, x, y, objets, octets)
    FROM tuiles
    UNION ALL
    SELECT 2, -tolerance, 0, 0, 0, 0,
           format(
               'VUE;10;%s;%s;%s;%s;%s;%s;%s',
               tolerance, communes, sommets, ouest, sud, est, nord
           )
    FROM vues
    UNION ALL
    SELECT 3, metres, 0, 0, 0, 0,
           format('IMAGE;%s;%s;%s', metres, octets, chemins)
    FROM images
    UNION ALL
    SELECT 4, 0, 0, 0, 0, 0,
           format('ORPHELIN_VALEUR;%s;%s;%s', code, source, niveau)
    FROM orphelins
    UNION ALL
    SELECT 5, 0, 0, 0, 0, 0,
           format('CONTOUR_SANS_VALEUR;%s;%s', code, niveau)
    FROM sans_valeur
    UNION ALL
    SELECT 6, 0, 0, 0, 0, 0,
           format('COMPTE;%s;%s;%s;%s', famille, niveau, source, nombre)
    FROM comptes
)
SELECT ligne
FROM lignes
ORDER BY famille, a, b, c, d, e, ligne;
