"""Choice of the reader and guards of the model (plan 04.14-09).

The rules read first; the model reads only a sentence they do not fully
understand, when the instance turns it on with a key, the daily breaker is
closed and the visitor's quota is not spent. Every failure falls back on the
rules, status 200. The provider is a fake transport: no network, no key. No
log line, on any path, holds the sentence or the key.
"""

import itertools
import json
import logging

import httpx2
import pytest
from pydantic import SecretStr
from starlette.requests import Request

from app.config import settings
from app.database import get_db
from app.main import app
from app.recherche import garde_modele
from app.recherche import router as recherche_router
from app.recherche.garde_modele import Disjoncteur, lecture_par_modele, lire_phrase
from app.recherche.modele import ClientModele
from tests.recherche_banc import referentiel_de_test

pytestmark = pytest.mark.unit

REF = referentiel_de_test()
CLE = "cle-factice-de-test-0000"
# Read whole by the rules: the model is never asked.
ENTIERE = "maisons à moins de 2 500 €/m² en Loire-Atlantique"
# « calmes » is not served: the rules read part of it, the model may read it.
PARTIELLE = "communes calmes avec plus de 1777 habitants"
SORTIE = {
    "criteres": [
        {
            "texte": "plus de 1777 habitants",
            "indicateur": "population",
            "op": "gt",
            "valeur": 1777,
            "valeur_max": None,
            "classes": [],
        }
    ],
    "territoires": [],
    "rayon": None,
    "tri": None,
    "limite": None,
    "commune_seule": None,
    "non_servi": [{"texte": "calmes", "motif": "calme_securite"}],
    "a_preciser": [],
}
# 0.10 $ in, 0.50 $ out per million tokens: 1000 + 1000 tokens cost 0.0006 $.
USAGE = {"input_tokens": 1000, "output_tokens": 1000}
_adresses = (f"198.51.100.{n}" for n in itertools.count(1))


def message(texte: str, stop_reason: str = "end_turn") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": texte}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": USAGE,
        },
    )


class Fournisseur:
    def __init__(self):
        self.reponse: httpx2.Response | Exception = message(json.dumps(SORTIE))
        self.appels = 0

    def __call__(self, requete: httpx2.Request) -> httpx2.Response:
        self.appels += 1
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return self.reponse


@pytest.fixture
def fournisseur(monkeypatch):
    """The model on, with a key, a fresh breaker and a fake provider."""
    faux = Fournisseur()
    transport = httpx2.MockTransport(faux)
    client = ClientModele(
        CLE, "claude-haiku-5-5", 4.0, httpx2.AsyncClient(transport=transport)
    )
    monkeypatch.setattr(settings, "recherche_modele_actif", True)
    monkeypatch.setattr(settings, "recherche_modele_cle", SecretStr(CLE))
    monkeypatch.setattr(settings, "recherche_modele_budget_jour_usd", 1.0)
    monkeypatch.setattr(settings, "recherche_modele_quota_ip_jour", 30)
    monkeypatch.setattr(garde_modele, "_client", client)
    monkeypatch.setattr(garde_modele, "DISJONCTEUR", Disjoncteur())
    return faux


def requete(ip: str | None = None) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/v1/communes/recherche/analyse",
            "headers": [],
            "query_string": b"",
            "client": (ip or next(_adresses), 50000),
        }
    )


async def lire(phrase: str, ip: str | None = None):
    return await lire_phrase(phrase, requete(ip), REF)


def test_the_sentences_of_these_tests_are_what_they_claim():
    from app.recherche.analyse import Analyseur

    assert Analyseur(REF).analyser(ENTIERE).classe == "entier"
    assert Analyseur(REF).analyser(PARTIELLE).classe == "partiel"


async def test_a_sentence_the_rules_fully_read_never_reaches_the_model(fournisseur):
    lecture, lecteur = await lire(ENTIERE)
    assert lecteur == "regles"
    assert lecture.recherche().requete() == "f=prix_maison.lt.2500&dep=44"
    assert fournisseur.appels == 0


