"""Deterministic reading of a French sentence into whitelisted criteria (D-01).

No model and no text reaches SQL: the sentence is read by rules into the
criteria of :mod:`app.recherche.criteres`, and only their canonical query
string leaves this module. Reading order on the normalised sentence, each rule
consuming its characters so that no later rule reads them again (CONTEXT §
Grammaire): topics not served, closed vocabularies (ABC zone, DPE class),
distance around a commune (not served yet: said, never dropped), scope,
limit, numbers with comparator and unit, sort words, indicators and property
types. A binding pass ties each number to the nearest compatible indicator
without crossing another number. Whatever is left outside a short stop list
is reported as not understood: nothing is dropped silently, and a reading that
is not sure is shown, not applied.

Ported from the throwaway probe of the phase (``spike/analyseur.py``).
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import cast

from app.common.exceptions import ErreurApiError
from app.recherche.criteres import (
    INDICATEURS,
    MAX_CRITERES,
    MAX_DEPARTEMENTS,
    PAR_PAGE_MAX,
    Critere,
    Recherche,
    Sens,
    Tri,
    lire_critere,
    tri_par_defaut,
)
from app.recherche.lexique import (
    COMPARATEURS,
    EUROS_M2_MAX,
    EUROS_TOTAL_MIN,
    FAMILLES,
    HOMONYME_DOMINANT,
    HORS_SUJET,
    LEXIQUE,
    LOYER_EUROS_MAX,
    NOMBRE,
    RAISON_COMMUNE,
    RAISON_MOT,
    RAISON_RAYON,
    SEUILS_PROPOSES,
    STOP,
    TRIS,
    TYPES,
    UNITE,
)
from app.recherche.lieux import (
    NOMS_COURANTS,
    TERRITOIRES,
    Commune,
    Referentiel,
    normaliser,
)
from app.recherche.territoires import (
    ANCIENNES_REGIONS,
    DEPARTEMENTS_NOMS,
    REGIONS,
    ordre_departement,
)

LONGUEUR_MAX = 200

_OPS_TEXTE = {"<": "lt", "<=": "lte", ">": "gt", ">=": "gte"}
_ZONES = {"abis": "Abis", "a bis": "Abis", "a": "A", "b1": "B1", "b2": "B2", "c": "C"}
_DPE = ("A", "B", "C", "D", "E", "F", "G")


@dataclass(frozen=True)
class NonCompris:
    texte: str
    raison: str


@dataclass(frozen=True)
class Proposition:
    """A parameter the page may add in one gesture; never applied."""

    libelle: str
    parametre: str
    valeur: str


@dataclass(frozen=True)
class Ambiguite:
    texte: str
    choix: tuple[Commune, ...]


@dataclass(frozen=True)
class CritereLu:
    critere: Critere
    par_defaut: bool = False


@dataclass
class Lecture:
    """What the analyser read in a sentence, before it becomes a search."""

    criteres: list[CritereLu] = field(default_factory=list)
    departements: list[str] = field(default_factory=list)
    regions: list[str] = field(default_factory=list)
    tri: Tri | None = None
    limite: int | None = None
    non_compris: list[NonCompris] = field(default_factory=list)
    propositions: list[Proposition] = field(default_factory=list)
    ambiguites: list[Ambiguite] = field(default_factory=list)
    hypotheses: list[str] = field(default_factory=list)
    renvoi_fiche: Commune | None = None

    def recherche(self) -> Recherche:
        """The search the reading gives: criteria, scope, sort and page size."""
        criteres = tuple(lu.critere for lu in self.criteres)
        return Recherche(
            criteres=criteres,
            departements=tuple(self.departements),
            regions=tuple(self.regions),
            tri=self.tri or tri_par_defaut(criteres),
            par_page=self.limite or Recherche().par_page,
        )

    @property
    def classe(self) -> str:
        """``entier``, ``partiel`` or ``rien``: what the reading claims."""
        if not (self.criteres or self.departements or self.regions or self.tri):
            return "rien"
        if self.non_compris or self.propositions or self.ambiguites:
            return "partiel"
        return "entier"


@dataclass
class _Atome:
    debut: int
    genre: str  # ind, type, cond, tri
    valeur: object = None
    lie: bool = False


@dataclass(frozen=True)
class _Condition:
    op: str  # <, <=, >, >=, =, ..
    v1: Decimal
    v2: Decimal | None
    unite: str | None
    texte: str


def lire_nombre(texte: str) -> Decimal:
    """'2 000' -> 2000, '2,5k' -> 2500, '10.000' -> 10000, '1.5' -> 1.5."""
    t = texte.strip()
    mille = t.endswith("k")
    t = t.rstrip("k").strip()
    # Groups of three digits after a space or a dot are thousands; what follows
    # a last dot or comma is the decimal part (« 1.000.5 » is 1000.5).
    m = re.fullmatch(r"(\d+)((?:[ .]\d{3})*)(?:[.,](\d+))?", t)
    if m is None:  # pragma: no cover - NOMBRE only matches this form
        raise ValueError(texte)
    entier = m.group(1) + re.sub(r"[ .]", "", m.group(2))
    valeur = Decimal(f"{entier}.{m.group(3)}" if m.group(3) else entier)
    return valeur * 1000 if mille else valeur


def famille_unite(unite: str | None) -> str | None:
    u = (unite or "").strip()
    if not u:
        return None
    if "%" in u or "cent" in u:
        return "pct"
    if u.startswith("hab"):
        return "hab"
    if u == "km":
        return "km"
    if "mois" in u:
        return "eur_m2_mois"
    if ("m2" in u or "metre" in u) and re.search(r"€|eur|\be\b|^e", u):
        return "eur_m2"
    if "m2" in u or "metre" in u:
        return "m2"
    return "eur"


def _compatible(ind: str, unite: str | None, valeur: Decimal) -> bool:
    if ind == "prix":
        return unite in (None, "eur_m2") or (unite == "eur" and valeur <= EUROS_M2_MAX)
    if ind == "loyer":
        return unite in (None, "eur_m2", "eur_m2_mois") or (
            unite == "eur" and valeur <= LOYER_EUROS_MAX
        )
    if ind.startswith("annee_construction"):
        return unite is None and 1800 <= valeur <= 2100
    famille = FAMILLES.get(ind)
    if famille is None:
        return False
    return unite is None or unite == famille


def _normaliser_phrase(texte: str) -> str:
    s = normaliser(texte).replace("m²", "m2").replace("€", " € ")
    s = re.sub(r"(\d)\s*e\s*/\s*m2", r"\1 € m2", s)
    s = re.sub(r"(\d)e\b", r"\1 €", s)
    s = re.sub(r"\bm 2\b", "m2", s)
    s = re.sub(r"\bmetres? carres?\b", "m2", s)
    # Punctuation separates words; a comma between two digits stays a decimal
    # comma. Parentheses stay: "(44)" is a departement.
    s = re.sub(r"(?<!\d),|,(?!\d)|[;:!?\[\]\"«»]|\.(?!\d)", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _restes(s: str, pris: list[bool]) -> list[str]:
    morceaux: list[str] = []
    courant: list[str] = []
    for caractere, est_pris in zip(s, pris, strict=True):
        if est_pris:
            if courant:
                morceaux.append("".join(courant))
                courant = []
        else:
            courant.append(caractere)
    if courant:
        morceaux.append("".join(courant))
    return [m.strip() for m in morceaux if m.strip()]


class _Phrase:
    """The normalised sentence and the characters already read."""

    def __init__(self, texte: str):
        self.s = _normaliser_phrase(texte)
        self.pris = [False] * len(self.s)

    def libre(self, debut: int, fin: int) -> bool:
        return not any(self.pris[debut:fin])

    def prendre(self, debut: int, fin: int) -> None:
        for i in range(debut, fin):
            self.pris[i] = True

    def lire(self, motif: str) -> list[re.Match[str]]:
        """Matches of *motif* on free characters, each one taken."""
        prises = []
        for m in re.finditer(motif, self.s):
            if m.group(0).strip() and self.libre(m.start(), m.end()):
                self.prendre(m.start(), m.end())
                prises.append(m)
        return prises


class Analyseur:
    """Reads sentences against a commune referential."""

    def __init__(self, referentiel: Referentiel):
        self.ref = referentiel
        noms = sorted(TERRITOIRES, key=len, reverse=True)
        self._territoires = "|".join(re.escape(n) for n in noms)

    def analyser(self, texte: str) -> Lecture:
        if len(texte) > LONGUEUR_MAX:
            raise ErreurApiError(
                422,
                "Phrase trop longue",
                f"q : {LONGUEUR_MAX} caractères au plus",
            )
        phrase = _Phrase(texte)
        lecture = Lecture()
        atomes: list[_Atome] = []
        self._hors_sujet(phrase, lecture)
        self._vocabulaires(phrase, lecture)
        self._rayon(phrase, lecture)
        self._perimetre(phrase, lecture)
        self._limite(phrase, lecture)
        self._conditions(phrase, atomes)
        self._tris(phrase, atomes)
        self._indicateurs(phrase, atomes)
        atomes.sort(key=lambda a: a.debut)
        _Liaison(lecture, atomes, texte).lier()
        self._restes(phrase, lecture)
        _valider(lecture)
        return lecture

    # --- 1. topics not served --------------------------------------------
    def _hors_sujet(self, phrase: _Phrase, lecture: Lecture) -> None:
        for motif, raison in HORS_SUJET:
            for m in phrase.lire(motif):
                lecture.non_compris.append(NonCompris(m.group(0), raison))

    # --- 2. closed vocabularies -------------------------------------------
    def _vocabulaires(self, phrase: _Phrase, lecture: Lecture) -> None:
        zones = r"(?:a bis|abis|a|b1|b2|c)"
        for m in phrase.lire(rf"\bzones? ({zones}(?: (?:ou|et|,) {zones})*)\b"):
            lues = {_ZONES[z] for z in re.split(r" (?:ou|et|,) ", m.group(1))}
            zones_lues = ",".join(
                c for c in INDICATEURS["zone_abc"].classes if c in lues
            )
            lecture.criteres.append(
                CritereLu(lire_critere(f"zone_abc.in.{zones_lues}"))
            )
        for m in phrase.lire(
            r"\b(?:dpe|classe energetique|etiquette)(?: moyen| median| mediane)? "
            r"([a-g])(?: (ou mieux|ou plus|minimum|ou pire|ou moins|au mieux))?\b"
        ):
            lettre, sens = m.group(1).upper(), m.group(2) or ""
            rang = _DPE.index(lettre)
            classes: tuple[str, ...]
            if sens in ("ou mieux", "ou plus", "minimum"):
                classes = _DPE[: rang + 1]
            elif sens:
                classes = _DPE[rang:]
            else:
                classes = (lettre,)
            lecture.criteres.append(
                CritereLu(lire_critere(f"dpe_median.in.{','.join(classes)}"))
            )

    # --- 3. distance around a commune: read, said, not served -----------
    def _rayon(self, phrase: _Phrase, lecture: Lecture) -> None:
        s = phrase.s
        motif = (
            r"\b(?:(?:a moins de|dans un rayon de) (\d+) ?km (?:de|d|du|autour de)"
            r"|(?:pres|proche|autour|a cote|aux alentours|pas loin) (?:de|d|du))"
            r"( la| le| les)? "
        )
        for m in re.finditer(motif, s):
            if not phrase.libre(m.start(), m.end()):
                continue
            nom, fin = self._commune_en_tete(s, m.end(), m.group(2))
            if nom is None:
                continue
            suite = re.match(r" (?:a moins de|dans un rayon de) (\d+) ?km\b", s[fin:])
            if suite:
                fin += suite.end()
            phrase.prendre(m.start(), fin)
            lecture.non_compris.append(NonCompris(s[m.start() : fin], RAISON_RAYON))
            choix = self._choix(nom, lecture)
            if len(choix) == 1:
                departement = choix[0].departement
                nom_dep = DEPARTEMENTS_NOMS.get(departement)
                if nom_dep is not None:
                    lecture.propositions.append(
                        Proposition(
                            f"Chercher en {nom_dep} ({departement}), "
                            f"le département de {choix[0].nom}",
                            "dep",
                            departement,
                        )
                    )

    def _commune_en_tete(
        self, s: str, debut: int, article: str | None
    ) -> tuple[str | None, int]:
        """Longest commune name starting at *debut* (an article kept when named)."""
        mots = s[debut:].split(" ")
        for n in range(min(self.ref.max_mots, len(mots)), 0, -1):
            nom = " ".join(mots[:n])
            avec_article = f"{article.strip()} {nom}" if article else None
            if avec_article and avec_article in self.ref.index:
                return avec_article, debut + len(nom)
            if nom in self.ref.index and nom not in STOP:
                return nom, debut + len(nom)
        return None, debut

    def _choix(self, nom: str, lecture: Lecture) -> tuple[Commune, ...]:
        """The communes a name designates: one, or several to choose from."""
        choix = tuple(self.ref.index[nom])
        if len(choix) > 1 and choix[0].population >= HOMONYME_DOMINANT * max(
            choix[1].population, 1
        ):
            lecture.hypotheses.append(
                f"« {nom} » lu comme {choix[0].nom} ({choix[0].departement}) : "
                f"{len(choix) - 1} autre(s) commune(s) de ce nom, bien moins peuplée(s)"
            )
            return choix[:1]
        if len(choix) > 1:
            lecture.ambiguites.append(Ambiguite(nom, choix))
        return choix

    # --- 4. scope ---------------------------------------------------------
    def _perimetre(self, phrase: _Phrase, lecture: Lecture) -> None:
        deps: list[str] = []
        apres = r"(?! ?(?:\d{3}\b|%|€|eur|hab|km|m2|k\b))"
        for m in re.finditer(
            rf"\b(?:dans le|du|en) (\d{{2,3}}|2a|2b)\b{apres}", phrase.s
        ):
            code = m.group(1).upper()
            if phrase.libre(m.start(), m.end()) and code in DEPARTEMENTS_NOMS:
                phrase.prendre(m.start(), m.end())
                deps.append(code)
        for m in re.finditer(r"\((\d{2,3}|2a|2b)\)", phrase.s):
            code = m.group(1).upper()
            if phrase.libre(m.start(), m.end()) and code in DEPARTEMENTS_NOMS:
                phrase.prendre(m.start(), m.end())
                deps.append(code)
        prep = (
            r"(?:en|dans|dans le|dans la|dans les|dans l|du|de la|de l|de|des|et"
            r"|et le|et la|et l|pour)"
        )
        for m in re.finditer(rf"(?:\b{prep} )?\b({self._territoires})\b", phrase.s):
            if not phrase.libre(m.start(), m.end()):
                continue
            nom = m.group(1)
            avec_prep = m.group(0) != nom
            if not avec_prep and (nom in NOMS_COURANTS or nom in self.ref.index):
                continue
            phrase.prendre(m.start(), m.end())
            territoire = TERRITOIRES[nom]
            if territoire.genre == "dep":
                deps.append(territoire.code)
            elif territoire.genre == "region":
                lecture.regions.append(territoire.code)
            else:
                anciens = ANCIENNES_REGIONS[territoire.code]
                deps.extend(anciens)
                lecture.hypotheses.append(
                    f"{territoire.code} lue comme ses départements d'avant 2016 : "
                    f"{', '.join(anciens)}"
                )
        lecture.departements = sorted(dict.fromkeys(deps), key=ordre_departement)
        lecture.regions = list(dict.fromkeys(lecture.regions))

    # --- 5. limit -----------------------------------------------------------
    def _limite(self, phrase: _Phrase, lecture: Lecture) -> None:
        for m in phrase.lire(
            r"\btop (\d+)\b|\bles (\d+) (?:premieres?|communes|villes)\b"
            r"|\b(\d+) premieres?\b"
        ):
            limite = int(next(g for g in m.groups() if g))
            if 1 <= limite <= PAR_PAGE_MAX:
                lecture.limite = limite
            else:
                lecture.non_compris.append(
                    NonCompris(m.group(0), f"{PAR_PAGE_MAX} communes au plus par page")
                )

    # --- 6. numbers -------------------------------------------------------
    def _conditions(self, phrase: _Phrase, atomes: list[_Atome]) -> None:
        comparateurs = "|".join(
            f"(?P<c{i}>{c})" for i, (c, _) in enumerate(COMPARATEURS)
        )
        motif = (
            rf"(?:\b(?:a )?(?:entre) (?P<a>{NOMBRE}) ?(?P<ua>{UNITE}) et "
            rf"(?P<b>{NOMBRE})(?P<ub>{UNITE}))"
            rf"|(?:(?:{comparateurs}) ?(?:les |la |a )?(?P<n>{NOMBRE})(?P<u>{UNITE}))"
            rf"|(?:\b(?:a )?(?P<n2>{NOMBRE})(?P<u2>{UNITE}) ?"
            rf"(?P<post>max(?:imum)?|min(?:imum)?)?)"
        )
        for m in phrase.lire(motif):
            if m.group("a"):
                condition = _Condition(
                    "..",
                    lire_nombre(m.group("a")),
                    lire_nombre(m.group("b")),
                    famille_unite(m.group("ub") or m.group("ua")),
                    m.group(0),
                )
            elif m.group("n"):
                i = next(i for i in range(len(COMPARATEURS)) if m.group(f"c{i}"))
                op = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">="}[
                    COMPARATEURS[i][1]
                ]
                condition = _Condition(
                    op,
                    lire_nombre(m.group("n")),
                    None,
                    famille_unite(m.group("u")),
                    m.group(0),
                )
            else:
                post = m.group("post") or ""
                op = "<=" if post.startswith("max") else ">=" if post else "="
                condition = _Condition(
                    op,
                    lire_nombre(m.group("n2")),
                    None,
                    famille_unite(m.group("u2")),
                    m.group(0),
                )
            atomes.append(_Atome(m.start(), "cond", condition))

    # --- 7. sort words, 8. indicators and types -----------------------------
    def _tris(self, phrase: _Phrase, atomes: list[_Atome]) -> None:
        for motif, sens, cible in TRIS:
            atomes.extend(
                _Atome(m.start(), "tri", (sens, cible)) for m in phrase.lire(motif)
            )

    def _indicateurs(self, phrase: _Phrase, atomes: list[_Atome]) -> None:
        for expression in sorted(LEXIQUE, key=len, reverse=True):
            atomes.extend(
                _Atome(m.start(), "ind", LEXIQUE[expression])
                for m in phrase.lire(rf"\b{re.escape(expression)}\b")
            )
        for mot, genre in TYPES.items():
            atomes.extend(
                _Atome(m.start(), "type", genre) for m in phrase.lire(rf"\b{mot}\b")
            )

    # --- 10. what is left -----------------------------------------------------
    def _restes(self, phrase: _Phrase, lecture: Lecture) -> None:
        for reste in _restes(phrase.s, phrase.pris):
            mots = reste.split()
            i = 0
            while i < len(mots):
                for n in range(min(self.ref.max_mots, len(mots) - i), 0, -1):
                    nom = " ".join(mots[i : i + n])
                    if (
                        nom in self.ref.index
                        and (n > 1 or len(nom) > 3)
                        and nom not in STOP
                    ):
                        choix = self._choix(nom, lecture)
                        if len(choix) == 1:
                            lecture.renvoi_fiche = choix[0]
                        lecture.non_compris.append(NonCompris(nom, RAISON_COMMUNE))
                        mots[i : i + n] = ["\0"] * n
                        i += n - 1
                        break
                i += 1
            for mot in mots:
                if (
                    mot != "\0"
                    and mot not in STOP
                    and not mot.isdigit()
                    and re.search(r"\w", mot)
                ):
                    lecture.non_compris.append(NonCompris(mot, RAISON_MOT))


class _Liaison:
    """Binding of numbers, sorts and lone indicators (rule 9)."""

    def __init__(self, lecture: Lecture, atomes: list[_Atome], texte: str):
        self.lecture = lecture
        self.atomes = atomes
        self.texte = normaliser(texte)
        self.types = [a for a in atomes if a.genre == "type"]
        self.inds = [a for a in atomes if a.genre == "ind"]
        genres = {a.valeur for a in self.types}
        self.type_unique = next(iter(genres)) if len(genres) == 1 else None

    def resoudre(self, generique: str, pres_de: int) -> tuple[str, bool]:
        """(key, par_defaut) of a generic price or rent, by the type said."""
        if generique not in ("prix", "loyer"):
            return generique, False
        genre = self.type_unique
        if genre is None and self.types:
            genre = min(self.types, key=lambda a: abs(a.debut - pres_de)).valeur
        if genre is None:
            # D-06 ([VI-3]): a rent without type is an apartment's, a price
            # without type is every residential sale; both said « par défaut ».
            return ("loyer_appartement" if generique == "loyer" else "prix_m2"), True
        return f"{generique}_{genre}", False

    def lier(self) -> None:
        self._conditions()
        self._tris()
        self._seuls()

    def _ajouter(self, cle: str, op: str, cond: _Condition, par_defaut: bool) -> None:
        if op == "..":
            assert cond.v2 is not None
            texte = f"{cle}.between.{cond.v1}..{cond.v2}"
        else:
            texte = f"{cle}.{_OPS_TEXTE[op]}.{cond.v1}"
        try:
            critere = lire_critere(texte)
        except ErreurApiError:
            self.lecture.non_compris.append(
                NonCompris(cond.texte.strip(), "valeur hors des valeurs plausibles")
            )
            return
        self.lecture.criteres.append(CritereLu(critere, par_defaut))

    def _conditions(self) -> None:
        conds = [a for a in self.atomes if a.genre == "cond"]
        for k, atome in enumerate(conds):
            cond: _Condition = atome.valeur  # type: ignore[assignment]
            avant = conds[k - 1].debut if k else -1
            apres = conds[k + 1].debut if k + 1 < len(conds) else 10**9
            candidats = sorted(
                (i for i in self.inds if avant < i.debut < atome.debut),
                key=lambda i: -i.debut,
            )
            candidats += sorted(
                (i for i in self.inds if atome.debut < i.debut < apres),
                key=lambda i: i.debut,
            )
            cle = None
            for ind in candidats:
                if _compatible(str(ind.valeur), cond.unite, cond.v1):
                    ind.lie = True
                    cle = str(ind.valeur)
                    break
            if cle is None:
                cle = self._par_unite(cond)
                if cle is None:
                    continue
            op = cond.op
            if cle == "annee_construction_apres":
                op, cle = ">", "annee_construction"
            elif cle == "annee_construction_avant":
                op, cle = "<", "annee_construction"
            cle, par_defaut = self.resoudre(cle, atome.debut)
            if op == "=":
                self.lecture.non_compris.append(
                    NonCompris(cond.texte.strip(), "nombre sans comparateur")
                )
            else:
                self._ajouter(cle, op, cond, par_defaut)

    def _refuser(self, cond: _Condition, raison: str, lie: str | None = None) -> None:
        self.lecture.non_compris.append(NonCompris(cond.texte.strip(), raison))
        # Recognised but refused: its indicator is spoken for.
        for ind in self.inds:
            if lie is not None and ind.valeur == lie:
                ind.lie = True

    def _par_unite(self, cond: _Condition) -> str | None:
        unite, valeur = cond.unite, cond.v1
        if any(i.valeur == "taxe_fonciere" for i in self.inds) and unite in (
            "eur",
            "eur_m2",
        ):
            self._refuser(
                cond,
                "montant de taxe d'un logement : seul le taux (%) est servi",
                "taxe_fonciere",
            )
            return None
        if unite == "hab":
            return "population"
        if unite == "eur_m2":
            return "prix"
        if unite == "eur_m2_mois":
            return "loyer"
        if unite == "m2":
            self._refuser(cond, "surface d'un logement : non servie")
            return None
        contexte_prix = bool(self.types) or any(i.valeur == "prix" for i in self.inds)
        if contexte_prix and unite in ("eur", None):
            if valeur >= EUROS_TOTAL_MIN:
                self._refuser(
                    cond,
                    "prix total d'un logement : seul le prix au m² est servi",
                    "prix",
                )
                return None
            if valeur <= EUROS_M2_MAX:
                return "prix"
            self._refuser(cond, "montant ambigu : prix au m² ou prix total ?")
            return None
        self._refuser(cond, "nombre sans indicateur")
        return None

    def _tris(self) -> None:
        for atome in (a for a in self.atomes if a.genre == "tri"):
            sens, cible = cast(tuple[Sens, str], atome.valeur)
            cle = None
            if cible == "prix":
                if any(
                    c.critere.definition.source == "dvf"
                    and c.critere.indicateur != "ventes"
                    for c in self.lecture.criteres
                ):
                    continue  # « pas cher » is absorbed by a price threshold (D-06)
                cle = "prix"
            elif cible in ("avant", "apres"):
                voisins = [
                    i
                    for i in self.inds
                    if (
                        i.debut > atome.debut
                        if cible == "apres"
                        else i.debut < atome.debut
                    )
                ]
                if voisins:
                    cle = str(
                        min(voisins, key=lambda i: abs(i.debut - atome.debut)).valeur
                    )
            else:
                cle = cible
            if cle is None or cle.startswith("annee_construction_"):
                self.lecture.non_compris.append(
                    NonCompris("tri", "ordre demandé sans indicateur reconnu")
                )
                continue
            for ind in self.inds:
                if ind.valeur == cle:
                    ind.lie = True
            cle, par_defaut = self.resoudre(cle, atome.debut)
            self.lecture.tri = Tri(cle, sens, par_defaut=par_defaut)

    def _seuls(self) -> None:
        """Indicators said without a number: « sans X », proposal, or said."""
        for ind in self.inds:
            if ind.lie:
                continue
            valeur = str(ind.valeur)
            if re.search(rf"\bsans {re.escape(valeur[:6])}", self.texte):
                cle, par_defaut = self.resoudre(valeur, ind.debut)
                try:
                    critere = lire_critere(f"{cle}.lte.0")
                except ErreurApiError:
                    continue
                self.lecture.criteres.append(CritereLu(critere, par_defaut))
                continue
            if valeur == "prix" and (
                self.lecture.renvoi_fiche
                or any(
                    c.critere.indicateur.startswith("prix")
                    for c in self.lecture.criteres
                )
                or (self.lecture.tri and self.lecture.tri.indicateur.startswith("prix"))
            ):
                continue
            cle, _ = self.resoudre(valeur, ind.debut)
            if cle not in INDICATEURS:
                continue
            seuil = SEUILS_PROPOSES.get(cle)
            if seuil is not None:
                critere = lire_critere(f"{cle}.{seuil[0]}.{seuil[1]}")
                self.lecture.propositions.append(
                    Proposition(critere.libelle(), "f", critere.parametre())
                )
            nom = INDICATEURS[cle].nom
            self.lecture.non_compris.append(
                NonCompris(
                    nom,
                    "indicateur sans seuil : précisez une valeur"
                    + (" (une valeur vous est proposée)" if seuil else ""),
                )
            )


def _valider(lecture: Lecture) -> None:
    """Caps of D-08: a criterion beyond them is said, never silently dropped."""
    pris: set[tuple[str, str]] = set()
    gardes: list[CritereLu] = []
    for lu in lecture.criteres:
        cotes = {"lt": ("haut",), "lte": ("haut",), "gt": ("bas",), "gte": ("bas",)}
        cles = {
            (lu.critere.indicateur, c)
            for c in cotes.get(lu.critere.op, ("bas", "haut"))
        }
        if cles & pris or len(gardes) >= MAX_CRITERES:
            lecture.non_compris.append(
                NonCompris(lu.critere.libelle(), "critère en double ou en trop")
            )
            continue
        pris |= cles
        gardes.append(lu)
    lecture.criteres = gardes
    if len(lecture.departements) > MAX_DEPARTEMENTS:
        lecture.non_compris.append(
            NonCompris(
                ", ".join(lecture.departements[MAX_DEPARTEMENTS:]),
                f"{MAX_DEPARTEMENTS} départements au plus",
            )
        )
        lecture.departements = lecture.departements[:MAX_DEPARTEMENTS]
    lecture.regions = [r for r in lecture.regions if r in REGIONS]
