"""The search query on the commune synthesis (D-03, D-04, D-08).

One statement behind the publication barrier reads the scope once and gives
four answers: the counts (scope, retained, excluded, set aside), the codes of
the page, the served range of each criterion, and the excluded communes
grouped by the facts their absence state is derived from. Column names come
from the whitelist only; every value is a bound parameter.

The state of an excluded commune is never written in SQL: each group is handed
to ``app.commune.absences.column_state``, the rule of the fiche, with a row
carrying the same facts (null value, sample count up to the threshold,
presence of sibling columns). The one fact the view does not hold, the
indicator block of the F/G share, is read for its few communes through the
fiche's own projection. The listed communes are then read and projected
exactly as ``/v1/commune`` serves them.
"""

from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import ErreurApiError
from app.common.schemas import DatasetHosting
from app.commune.absences import (
    COLUMN_ABSENCE_RULES,
    ColumnAbsenceRule,
    EtatAbsenceColonne,
    column_state,
)
from app.commune.queries import (
    commune_synthese_par_codes,
    fenetre_mediane_commune,
    synthese_sous_barriere,
)
from app.commune.schemas import (
    COMMUNE_SOURCE_KEYS,
    apply_commune_coverage,
    commune_coverage,
)
from app.dvf.couverture import SEUIL_ND_COMMUNE
from app.recherche.criteres import (
    INDICATEURS,
    Critere,
    Recherche,
    nombre_json,
)
from app.recherche.schemas import (
    CommuneTrouvee,
    CritereServi,
    Exclues,
    HorsCouverture,
    IndicateurServi,
    Perimetre,
    Plage,
    RayonServi,
    ResultatRecherche,
    TriServi,
    ValeurServie,
)
from app.recherche.territoires import DEPARTEMENTS_NOMS, ordre_departement
from app.scope.coverage import hosting_by_source, hosting_for_key
from app.scope.model import InstanceScope

# Budget of the search statement (D-08): a full scan costs 14 ms on the
# national base (measured 2026-11-29); past 2 s something else is wrong.
BUDGET_MS = 2000
_FIXER_BUDGET = text("SELECT set_config('statement_timeout', :valeur, true)")

# Territory of a synthesis row, the key every coverage rule reads: three
# digits overseas, two elsewhere (2A, 2B included).
_TERRITOIRE = (
    "CASE WHEN v.code_insee LIKE '97%' THEN left(v.code_insee, 3) "
    "ELSE left(v.code_insee, 2) END"
)

# The point of a commune: the label point of the national map, on the same
# geometry; the expression of the GIST index of migration 119, so that the
# radius is an index search, never a geometric computation over every contour.
_POINT = "ST_PointOnSurface({}.geometry)::geography"
_CENTRE_SQL = text(
    "SELECT code, nom, departement_code FROM geo_communes WHERE code = :code"
)

_COMPARAISONS = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


# (key, absence state, D-24 reason when out of coverage, count, territory).
Constat = tuple[str, EtatAbsenceColonne, str | None, int, str]


class LectureIncoherenteError(RuntimeError):
    """A listed commune whose fiche value does not satisfy a criterion: a defect."""


def _regle(cle: str) -> ColumnAbsenceRule:
    return COLUMN_ABSENCE_RULES[INDICATEURS[cle].colonne]


def _condition(i: int, critere: Critere, params: dict[str, Any]) -> str:
    colonne = f"c{i}"
    if critere.op == "in":
        params[f"l{i}"] = list(critere.classes)
        return f"{colonne} = ANY(CAST(:l{i} AS text[]))"
    if critere.op == "between":
        assert critere.bornes is not None
        params[f"a{i}"], params[f"b{i}"] = critere.bornes
        return f"{colonne} BETWEEN CAST(:a{i} AS numeric) AND CAST(:b{i} AS numeric)"
    params[f"v{i}"] = critere.valeur
    return f"{colonne} {_COMPARAISONS[critere.op]} CAST(:v{i} AS numeric)"


