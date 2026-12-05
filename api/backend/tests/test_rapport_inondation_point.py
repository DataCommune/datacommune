"""Flood zones read at the BAN point (quick 261203-a2, Gemini P0-2).

The text status of the Géorisques risk report never makes the verdict at the
address: the maps do. Three verdicts, strictly apart:

(a) inside a mapped flood zone: a TRI flood surface (type, hazard, water
    height) or a hazard zone of a prevention plan (PPR) at the point, or a
    TRI extent on the parcel (ERRIAL);
(b) inside a plan's perimeter or a TRI commune, outside its mapped zones;
(c) listed in the commune, not determined at the address.

Answers recorded on 2026-12-03 at three addresses (fixtures), no live call.
"""

from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
import respx

from app.adresse import lieu
from app.adresse.relations import PointBan
from app.adresse.schemas import CommuneRef
from app.common.exceptions import UpstreamUnavailableError
from app.georisques.client import GEORISQUES_BASE
from app.rapport import partage
from app.rapport.partage import (
    ErrialLu,
    LignesLues,
    PerimetrePpr,
    PlansLus,
    RapportRisques,
    StatutRisque,
    SurfacesLues,
    ZoneInondable,
    ZoneReglementaire,
)
from app.rapport.socle import ContexteAmont, Memo
from app.rapport.themes import inondation
from tests.test_rapport_themes import AS_OF, _contexte

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures" / "georisques_inondation"

# The BAN points of the three addresses of the Gemini review.
ADRESSES = {
    "aiguillon_85001": (PointBan(lon=-1.324268, lat=46.332727), "85001"),
    "nantes_44109": (PointBan(lon=-1.559641, lat=47.219851), "44109"),
    "strasbourg_67482": (PointBan(lon=7.789419, lat=48.612644), "67482"),
}


@pytest.fixture(autouse=True)
def _caches_vides():
    partage.vider_caches()
    yield
    partage.vider_caches()


def _fixture(nom: str) -> bytes:
    return (FIXTURES / nom).read_bytes()


# --- Parsers of the two map services -----------------------------------------


def test_the_tri_surfaces_read_the_type_the_hazard_and_the_water_height():
    lu = partage.surfaces_tri_de(_fixture("aiguillon_85001_surfaces_tri.xml"))
    assert lu == SurfacesLues(
        zones=(
            ZoneInondable("03", "02MOY", ((1.0, 2.0),)),
            ZoneInondable("03", "04FAI", ((2.0, None),)),
        )
    )


def test_an_empty_wfs_answer_is_no_surface_at_the_point():
    for nom in ("nantes_44109", "strasbourg_67482"):
        lu = partage.surfaces_tri_de(_fixture(f"{nom}_surfaces_tri.xml"))
        assert lu == SurfacesLues(zones=())


_VIDE = (
    '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
    'numberMatched="{m}" numberReturned="{r}">{membres}</wfs:FeatureCollection>'
)


@pytest.mark.parametrize(
    "gml",
    [
        "<wfs:FeatureCollection",  # cut answer
        '<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1"/>',
        _VIDE.format(m="3", r="0", membres=""),  # more matched than returned
        _VIDE.format(m="unknown", r="1", membres=""),  # members missing
        # The page cap reached, every member there.
        _VIDE.format(
            m="unknown",
            r="100",
            membres="<wfs:member><ms:ALEA_SYNT_01_01FOR_FXX "
            'xmlns:ms="http://mapserver.gis.umn.edu/mapserver"/></wfs:member>' * 100,
        ),
        _VIDE.format(
            m="1",
            r="1",
            membres="<wfs:member><ms:ISO_HT_01_02MOY_FXX "
            'xmlns:ms="http://mapserver.gis.umn.edu/mapserver">'
            "<ms:ht_min>x</ms:ht_min></ms:ISO_HT_01_02MOY_FXX></wfs:member>",
        ),
    ],
    ids=["cut", "exception", "matched", "members", "cap", "height"],
)
def test_a_malformed_wfs_answer_is_an_outage(gml):
    with pytest.raises(UpstreamUnavailableError):
        partage.surfaces_tri_de(gml)


