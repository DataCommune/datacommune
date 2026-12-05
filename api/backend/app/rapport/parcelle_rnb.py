"""A3 (Gemini P1-4): the parcel of the building the RNB links to the address.

When the BAN point is in no parcel, or on a parcel without any building, the
report reads its parcel themes (parcel, sales, condominium, buildings,
construction) on the principal parcel of the one constructed building the
RNB links to the BAN key, within ``BORNE_RNB_M`` of the point
(:func:`app.adresse.relations.parcelle_du_batiment_rnb`).

Never silent: each theme read through it carries the chain « building the
RNB links to the address » then « parcel of that building », both
``probable`` (I-2: a third-party key is no proof of identity), an alert that
says it, and the parcel theme states the reason and the distance. The served
identity (``RapportAdresse.adresse``), the D-110 statement, ERRIAL and every
page outside the report keep the strict parcel of the point (N-02), except
the sales list of the address page, aligned on the same parcel (D3,
2026-12-05).
"""

import dataclasses

from app.adresse.relations import ParcelleDuBatimentRnb, retenir_parcelle_rnb
from app.rapport.libelles import a_distance
from app.rapport.schemas import VERDICT_MAX, Maillon, Theme
from app.rapport.socle import ContexteRapport, nombre

ENTITE = "parcelle_du_batiment_rnb"
LIEN_BATIMENT = "batiment_rnb_de_l_adresse"
# Themes that read the parcel of the address.
THEMES_DE_LA_PARCELLE = frozenset(
    {"parcelle", "ventes_parcelle", "copropriete", "batiment", "construction"}
)
_ETATS_LUS = frozenset({"ok", "zero", "manque"})
_RANG = {"incertaine": 0, "probable": 1, "sure": 2}
_DEBUTS = {
    "point_hors_parcelle": "Point hors parcelle",
    "parcelle_sans_batiment": "Point sur une parcelle sans bâtiment",
}


async def retenir(contexte: ContexteRapport) -> ContexteRapport:
    """*contexte* whose identity names the parcel of the RNB building, when
    one is retained; unchanged otherwise (an outage keeps the strict
    relation, never a guess)."""
    rnb = await retenir_parcelle_rnb(
        contexte.session,
        contexte.identite.ban_id,
        contexte.point,
        contexte.identite.parcelle,
        contexte.hosting,
    )
    if rnb is None:
        return contexte
    identite = contexte.identite.model_copy(update={"parcelle": rnb.relation()})
    return dataclasses.replace(contexte, identite=identite, parcelle_rnb=rnb)


def _metres(rnb: ParcelleDuBatimentRnb) -> float:
    # One value for the verdict, the detail and the head sentence.
    return round(rnb.distance_m, 1)


def _verdict(theme: Theme, rnb: ParcelleDuBatimentRnb) -> str:
    debut = f"{_DEBUTS[rnb.raison]} : le bâtiment que le RNB rattache à l'adresse"
    surface = theme.details.get("contenance_m2")
    fin = f", {a_distance(_metres(rnb))}."
    if isinstance(surface, int):
        verdict = f"{debut} est sur une parcelle de {nombre(surface)} m²{fin}"
        if len(verdict) <= VERDICT_MAX:
            return verdict
    return f"{debut} est sur une autre parcelle{fin}"


def appliquer(theme: Theme, rnb: ParcelleDuBatimentRnb | None) -> Theme:
    """*theme* as read through the parcel of the RNB building: its chain,
    its weakest confidence, the reason of its alert; unchanged when no RNB
    parcel is retained or the theme did not read the parcel."""
    lien = theme.rattachement
    if (
        rnb is None
        or lien is None
        or theme.id not in THEMES_DE_LA_PARCELLE
        or theme.etat not in _ETATS_LUS
    ):
        return theme
    confiance = min(lien.confiance, "probable", key=_RANG.__getitem__)
    maillons = [
        Maillon(lien=LIEN_BATIMENT, confiance="probable"),
        Maillon(lien=ENTITE, confiance="probable"),
    ]
    entite = lien.entite
    if entite == "parcelle_du_point":
        entite = ENTITE
    else:
        maillons.append(Maillon(lien=entite, confiance=lien.confiance))
    rattachement = lien.model_copy(
        update={
            "entite": entite,
            "confiance": confiance,
            "motif": lien.motif or ENTITE,
            "maillons": maillons,
        }
    )
    update: dict = {"rattachement": rattachement}
    if theme.id == "parcelle" and theme.etat == "ok":
        update["verdict"] = _verdict(theme, rnb)
        update["details"] = {
            **theme.details,
            "rattachement_rnb": {
                "batiment_rnb": rnb.id_rnb,
                "distance_m": _metres(rnb),
                "raison": rnb.raison,
                "parcelle_du_point": rnb.parcelle_du_point,
            },
        }
    return theme.model_copy(update=update)
