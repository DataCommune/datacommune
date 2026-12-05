"""One stop per place in the stops read near a point.

The national GTFS aggregate holds one stop several times: the regional stop
place, the network's station and each of its quays, under one name a few
metres to a hundred metres apart (Viarme-Talensac, Nantes: three rows at 133,
134 and 139 m on CT 102, 2026-12-05). The import keeps them apart (it merges
only on rounded coordinates), so the reading merges them.

Two rows are one stop when their normalised names are equal and they lie
within :data:`SEUIL_MEME_ARRET_M` of each other. The threshold comes from the
work base (CT 102, 2026-12-05): of the stops with a same-name neighbour within
3 km, 257 272 have it under 200 m and 956 between 200 and 300 m, all of them
the same place on a sample (both sides of a road, bus and tram of one
interchange); distinct homonyms of neighbouring communes (« Mairie ») start
around 600 m and make the second mode beyond 1 km.
"""

import math
import re
import unicodedata

SEUIL_MEME_ARRET_M = 300.0

# GTFS location_type of the rows that are not a place to board: 2 entrance or
# exit (2 510 rows on CT 102, 2026-12-05, named « Entrée / Sortie » or after a
# street: Paris Gare du Nord served « Entrée / Sortie » at 10 m as its nearest
# stop), 3 generic node, 4 boarding area.
LOCATION_TYPES_HORS_ARRET = frozenset({2, 3, 4})

_RAYON_TERRE_M = 6_371_008.8


def nom_normalise(nom: str) -> str:
    """Case, accents and punctuation folded: « VIARME TALENSAC » is
    « Viarme-Talensac »."""
    sans_accents = "".join(
        c
        for c in unicodedata.normalize("NFKD", nom.casefold())
        if not unicodedata.combining(c)
    )
    return " ".join(re.split(r"[\W_]+", sans_accents)).strip()


def _metres(a: dict, b: dict) -> float:
    """Haversine distance between two rows; precise to well under a metre
    at the scale of the threshold."""
    lat1, lat2 = math.radians(a["latitude"]), math.radians(b["latitude"])
    dlat = lat2 - lat1
    dlon = math.radians(b["longitude"] - a["longitude"])
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * _RAYON_TERRE_M * math.asin(math.sqrt(h))


def regrouper_arrets(
    lignes: list[dict], seuil_m: float = SEUIL_MEME_ARRET_M
) -> list[dict]:
    """The rows of :func:`~app.transport.queries.transports_a_proximite`
    (ordered by distance), one per stop: the nearest row of each stop, a
    station when one of its rows is a station. Station entrances and inner
    nodes (:data:`LOCATION_TYPES_HORS_ARRET`) are not stops and are dropped.

    A row joins the stop of the same name whose nearest row lies within
    *seuil_m* of it; otherwise it starts a stop of its own, so two homonyms
    far apart stay two stops. Rows without a name or a position are kept as
    they are.
    """
    arrets: list[dict] = []
    for ligne in sorted(lignes, key=lambda ligne: ligne["distance_m"]):
        if ligne.get("location_type") in LOCATION_TYPES_HORS_ARRET:
            continue
        nom = ligne.get("stop_name")
        cle = nom_normalise(nom) if isinstance(nom, str) else ""
        if not cle or ligne.get("latitude") is None or ligne.get("longitude") is None:
            arrets.append(dict(ligne))
            continue
        arret = next(
            (
                arret
                for arret in arrets
                if isinstance(arret.get("stop_name"), str)
                and arret.get("latitude") is not None
                and arret.get("longitude") is not None
                and nom_normalise(arret["stop_name"]) == cle
                and _metres(arret, ligne) <= seuil_m
            ),
            None,
        )
        if arret is None:
            arrets.append(dict(ligne))
        elif ligne.get("type_transport") == "gare":
            arret["type_transport"] = "gare"
    return arrets