def construire_sql(
    recherche: Recherche, heberges: Mapping[str, list[str]]
) -> tuple[str, dict[str, Any]]:
    """The select of the search and its parameters.

    *heberges*: for each key of ``recherche.indicateurs()``, the territories
    of the scope where its source is hosted (elsewhere its value is masked,
    as ``apply_commune_coverage`` masks it).
    """
    cles = recherche.indicateurs()
    params: dict[str, Any] = {
        "limite": recherche.par_page,
        "decalage": (recherche.page - 1) * recherche.par_page,
        "seuil": SEUIL_ND_COMMUNE,
    }
    colonnes = ["v.code_insee", f"{_TERRITOIRE} AS terr"]
    groupes = ["terr"]
    plages: list[str] = []
    blocs: list[str] = []
    for i, cle in enumerate(cles):
        definition, regle = INDICATEURS[cle], _regle(cle)
        params[f"h{i}"] = list(heberges[cle])
        colonnes.append(
            f"CASE WHEN {_TERRITOIRE} = ANY(:h{i}) THEN v.{definition.colonne} "
            f"END AS c{i}"
        )
        groupes.append(f"(c{i} IS NULL) AS z{i}")
        if regle.sample is not None:
            colonnes.append(f"v.{regle.sample.count_column} AS n{i}")
            groupes.append(
                f"CASE WHEN n{i} IS NULL THEN NULL ELSE LEAST(n{i}, :seuil) END AS m{i}"
            )
        presences = []
        for j, colonne in enumerate(regle.presence):
            colonnes.append(f"(v.{colonne} IS NOT NULL) AS p{i}_{j}")
            groupes.append(f"p{i}_{j}")
            presences.append(f"p{i}_{j}")
        if regle.block_state:
            present = " OR ".join(presences) or "false"
            blocs.append(f"(c{i} IS NULL AND terr = ANY(:h{i}) AND NOT ({present}))")
        if definition.numerique:
            plages.append(f"'c{i}', jsonb_build_array(min(c{i}), max(c{i}))")
    manque = " OR ".join(f"c{i} IS NULL" for i in range(len(cles)))
    conditions = [
        _condition(i, critere, params) for i, critere in enumerate(recherche.criteres)
    ]
    retenue = " AND ".join([f"NOT ({manque})", *conditions])
    rayon = ""
    if recherche.rayon is not None:
        params["rayon_code"] = recherche.rayon.code_insee
        params["rayon_m"] = recherche.rayon.km * 1000
        centre = (
            f"(SELECT {_POINT.format('c')} FROM geo_communes c "
            "WHERE c.code = :rayon_code)"
        )
        rayon = f" AND ST_DWithin({_POINT.format('g')}, {centre}, :rayon_m)"
    tri = f"c{cles.index(recherche.tri.indicateur)}"
    sens = "ASC" if recherche.tri.sens == "asc" else "DESC"
    noms_groupes = [g.rsplit(" AS ", 1)[-1] for g in groupes]
    # Presence flags are already columns of ``classe``; only z and m are computed.
    calcules = [g for g in groupes if " AS " in g] or ["true AS sans_objet"]
    codes_bloc = (
        f"jsonb_agg(code_insee) FILTER (WHERE {' OR '.join(blocs)})"
        if blocs
        else "NULL::jsonb"
    )
    select = f"""
        , base AS MATERIALIZED (
            SELECT {", ".join(colonnes)}
            FROM v_commune_synthese v
            JOIN geo_communes g ON g.code = v.code_insee
            WHERE (SELECT ready FROM readiness) AND {_TERRITOIRE} = ANY(:territoires)
                {rayon}
        ), classe AS (
            SELECT base.*, ({manque}) AS manque, ({retenue}) AS retenue FROM base
        )
        SELECT r.ready,
            CASE WHEN r.ready THEN (
                SELECT jsonb_build_object(
                    'perimetre', count(*),
                    'retenues', count(*) FILTER (WHERE retenue),
                    'exclues', count(*) FILTER (WHERE manque),
                    'ecartees', count(*) FILTER (WHERE NOT manque AND NOT retenue))
                FROM classe
            ) END AS comptes,
            CASE WHEN r.ready THEN (
                SELECT coalesce(jsonb_agg(code_insee ORDER BY cle {sens}, code_insee),
                                '[]'::jsonb)
                FROM (
                    SELECT code_insee, {tri} AS cle FROM classe WHERE retenue
                    ORDER BY {tri} {sens}, code_insee
                    LIMIT :limite OFFSET :decalage
                ) page
            ) END AS page,
            CASE WHEN r.ready THEN (
                SELECT jsonb_build_object({", ".join(plages)}) FROM classe
            ) END AS plages,
            CASE WHEN r.ready THEN (
                SELECT coalesce(jsonb_agg(to_jsonb(groupe)), '[]'::jsonb) FROM (
                    SELECT min(code_insee) AS code, count(*) AS n,
                           {", ".join(noms_groupes)},
                           {codes_bloc} AS codes
                    FROM (SELECT classe.*, {", ".join(calcules)} FROM classe
                          WHERE manque) manquantes
                    GROUP BY {", ".join(noms_groupes)}
                ) groupe
            ) END AS groupes
        FROM readiness r
    """
    return select, params


