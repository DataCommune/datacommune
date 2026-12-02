"""The client of the model (plan 04.14-08): its request, its failures, its silence.

Every test runs on a fake transport of the SDK's HTTP library: no network, no
key (a socket opened anywhere fails the test). Any failure becomes
``ModeleIndisponibleError`` with a closed reason, and neither the sentence nor
the key reaches an exception, a traceback or a log, even when the provider's
error body quotes the request.
"""

import json
import logging
import socket
import traceback

import httpx2
import pytest
from pydantic import SecretStr

from app.config import Settings, modele_sans_cle
from app.recherche.lecture_modele import RAISONS_MOTIF
from app.recherche.modele import (
    MAX_TOKENS,
    MOTIFS,
    SCHEMA,
    SYSTEME,
    ClientModele,
    ModeleIndisponibleError,
    cout_usd,
)

pytestmark = pytest.mark.unit

# Not shaped like a real provider key, so no secret scanner mistakes it for one.
CLE = "cle-factice-de-test-0000"
PHRASE = "maison moins de 1777 le m2 vers Plouzizi-sur-Test"
SORTIE = {
    "criteres": [
        {
            "texte": "moins de 1777",
            "indicateur": "prix_maison",
            "op": "lt",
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
    "non_servi": [],
    "a_preciser": [],
}
USAGE = {
    "input_tokens": 40,
    "output_tokens": 120,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 5091,
}


LOCAL = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def sans_reseau(monkeypatch):
    """Any connection or name lookup beyond the machine fails the test.

    The event loop's own socket pair (loopback, on Windows) stays allowed.
    """
    connecter = socket.socket.connect
    resoudre = socket.getaddrinfo

    def connect(self, adresse):
        if not (isinstance(adresse, tuple) and adresse[0] in LOCAL):
            raise AssertionError(f"a network connection was opened: {adresse!r}")
        return connecter(self, adresse)

    def getaddrinfo(hote, *args, **kwargs):
        if hote not in LOCAL:
            raise AssertionError(f"a name was looked up: {hote!r}")
        return resoudre(hote, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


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


def erreur(statut: int) -> httpx2.Response:
    """A provider error whose body quotes the request: sentence and key."""
    return httpx2.Response(
        statut,
        json={
            "type": "error",
            "error": {
                "type": "invalid_request_error",
                "message": f"refused request for {PHRASE!r} with key {CLE}",
            },
        },
    )


class Fournisseur:
    """A fake provider: records each request, answers with *reponse*."""

    def __init__(self, reponse):
        self.reponse = reponse
        self.requetes: list[httpx2.Request] = []

    def __call__(self, requete: httpx2.Request) -> httpx2.Response:
        self.requetes.append(requete)
        if isinstance(self.reponse, Exception):
            raise self.reponse
        return self.reponse

    def client(self) -> ClientModele:
        transport = httpx2.MockTransport(self)
        return ClientModele(
            CLE, "claude-haiku-5-5", 4.0, httpx2.AsyncClient(transport=transport)
        )


async def test_the_request_is_closed_cached_and_without_reasoning():
    fournisseur = Fournisseur(message(json.dumps(SORTIE)))
    sortie, usage = await fournisseur.client().lire(PHRASE)

    assert sortie == SORTIE
    (requete,) = fournisseur.requetes
    corps = json.loads(requete.content)
    assert str(requete.url) == "https://api.anthropic.com/v1/messages"
    assert requete.headers["authorization"] == f"Bearer {CLE}"
    assert corps["model"] == "claude-haiku-5-5"
    assert corps["max_tokens"] == MAX_TOKENS <= 400
    assert corps["thinking"] == {"type": "disabled"}
    assert corps["system"] == [
        {"type": "text", "text": SYSTEME, "cache_control": {"type": "ephemeral"}}
    ]
    assert corps["messages"] == [{"role": "user", "content": PHRASE}]
    assert corps["output_config"] == {
        "format": {"type": "json_schema", "schema": SCHEMA}
    }
    assert "temperature" not in corps
    assert usage.cache_lu == 5091 and usage.sortie == 120
    assert usage.cout_usd == pytest.approx((40 * 0.10 + 120 * 0.50 + 5091 * 0.01) / 1e6)


def test_the_cost_of_an_unknown_model_is_never_underestimated():
    assert cout_usd("modele-inconnu", 1000, 1000, 0, 0) >= cout_usd(
        "claude-opus-5-5", 1000, 1000, 0, 0
    )


@pytest.mark.parametrize(
    ("reponse", "raison"),
    [
        (httpx2.ReadTimeout("lent"), "delai"),
        (httpx2.ConnectError("coupé"), "connexion"),
        (erreur(429), "debit"),
        (erreur(529), "debit"),
        (erreur(500), "serveur"),
        (erreur(503), "serveur"),
        (erreur(400), "requete"),
        (erreur(404), "requete"),
        (erreur(401), "cle"),
        (erreur(403), "cle"),
    ],
    ids=lambda v: str(getattr(v, "status_code", v)),
)
async def test_every_failure_has_a_closed_reason_and_no_retry(reponse, raison):
    fournisseur = Fournisseur(reponse)
    with pytest.raises(ModeleIndisponibleError) as exc:
        await fournisseur.client().lire(PHRASE)
    assert exc.value.raison == raison
    assert exc.value.usage is None
    assert len(fournisseur.requetes) == 1


@pytest.mark.parametrize(
    ("reponse", "raison"),
    [
        (message("", stop_reason="refusal"), "refus"),
        (message('{"criteres": [', stop_reason="max_tokens"), "tronque"),
        (message("pas du JSON"), "json"),
        (message("[1, 2]"), "json"),
    ],
    ids=["refus", "tronque", "json", "liste"],
)
async def test_an_unusable_answer_is_a_failure_that_was_billed(reponse, raison):
    with pytest.raises(ModeleIndisponibleError) as exc:
        await Fournisseur(reponse).client().lire(PHRASE)
    assert exc.value.raison == raison
    assert exc.value.usage is not None and exc.value.usage.cout_usd > 0


@pytest.mark.parametrize("statut", [400, 401])
async def test_an_error_quoting_the_request_leaks_neither_sentence_nor_key(
    statut, caplog
):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ModeleIndisponibleError) as exc:
        await Fournisseur(erreur(statut)).client().lire(PHRASE)

    erreur_levee = exc.value
    assert erreur_levee.__cause__ is None and erreur_levee.__context__ is None
    textes = [
        str(erreur_levee),
        repr(erreur_levee),
        "".join(traceback.format_exception(erreur_levee)),
        caplog.text,
        *(str(r.args) for r in caplog.records),
    ]
    for texte in textes:
        assert PHRASE not in texte
        assert CLE not in texte


async def test_a_successful_reading_logs_neither_sentence_nor_key(caplog):
    caplog.set_level(logging.DEBUG)
    await Fournisseur(message(json.dumps(SORTIE))).client().lire(PHRASE)
    assert PHRASE not in caplog.text and CLE not in caplog.text
    assert all(PHRASE not in str(r.args) for r in caplog.records)


def test_the_key_never_shows_in_the_settings():
    reglages = Settings(recherche_modele_cle=SecretStr(CLE))
    assert CLE not in repr(reglages)
    assert CLE not in str(reglages.model_dump())
    assert reglages.recherche_modele_cle.get_secret_value() == CLE


def test_the_model_is_off_by_default_and_warns_without_a_key(caplog):
    defaut = Settings()
    assert defaut.recherche_modele_actif is False
    assert defaut.recherche_modele == "claude-haiku-5-5"
    assert defaut.recherche_modele_cle.get_secret_value() == ""
    assert modele_sans_cle(defaut) is False

    assert modele_sans_cle(Settings(recherche_modele_actif=True)) is True
    assert "RECHERCHE_MODELE_CLE is empty" in caplog.text
    avec_cle = Settings(recherche_modele_actif=True, recherche_modele_cle=CLE)
    assert modele_sans_cle(avec_cle) is False


def test_every_topic_of_the_schema_has_a_reason():
    assert set(MOTIFS) == set(RAISONS_MOTIF)


def _objets(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            yield schema
        for valeur in schema.values():
            yield from _objets(valeur)
    elif isinstance(schema, list):
        for valeur in schema:
            yield from _objets(valeur)


def test_the_schema_is_closed():
    objets = list(_objets(SCHEMA))
    assert len(objets) == 6
    for objet in objets:
        assert objet["additionalProperties"] is False
        assert sorted(objet["required"]) == sorted(objet["properties"])