def test_the_ppr_zones_and_perimeters_are_read_once_per_plan():
    lu = partage.plans_au_point_de(_fixture("aiguillon_85001_plans_ppr.xml"))
    # The same zone is drawn in the flood and the coastal layers: read once.
    assert lu.zones == (
        ZoneReglementaire(
            plan="PPRL-Faute-sur-mer",
            id_gaspar="85DDTM20150001",
            zone="Zones roses d\u2019interdiction avec dérogations sous conditions Rc",
            code="Rc",
            reglement="Interdiction",
            etat="Approuvé",
        ),
    )
    assert lu.perimetres == (
        PerimetrePpr(
            plan="PPRL-Faute-sur-mer",
            id_gaspar="85DDTM20150001",
            etat="Approuvé",
            zonage_publie=True,
        ),
    )


def test_a_ppr_zone_of_strasbourg_is_read_with_its_regulation():
    lu = partage.plans_au_point_de(_fixture("strasbourg_67482_plans_ppr.xml"))
    assert [(z.plan, z.zone, z.reglement) for z in lu.zones] == [
        ("PPRi EMS", "Zone jaune", "Prescriptions")
    ]
    assert [p.zonage_publie for p in lu.perimetres] == [True]


def test_an_empty_gml_answer_is_no_plan_at_the_point():
    assert partage.plans_au_point_de(
        _fixture("nantes_44109_plans_ppr.xml")
    ) == PlansLus(zones=(), perimetres=())


@pytest.mark.parametrize(
    "gml",
    [
        "<msGMLOutput><PPRN_ZONE_INOND_layer>",  # cut answer
        "<ServiceExceptionReport/>",
        # A zone without its plan cannot be named.
        "<msGMLOutput><PPRN_ZONE_INOND_layer><PPRN_ZONE_INOND_feature>"
        "<libelle_zone>A</libelle_zone></PPRN_ZONE_INOND_feature>"
        "</PPRN_ZONE_INOND_layer></msGMLOutput>",
        # The feature cap reached: the answer may be cut.
        "<msGMLOutput><PPRN_PERIMETRE_INOND_layer>"
        + "".join(
            f"<PPRN_PERIMETRE_INOND_feature><id_gaspar>P{n}</id_gaspar>"
            f"<lib_ppr>P{n}</lib_ppr><zr_exists>t</zr_exists>"
            "</PPRN_PERIMETRE_INOND_feature>"
            for n in range(50)
        )
        + "</PPRN_PERIMETRE_INOND_layer></msGMLOutput>",
    ],
    ids=["cut", "exception", "no_plan", "cap"],
)
def test_a_malformed_ppr_answer_is_an_outage(gml):
    with pytest.raises(UpstreamUnavailableError):
        partage.plans_au_point_de(gml)


# --- The three verdicts of the theme -----------------------------------------


def _rapport(adresse="Risque Existant", present=True):
    return RapportRisques(
        statuts={
            "inondation": StatutRisque(
                present=present,
                commune="Risque Existant" if present else None,
                adresse=adresse,
            )
        },
        adresse_concordante=True,
        distance_m=0.0,
        code_insee="44109",
    )


def _lignes(*lignes, complet=True):
    return LignesLues(lignes=list(lignes), complet=complet)


SANS_SURFACE = SurfacesLues(zones=())
SANS_PLAN = PlansLus(zones=(), perimetres=())
SUBMERSION = SurfacesLues(zones=(ZoneInondable("03", "02MOY", ((1.0, 2.0),)),))
ZONE_JAUNE = ZoneReglementaire(
    plan="PPRi EMS",
    id_gaspar="67DREAL20120003",
    zone="Zone jaune",
    code="Zone jaune",
    reglement="Prescriptions",
    etat="Approuvé",
)
PERIMETRE = PerimetrePpr(
    plan="PPRi EMS", id_gaspar="67DREAL20120003", etat="Approuvé", zonage_publie=True
)
TRI_NANTES = _lignes({"libelle_tri": "Nantes"})


def _amont(rapport=None, surfaces=SANS_SURFACE, plans=SANS_PLAN, tri=None, errial=None):
    return partage.AmontInondation(
        rapport=rapport if rapport is not None else _rapport(),
        azi=_lignes(),
        tri=tri if tri is not None else _lignes(),
        errial=errial,
        surfaces=surfaces,
        plans=plans,
    )


async def _lire(amont):
    return await inondation.lire(_contexte(amonts={"inondation": amont}))