def _perimetre(
    scope: InstanceScope, recherche: Recherche
) -> tuple[list[str], list[str]]:
    """Served departements of the scope and the requested ones that are not."""
    demandes = recherche.perimetre_demande() or tuple(DEPARTEMENTS_NOMS)
    servis, hors = [], []
    for code in demandes:
        commune = hosting_for_key("commune", scope, code)
        if code in scope.departements and commune.etat == "heberge":
            servis.append(code)
        elif recherche.perimetre_demande():
            hors.append(code)
    return servis, hors


def _criteres_servis(
    recherche: Recherche, plages: Mapping[str, list[Any]]
) -> list[CritereServi]:
    cles = recherche.indicateurs()
    servis = []
    for critere in recherche.criteres:
        definition = critere.definition
        plage = plages.get(f"c{cles.index(critere.indicateur)}") or [None, None]
        servis.append(
            CritereServi(
                indicateur=critere.indicateur,
                op=critere.op,
                valeur=None if critere.valeur is None else nombre_json(critere.valeur),
                bornes=(
                    None
                    if critere.bornes is None
                    else [nombre_json(b) for b in critere.bornes]
                ),
                classes=list(critere.classes) or None,
                parametre=critere.parametre(),
                libelle=critere.libelle(),
                unite=definition.unite,
                source=definition.source,
                plage=(
                    None
                    if plage[0] is None
                    else Plage(min=float(plage[0]), max=float(plage[1]))
                ),
            )
        )
    return servis


async def _etats_projetes(
    db: AsyncSession,
    scope: InstanceScope,
    a_projeter: list[tuple[str, list[str]]],
    sources: list[str],
) -> list[tuple[str, EtatAbsenceColonne, str | None, int]]:
    """(key, state, D-24 reason, count) of communes read through the fiche."""
    codes = sorted({code for _, liste in a_projeter for code in liste})
    if not codes:
        return []
    etats: dict[str, dict[str, Any]] = {}
    for row in await commune_synthese_par_codes(db, codes, sources):
        served = apply_commune_coverage(row, commune_coverage(scope, row["code_insee"]))
        if served is not None:
            etats[row["code_insee"]] = served.get("etats") or {}
    compte: dict[tuple[str, EtatAbsenceColonne, str | None], int] = defaultdict(int)
    for cle, liste in a_projeter:
        colonne = INDICATEURS[cle].colonne
        for code in liste:
            etat = etats[code][colonne]
            motif = etat["motif"] if etat["etat"] == "out_of_coverage" else None
            compte[(cle, etat["etat"], motif)] += 1
    return [(cle, etat, motif, n) for (cle, etat, motif), n in compte.items()]


def _constats_du_groupe(
    scope: InstanceScope,
    cles: tuple[str, ...],
    groupe: Mapping[str, Any],
    a_projeter: list[tuple[str, list[str]]],
) -> list[Constat]:
    """(key, state, D-24 reason, count, territory) of one group of excluded rows.

    A key whose state needs the indicator block is left in *a_projeter*.
    """
    couverture = commune_coverage(scope, groupe["code"])
    constats: list[Constat] = []
    for i, cle in enumerate(cles):
        if not groupe[f"z{i}"]:
            continue
        regle = _regle(cle)
        presences = [groupe[f"p{i}_{j}"] for j in range(len(regle.presence))]
        if (
            regle.block_state
            and couverture[regle.source].etat == "heberge"
            and not any(presences)
        ):
            a_projeter.append((cle, list(groupe["codes"] or [])))
            continue
        ligne: dict[str, Any] = {INDICATEURS[cle].colonne: None}
        if regle.sample is not None:
            ligne[regle.sample.count_column] = groupe[f"m{i}"]
        for colonne, present in zip(regle.presence, presences, strict=True):
            ligne[colonne] = True if present else None
        etat = column_state(regle, ligne, couverture)
        motif = etat.motif if etat.etat == "out_of_coverage" else None
        constats.append((cle, etat.etat, motif, groupe["n"], groupe["terr"]))
    return constats


