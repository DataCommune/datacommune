"""Measures of the national map, as read by ``scripts/carte_mesure.sql`` (04.11-01).

Before any contour view or route, the orchestrator plays this statement on the
real base: the heaviest contour tile of each zoom (5 to 13) at each candidate
tolerance, the densest zoom-10 view, the weight of the metropolitan Lambert-93
SVG of the shareable image, and the codes of values without a contour and of
contours without a value. Departements are drawn at zooms 5 to 9, communes from
zoom 10 (R-01, D-22). This file proves the statement on synthetic squares:
which tile comes first and what it weighs, the Paris-Lyon-Marseille rule of the
provisional referential, the view, the image and the orphans.

The statement is read from ``api/backend/scripts/`` and played as the
orchestrator plays it: one read-only session, every result printed.

Run via the wrapper script, never directly:
    pwsh -NoProfile -File scripts/test-postgis.ps1 \
        -Paths tests/integration/test_carte_mesure.py
"""

import json
import math
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from tests.integration.test_adresse_ventes_contract import _rect, migrate
from tests.integration.test_departement_synthese import _tombstone

pytestmark = pytest.mark.destructive

BACKEND = Path(__file__).resolve().parents[2]
ENONCE = BACKEND / "scripts" / "carte_mesure.sql"
# First zoom of the communes (D-22): the tiles below read the departements.
Z = 10
TOLERANCES = {
    Decimal("0.01"): 3,
    Decimal("0.005"): 4,
    Decimal("0.002"): 4,
    Decimal("0.001"): 5,
    Decimal("0.0005"): 5,
    Decimal("0.0002"): 5,
}
# Arbitrary zoom-10 tiles: nothing depends on where they are, only on their
# edges and on their distance (a 1440 x 900 view spans 5.6 x 3.5 tiles). The
# dense and zigzag tiles share one zoom-9 tile.
DENSE = (506, 360)
ZIGZAG = (DENSE[0] + 1, DENSE[1])
LOINTAINE = (DENSE[0] + 10, DENSE[1])
PLM = (DENSE[0] + 3, DENSE[1] + 6)
# Half side of a square as a share of the tile side.
DEMI = 0.08
# Depth of the teeth of the zigzag commune, in degrees: above the four finest
# tolerances, under the two coarsest; about 330 m, above 200 m and under 400 m.
DENT = 0.003


def bornes(tuile: tuple[int, int]) -> tuple[float, float, float, float]:
    """West, south, east and north edges of a zoom-10 tile, in degrees."""
    n = 2**Z

    def lat(rang: int) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * rang / n))))

    x, y = tuile
    return x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y)


def coin(tuile, fx: float, fy: float) -> tuple[float, float]:
    ouest, sud, est, nord = bornes(tuile)
    return ouest + fx * (est - ouest), sud + fy * (nord - sud)


def carre(tuile, fx: float, fy: float, demi: float = DEMI) -> str:
    """A square centred at the share (*fx*, *fy*) of the tile, from its south-west."""
    x0, y0 = coin(tuile, fx - demi, fy - demi)
    x1, y1 = coin(tuile, fx + demi, fy + demi)
    return _rect(x0, y0, x1, y1)


def zigzag(tuile, dents: int = 20) -> str:
    """A square whose north edge is a saw of *dents* teeth, DENT deep."""
    x0, y0 = coin(tuile, 0.3, 0.3)
    x1, y1 = coin(tuile, 0.7, 0.7)
    points = [(x0, y0), (x1, y0), (x1, y1)]
    pas = (x1 - x0) / (2 * dents)
    points.extend(
        (x1 - k * pas, y1 - DENT if k % 2 else y1) for k in range(1, 2 * dents)
    )
    points += [(x0, y1), (x0, y0)]
    return "MULTIPOLYGON(((" + ", ".join(f"{x} {y}" for x, y in points) + ")))"


def englobant(*tuiles) -> str:
    """A departement square around whole tiles."""
    ouest = min(bornes(t)[0] for t in tuiles)
    sud = min(bornes(t)[1] for t in tuiles)
    est = max(bornes(t)[2] for t in tuiles)
    nord = max(bornes(t)[3] for t in tuiles)
    return _rect(ouest + 0.01, sud + 0.01, est - 0.01, nord - 0.01)


