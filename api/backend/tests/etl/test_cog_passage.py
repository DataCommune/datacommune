"""04.11-13: the passage of the INSEE codes, read and resolved without a database.

The file of the events on the communes of the Code officiel géographique
(``v_mvt_commune_<millesime>.csv``) is read with its exact header and its closed
lists of values; ``resolve_passages`` follows each code of a commune to the
commune of the millesime it became (D-23). Every code here is synthetic: no
real commune, no real name.
"""

from __future__ import annotations

from datetime import date
from itertools import pairwise
from pathlib import Path

import pytest

from app.etl_cog import config
from app.etl_cog.passage import (
    Evenement,
    FichierCogInvalideError,
    lire_fichier,
    resolve_passages,
)

pytestmark = pytest.mark.unit

ENTETE = ",".join(config.EXPECTED_COLUMNS)


def ligne(
    mod: str,
    jour: str,
    av: str,
    ap: str,
    *,
    typecom_av: str = "COM",
    typecom_ap: str = "COM",
    libelle_av: str | None = None,
    libelle_ap: str | None = None,
) -> str:
    """One line of the file, in the order of its header."""
    libelle_av = libelle_av or f"Lieu {av}"
    libelle_ap = libelle_ap or f"Lieu {ap}"
    return ",".join(
        [
            mod,
            jour,
            typecom_av,
            av,
            "0",
            libelle_av.upper(),
            libelle_av,
            libelle_av,
            typecom_ap,
            ap,
            "0",
            libelle_ap.upper(),
            libelle_ap,
            libelle_ap,
        ]
    )


def fichier(tmp_path: Path, *lignes: str, entete: str = ENTETE) -> Path:
    chemin = tmp_path / "v_mvt_commune.csv"
    chemin.write_text("\n".join([entete, *lignes]) + "\n", encoding="utf-8")
    return chemin


def resolutions(tmp_path: Path, *lignes: str) -> dict[str, tuple]:
    """code_ancien -> (code_actuel, chemin, motif) of the file of *lignes*."""
    return {
        r.code_ancien: (r.code_actuel, r.chemin, r.motif)
        for r in resolve_passages(lire_fichier(fichier(tmp_path, *lignes)))
    }


# --- Task 1: a simple merger, the header ------------------------------------------


def test_a_simple_merger_reaches_the_commune_it_joined(tmp_path):
    chemin = fichier(
        tmp_path,
        ligne("31", "2024-01-01", "44901", "44001", libelle_av="Ancienne A"),
        ligne("31", "2024-01-01", "44001", "44001"),
    )
    lues = {r.code_ancien: r for r in resolve_passages(lire_fichier(chemin))}

    assert {code: (r.code_actuel, r.chemin, r.motif) for code, r in lues.items()} == {
        "44901": ("44001", ("44001",), None),
        "44001": ("44001", (), None),
    }
    assert lues["44901"].nom_ancien == "Ancienne A"
    assert lues["44901"].date_evenement == date(2024, 1, 1)
    # A code still current has no exit: neither a name of before nor a date.
    assert (lues["44001"].nom_ancien, lues["44001"].date_evenement) == (None, None)


@pytest.mark.parametrize(
    "entete",
    [
        # A column missing, one more, two exchanged.
        ",".join(config.EXPECTED_COLUMNS[:-1]),
        ",".join([*config.EXPECTED_COLUMNS, "EXTRA"]),
        ",".join(
            [
                config.EXPECTED_COLUMNS[1],
                config.EXPECTED_COLUMNS[0],
                *config.EXPECTED_COLUMNS[2:],
            ]
        ),
    ],
)
def test_another_header_is_refused_before_any_line(tmp_path, entete):
    chemin = fichier(
        tmp_path, ligne("31", "2024-01-01", "44901", "44001"), entete=entete
    )
    with pytest.raises(FichierCogInvalideError, match="en-tête"):
        lire_fichier(chemin)


def test_an_event_is_hashable_and_kept_whole():
    evenement = Evenement(
        mod="31",
        date_eff=date(2024, 1, 1),
        typecom_av="COM",
        com_av="44901",
        libelle_av="Ancienne A",
        typecom_ap="COM",
        com_ap="44001",
        libelle_ap="Lieu 44001",
    )
    assert len({evenement, evenement}) == 1


# --- Task 2: every rule of the resolver --------------------------------------------

SCISSION = config.SCISSION
SANS_PASSAGE = config.SANS_PASSAGE


def _commune_nouvelle(jour: str, chef_lieu: str, *deleguees: str) -> list[str]:
    """MOD 32: each former commune goes to the chef-lieu and stays a COMD."""
    lignes = []
    for code in (chef_lieu, *deleguees):
        lignes.append(ligne("32", jour, code, chef_lieu))
        lignes.append(ligne("32", jour, code, code, typecom_ap="COMD"))
    return lignes