async def test_the_model_reads_what_the_rules_do_not(fournisseur):
    lecture, lecteur = await lire(PARTIELLE)
    assert lecteur == "modele"
    assert lecture.recherche().requete() == "f=population.gt.1777"
    assert fournisseur.appels == 1
    assert garde_modele.DISJONCTEUR.depense_usd == pytest.approx(0.0006)


@pytest.mark.parametrize("reglage", ["inactif", "sans_cle"])
async def test_off_or_keyless_the_rules_read(fournisseur, monkeypatch, reglage):
    if reglage == "inactif":
        monkeypatch.setattr(settings, "recherche_modele_actif", False)
    else:
        monkeypatch.setattr(settings, "recherche_modele_cle", SecretStr(""))
    monkeypatch.setattr(garde_modele, "_client", None)
    _, lecteur = await lire(PARTIELLE)
    assert lecteur == "regles"
    assert fournisseur.appels == 0
    assert lecture_par_modele() is False


@pytest.mark.parametrize(
    ("reponse", "facture"),
    [
        (httpx2.Response(500, json={"type": "error", "error": {}}), False),
        (httpx2.Response(529, json={"type": "error", "error": {}}), False),
        (httpx2.Response(429, json={"type": "error", "error": {}}), False),
        (httpx2.Response(401, json={"type": "error", "error": {}}), False),
        (httpx2.Response(400, json={"type": "error", "error": {}}), False),
        (httpx2.ReadTimeout("lent"), False),
        (httpx2.ConnectError("coupé"), False),
        (message("", stop_reason="refusal"), True),
        (message('{"crit', stop_reason="max_tokens"), True),
        (message("pas du JSON"), True),
    ],
    ids=lambda v: str(getattr(v, "status_code", v)),
)
async def test_any_failure_of_the_model_falls_back_on_the_rules(
    fournisseur, reponse, facture
):
    fournisseur.reponse = reponse
    lecture, lecteur = await lire(PARTIELLE)
    assert lecteur == "regles"
    assert lecture.classe == "partiel"
    assert fournisseur.appels == 1
    assert (garde_modele.DISJONCTEUR.depense_usd > 0) is facture


async def test_an_open_breaker_keeps_the_model_unasked(fournisseur, monkeypatch):
    monkeypatch.setattr(settings, "recherche_modele_budget_jour_usd", 0.001)
    assert (await lire(PARTIELLE))[1] == "modele"  # 0.0006 $ spent
    assert (await lire(PARTIELLE))[1] == "modele"  # 0.0012 $: open now
    assert (await lire(PARTIELLE))[1] == "regles"
    assert fournisseur.appels == 2


async def test_the_breaker_warns_at_each_share_once(fournisseur, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="app.recherche.garde_modele")
    monkeypatch.setattr(settings, "recherche_modele_budget_jour_usd", 0.001)
    for _ in range(3):
        await lire(PARTIELLE)
    paliers = [r.getMessage() for r in caplog.records if "budget" in r.getMessage()]
    assert [m.split()[1] for m in paliers] == [
        "palier=50%",
        "palier=80%",
        "palier=100%",
    ]


def test_the_breaker_starts_again_each_utc_day():
    disjoncteur = Disjoncteur()
    disjoncteur.ajouter(5.0, 1.0)
    assert disjoncteur.ouvert(1.0)
    disjoncteur.jour = "2000-01-01"
    assert not disjoncteur.ouvert(1.0)
    assert disjoncteur.depense_usd == 0


async def test_a_spent_quota_keeps_the_model_unasked(fournisseur, monkeypatch):
    monkeypatch.setattr(settings, "recherche_modele_quota_ip_jour", 2)
    ip = "192.0.2.200"
    assert [(await lire(PARTIELLE, ip))[1] for _ in range(3)] == [
        "modele",
        "modele",
        "regles",
    ]
    assert (await lire(PARTIELLE, "192.0.2.201"))[1] == "modele"
    assert fournisseur.appels == 3


async def test_two_addresses_of_one_ipv6_64_share_a_quota(fournisseur, monkeypatch):
    monkeypatch.setattr(settings, "recherche_modele_quota_ip_jour", 1)
    assert (await lire(PARTIELLE, "2001:db8:aa:bb::1"))[1] == "modele"
    assert (await lire(PARTIELLE, "2001:db8:aa:bb:ffff::2"))[1] == "regles"
    assert (await lire(PARTIELLE, "2001:db8:aa:cc::1"))[1] == "modele"