async def _exclues(
    db: AsyncSession,
    scope: InstanceScope,
    recherche: Recherche,
    groupes: list[dict[str, Any]],
    total: int,
    sources: list[str],
) -> Exclues:
    """Excluded communes counted by key and by the state the fiche would serve."""
    cles = recherche.indicateurs()
    par_cle: dict[str, dict[EtatAbsenceColonne, int]] = {cle: {} for cle in cles}
    hors: dict[tuple[str, str], dict[str, Any]] = {}
    a_projeter: list[tuple[str, list[str]]] = []
    constats = [
        constat
        for groupe in groupes
        for constat in _constats_du_groupe(scope, cles, groupe, a_projeter)
    ]
    for cle, etat, motif, n in await _etats_projetes(db, scope, a_projeter, sources):
        constats.append((cle, etat, motif, n, ""))
    for cle, etat, motif, n, territoire in constats:
        par_cle[cle][etat] = par_cle[cle].get(etat, 0) + n
        if motif is not None:
            detail = hors.setdefault((cle, motif), {"departements": set(), "n": 0})
            detail["n"] += n
            if territoire:
                detail["departements"].add(territoire)
    return Exclues(
        total=total,
        par_critere=par_cle,
        hors_couverture=[
            HorsCouverture(
                indicateur=cle,
                motif=motif,
                departements=sorted(detail["departements"], key=ordre_departement),
                communes=detail["n"],
            )
            for (cle, motif), detail in hors.items()
        ],
    )


def _satisfait(critere: Critere, valeur: Any) -> bool:
    if critere.op == "in":
        return valeur in critere.classes
    nombre = Decimal(str(valeur))
    if critere.op == "between":
        assert critere.bornes is not None
        return critere.bornes[0] <= nombre <= critere.bornes[1]
    assert critere.valeur is not None
    return {
        "lt": nombre < critere.valeur,
        "lte": nombre <= critere.valeur,
        "gt": nombre > critere.valeur,
        "gte": nombre >= critere.valeur,
    }[critere.op]


def _millesime(served: Mapping[str, Any], chemin: tuple[str, ...]) -> int | None:
    noeud: Any = served
    for cle in chemin:
        if not isinstance(noeud, Mapping):
            return None
        noeud = noeud.get(cle)
    return int(noeud) if isinstance(noeud, int | float) else None


def _commune_trouvee(recherche: Recherche, served: dict[str, Any]) -> CommuneTrouvee:
    """A listed commune with the values of its fiche; a mismatch is a defect."""
    valeurs = {}
    for cle in recherche.indicateurs():
        definition = INDICATEURS[cle]
        valeur = served.get(definition.colonne)
        if valeur is None:
            raise LectureIncoherenteError(f"{served['code_insee']}: {cle} served null")
        valeurs[cle] = ValeurServie(
            valeur=valeur if isinstance(valeur, str) else float(valeur),
            effectif=served.get(definition.effectif) if definition.effectif else None,
            millesime=_millesime(served, definition.millesime),
        )
    for critere in recherche.criteres:
        valeur = served.get(critere.definition.colonne)
        if not _satisfait(critere, valeur):
            raise LectureIncoherenteError(
                f"{served['code_insee']}: {critere.parametre()} not met by {valeur}"
            )
    return CommuneTrouvee(
        code_insee=served["code_insee"],
        nom=served.get("nom_commune") or served["code_insee"],
        departement=served.get("code_departement") or "",
        population=served.get("population"),
        population_annee=served.get("annee_demographie"),
        valeurs=valeurs,
    )


def _indicateurs_servis(recherche: Recherche) -> dict[str, IndicateurServi]:
    return {
        cle: IndicateurServi(
            nom=INDICATEURS[cle].nom,
            unite=INDICATEURS[cle].unite,
            source=INDICATEURS[cle].source,
        )
        for cle in recherche.indicateurs()
    }


def _tri_servi(recherche: Recherche) -> TriServi:
    return TriServi(
        indicateur=recherche.tri.indicateur,
        sens=recherche.tri.sens,
        par_defaut=recherche.tri.par_defaut,
        libelle=recherche.tri.libelle(),
    )


