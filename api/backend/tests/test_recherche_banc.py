"""The search bench (plan 04.14-07): 126 sentences written blind, replayed on every run.

What the page would execute for each sentence is judged against its acceptable
readings (``tests/recherche_banc.py``). The thresholds are ratchets, measured on
the first green run after plan 04.14-06 (before it: 64 exact, 17 wrong) and
written without margin: a reader may do better, never worse. A threshold is only
loosened by a commit that says so.
"""

from collections import Counter

import pytest

from app.recherche.analyse import Analyseur
from tests.recherche_banc import (
    charger_banc,
    expliquer,
    referentiel_de_test,
    verdicts,
)

pytestmark = pytest.mark.unit

BANC = charger_banc()
REGLES = Analyseur(referentiel_de_test()).analyser

# Rules analyser, measured on 2026-12-02 (integration of plans 04.14-06 and 07):
# 72 exact, 13 wrong, 1 invented threshold, 16 wrong sort or link, 23 incomplete
# and said, 1 silent.
REGLES_EXACT_MIN = 72
REGLES_FAUX_MAX = 13

# Families fixed by plan 04.14-06, by bench id.
# A negation read the wrong way round applied the opposite filter.
NEGATIONS = (32, 33, 35, 104, 105)
# A sort read then lost on its way to the URL (« pas cher », « loyer au m2 »).
ORDRE = (22, 33, 66, 74, 119)


@pytest.fixture(scope="module")
def jugees():
    return verdicts(REGLES, BANC)


def test_the_bench_is_the_one_of_the_cadrage():
    assert len(BANC) == 126
    assert len({p["id"] for p in BANC}) == 126
    assert all(p["lectures"] for p in BANC)


def test_the_rules_apply_no_more_wrong_filters_than_measured(jugees):
    fausses = [i for i, (v, _) in jugees.items() if v == "faux"]
    assert len(fausses) <= REGLES_FAUX_MAX, (
        f"{len(fausses)} sentences apply a wrong filter (at most {REGLES_FAUX_MAX}):\n"
        + expliquer(BANC, jugees, fausses)
    )


def test_the_rules_read_at_least_as_many_sentences_exactly_as_measured(jugees):
    exactes = [i for i, (v, _) in jugees.items() if v == "exact"]
    if len(exactes) < REGLES_EXACT_MIN:
        autres = [i for i in jugees if i not in exactes]
        pytest.fail(
            f"{len(exactes)} exact readings (at least {REGLES_EXACT_MIN}); "
            "the others:\n" + expliquer(BANC, jugees, autres)
        )


def test_a_negation_is_never_read_the_wrong_way_round(jugees):
    fausses = [i for i in NEGATIONS if jugees[i][0] == "faux"]
    assert not fausses, expliquer(BANC, jugees, fausses)


def test_a_sort_read_reaches_the_url(jugees):
    par_id = {p["id"]: p for p in BANC}
    perdues = []
    for i in ORDRE:
        attendu = {t for t in par_id[i]["lectures"][0]["canon"] if t.startswith("tri=")}
        if not attendu <= set(jugees[i][1].canon):
            perdues.append(i)
    assert not perdues, expliquer(BANC, jugees, perdues)


# --- The hybrid reader of the route, the model replayed (plan 04.14-09) -------------
# The real closed-schema outputs of Claude Haiku 5.5 on the bench (2026-12-02, first
# pass) answer through a simulated provider; the whole path of the route runs: the
# rules first, the model when they do not read the whole sentence, its output through
# the whitelist and the value checks. Measured on the first green run, 2026-12-02:
# - the model alone (every sentence through lecture_depuis_sortie): 122 exact, 2 wrong
#   (34: « zone tendue » read as ABC zones; 107: a double negation). The cadrage
#   scored the same outputs 119 and 2: a commune named alone is now said, as the rules
#   say it, which makes 1, 4 and 17 exact;
# - the hybrid of the route (the rules when they read the whole sentence): 121 exact,
#   3 wrong, the model asked for 101 sentences out of 126. The third wrong one (14,
#   « DPE median B ou C » read as B) is a rules reading that claims to be whole.
MODELE_EXACT_MIN = 122
MODELE_FAUX_MAX = 2
HYBRIDE_EXACT_MIN = 121
HYBRIDE_FAUX_MAX = 3