async def test_a_sentence_the_rules_read_spends_no_quota(fournisseur, monkeypatch):
    monkeypatch.setattr(settings, "recherche_modele_quota_ip_jour", 1)
    ip = "192.0.2.210"
    for _ in range(3):
        assert (await lire(ENTIERE, ip))[1] == "regles"
    assert (await lire(PARTIELLE, ip))[1] == "modele"


@pytest.fixture
def referentiel_de_la_route(monkeypatch):
    async def charger(_db):
        return REF

    async def session():
        yield object()

    monkeypatch.setattr(recherche_router, "referentiel_communes", charger)
    app.dependency_overrides[get_db] = session
    yield
    app.dependency_overrides.pop(get_db, None)


async def test_the_route_says_which_reader_read(
    client, referentiel_de_la_route, fournisseur
):
    url = "/v1/communes/recherche/analyse"
    lue = await client.get(url, params={"q": PARTIELLE})
    assert lue.status_code == 200, lue.text
    assert lue.json()["donnees"]["lecteur"] == "modele"
    assert lue.json()["donnees"]["requete"] == "f=population.gt.1777"

    entiere = await client.get(url, params={"q": ENTIERE})
    assert entiere.json()["donnees"]["lecteur"] == "regles"

    fournisseur.reponse = httpx2.Response(503, json={"type": "error", "error": {}})
    en_panne = await client.get(url, params={"q": PARTIELLE})
    assert en_panne.status_code == 200
    assert en_panne.json()["donnees"]["lecteur"] == "regles"


async def test_no_log_holds_the_sentence_or_the_key(
    client, referentiel_de_la_route, fournisseur, monkeypatch, caplog
):
    caplog.set_level(logging.DEBUG)
    url = "/v1/communes/recherche/analyse"
    reponses = [
        message(json.dumps(SORTIE)),
        httpx2.Response(500, json={"type": "error", "error": {"message": PARTIELLE}}),
        httpx2.Response(401, json={"type": "error", "error": {"message": CLE}}),
        message("", stop_reason="refusal"),
        httpx2.ReadTimeout(PARTIELLE),
    ]
    for reponse in reponses:
        fournisseur.reponse = reponse
        assert (await client.get(url, params={"q": PARTIELLE})).status_code == 200
    await client.get(url, params={"q": ENTIERE})
    monkeypatch.setattr(settings, "recherche_modele_budget_jour_usd", 0.0)
    await client.get(url, params={"q": PARTIELLE})
    monkeypatch.setattr(settings, "recherche_modele_budget_jour_usd", 1.0)
    monkeypatch.setattr(settings, "recherche_modele_quota_ip_jour", 0)
    await client.get(url, params={"q": PARTIELLE})

    issues = [
        r.getMessage().split()[1]
        for r in caplog.records
        if r.getMessage().startswith("recherche_lecture")
    ]
    assert issues == [
        "issue=modele",
        "issue=serveur",
        "issue=cle",
        "issue=refus",
        "issue=delai",
        "issue=disjoncteur",
        "issue=quota",
    ]
    # The test's own HTTP client (logger ``httpx``) logs the URL it sends, as a
    # visitor's browser would: it is the visitor's side, not the API's. (Whether it
    # logs depends on the level other tests leave it at; the seven journal lines
    # above prove the API's records are read.)
    api = [r for r in caplog.records if r.name != "httpx"]
    textes = "".join(f"{r.getMessage()} {r.args} {r.exc_text}" for r in api)
    for secret in (PARTIELLE, "calmes", "1777", "communes+calmes", ENTIERE, CLE):
        assert secret not in textes, secret


def test_the_instance_says_whether_the_model_may_read(monkeypatch):
    monkeypatch.setattr(settings, "recherche_modele_actif", True)
    monkeypatch.setattr(settings, "recherche_modele_cle", SecretStr(CLE))
    assert lecture_par_modele() is True
    monkeypatch.setattr(settings, "recherche_modele_cle", SecretStr(""))
    assert lecture_par_modele() is False