async def test_a_tri_surface_at_the_point_is_a_mapped_flood_zone():
    theme = await _lire(_amont(surfaces=SUBMERSION))
    assert (theme.etat, theme.ton, theme.granularite.niveau) == (
        "ok",
        "vigilance",
        "adresse",
    )
    assert theme.verdict == (
        "Adresse en zone inondable cartographiée\u00a0: "
        "submersion marine dès l'aléa moyen."
    )
    assert theme.details["zones_inondables_adresse"] == [
        {
            "type_inondation": "Submersion marine",
            "alea": "Moyen",
            "hauteur_eau": "1 à 2 m",
        }
    ]


async def test_the_longest_verdicts_fit_the_theme():
    """A verdict holds 140 characters (schema): every type and hazard at
    once, every regulation at once."""
    toutes = SurfacesLues(
        zones=tuple(
            ZoneInondable(t, s, ())
            for t in ("01", "02", "03")
            for s in ("03MCC", "04FAI")
        )
    )
    theme = await _lire(_amont(surfaces=toutes))
    assert theme.verdict == (
        "Adresse en zone inondable cartographiée\u00a0: débordement de cours d'eau, "
        "ruissellement et submersion marine."
    )
    seul = SurfacesLues(zones=(ZoneInondable("01", "03MCC", ()),))
    assert len((await _lire(_amont(surfaces=seul))).verdict) <= 140
    reglements = ("Prescriptions", "Interdiction", "Interdiction stricte")
    plans = PlansLus(
        zones=tuple(replace(ZONE_JAUNE, code=r, reglement=r) for r in reglements),
        perimetres=(PERIMETRE,),
    )
    assert len((await _lire(_amont(plans=plans))).verdict) <= 140


async def test_a_map_proof_prevails_over_a_report_saying_not_listed():
    theme = await _lire(_amont(rapport=_rapport(present=False), surfaces=SUBMERSION))
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "adresse")


async def test_a_ppr_hazard_zone_at_the_point_is_a_regulated_flood_zone():
    plans = PlansLus(zones=(ZONE_JAUNE,), perimetres=(PERIMETRE,))
    theme = await _lire(_amont(plans=plans))
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "adresse")
    assert theme.verdict == (
        "Adresse en zone inondable réglementée par un plan de prévention des "
        "risques (prescriptions)."
    )
    assert theme.details["zonage_reglementaire_adresse"] == [
        {
            "plan": "PPRi EMS",
            "zone": "Zone jaune",
            "reglement": "Prescriptions",
            "etat": "Approuvé",
        }
    ]


async def test_outside_the_maps_of_a_tri_commune_is_neutral_at_the_address():
    theme = await _lire(_amont(tri=TRI_NANTES))
    assert (theme.etat, theme.ton, theme.granularite.niveau) == (
        "ok",
        "neutre",
        "adresse",
    )
    assert theme.verdict == (
        "Adresse hors des zones inondables cartographiées du territoire à "
        "risque important d'inondation dont elle relève."
    )


async def test_outside_the_zones_of_a_plan_perimeter_is_neutral_at_the_address():
    plans = PlansLus(zones=(), perimetres=(PERIMETRE,))
    theme = await _lire(_amont(plans=plans, tri=TRI_NANTES))
    assert (theme.ton, theme.granularite.niveau) == ("neutre", "adresse")
    assert theme.verdict == (
        "Adresse hors des zones inondables cartographiées du plan de "
        "prévention et du territoire à risque important d'inondation dont "
        "elle relève."
    )
    assert theme.details["plans_prevention_adresse"] == ["PPRi EMS"]


async def test_the_report_status_at_the_address_never_makes_the_verdict():
    """Gemini P0-2: « Risque Existant » at the address with no map at the
    point is a fact of the commune, not « at the address »."""
    theme = await _lire(_amont())
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "commune")
    assert theme.verdict == (
        "Risque d'inondation recensé dans la commune\u202f; non déterminé à l'adresse."
    )
    neutre = await _lire(_amont(rapport=_rapport(adresse="Risque non Concerne")))
    assert (neutre.ton, neutre.granularite.niveau) == ("vigilance", "commune")