DANS_LA_DENSE = {
    "85001": carre(DENSE, 0.25, 0.25),
    "85002": carre(DENSE, 0.25, 0.75),
    "85003": carre(DENSE, 0.75, 0.50),
}
# A PLM commune and its two arrondissements, its west and east halves.
PLM_OUEST, PLM_SUD = coin(PLM, 0.3, 0.3)
PLM_EST, PLM_NORD = coin(PLM, 0.7, 0.7)
PLM_MILIEU = (PLM_OUEST + PLM_EST) / 2
COMMUNES = {
    **DANS_LA_DENSE,
    "85004": zigzag(ZIGZAG),
    "44001": carre(LOINTAINE, 0.5, 0.5),
    "75056": _rect(PLM_OUEST, PLM_SUD, PLM_EST, PLM_NORD),
    # Overseas: out of the metropolitan image.
    "97101": _rect(-61.6, 16.1, -61.4, 16.3),
}
ARRONDISSEMENTS = {
    "75101": _rect(PLM_OUEST, PLM_SUD, PLM_MILIEU, PLM_NORD),
    "75102": _rect(PLM_MILIEU, PLM_SUD, PLM_EST, PLM_NORD),
}
DEPARTEMENTS = {
    "85": englobant(DENSE, ZIGZAG),
    "44": englobant(LOINTAINE),
    "75": englobant(PLM),
    "971": _rect(-61.8, 15.9, -61.2, 16.5),
}
REFERENTIEL_METROPOLE = {"85001", "85002", "85003", "85004", "44001", "75101", "75102"}


def _vente(conn, code: str, jour: date, *, est_vente: bool = True) -> None:
    conn.execute(
        """INSERT INTO mutations_grain (
            code_departement, id_mutation, date_mutation, classe_mutation,
            nb_lignes, nb_dispositions, nb_communes, nb_parcelles,
            mono_local, est_vente, hors_stats_vefa, valeur_fonciere,
            surface_bati_totale, code_commune)
        VALUES (%s, %s, %s, 'residentiel_appartement', 1, 1, 1, 1, true, %s,
                false, 150000, 50, %s)""",
        (code[:2], f"MESURE-{code}-{jour.isoformat()}", jour, est_vente, code),
    )


def _diagnostic(conn, numero: str, code: str, departement: str) -> None:
    conn.execute(
        "INSERT INTO diagnostics_dpe (numero_dpe, code_departement, code_insee, "
        "etiquette_dpe, date_etablissement_dpe) VALUES (%s, %s, %s, 'D', %s)",
        (numero, departement, code, date(2024, 5, 1)),
    )


@pytest.fixture(scope="module")
def peuplee(isolated_pg_dsn):
    migrate(isolated_pg_dsn)
    with psycopg.connect(isolated_pg_dsn) as conn:
        for code, wkt in DEPARTEMENTS.items():
            conn.execute(
                "INSERT INTO geo_departements (code, nom, geometry) "
                "VALUES (%s, %s, ST_GeomFromText(%s, 4326))",
                (code, f"Departement {code}", wkt),
            )
        for code, wkt in COMMUNES.items():
            departement = "971" if code.startswith("97") else code[:2]
            conn.execute(
                "INSERT INTO geo_communes (code, nom, departement_code, geometry) "
                "VALUES (%s, %s, %s, ST_GeomFromText(%s, 4326))",
                (code, f"Commune {code}", departement, wkt),
            )
        for code, wkt in ARRONDISSEMENTS.items():
            conn.execute(
                "INSERT INTO geo_arrondissements (code, nom, departement_code, "
                "commune_code, geometry) VALUES (%s, %s, '75', '75056', "
                "ST_GeomFromText(%s, 4326))",
                (code, f"Arrondissement {code}", wkt),
            )
        for code in ("85001", "85002", "75101", "85999"):
            conn.execute(
                "INSERT INTO demographie (code_insee, code_departement, annee, "
                "population) VALUES (%s, %s, 2022, 1000)",
                (code, code[:2]),
            )
        # Closed years 2021 to 2025: the latest sale of the base is in 2026.
        for code in ("85003", "75102", "85998"):
            _vente(conn, code, date(2023, 4, 1))
        _vente(conn, "85997", date(2026, 3, 1))  # unclosed year
        _vente(conn, "85994", date(2019, 4, 1))  # before the five years
        _vente(conn, "85996", date(2023, 4, 1), est_vente=False)  # not a sale
        _diagnostic(conn, "MESURE-1", "85004", "85")
        _diagnostic(conn, "MESURE-2", "97101", "971")
        _diagnostic(conn, "MESURE-3", "98799", "987")
        # Out of the documentary population.
        _tombstone(conn, "MESURE-4", "85995")
    return isolated_pg_dsn


