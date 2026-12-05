"""« Inondation » : flood exposure at the address, with the commune's plans.

Quick 261203-a2 (Gemini P0-2): the verdict at the address is read on the
maps at the BAN point, never from the text status of the Géorisques risk
report. Three verdicts, strictly apart:

(a) inside a mapped flood zone: a TRI flood surface (type, hazard, water
    height) or a hazard zone of a prevention plan's zoning at the point, or
    a TRI extent ERRIAL finds on the parcel (only when its parcel is the
    address's): a point to check, at the address;
(b) the maps read completely, the address inside a plan's perimeter whose
    zoning is drawn or in a TRI commune, outside their zones: neutral, at
    the address (outside the mapped zones, never a proof of absence);
(c) otherwise the commune's fact of the report (common rule,
    :func:`app.rapport.partage.risque_du_rapport`, without its status at the
    address), or the commune's GASPAR list when the report is down.

The details carry what the maps say at the point, the commune's flood
atlases (AZI) and territories at important risk (TRI) from GASPAR.

Tone rule: (a) a point to check at the address; (b) neutral at the address;
(c) the common rule at the commune. A map read down is a partial outage
(``zones_tri``, ``zones_ppr``) and never concludes (b).
"""

import asyncio
from dataclasses import replace

from app.adresse import lieu
from app.rapport.partage import (
    AmontInondation,
    ErrialLu,
    LignesLues,
    PhrasesRisque,
    PlansLus,
    SurfacesLues,
    ZoneInondable,
    ZoneReglementaire,
    errial,
    lignes_commune,
    plans_au_point,
    rapport_risques,
    risque_du_rapport,
    risques_commune_amont,
    surfaces_tri_au_point,
)
from app.rapport.schemas import Theme
from app.rapport.socle import (
    ContexteAmont,
    ContexteRapport,
    DefinitionTheme,
    granularite,
    source,
)

PHRASES = PhrasesRisque(
    adresse="La parcelle de l'adresse touche une zone inondable cartographiée.",
    hors_zone=(
        "Risque d'inondation recensé dans la commune ; l'adresse est hors des "
        "zones cartographiées."
    ),
    commune=(
        "Risque d'inondation recensé dans la commune ; non déterminé à l'adresse."
    ),
    non_concerne="Aucun risque d'inondation recensé dans la commune.",
)
TYPES_INONDATION = {
    "01": "Débordement de cours d'eau",
    "02": "Ruissellement",
    "03": "Submersion marine",
}
# The TRI scenarios, from the most to the least frequent.
ALEAS_TRI = {
    "01FOR": "Fréquent",
    "02MOY": "Moyen",
    "03MCC": "Moyen avec changement climatique",
    "04FAI": "Extrême",
}
# The standardised regulations of a hazard zone; a zone « hors zone d'aléa »
# is outside the hazard; any other wording is unknown and concludes nothing.
REGLEMENTS_ALEA = frozenset({"prescriptions", "interdiction", "interdiction stricte"})


def _libelles(lu: object, cle: str) -> list[str] | None:
    if not isinstance(lu, LignesLues):
        return None
    return [str(ligne[cle]).strip() for ligne in lu.lignes if ligne.get(cle)]


def _classe(zone: ZoneReglementaire) -> str:
    texte = (zone.reglement or "").strip().lower()
    if texte in REGLEMENTS_ALEA:
        return "alea"
    if "hors zone" in texte:
        return "hors"
    return "inconnu"


def _metres(valeur: float) -> str:
    return f"{valeur:g}".replace(".", ",")


def _hauteur(mini: float, maxi: float | None) -> str:
    if maxi is None:
        return f"plus de {_metres(mini)} m"
    if mini == 0:
        return f"moins de {_metres(maxi)} m"
    return f"{_metres(mini)} à {_metres(maxi)} m"


def _ligne_surface(zone: ZoneInondable) -> dict:
    return {
        "type_inondation": TYPES_INONDATION[zone.type_inondation],
        "alea": ALEAS_TRI[zone.scenario],
        "hauteur_eau": " ; ".join(_hauteur(*h) for h in zone.hauteurs) or None,
    }


def _verdict_surfaces(zones: tuple[ZoneInondable, ...]) -> str:
    premier: dict[str, str] = {}
    for zone in sorted(zones, key=lambda z: (z.type_inondation, z.scenario)):
        premier.setdefault(zone.type_inondation, zone.scenario)
    types = [TYPES_INONDATION[t].lower() for t in premier]
    if len(types) == 1:
        # One type: from which hazard; several: the types, the hazards of
        # each in the details (a verdict holds 140 characters).
        (scenario,) = premier.values()
        return (
            f"Adresse en zone inondable cartographiée : {types[0]} dès l'aléa "
            f"{ALEAS_TRI[scenario].lower()}."
        )
    lus = ", ".join(types[:-1]) + " et " + types[-1]
    return f"Adresse en zone inondable cartographiée : {lus}."