@pytest.mark.parametrize(
    ("surfaces", "plans", "tri", "pannes"),
    [
        # A surface read down: never « outside the zones ».
        (lieu.PanneAmont(), SANS_PLAN, TRI_NANTES, ["zones_tri"]),
        (SANS_SURFACE, lieu.PanneAmont(), TRI_NANTES, ["zones_ppr"]),
        # Not read (overseas: the TRI layers are of mainland France only).
        (None, SANS_PLAN, TRI_NANTES, []),
        # A perimeter whose zoning is not published.
        (
            SANS_SURFACE,
            PlansLus(zones=(), perimetres=(replace(PERIMETRE, zonage_publie=False),)),
            _lignes(),
            [],
        ),
        # A zone of an unknown regulation is not « outside ».
        (
            SANS_SURFACE,
            PlansLus(
                zones=(replace(ZONE_JAUNE, reglement="Autre"),),
                perimetres=(PERIMETRE,),
            ),
            TRI_NANTES,
            [],
        ),
        # An incomplete TRI list proves no TRI.
        (
            SANS_SURFACE,
            SANS_PLAN,
            _lignes({"libelle_tri": "Nantes"}, complet=False),
            [],
        ),
        # Nothing mapped for the commune at all.
        (SANS_SURFACE, SANS_PLAN, _lignes(), []),
    ],
)
async def test_without_a_complete_map_read_it_stays_at_the_commune(
    surfaces, plans, tri, pannes
):
    theme = await _lire(_amont(surfaces=surfaces, plans=plans, tri=tri))
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "commune")
    assert theme.pannes_partielles == pannes


async def test_a_zone_outside_the_hazard_is_outside_the_mapped_zones():
    hors = replace(ZONE_JAUNE, reglement="Hors zone réglementée")
    plans = PlansLus(zones=(hors,), perimetres=(PERIMETRE,))
    theme = await _lire(_amont(plans=plans))
    assert (theme.ton, theme.granularite.niveau) == ("neutre", "adresse")


async def test_a_surface_read_down_never_hides_a_ppr_zone():
    plans = PlansLus(zones=(ZONE_JAUNE,), perimetres=(PERIMETRE,))
    theme = await _lire(_amont(surfaces=lieu.PanneAmont(), plans=plans))
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "adresse")
    assert theme.pannes_partielles == ["zones_tri"]


async def test_a_tri_on_the_parcel_is_still_a_proof_at_the_address():
    errial = ErrialLu(
        parcelle="000-LB-369@44109",
        concordance=True,
        resume={},
        tris=[{"libelle": "Nantes", "aleas": ["Crue rare"]}],
    )
    theme = await _lire(_amont(tri=TRI_NANTES, errial=errial))
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "adresse")
    assert theme.verdict == (
        "La parcelle de l'adresse touche une zone inondable cartographiée."
    )


# --- Contract on the three addresses, from the recorded answers --------------


def _contextes(nom):
    point, code = ADRESSES[nom]
    base = _contexte(point=point, hors=("errial",))
    identite = base.identite.model_copy(
        update={"commune": CommuneRef(code_insee=code, nom=nom)}
    )
    rapport = replace(base, identite=identite)
    amont = ContexteAmont(
        identite=identite,
        point=point,
        hosting=base.hosting,
        as_of=AS_OF,
        memo=Memo(),
    )
    return amont, rapport


async def _theme_de(nom, monkeypatch):
    monkeypatch.setattr(
        inondation, "risques_commune_amont", AsyncMock(return_value=None)
    )
    amont, contexte = _contextes(nom)
    with respx.mock() as mock:
        wfs = mock.get(partage.TRI_WFS_URL).respond(
            200, content=_fixture(f"{nom}_surfaces_tri.xml")
        )
        wms = mock.get(partage.PPR_WMS_URL).respond(
            200, content=_fixture(f"{nom}_plans_ppr.xml")
        )
        mock.get(f"{GEORISQUES_BASE}/resultats_rapport_risque").respond(
            200, content=_fixture(f"{nom}_rapport.json")
        )
        for chemin in ("azi", "tri"):
            mock.get(f"{GEORISQUES_BASE}/gaspar/{chemin}").respond(
                200, content=_fixture(f"{nom}_gaspar_{chemin}.json")
            )
        lu = await inondation.amont(amont)
    # Géorisques drops gzip requests (patterns): the app's headers go along.
    assert wfs.calls[0].request.headers["accept-encoding"] == "identity"
    assert wms.call_count == 1
    return await inondation.lire(replace(contexte, amonts={"inondation": lu}))


