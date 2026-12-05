"""Géorisques by INSEE code for the arrondissements of Paris, Lyon and Marseille.

Géorisques does not list everything under an arrondissement code. Probed on
2026-12-02 with the app client (``lignes_georisques``): catnat, AZI, TRI,
GASPAR and ICPE answer an empty, complete list for ``75109``, ``69381`` and
``13201`` and answer under ``75056``, ``69123`` and ``13055``; radon answers
under the arrondissement only; the seismic zoning answers under the
arrondissement in Paris and under the commune in Lyon and Marseille.

So an arrondissement is read at its own code first, then at its parent
commune when Géorisques lists nothing under it: an empty list of an
arrondissement is never a zero, a value read at the commune is said to be the
whole city's, and an outage of the commune is an outage. No network: the
upstream below replays the answers of the probe.
"""

import contextlib
from collections.abc import Iterator

import httpx
import pytest
import respx

from app.adresse import risques
from app.adresse.schemas import CommuneRef
from app.georisques.client import query_all_risks
from app.rapport import partage, service
from app.rapport.partage import LignesLues
from app.rapport.socle import ContexteAmont, Memo
from app.rapport.themes import (
    catnat,
    icpe_commune,
    radon,
    risques_commune,
    sismicite,
)
from tests.test_rapport_themes import (  # noqa: F401 (autouse fixtures)
    POINT,
    _contexte,
    _publication_validee,
    _sans_provenance,
)

pytestmark = pytest.mark.unit

GEORISQUES = "https://georisques.gouv.fr/api/v1"
ARRONDISSEMENTS = {
    "75109": ("75056", "Paris"),
    "69381": ("69123", "Lyon"),
    "13201": ("13055", "Marseille"),
}
# Counts announced by Géorisques at the parent commune (probe of 2026-12-02).
CATNAT = {"75056": 20, "69123": 24, "13055": 54}
ICPE = {"75056": 1444, "69123": 194, "13055": 413}
ZONES = {"75109": "1", "69123": "2", "13055": "2"}


def _arrete(i: int) -> dict:
    return {
        "libelle_risque_jo": "Inondations et/ou Coulées de Boue",
        "date_debut_evt": f"01/06/{2000 + i % 25}",
        "date_fin_evt": f"02/06/{2000 + i % 25}",
        "date_publication_jo": f"01/09/{2000 + i % 25}",
    }


def _rangs(chemin: str, code: str) -> list[dict]:
    """The rows Géorisques lists under *code* (the probe of 2026-12-02)."""
    communes = CATNAT.keys()
    if chemin == "/gaspar/catnat":
        return [_arrete(i) for i in range(CATNAT.get(code, 0))]
    if chemin == "/gaspar/azi":
        return [{"code_insee": code, "libelle_azi": "AZI"}] if code in communes else []
    if chemin == "/gaspar/tri":
        return [{"code_insee": code, "libelle_tri": "TRI"}] if code in communes else []
    if chemin == "/gaspar/risques":
        detail = [{"libelle_risque_long": "Inondation"},
                  {"libelle_risque_long": "Mouvement de terrain"}]  # fmt: skip
        return (
            [{"code_insee": code, "risques_detail": detail}] if code in communes else []
        )
    if chemin == "/radon":
        return (
            [{"code_insee": code, "classe_potentiel": "1"}]
            if code in ARRONDISSEMENTS
            else []
        )
    if chemin == "/zonage_sismique":
        return [{"code_insee": code, "code_zone": ZONES[code]}] if code in ZONES else []
    if chemin == "/installations_classees":
        return [
            {"codeInsee": code, "raisonSociale": f"I{i}"}
            for i in range(ICPE.get(code, 0))
        ]
    raise AssertionError(f"unexpected path {chemin}")