def test_a_new_commune_its_delegated_commune_of_the_same_code_is_never_the_target(
    tmp_path,
):
    lus = resolutions(tmp_path, *_commune_nouvelle("2019-01-01", "44010", "44911"))

    assert lus["44911"] == ("44010", ("44010",), None)
    # The chef-lieu keeps its code: still current.
    assert lus["44010"] == ("44010", (), None)


def test_a_chain_of_two_mergers_reaches_the_last_commune(tmp_path):
    lus = resolutions(
        tmp_path,
        ligne("31", "2016-01-01", "44921", "44922"),
        ligne("31", "2016-01-01", "44922", "44922"),
        *_commune_nouvelle("2019-01-01", "44020", "44922"),
    )

    assert lus["44921"] == ("44020", ("44922", "44020"), None)
    assert lus["44922"] == ("44020", ("44020",), None)


def test_a_change_of_code_after_a_new_commune_keeps_the_reattributed_code(tmp_path):
    """MOD 50: the chef-lieu moves, the new commune takes the code of a former
    commune. That code, given again, is current; the other one follows it."""
    lus = resolutions(
        tmp_path,
        *_commune_nouvelle("2017-01-01", "44930", "44931", "44932"),
        ligne("50", "2020-01-01", "44930", "44931"),
    )

    assert lus["44931"] == ("44931", (), None)
    assert lus["44930"] == ("44931", ("44931",), None)
    assert lus["44932"] == ("44931", ("44930", "44931"), None)


def test_a_delegated_commune_created_later_keeps_the_commune_and_its_former_codes(
    tmp_path,
):
    """MOD 72 (millesime 2026): a commune creates a delegated commune of its own
    code. It stays the same commune: no code moves, nothing is split."""
    lus = resolutions(
        tmp_path,
        *_commune_nouvelle("2017-01-01", "44960", "44961", "44962"),
        ligne("72", "2026-01-01", "44960", "44960", typecom_ap="COMD"),
    )

    assert lus["44960"] == ("44960", (), None)
    assert lus["44961"] == ("44960", ("44960",), None)
    assert lus["44962"] == ("44960", ("44960",), None)


def _cote_vide(cellules: str, cote: str) -> str:
    """*cellules* with its side before (``av``) or after (``ap``) left empty."""
    valeurs = cellules.split(",")
    debut = 2 if cote == "av" else 8
    valeurs[debut : debut + 6] = [""] * 6
    return ",".join(valeurs)


def test_a_creation_from_nothing_and_a_suppression_to_nothing_are_read(tmp_path):
    """MOD 20 without a side before (communes created with a departement), MOD 30
    without a side after (a commune that left the list of communes): the
    file of the INSEE leaves that side empty."""
    lus = resolutions(
        tmp_path,
        _cote_vide(ligne("20", "2011-03-31", "44970", "44971"), "av"),
        _cote_vide(ligne("30", "2007-02-23", "44972", "44973"), "ap"),
    )

    assert lus["44971"] == ("44971", (), None)
    # Gone to no commune: none is guessed.
    assert lus["44972"] == (None, (), SANS_PASSAGE)


@pytest.mark.parametrize(
    ("mod", "cote"), [("31", "ap"), ("32", "av"), ("20", "ap"), ("30", "av")]
)
def test_an_empty_side_is_refused_for_any_other_event(tmp_path, mod, cote):
    chemin = fichier(
        tmp_path, _cote_vide(ligne(mod, "2016-01-01", "44974", "44975"), cote)
    )

    with pytest.raises(FichierCogInvalideError):
        lire_fichier(chemin)


def test_a_change_of_departement_is_followed_wherever_it_goes(tmp_path):
    # MOD 41 to a code the referential may not draw: the view decides that.
    lus = resolutions(tmp_path, ligne("41", "2022-01-01", "44941", "85941"))

    assert lus["44941"] == ("85941", ("85941",), None)
    assert lus["85941"] == ("85941", (), None)


def test_a_merger_association_then_a_simple_merger(tmp_path):
    lus = resolutions(
        tmp_path,
        ligne("33", "1973-01-01", "44951", "44951", typecom_ap="COMA"),
        ligne("33", "1973-01-01", "44951", "44050"),
        ligne("33", "1973-01-01", "44050", "44050"),
        # The associated commune merges for good: a COMA line, never a group.
        ligne("34", "2000-01-01", "44951", "44050", typecom_av="COMA"),
    )

    assert lus["44951"] == ("44050", ("44050",), None)
    assert lus["44050"] == ("44050", (), None)