@pytest.fixture
async def jugees_hybride(monkeypatch):
    import httpx2
    from pydantic import SecretStr
    from starlette.requests import Request

    from app.config import settings
    from app.recherche import garde_modele
    from app.recherche.modele import ClientModele
    from tests.recherche_banc import charger_lectures_modele, transport_rejoue

    par_id = {p["id"]: p["q"] for p in BANC}
    sorties = {par_id[i]: s for i, s in charger_lectures_modele().items()}
    client = ClientModele(
        "cle-factice-du-banc",
        "claude-haiku-5-5",
        4.0,
        httpx2.AsyncClient(transport=transport_rejoue(sorties)),
    )
    monkeypatch.setattr(settings, "recherche_modele_actif", True)
    monkeypatch.setattr(settings, "recherche_modele_cle", SecretStr("cle-factice"))
    monkeypatch.setattr(settings, "recherche_modele_quota_ip_jour", 10_000)
    monkeypatch.setattr(settings, "recherche_modele_budget_jour_usd", 100.0)
    monkeypatch.setattr(garde_modele, "_client", client)
    monkeypatch.setattr(garde_modele, "DISJONCTEUR", garde_modele.Disjoncteur())
    referentiel = referentiel_de_test()
    portee = {
        "type": "http",
        "method": "GET",
        "path": "/v1/communes/recherche/analyse",
        "headers": [],
        "query_string": b"",
        "client": ("192.0.2.77", 50000),
    }
    lectures, lecteurs = {}, Counter()
    for phrase in BANC:
        lecture, lecteur = await garde_modele.lire_phrase(
            phrase["q"], Request(portee), referentiel
        )
        lectures[phrase["q"]], lecteurs[lecteur] = lecture, lecteurs[lecteur] + 1
    return verdicts(lectures.__getitem__, BANC), lecteurs


def test_the_model_reading_alone_scores_as_measured():
    from app.recherche.lecture_modele import lecture_depuis_sortie
    from tests.recherche_banc import charger_lectures_modele

    referentiel = referentiel_de_test()
    sorties = charger_lectures_modele()
    par_phrase = {p["q"]: sorties[p["id"]] for p in BANC}
    jugees = verdicts(
        lambda q: lecture_depuis_sortie(par_phrase[q], q, referentiel), BANC
    )
    fausses = [i for i, (v, _) in jugees.items() if v == "faux"]
    exactes = [i for i, (v, _) in jugees.items() if v == "exact"]
    assert len(fausses) <= MODELE_FAUX_MAX, expliquer(BANC, jugees, fausses)
    assert len(exactes) >= MODELE_EXACT_MIN, expliquer(
        BANC, jugees, [i for i in jugees if i not in exactes]
    )


async def test_the_hybrid_reading_scores_as_measured(jugees_hybride):
    jugees, lecteurs = jugees_hybride
    assert lecteurs == {"modele": 101, "regles": 25}
    fausses = [i for i, (v, _) in jugees.items() if v == "faux"]
    exactes = [i for i, (v, _) in jugees.items() if v == "exact"]
    assert len(fausses) <= HYBRIDE_FAUX_MAX, expliquer(BANC, jugees, fausses)
    assert len(exactes) >= HYBRIDE_EXACT_MIN, expliquer(
        BANC, jugees, [i for i in jugees if i not in exactes]
    )


@pytest.mark.parametrize(
    ("environnement", "arguments", "motif"),
    [
        ({"CI": "1", "RECHERCHE_MODELE_CLE": "x"}, [], "jamais en CI"),
        ({}, [], "RECHERCHE_MODELE_CLE absente"),
        ({"RECHERCHE_MODELE_CLE": "x"}, ["--budget", "5"], "budget"),
        ({"RECHERCHE_MODELE_CLE": "x"}, ["--sorties", "."], "hors du dépôt"),
    ],
    ids=["ci", "sans_cle", "budget", "sorties_dans_le_depot"],
)
def test_the_real_trial_refuses_to_run(
    monkeypatch, capsys, tmp_path, environnement, arguments, motif
):
    """The real trial never runs in CI, without a key, over 1 $ or into the repo."""
    from scripts import recherche_banc_essai

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("RECHERCHE_MODELE_CLE", raising=False)
    for nom, valeur in environnement.items():
        monkeypatch.setenv(nom, valeur)
    appele = []
    monkeypatch.setattr(
        recherche_banc_essai, "ClientModele", lambda *a, **k: appele.append(a)
    )
    defaut = ["--budget", "0.1", "--sorties", str(tmp_path)]
    assert recherche_banc_essai.main(defaut + arguments) == 2
    assert motif in capsys.readouterr().err
    assert appele == []