def jouer(dsn: str) -> list[list[str]]:
    """Play the whole file on a read-only session; every row, split on ``;``."""
    lignes: list[str] = []
    with psycopg.connect(dsn) as conn:
        conn.read_only = True
        cur = conn.execute(ENONCE.read_text(encoding="utf-8"))
        while True:
            if cur.description is not None:
                lignes.extend(row[0] for row in cur.fetchall())
            if not cur.nextset():
                break
    return [ligne.split(";") for ligne in lignes]


@pytest.fixture(scope="module")
def sortie(peuplee) -> list[list[str]]:
    return jouer(peuplee)


def famille(sortie, nom: str) -> list[list[str]]:
    return [champs for champs in sortie if champs[0] == nom]


def tuiles(sortie, z: int, tolerance: Decimal) -> list[dict]:
    return [
        {"x": int(c[3]), "y": int(c[4]), "objets": int(c[5]), "octets": int(c[6])}
        for c in famille(sortie, "TUILE")
        if int(c[1]) == z and Decimal(c[2]) == tolerance
    ]


def valeur_sql(dsn: str, requete: str, *params):
    with psycopg.connect(dsn) as conn:
        return conn.execute(requete, params).fetchone()[0]


def test_each_line_starts_with_a_known_family_and_the_tiles_cover_every_zoom(sortie):
    assert {c[0] for c in sortie} == {
        "TUILE",
        "VUE",
        "IMAGE",
        "ORPHELIN_VALEUR",
        "CONTOUR_SANS_VALEUR",
        "COMPTE",
    }
    for z in range(5, 14):
        for tolerance in TOLERANCES:
            assert tuiles(sortie, z, tolerance), (z, tolerance)


def test_the_dense_zoom_10_tile_comes_first_with_its_communes_and_geojson_bytes(
    peuplee, sortie
):
    for tolerance, decimales in TOLERANCES.items():
        lignes = tuiles(sortie, Z, tolerance)
        premiere = lignes[0]
        assert (premiere["x"], premiere["y"]) == DENSE
        assert premiere["objets"] == 3
        # Squares are left whole by every tolerance: the bytes are their
        # GeoJSON at the decimals of the tolerance.
        attendu = sum(
            len(
                valeur_sql(
                    peuplee,
                    "SELECT ST_AsGeoJSON(ST_GeomFromText(%s, 4326), %s)",
                    wkt,
                    decimales,
                ).encode()
            )
            for wkt in DANS_LA_DENSE.values()
        )
        assert premiere["octets"] == attendu, tolerance
    # More decimals weigh more.
    assert (
        tuiles(sortie, Z, Decimal("0.01"))[0]["octets"]
        < tuiles(sortie, Z, Decimal("0.0005"))[0]["octets"]
    )


def test_a_coarser_tolerance_lightens_a_detailed_contour(sortie):
    def zig(tolerance):
        return next(
            t for t in tuiles(sortie, Z, tolerance) if (t["x"], t["y"]) == ZIGZAG
        )

    assert zig(Decimal("0.01"))["objets"] == 1
    assert zig(Decimal("0.01"))["octets"] < zig(Decimal("0.002"))["octets"]


def test_paris_lyon_marseille_counts_its_arrondissements_never_the_commune_too(sortie):
    for z in range(Z, 14):
        plm = [t for t in tuiles(sortie, z, Decimal("0.01")) if t["objets"] == 3]
        # Only the dense tile holds three objects at zoom 10; the PLM tile two.
        assert all((t["x"], t["y"]) != PLM for t in plm)
    plm10 = next(
        t for t in tuiles(sortie, Z, Decimal("0.01")) if (t["x"], t["y"]) == PLM
    )
    assert plm10["objets"] == 2


def test_departement_zooms_5_to_9_read_departements(sortie):
    for z in range(5, Z):
        for tolerance in TOLERANCES:
            assert max(t["objets"] for t in tuiles(sortie, z, tolerance)) <= len(
                DEPARTEMENTS
            )
    # The departements lie apart: a zoom-9 tile touches one, where the zoom-9
    # tile around the dense and zigzag tiles holds four communes.
    for tolerance in TOLERANCES:
        assert {t["objets"] for t in tuiles(sortie, Z - 1, tolerance)} == {1}


