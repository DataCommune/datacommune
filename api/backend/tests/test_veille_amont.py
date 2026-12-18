"""Upstream watch (scripts/veille_amont.py): simulated transport, real shapes.

Every producer answer below is a trimmed copy of what the producer returned
on 2026-11-29 (same keys, same value formats); only the fields the script
reads are kept. No network, no database.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from app.common.source_catalog import DATASET_CATALOG
from scripts import veille_amont as va

pytestmark = pytest.mark.unit

IMPORT = "2026-10-31T11:31:56.316249+00:00"

# data.gouv.fr API v2, GET /api/2/datasets/resources/<rid>/
RESOURCE_RNIC = {
    "dataset_id": "62da71c068871f4c54258c7c",
    "resource": {
        "id": "3ea8e2c3-0038-464a-b17e-cd5c91f65ce2",
        "title": "RNIC - Actualisation quotidienne",
        "last_modified": "2026-11-28T07:06:22.728000+00:00",
        "filesize": 413081274,
    },
}
# data.gouv.fr API v1, GET /api/1/datasets/<slug>/ (two of its resources)
DATASET_PM = {
    "title": "Fichiers des locaux et des parcelles des personnes morales",
    "last_update": "2021-03-25T09:31:57+00:00",
    "resources": [
        {
            "title": "fichiers des parcelles dpts 61 à 976 (situation 2026).zip",
            "last_modified": "2026-11-10T15:50:06+00:00",
            "filesize": None,
            "url": "https://data.economie.gouv.fr/api/v2/x/attachments/y",
        },
        {
            "title": "fichiers des parcelles situation 2025 dpts 01 à 56.zip",
            "last_modified": "2025-07-01T10:00:00+00:00",
            "filesize": None,
            "url": "https://data.economie.gouv.fr/api/v2/x/attachments/z",
        },
    ],
}
# data.gouv.fr API v1, GET /api/1/datasets/58c984b088ee386cdb1261f3/ (Insee
# COG; two of its resources, read on 2026-12-08)
DATASET_COG = {
    "slug": "code-officiel-geographique-1",
    "resources": [
        {
            "title": "Millésime 2026 : Liste des événements survenus aux communes, "
            "arrondissements municipaux, communes associées et communes déléguées "
            "depuis 1943",
            "url": "https://www.insee.fr/fr/statistiques/fichier/8740222/"
            "v_mvt_commune_2026.csv",
            "last_modified": "2026-02-24T14:15:18.781000+00:00",
            "filesize": None,
        },
        {
            "title": "Millésime 2025 : Liste des événements survenus aux communes, "
            "arrondissements municipaux, communes associées et communes déléguées "
            "depuis 1943",
            "url": "https://www.insee.fr/fr/statistiques/fichier/8377162/"
            "v_mvt_commune_2025.csv",
            "last_modified": "2025-03-04T14:27:57.573000+00:00",
            "filesize": None,
        },
    ],
}
# Géoplateforme, GET /telechargement/resource/BDTOPO?zone=D001&format=GPKG
ATOM_BDTOPO = """<?xml version='1.0' encoding='UTF-8' standalone='yes'?>
<feed xmlns="http://www.w3.org/2005/Atom">   <title>BD TOPO®</title>
<entry>     <title>BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D001_2025-12-15</title>
<updated>2026-01-07T14:59:00+01:00</updated>   </entry>
<entry>     <title>BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D001_2026-09-15</title>
<updated>2026-10-01T14:59:00+01:00</updated>   </entry>
<entry>     <title>BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D001_2026-06-15</title>
<updated>2026-07-09T14:59:00+01:00</updated>   </entry>
</feed>"""
# Insee Melodi, GET /melodi/catalog/all (one element of the array)
MELODI = [
    {
        "identifier": "DS_FILOSOFI_CC",
        "issued": "2026-05-01T14:31:06.000815005",
        "temporal": {
            "endPeriod": "2023-01-01T00:00:00",
            "startPeriod": "2023-01-01T00:00:00",
        },
    }
]
# ADEME data-fair, GET /data-fair/api/v1/datasets/dpe03existant
DATAFAIR_DPE = {
    "title": "DPE Logements existants (depuis juillet 2021)",
    "dataUpdatedAt": "2026-11-25T20:12:52.430Z",
    "count": 16091409,
}
# HEAD on an S3 object (Mérimée): RFC 1123 date and byte length
HEAD_MERIMEE = {
    "last-modified": "Thu, 26 Nov 2026 02:18:37 GMT",
    "content-length": "100222717",
}
# Public /v1/health (one dataset)
SANTE = {
    "statut": "ok",
    "datasets_status": [
        {
            "nom": "monuments",
            "fraicheur": "fresh",
            "derniere_maj": "2026-11-01T05:16:21.928489Z",
            "etat_pipeline": "sain",
        }
    ],
}


def _transport(routes: dict[str, httpx.Response]) -> httpx.MockTransport:
    """Answer by URL prefix; anything else is a 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        for prefix, response in routes.items():
            if str(request.url).startswith(prefix):
                return response
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _client(routes: dict[str, httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=_transport(routes))


def _sonde(dataset: str) -> va.Sonde:
    return next(s for s in va.SONDES if s.dataset == dataset)


def _row(dataset: str, files=(), label=None, started=IMPORT) -> dict:
    return {
        "dataset": dataset,
        "started_at": started,
        "total_duration_seconds": 13548.6,
        "source_period_label": label,
        "source_files": [{"name": n, "bytes": b} for n, b in files],
    }


def _run(sondes, servi, routes, sante=None):
    with _client(routes) as client:
        return va.veiller(client, servi, sante or {}, sondes)


def test_same_file_size_is_up_to_date_and_a_new_size_after_import_is_newer():
    sonde = _sonde("copropriete")
    url = sonde.url
    same = _row("copropriete", [("rnic.csv", 413081274)])
    old = _row("copropriete", [("rnic.csv", 412193163)])

    up = _run(
        (sonde,), {"copropriete": same}, {url: httpx.Response(200, json=RESOURCE_RNIC)}
    )
    late = _run(
        (sonde,), {"copropriete": old}, {url: httpx.Response(200, json=RESOURCE_RNIC)}
    )

    assert up[0]["verdict"] == "a_jour"
    assert late[0]["verdict"] == "plus_recente"
    assert late[0]["amont"] == {
        "edition": None,
        "date": "2026-11-28",
        "taille": 413081274,
    }
    assert "resource.last_modified" in late[0]["preuve"]


def test_dataset_titles_give_the_newest_situation_against_the_served_file_names():
    sonde = _sonde("foncier_pm")
    servi = {"foncier_pm": _row("foncier_pm", [("PM_25_NB_010.csv", 55389872)])}

    ligne = _run((sonde,), servi, {sonde.url: httpx.Response(200, json=DATASET_PM)})[0]

    assert ligne["servi"]["edition"] == "2025"
    assert ligne["amont"]["edition"] == "2026"
    assert ligne["verdict"] == "plus_recente"


def test_bdtopo_feed_edition_is_compared_with_the_edition_the_code_downloads():
    sonde = _sonde("batiments")
    servi = {"batiments": _row("batiments")}

    ligne = _run((sonde,), servi, {sonde.url: httpx.Response(200, text=ATOM_BDTOPO)})[0]

    # BDTOPO_EDITION follows the newest edition of the feed (2026-12-03).
    assert ligne["servi"]["edition"] == "2026-09-15"
    assert ligne["amont"]["edition"] == "2026-09-15"
    assert ligne["amont"]["date"] == "2026-10-01"
    assert ligne["verdict"] == "a_jour"
    assert ligne["reimport"] == "3 h 46"


def test_melodi_vintage_against_the_served_filosofi_file():
    sonde = _sonde("revenus")
    servi = {"revenus": _row("revenus", [("FILO2021_DEC_COM.csv", 48824855)])}

    ligne = _run((sonde,), servi, {sonde.url: httpx.Response(200, json=MELODI)})[0]

    assert (ligne["servi"]["edition"], ligne["amont"]["edition"]) == ("2021", "2023")
    assert ligne["verdict"] == "plus_recente"


def test_dates_only_when_nothing_else_is_comparable():
    sonde = _sonde("dpe")
    before = {"dpe": _row("dpe", started="2026-11-26T00:00:00+00:00")}
    after = {"dpe": _row("dpe", started="2026-10-30T19:48:58+00:00")}
    routes = {sonde.url: httpx.Response(200, json=DATAFAIR_DPE)}

    assert _run((sonde,), before, routes)[0]["verdict"] == "a_jour"
    late = _run((sonde,), after, routes)[0]
    assert late["verdict"] == "plus_recente"
    assert "count=16091409" in late["preuve"]


def test_without_snapshot_the_production_date_of_health_is_used():
    sonde = _sonde("monuments")
    sante = {"monuments": va._date("2026-11-01T05:16:21.928489Z")}
    routes = {sonde.url: httpx.Response(200, headers=HEAD_MERIMEE)}

    ligne = _run((sonde,), {}, routes, sante)[0]

    assert ligne["servi"]["importe"] == "2026-11-01"
    assert ligne["servi"]["taille"] is None
    assert ligne["verdict"] == "plus_recente"


def test_work_base_ahead_of_production_is_said():
    sonde = _sonde("monuments")
    servi = {
        "monuments": _row(
            "monuments",
            [("merimee.csv", 100222717)],
            started="2026-11-27T00:00:00+00:00",
        )
    }
    sante = {"monuments": va._date("2026-11-01T05:16:21Z")}
    routes = {sonde.url: httpx.Response(200, headers=HEAD_MERIMEE)}

    ligne = _run((sonde,), servi, routes, sante)[0]

    assert ligne["verdict"] == "a_jour"
    assert "production du 2026-11-01" in " ".join(ligne["notes"])


def test_a_failed_read_is_unknown_and_the_other_probes_still_run():
    panne, saine = _sonde("dpe"), _sonde("revenus")
    servi = {"revenus": _row("revenus", [("FILO2023_DEC_COM.csv", 1)])}
    routes = {
        panne.url: httpx.Response(503),
        saine.url: httpx.Response(200, json=MELODI),
    }

    lignes = _run((panne, saine), servi, routes)

    assert [ligne["verdict"] for ligne in lignes] == ["inconnu", "a_jour"]
    assert "HTTPStatusError" in lignes[0]["preuve"]


def test_a_served_dataset_without_probe_is_listed_not_hidden():
    lignes = _run((), {"sans_sonde": _row("sans_sonde", label="2026")}, {})

    assert lignes[0]["dataset"] == "sans_sonde"
    assert lignes[0]["verdict"] == "non_comparable"
    assert lignes[0]["preuve"] == "aucune sonde déclarée"


def test_dvf_watch_follows_the_annual_files_including_half_years():
    from app.etl_dvf.annual import ANNUAL_FILES

    sonde = _sonde("dvf")
    resources = [
        {"url": part.url, "last_modified": "2026-10-20T11:48:28+00:00"}
        for part in ANNUAL_FILES
    ]
    resources.append({"url": "https://example.org/doc.pdf", "last_modified": IMPORT})
    for day, expected in (("2026-10-19", "plus_recente"), ("2026-10-21", "a_jour")):
        rows = _run(
            (sonde,),
            {"dvf": _row("dvf", started=f"{day}T08:00:00+00:00")},
            {sonde.url: httpx.Response(200, json={"resources": resources})},
        )
        assert rows[0]["verdict"] == expected

    # A new half-year, even when the previous full year is unchanged.
    resources.append(
        {
            "url": "https://example.org/full-2027-s1.csv.gz",
            "last_modified": "2027-10-20T00:00:00+00:00",
        }
    )
    updated = _run(
        (sonde,),
        {"dvf": _row("dvf")},
        {sonde.url: httpx.Response(200, json={"resources": resources})},
    )
    assert updated[0]["verdict"] == "plus_recente"


def test_a_new_cog_millesime_is_seen_with_the_url_it_is_published_under():
    # The URL of a millesime has a page number the code cannot derive: the
    # watch says a new one is out and where (docs/PASSAGE-COG.md).
    from app.etl_cog import config as cog

    sonde = _sonde("cog_passage")
    servi = {"cog_passage": _row("cog_passage", [("v_mvt_commune.csv", 1)], "2026")}
    publie = json.loads(json.dumps(DATASET_COG))
    # Constructed: a 2027 resource as the 2026 one was published.
    publie["resources"].insert(
        0,
        {
            **publie["resources"][0],
            "title": "Millésime 2027 : Liste des événements",
            "url": "https://www.insee.fr/fr/statistiques/fichier/9999999/"
            "v_mvt_commune_2027.csv",
            "last_modified": "2027-02-25T14:00:00+00:00",
        },
    )

    a_jour = _run((sonde,), servi, {sonde.url: httpx.Response(200, json=DATASET_COG)})
    nouveau = _run((sonde,), servi, {sonde.url: httpx.Response(200, json=publie)})

    assert cog.DATAGOUV_DATASET_ID in sonde.url
    assert a_jour[0]["verdict"] == "a_jour"
    assert a_jour[0]["amont"]["edition"] == str(cog.MILLESIME)
    assert nouveau[0]["verdict"] == "plus_recente"
    assert nouveau[0]["amont"]["edition"] == "2027"
    assert "Millésime 2027" in nouveau[0]["preuve"]


def test_every_imported_catalogue_source_has_a_probe():
    # A source added to the catalogue without a probe would silently escape
    # the watch: aggregates and sources never imported are named here.
    sans_import = {"commune", "gares", "encadrement_loyers"}
    importees = {
        key
        for key, entry in DATASET_CATALOG.items()
        if entry.coverage_policy in ("instance", "national", "unknown")
    }

    assert importees - sans_import <= {s.dataset for s in va.SONDES}


def test_probes_read_the_etl_urls():
    from app.etl_copropriete import config as copropriete
    from app.etl_monuments import config as monuments

    assert copropriete.DOWNLOAD_URL.rsplit("/", 1)[-1] in _sonde("copropriete").url
    assert _sonde("monuments").url == monuments.MONUMENTS_CSV_URL


def test_main_writes_only_its_output_and_exits_1_when_a_source_is_behind(
    tmp_path, monkeypatch
):
    sonde = _sonde("monuments")
    monkeypatch.setattr(va, "SONDES", (sonde,))
    snap = tmp_path / "servi.json"
    snap.write_text(
        json.dumps([_row("monuments", [("merimee.csv", 100167145)])]), encoding="utf-8"
    )
    out = tmp_path / "etat.md"
    routes = {
        va.SANTE_URL: httpx.Response(200, json=SANTE),
        sonde.url: httpx.Response(200, headers=HEAD_MERIMEE),
    }

    code = va.main(
        ["--servi", str(snap), "--out", str(out)], transport=_transport(routes)
    )

    assert code == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["etat.md", "servi.json"]
    texte = out.read_text(encoding="utf-8")
    assert "| `monuments` |" in texte
    assert "édition plus récente disponible" in texte
    assert "100222717 o" in texte


def test_sql_is_read_only():
    sql = va.SQL_SERVI.upper()

    assert sql.startswith("BEGIN READ ONLY;")
    assert sql.rstrip().endswith("ROLLBACK;")
    for verbe in ("INSERT", "UPDATE", "DELETE", "ALTER", "DROP", "CREATE"):
        assert verbe not in sql


def test_verdict_prefers_labels_then_sizes_then_dates():
    late = datetime(2026, 12, 1, tzinfo=UTC)
    before = datetime(2026, 10, 1, tzinfo=UTC)

    assert (
        va.verdict(va.Amont(edition="2026_T2", taille=2), "2026_T2", 1, before)
        == "a_jour"
    )
    assert (
        va.verdict(va.Amont(taille=5, date=before), None, 4, late) == "non_comparable"
    )
    assert va.verdict(va.Amont(), None, None, late) == "non_comparable"