def _verdict_plans(zones: list[ZoneReglementaire]) -> str:
    reglements = " ; ".join(
        dict.fromkeys((z.reglement or "").strip().lower() for z in zones)
    )
    return (
        "Adresse en zone inondable réglementée par un plan de prévention des "
        f"risques ({reglements})."
    )


def _verdict_hors_zones(plan: bool, tri: bool) -> str:
    cartes = " et ".join(
        nom
        for nom, lu in (
            ("du plan de prévention", plan),
            ("du territoire à risque important d'inondation", tri),
        )
        if lu
    )
    return (
        f"Adresse hors des zones inondables cartographiées {cartes} dont elle relève."
    )


async def lire(contexte: ContexteRapport) -> Theme:
    amont = contexte.amonts.get(THEME.id)
    if not isinstance(amont, AmontInondation):
        amont = AmontInondation(rapport=amont, azi=None, tri=None, errial=None)
    atlas = _libelles(amont.azi, "libelle_azi")
    territoires = _libelles(amont.tri, "libelle_tri")
    tri_parcelle = (
        amont.errial.tris
        if isinstance(amont.errial, ErrialLu) and amont.errial.concordance is True
        else None
    )
    surfaces = amont.surfaces if isinstance(amont.surfaces, SurfacesLues) else None
    plans = amont.plans if isinstance(amont.plans, PlansLus) else None
    zones_tri = surfaces.zones if surfaces else ()
    zones_plans = list(plans.zones) if plans else []
    zones_alea = [z for z in zones_plans if _classe(z) == "alea"]
    perimetres = list(plans.perimetres) if plans else []
    tri_commune = (
        isinstance(amont.tri, LignesLues) and amont.tri.complet and bool(territoires)
    )
    # (b) only on complete reads of both maps, every zone at the point outside
    # the hazard, every perimeter with its zoning drawn.
    hors_zones = (
        surfaces is not None
        and plans is not None
        and not zones_tri
        and not tri_parcelle
        and all(_classe(z) == "hors" for z in zones_plans)
        and all(p.zonage_publie is True for p in perimetres)
        and (bool(perimetres) or tri_commune)
    )
    if zones_tri:
        adresse = _verdict_surfaces(zones_tri)
    elif zones_alea:
        adresse = _verdict_plans(zones_alea)
    else:
        adresse = PHRASES.adresse
    phrases = replace(
        PHRASES,
        adresse=adresse,
        hors_zone=_verdict_hors_zones(bool(perimetres), tri_commune),
    )
    pannes = [
        cle
        for cle, valeur in (("azi", atlas), ("tri", territoires))
        if valeur is None and contexte.hosting.hostings["georisques"].etat == "heberge"
    ]
    pannes += [
        cle
        for cle, valeur in (("zones_tri", amont.surfaces), ("zones_ppr", amont.plans))
        if isinstance(valeur, lieu.PanneAmont)
    ]
    return risque_du_rapport(
        contexte,
        THEME,
        amont.rapport,
        "inondation",
        phrases,
        details={
            "zones_inondables_adresse": [_ligne_surface(z) for z in zones_tri] or None,
            "zonage_reglementaire_adresse": [
                {
                    "plan": z.plan,
                    "zone": z.zone,
                    "reglement": z.reglement,
                    "etat": z.etat,
                }
                for z in zones_plans
            ]
            or None,
            "plans_prevention_adresse": list(dict.fromkeys(p.plan for p in perimetres))
            or None,
            "atlas_zones_inondables": atlas,
            "territoires_risque_important": territoires,
            "tri_parcelle": tri_parcelle,
        },
        vigilance_a_l_adresse=bool(zones_tri or zones_alea or tri_parcelle),
        hors_zones_a_l_adresse=hors_zones,
        statut_adresse_lu=False,
        pannes_partielles=pannes,
        gaspar=amont.gaspar,
        libelles_gaspar=("inondation",),
        sources_preuve=(
            [source("errial", contexte.as_of.isoformat())] if tri_parcelle else []
        ),
    )


async def amont(contexte: ContexteAmont) -> AmontInondation:
    rapport, azi, tri, avis, gaspar, surfaces, plans = await asyncio.gather(
        rapport_risques(contexte),
        lignes_commune(contexte, "/gaspar/azi"),
        lignes_commune(contexte, "/gaspar/tri"),
        errial(contexte),
        risques_commune_amont(contexte),
        surfaces_tri_au_point(contexte),
        plans_au_point(contexte),
    )
    return AmontInondation(
        rapport=rapport,
        azi=azi,
        tri=tri,
        errial=avis,
        gaspar=gaspar,
        surfaces=surfaces,
        plans=plans,
    )


THEME = DefinitionTheme(
    id="inondation",
    section="risques",
    ordre=12,
    titre="Inondation",
    granularite=granularite("adresse"),
    sources=("georisques", "errial"),
    lire=lire,
    amont=amont,
)