async def test_l_aiguillon_is_in_a_mapped_flood_zone(monkeypatch):
    """Before: « non déterminé à l'adresse » (the BAN gives no parcel)."""
    theme = await _theme_de("aiguillon_85001", monkeypatch)
    assert (theme.etat, theme.ton, theme.granularite.niveau) == (
        "ok",
        "vigilance",
        "adresse",
    )
    assert theme.verdict == (
        "Adresse en zone inondable cartographiée\u00a0: "
        "submersion marine dès l'aléa moyen."
    )
    assert theme.details["zones_inondables_adresse"] == [
        {
            "type_inondation": "Submersion marine",
            "alea": "Moyen",
            "hauteur_eau": "1 à 2 m",
        },
        {
            "type_inondation": "Submersion marine",
            "alea": "Extrême",
            "hauteur_eau": "plus de 2 m",
        },
    ]
    assert [z["reglement"] for z in theme.details["zonage_reglementaire_adresse"]] == [
        "Interdiction"
    ]
    assert theme.pannes_partielles == []


async def test_nantes_is_outside_the_mapped_zones_of_its_tri(monkeypatch):
    """Before: « Risque d'inondation recensé à l'adresse. »"""
    theme = await _theme_de("nantes_44109", monkeypatch)
    assert (theme.etat, theme.ton, theme.granularite.niveau) == (
        "ok",
        "neutre",
        "adresse",
    )
    assert theme.verdict == (
        "Adresse hors des zones inondables cartographiées du territoire à "
        "risque important d'inondation dont elle relève."
    )
    assert theme.details["territoires_risque_important"] == ["Nantes"]


async def test_strasbourg_is_in_a_zone_of_its_ppri(monkeypatch):
    """Before: « recensé à l'adresse », read from the report's text status;
    now read from the PPRi zoning at the point."""
    theme = await _theme_de("strasbourg_67482", monkeypatch)
    assert (theme.ton, theme.granularite.niveau) == ("vigilance", "adresse")
    assert theme.verdict == (
        "Adresse en zone inondable réglementée par un plan de prévention des "
        "risques (prescriptions)."
    )
    assert theme.details["zones_inondables_adresse"] is None


async def test_an_upstream_failure_of_the_maps_is_an_outage_never_cached(
    monkeypatch,
):
    monkeypatch.setattr(
        inondation, "risques_commune_amont", AsyncMock(return_value=None)
    )
    amont, _ = _contextes("nantes_44109")
    with respx.mock(assert_all_called=False) as mock:
        mock.get(partage.TRI_WFS_URL).respond(503)
        mock.get(partage.PPR_WMS_URL).mock(side_effect=httpx.ReadTimeout("t"))
        mock.get(url__startswith=GEORISQUES_BASE).respond(503)
        lu = await inondation.amont(amont)
    assert isinstance(lu.surfaces, lieu.PanneAmont)
    assert isinstance(lu.plans, lieu.PanneAmont)
    amont, _ = _contextes("nantes_44109")
    with respx.mock(assert_all_called=False) as mock:
        wfs = mock.get(partage.TRI_WFS_URL).respond(
            200, content=_fixture("nantes_44109_surfaces_tri.xml")
        )
        mock.get(partage.PPR_WMS_URL).respond(
            200, content=_fixture("nantes_44109_plans_ppr.xml")
        )
        mock.get(url__startswith=GEORISQUES_BASE).respond(503)
        lu = await inondation.amont(amont)
    assert wfs.call_count == 1
    assert lu.surfaces == SurfacesLues(zones=())


async def test_overseas_the_tri_layers_are_not_read(monkeypatch):
    amont, _ = _contextes("nantes_44109")
    identite = amont.identite.model_copy(
        update={"commune": CommuneRef(code_insee="97411", nom="Saint-Denis")}
    )
    with respx.mock(assert_all_called=False) as mock:
        wfs = mock.get(partage.TRI_WFS_URL).respond(500)
        assert (
            await partage.surfaces_tri_au_point(replace(amont, identite=identite))
            is None
        )
    assert wfs.call_count == 0