def _reponse(chemin: str, code: str, page: int, taille: int) -> httpx.Response:
    rangs = _rangs(chemin, code)
    debut = (page - 1) * taille
    suite = len(rangs) > debut + taille
    return httpx.Response(
        200,
        json={
            "data": rangs[debut : debut + taille],
            "results": len(rangs),
            "total_pages": max(1, -(-len(rangs) // taille)),
            "next": f"page={page + 1}" if suite else None,
        },
    )


@contextlib.contextmanager
def _georisques(en_panne: frozenset[tuple[str, str]] = frozenset()) -> Iterator[list]:
    """Géorisques as probed; *en_panne* holds the (path, code) that fail."""
    appels: list[tuple[str, str]] = []

    def repondre(request: httpx.Request) -> httpx.Response:
        chemin = request.url.path.removeprefix("/api/v1")
        if chemin == "/rga":
            return httpx.Response(200, json={"code": "1"})
        code = request.url.params["code_insee"]
        appels.append((chemin, code))
        if (chemin, code) in en_panne:
            return httpx.Response(503)
        page = int(request.url.params.get("page", "1"))
        taille = int(request.url.params.get("page_size", "100"))
        return _reponse(chemin, code, page, taille)

    with respx.mock(assert_all_called=False) as mock:
        mock.get(url__startswith=GEORISQUES).mock(side_effect=repondre)
        yield appels


@pytest.fixture(autouse=True)
def _caches_vides():
    partage.vider_caches()
    yield
    partage.vider_caches()


def _rapport(code: str = "44109", nom: str = "Nantes", amonts=None):
    contexte = _contexte(amonts=amonts)
    commune = CommuneRef(code_insee=code, nom=nom)
    return contexte.__class__(
        **{
            **contexte.__dict__,
            "identite": contexte.identite.model_copy(update={"commune": commune}),
        }
    )


def _amont(code: str = "44109", nom: str = "Nantes") -> ContexteAmont:
    contexte = _rapport(code, nom)
    return ContexteAmont(
        identite=contexte.identite,
        point=POINT,
        hosting=contexte.hosting,
        as_of=contexte.as_of,
        memo=Memo(),
    )


async def _theme(module, code: str, nom: str, **upstream):
    with _georisques(**upstream) as appels:
        amonts = await service.lire_amonts([module.THEME], _amont(code, nom))
    theme = await service.lire_theme(module.THEME, _rapport(code, nom, amonts))
    return theme, appels


# --- Contract: every communal Géorisques theme of an arrondissement ------------

COMMUNAUX = (catnat, risques_commune, icpe_commune, radon, sismicite)


@pytest.mark.parametrize("code", ARRONDISSEMENTS)
async def test_contract_no_communal_georisques_theme_of_an_arrondissement_is_a_zero(
    code,
):
    parent, ville = ARRONDISSEMENTS[code]
    definitions = [module.THEME for module in COMMUNAUX]
    with _georisques() as appels:
        amonts = await service.lire_amonts(definitions, _amont(code, ville))
    contexte = _rapport(code, ville, amonts)
    themes = {d.id: await service.lire_theme(d, contexte) for d in definitions}

    assert {cle: t.etat for cle, t in themes.items()} == dict.fromkeys(themes, "ok"), {
        cle: (t.etat, t.motif, t.verdict) for cle, t in themes.items()
    }
    # The parent is queried where the arrondissement lists nothing ...
    for chemin in ("/gaspar/catnat", "/gaspar/risques", "/installations_classees"):
        assert (chemin, code) in appels and (chemin, parent) in appels, chemin
    # ... and only there: radon is published for the arrondissement itself.
    assert ("/radon", parent) not in appels
    assert themes["radon"].details["classe"] == "1"
    assert "valeur_communale" not in themes["radon"].details

    assert themes["catnat"].chiffres[0].valeur == CATNAT[parent]
    assert themes["icpe_commune"].chiffres[0].valeur == ICPE[parent]
    assert themes["risques_commune"].chiffres[0].valeur == 2
    assert themes["sismicite"].details["zone"] == ZONES.get(code, ZONES.get(parent))
    for cle in ("catnat", "icpe_commune", "risques_commune"):
        verdict = themes[cle].verdict
        assert ville in verdict and "la commune" not in verdict, verdict
        assert themes[cle].details["valeur_communale"] is True
        assert themes[cle].granularite.niveau == "commune"


# --- The shared reader of the report (catnat, AZI, TRI, seismic zoning) -------


@pytest.mark.parametrize("code", ARRONDISSEMENTS)
@pytest.mark.parametrize("chemin", ["/gaspar/catnat", "/gaspar/azi", "/gaspar/tri"])
async def test_a_list_empty_under_the_arrondissement_is_read_at_its_commune(
    code, chemin
):
    parent, ville = ARRONDISSEMENTS[code]
    with _georisques() as appels:
        lu = await partage.lignes_commune(_amont(code, ville), chemin, pages_max=5)
    assert isinstance(lu, LignesLues)
    assert lu.lignes and lu.complet and lu.territoire == parent
    assert appels[0] == (chemin, code) and (chemin, parent) in appels


async def test_a_list_published_under_the_arrondissement_keeps_the_arrondissement():
    with _georisques() as appels:
        lu = await partage.lignes_commune(_amont("75109", "Paris"), "/zonage_sismique")
    assert isinstance(lu, LignesLues)
    assert (lu.territoire, lu.lignes[0]["code_zone"]) == ("75109", "1")
    assert appels == [("/zonage_sismique", "75109")]


async def test_a_commune_outside_paris_lyon_marseille_is_read_once():
    with _georisques() as appels:
        lu = await partage.lignes_commune(_amont("44109"), "/gaspar/catnat")
    assert isinstance(lu, LignesLues)
    assert (lu.lignes, lu.complet, lu.territoire) == ([], True, "44109")
    assert appels == [("/gaspar/catnat", "44109")]


@pytest.mark.parametrize("code", ARRONDISSEMENTS)
async def test_catnat_with_the_commune_down_is_an_outage_never_a_zero(code):
    parent, ville = ARRONDISSEMENTS[code]
    theme, appels = await _theme(
        catnat, code, ville, en_panne=frozenset({("/gaspar/catnat", parent)})
    )
    assert theme.etat == "panne"
    assert ("/gaspar/catnat", parent) in appels


async def test_catnat_of_a_commune_outside_plm_is_unchanged():
    theme, _ = await _theme(catnat, "44109", "Nantes")
    assert (theme.etat, theme.ton) == ("zero", "rassurant")
    assert theme.verdict == "Aucune catastrophe naturelle reconnue dans la commune."
    assert "valeur_communale" not in theme.details


@pytest.mark.parametrize(("code", "zone"), [("69381", "2"), ("13201", "2")])
async def test_the_seismic_zone_of_lyon_and_marseille_is_their_communes(code, zone):
    parent, ville = ARRONDISSEMENTS[code]
    theme, appels = await _theme(sismicite, code, ville)
    assert (theme.etat, theme.details["zone"]) == ("ok", zone)
    assert theme.details["valeur_communale"] is True
    assert ("/zonage_sismique", parent) in appels


# --- The communal risks of the address page and of the report ------------------


@pytest.mark.parametrize("code", ARRONDISSEMENTS)
async def test_communal_risks_read_each_sub_source_where_it_is_published(code):
    parent, _ = ARRONDISSEMENTS[code]
    with _georisques() as appels:
        lu = await risques.lire_risques_commune(code)
    assert lu.territoire == {"gaspar": parent, "radon": code, "icpe": parent}
    assert lu.lignes["gaspar"] and lu.lignes["radon"] and lu.lignes["icpe"]
    assert lu.total["icpe"] == ICPE[parent]
    assert ("/radon", parent) not in appels


@pytest.mark.parametrize("code", ARRONDISSEMENTS)
async def test_communal_risks_with_the_commune_down_are_unavailable_not_empty(code):
    parent, ville = ARRONDISSEMENTS[code]
    panne = frozenset(
        {("/gaspar/risques", parent), ("/installations_classees", parent)}
    )
    with _georisques(en_panne=panne):
        lu = await risques.lire_risques_commune(code)
    assert lu.lignes["gaspar"] is None and lu.lignes["icpe"] is None
    assert lu.couverture["icpe"].statut == "indisponible"
    theme = await icpe_commune.lire(_rapport(code, ville, {"icpe_commune": lu}))
    assert theme.etat != "zero"


async def test_communal_risks_of_a_commune_outside_plm_are_read_once():
    with _georisques() as appels:
        lu = await risques.lire_risques_commune("44109")
    assert lu.territoire == dict.fromkeys(("gaspar", "radon", "icpe"), "44109")
    assert sorted(appels) == [
        ("/gaspar/risques", "44109"),
        ("/installations_classees", "44109"),
        ("/radon", "44109"),
    ]


# --- GET /v1/risques with an arrondissement code --------------------------------


@pytest.mark.parametrize("code", ARRONDISSEMENTS)
async def test_the_risks_proxy_reads_an_arrondissement_like_the_report(code):
    parent, _ = ARRONDISSEMENTS[code]
    with _georisques() as appels:
        donnees = await query_all_risks(48.87, 2.34, code_insee=code)
    assert donnees["risques_naturels"][0]["code_insee"] == parent
    assert donnees["icpe"][0]["codeInsee"] == parent
    assert donnees["sources"]["icpe"]["total"] == ICPE[parent]
    assert donnees["radon"][0]["code_insee"] == code
    assert ("/radon", parent) not in appels


async def test_the_risks_proxy_with_the_commune_down_never_serves_an_empty_list():
    with _georisques(en_panne=frozenset({("/gaspar/risques", "75056")})):
        donnees = await query_all_risks(48.87, 2.34, code_insee="75109")
    assert donnees["risques_naturels"] is None
    assert donnees["sources"]["risques_naturels"]["statut"] == "indisponible"


def test_the_fakes_replay_the_probe():
    """The upstream of these tests is the probe, not a convenient guess."""
    assert not _rangs("/gaspar/catnat", "75109")
    assert len(_rangs("/gaspar/catnat", "75056")) == 20
    assert _rangs("/radon", "75109") and not _rangs("/radon", "75056")
    assert _rangs("/zonage_sismique", "75109") and not _rangs(
        "/zonage_sismique", "75056"
    )
    assert not _rangs("/zonage_sismique", "69381") and _rangs(
        "/zonage_sismique", "69123"
    )