def test_a_restoration_on_the_chain_shares_nothing_out(tmp_path):
    lus = resolutions(
        tmp_path,
        ligne("31", "2016-01-01", "44961", "44060"),
        ligne("31", "2016-01-01", "44962", "44060"),
        ligne("31", "2016-01-01", "44060", "44060"),
        # 2020: 44962 is restored out of 44060.
        ligne("21", "2020-01-01", "44060", "44962"),
        ligne("21", "2020-01-01", "44060", "44060"),
    )

    assert lus["44961"] == (None, ("44060",), SCISSION)
    # Given again after its last exit: current.
    assert lus["44962"] == ("44962", (), None)
    assert lus["44060"] == ("44060", (), None)


def test_a_creation_from_parts_on_the_chain_shares_nothing_out(tmp_path):
    lus = resolutions(
        tmp_path,
        ligne("31", "2015-01-01", "44972", "44070"),
        ligne("31", "2015-01-01", "44070", "44070"),
        ligne("20", "2021-01-01", "44070", "44971"),
        ligne("20", "2021-01-01", "44070", "44070"),
    )

    assert lus["44972"] == (None, ("44070",), SCISSION)
    assert lus["44971"] == ("44971", (), None)
    assert lus["44070"] == ("44070", (), None)


def test_a_suppression_into_two_communes_shares_nothing_out(tmp_path):
    lus = resolutions(
        tmp_path,
        ligne("30", "2018-01-01", "44981", "44080"),
        ligne("30", "2018-01-01", "44981", "44081"),
    )

    assert lus["44981"] == (None, (), SCISSION)
    assert lus["44080"] == ("44080", (), None)


def test_a_restoration_of_a_delegated_commune_touching_the_code_stops_it(tmp_path):
    lus = resolutions(
        tmp_path,
        *_commune_nouvelle("2017-01-01", "44090", "44991"),
        # MOD 71 names 44090, even towards a delegated commune: prudent (rule 7).
        ligne("71", "2022-01-01", "44090", "44993", typecom_ap="COMD"),
        ligne("71", "2022-01-01", "44090", "44090"),
    )

    assert lus["44991"] == (None, ("44090",), SCISSION)
    # 44090 keeps its code through the event: still current.
    assert lus["44090"] == ("44090", (), None)


def test_an_event_before_the_arrival_never_stops_the_chain(tmp_path):
    # 44060 was split in 2020; 44964 joins it in 2024: nothing to share.
    lus = resolutions(
        tmp_path,
        ligne("21", "2020-01-01", "44060", "44962"),
        ligne("21", "2020-01-01", "44060", "44060"),
        ligne("31", "2024-01-01", "44964", "44060"),
        ligne("31", "2024-01-01", "44060", "44060"),
    )

    assert lus["44964"] == ("44060", ("44060",), None)


def test_a_change_of_name_only_keeps_the_code_current(tmp_path):
    lus = resolutions(tmp_path, ligne("10", "2021-01-01", "44100", "44100"))

    assert lus["44100"] == ("44100", (), None)


def test_a_loop_of_one_date_is_never_resolved(tmp_path):
    lus = resolutions(
        tmp_path,
        ligne("31", "2019-01-01", "44110", "44111"),
        ligne("31", "2019-01-01", "44111", "44110"),
    )

    assert lus["44110"][0] is None
    assert lus["44110"][2] == SANS_PASSAGE
    assert lus["44111"][0] is None
    assert lus["44111"][2] == SANS_PASSAGE


def test_a_chain_longer_than_the_bound_is_never_resolved(tmp_path):
    codes = [f"44{200 + index:03d}" for index in range(config.MAX_PAS + 2)]
    lignes = [
        ligne("31", f"{1950 + index}-01-01", avant, apres)
        for index, (avant, apres) in enumerate(pairwise(codes))
    ]

    lus = resolutions(tmp_path, *lignes)

    assert lus[codes[0]][0] is None
    assert lus[codes[0]][2] == SANS_PASSAGE
    # A shorter chain of the same file still ends.
    assert lus[codes[-3]] == (codes[-1], tuple(codes[-2:]), None)


def test_the_order_and_the_duplicates_of_the_lines_change_nothing(tmp_path):
    lignes = [
        ligne("31", "2016-01-01", "44921", "44922"),
        ligne("31", "2016-01-01", "44922", "44922"),
        *_commune_nouvelle("2019-01-01", "44020", "44922"),
        ligne("21", "2020-01-01", "44060", "44962"),
    ]
    attendu = resolutions(tmp_path, *lignes)

    melangees = [*reversed(lignes), lignes[0], lignes[3]]
    assert resolutions(tmp_path, *melangees) == attendu


# --- Task 2: a file outside the closed lists is refused whole ----------------------