async def _rayon_servi(db: AsyncSession, recherche: Recherche) -> RayonServi | None:
    """The commune of the radius, from the referential; a 422 when it has none."""
    if recherche.rayon is None:
        return None
    ligne = (
        await db.execute(_CENTRE_SQL, {"code": recherche.rayon.code_insee})
    ).first()
    if ligne is None:
        raise ErreurApiError(
            422,
            "Critère de recherche invalide",
            f"rayon : aucune commune {recherche.rayon.code_insee} dans le référentiel",
        )
    code, nom, departement = ligne
    return RayonServi(
        code_insee=code, nom=nom, departement=departement, km=recherche.rayon.km
    )


def _sans_lecture(
    recherche: Recherche,
    hors: list[str],
    cles: tuple[str, ...],
    rayon: RayonServi | None,
) -> ResultatRecherche:
    """No served departement in the scope: nothing is read, nothing is invented."""
    return ResultatRecherche(
        criteres=_criteres_servis(recherche, {}),
        indicateurs=_indicateurs_servis(recherche),
        tri=_tri_servi(recherche),
        resultats=[],
        total=0,
        page=recherche.page,
        par_page=recherche.par_page,
        has_next=False,
        perimetre=Perimetre(
            communes=0, departements=[], departements_hors_couverture=hors, rayon=rayon
        ),
        ecartees=0,
        exclues=Exclues(
            total=0, par_critere={cle: {} for cle in cles}, hors_couverture=[]
        ),
        requete=recherche.requete(),
        fenetre_mediane_dvf=None,
    )


def _hebergements(
    scope: InstanceScope, servis: list[str]
) -> dict[str, dict[str, DatasetHosting]]:
    return {
        code: hosting_by_source(COMMUNE_SOURCE_KEYS, scope, code) for code in servis
    }


async def rechercher(
    db: AsyncSession, scope: InstanceScope, recherche: Recherche
) -> ResultatRecherche:
    """Communes of the scope meeting every criterion, with the excluded counted.

    A 503 of the synthesis (or of the fiche read of the listed communes)
    propagates: an outage is never an empty list (R-2).
    """
    cles = recherche.indicateurs()
    rayon = await _rayon_servi(db, recherche)
    servis, hors = _perimetre(scope, recherche)
    if not servis:
        return _sans_lecture(recherche, hors, cles, rayon)
    hebergements = _hebergements(scope, servis)
    heberges = {
        cle: [
            code
            for code in servis
            if hebergements[code][INDICATEURS[cle].source].etat == "heberge"
        ]
        for cle in cles
    }
    sources = sorted(
        {
            source
            for hosting in hebergements.values()
            for source, h in hosting.items()
            if h.etat == "heberge"
        }
    )
    select, params = construire_sql(recherche, heberges)
    params["territoires"] = servis
    await db.execute(_FIXER_BUDGET, {"valeur": str(BUDGET_MS)})
    ligne = await synthese_sous_barriere(db, sources, select, params)
    comptes, page_codes = ligne["comptes"], ligne["page"]
    exclues = await _exclues(
        db, scope, recherche, ligne["groupes"], comptes["exclues"], sources
    )
    resultats = []
    if page_codes:
        lues = {
            row["code_insee"]: row
            for row in await commune_synthese_par_codes(db, page_codes, sources)
        }
        for code in page_codes:
            served = apply_commune_coverage(lues[code], commune_coverage(scope, code))
            if served is None:
                raise LectureIncoherenteError(f"{code}: listed without a fiche")
            resultats.append(_commune_trouvee(recherche, served))
    fenetre = None
    if "dvf" in sources and any(INDICATEURS[c].source == "dvf" for c in cles):
        fenetre = await fenetre_mediane_commune(db)
    total = comptes["retenues"]
    return ResultatRecherche(
        criteres=_criteres_servis(recherche, ligne["plages"] or {}),
        indicateurs=_indicateurs_servis(recherche),
        tri=_tri_servi(recherche),
        resultats=resultats,
        total=total,
        page=recherche.page,
        par_page=recherche.par_page,
        has_next=recherche.page * recherche.par_page < total,
        perimetre=Perimetre(
            communes=comptes["perimetre"],
            departements=servis,
            departements_hors_couverture=hors,
            rayon=rayon,
        ),
        ecartees=comptes["ecartees"],
        exclues=exclues,
        requete=recherche.requete(),
        fenetre_mediane_dvf=fenetre,
    )