def test_the_densest_zoom_10_view_counts_communes_and_vertices_per_tolerance(
    peuplee, sortie
):
    vues = {Decimal(c[2]): c for c in famille(sortie, "VUE")}
    assert set(vues) == set(TOLERANCES)
    assert all(c[1] == str(Z) for c in vues.values())
    # The three squares of the dense tile and the zigzag of its neighbour.
    assert {int(c[3]) for c in vues.values()} == {4}
    tous = sum(
        valeur_sql(peuplee, "SELECT ST_NPoints(ST_GeomFromText(%s, 4326))", wkt)
        for code, wkt in COMMUNES.items()
        if code in {"85001", "85002", "85003", "85004"}
    )
    assert int(vues[Decimal("0.0002")][4]) == tous
    assert int(vues[Decimal("0.01")][4]) < tous
    # The window is given in degrees, west, south, east, north.
    ouest, sud, est, nord = (float(v) for v in vues[Decimal("0.01")][5:9])
    assert ouest < est and sud < nord


def test_the_image_reads_the_metropolitan_referential_in_lambert_93(sortie):
    images = {int(c[1]): c for c in famille(sortie, "IMAGE")}
    assert set(images) == {200, 400, 800}
    for c in images.values():
        assert int(c[3]) == len(REFERENTIEL_METROPOLE)
    # The teeth of the zigzag commune hold at 200 m and fall at 800 m.
    assert int(images[800][2]) < int(images[200][2])


def test_the_image_never_carries_overseas(peuplee, sortie):
    with psycopg.connect(peuplee) as conn:
        conn.execute("DELETE FROM geo_communes WHERE code = '97101'")
        conn.commit()
        try:
            sans = jouer(peuplee)
        finally:
            conn.execute(
                "INSERT INTO geo_communes (code, nom, departement_code, geometry) "
                "VALUES ('97101', 'Commune 97101', '971', ST_GeomFromText(%s, 4326))",
                (COMMUNES["97101"],),
            )
            conn.commit()
    assert famille(sans, "IMAGE") == famille(sortie, "IMAGE")


def test_values_without_contour_and_contours_without_value_are_listed_and_counted(
    sortie,
):
    orphelins = {tuple(c[1:]) for c in famille(sortie, "ORPHELIN_VALEUR")}
    assert orphelins == {
        ("85999", "demographie", "commune"),
        ("85998", "mutations_grain", "commune"),
        ("98799", "diagnostics_dpe", "commune"),
        ("987", "diagnostics_dpe", "departement"),
    }
    sans_valeur = {tuple(c[1:]) for c in famille(sortie, "CONTOUR_SANS_VALEUR")}
    # 75056 has no value either, but its arrondissements replace it.
    assert sans_valeur == {("44001", "commune"), ("44", "departement")}

    comptes = {tuple(c[1:4]): int(c[4]) for c in famille(sortie, "COMPTE")}
    assert comptes == {
        ("ORPHELIN_VALEUR", "commune", "demographie"): 1,
        ("ORPHELIN_VALEUR", "commune", "mutations_grain"): 1,
        ("ORPHELIN_VALEUR", "commune", "diagnostics_dpe"): 1,
        ("ORPHELIN_VALEUR", "departement", "demographie"): 0,
        ("ORPHELIN_VALEUR", "departement", "mutations_grain"): 0,
        ("ORPHELIN_VALEUR", "departement", "diagnostics_dpe"): 1,
        ("CONTOUR_SANS_VALEUR", "commune", "toutes"): 1,
        ("CONTOUR_SANS_VALEUR", "departement", "toutes"): 1,
        ("CONTOUR", "commune", "referentiel"): 8,
        ("CONTOUR", "departement", "referentiel"): 4,
    }


def test_the_file_sets_a_timeout_then_reads_with_one_select_naming_no_territory():
    texte = ENONCE.read_text(encoding="utf-8")
    corps = "\n".join(ligne.split("--")[0] for ligne in texte.splitlines()).strip()
    # A statement ends a line with ';' (the lines it prints carry ';' inside).
    enonces = [e.strip() for e in re.split(r";[ \t]*$", corps, flags=re.M) if e.strip()]

    assert len(enonces) == 2 and corps.endswith(";")
    assert re.fullmatch(r"SET statement_timeout = \d+", enonces[0])
    assert re.match(r"WITH\b", enonces[1])
    assert not re.search(
        r"\b(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|TRUNCATE|COPY|SET)\b", enonces[1]
    )
    assert "ST_TileEnvelope" in corps
    # No departement, commune or coordinate written in the file, comments included.
    assert not re.search(r"'[0-9][0-9AB]", texte)
    assert not re.search(r"\b[0-9]{1,3}\.[0-9]{3,}\b", texte)
    json.dumps(enonces)  # plain text, nothing binary