@pytest.mark.parametrize(
    ("ligne_refusee", "motif"),
    [
        (ligne("99", "2024-01-01", "44901", "44001"), "MOD"),
        (ligne("31", "2024-01-01", "44901", "44001", typecom_av="XYZ"), "TYPECOM"),
        (ligne("31", "2024-01-01", "44901", "44001", typecom_ap="ARR"), "TYPECOM"),
        (ligne("31", "2024/01/01", "44901", "44001"), "DATE_EFF"),
        (ligne("31", "2026-01-02", "44901", "44001"), "DATE_EFF"),
        (ligne("31", "2024-01-01", "4490", "44001"), "COM_AV"),
        (ligne("31", "2024-01-01", "44901", "2C001"), "COM_AP"),
        ("31,2024-01-01,COM,44901", "colonnes"),
    ],
)
def test_a_value_outside_the_closed_lists_refuses_the_file(
    tmp_path, ligne_refusee, motif
):
    chemin = fichier(
        tmp_path,
        ligne("31", "2024-01-01", "44902", "44001"),
        ligne_refusee,
    )
    with pytest.raises(FichierCogInvalideError, match=motif):
        lire_fichier(chemin)


def test_corsica_codes_and_the_date_of_the_millesime_are_read(tmp_path):
    jour = config.DATE_MILLESIME.isoformat()
    lus = resolutions(tmp_path, ligne("31", jour, "2A901", "2B001"))

    assert lus["2A901"] == ("2B001", ("2B001",), None)


def test_the_floor_of_the_pipeline_is_the_floor_of_the_configuration():
    from app.etl_cog.pipeline import CogPassagePipeline

    assert CogPassagePipeline().min_staging_rows == config.MIN_CODES
    assert config.MIN_CODES > 0


# --- Task 2: the download, its new attempts, its 404 -------------------------------

FICHIER_SERVI = (ENTETE + "\n" + ligne("31", "2024-01-01", "44901", "44001")).encode()


@pytest.fixture
def telechargement(monkeypatch, tmp_path):
    """The pipeline downloading into *tmp_path*, its waits removed."""
    from tenacity import wait_none

    from app.config import settings
    from app.etl_cog import pipeline as module

    monkeypatch.setattr(settings, "etl_temp_dir", str(tmp_path))
    monkeypatch.setattr(module, "ATTENTE", wait_none())
    return module.CogPassagePipeline()


def test_a_503_then_a_200_is_downloaded_after_a_new_attempt(telechargement):
    import httpx
    import respx

    with respx.mock(assert_all_called=True) as producteur:
        route = producteur.get(config.DOWNLOAD_URL).mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(200, content=FICHIER_SERVI),
            ]
        )
        (chemin,) = telechargement.download()

    assert route.call_count == 2
    assert chemin.read_bytes() == FICHIER_SERVI


def test_503_until_the_last_attempt_fails_without_any_file(telechargement):
    import httpx
    import respx

    with respx.mock(assert_all_called=True) as producteur:
        route = producteur.get(config.DOWNLOAD_URL).mock(
            return_value=httpx.Response(503)
        )
        with pytest.raises(httpx.HTTPStatusError):
            telechargement.download()

    assert route.call_count == config.MAX_RETRIES


def test_a_404_is_the_url_of_the_millesime_moved_never_another_url(telechargement):
    import httpx
    import respx

    from app.etl_cog.pipeline import UrlDuMillesimeIntrouvableError

    # Any other URL would reach respx unmatched and fail the test.
    with respx.mock(assert_all_called=True) as producteur:
        route = producteur.get(config.DOWNLOAD_URL).mock(
            return_value=httpx.Response(404)
        )
        with pytest.raises(UrlDuMillesimeIntrouvableError, match="millésime"):
            telechargement.download()

    assert route.call_count == 1


# --- Task 3: the command line of the cross-check ----------------------------------


def test_the_command_line_writes_one_sorted_line_per_code(tmp_path, capsys):
    from app.etl_cog.passage import main

    chemin = fichier(
        tmp_path,
        ligne("31", "2016-01-01", "44921", "44922"),
        ligne("31", "2016-01-01", "44922", "44922"),
        ligne("31", "2019-01-01", "44922", "44020"),
        ligne("30", "2018-01-01", "44981", "44080"),
        ligne("30", "2018-01-01", "44981", "44081"),
    )

    assert main([str(chemin)]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "44020|44020||",
        "44080|44080||",
        "44081|44081||",
        "44921|44020|44922,44020|",
        "44922|44020|44020|",
        "44981|||scission_ou_retablissement",
    ]


def test_the_command_line_refuses_the_file_the_pipeline_refuses(tmp_path, capsys):
    from app.etl_cog.passage import main

    chemin = fichier(tmp_path, ligne("99", "2024-01-01", "44901", "44001"))

    assert main([str(chemin)]) == 2
    sortie = capsys.readouterr()
    assert sortie.out == ""
    assert "fichier refusé" in sortie.err
    assert "MOD" in sortie.err
