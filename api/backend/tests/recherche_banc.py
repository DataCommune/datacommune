"""Scoring of the search bench: what the page would execute, against the readings.

The bench (``tests/data/recherche_banc.json``) holds 126 sentences written
blind on 2026-12-01, each with its acceptable readings in a canonical form of
the **executed** query string, not of the reading: a sort read then lost on its
way to the URL is not read. Canonical items: ``prix_maison<2000``,
``prix_appartement=2000..3000``, ``zone_abc=A,B1``, ``dpe_median<=D``,
``dep=23,36``, ``region=53``, ``rayon=44109:20`` (``rayon=?saint denis:20`` when
the commune must be chosen), ``tri=prix_m2:asc``, ``limite=10``,
``fiche=59350`` (a commune named alone: its page answers; ``fiche=?<name>``
when homonyms must be chosen). A sort equal to the default sort of the
criteria is not written, as the page does not write it.

A reader (:class:`Lecteur`) turns a sentence into a :class:`Lecture`: the
rules analyser today, the model behind its server checks later. Verdicts, in
this order, one per sentence:

- ``exact``: the executed search is one of the acceptable readings, and the
  page says what it must say;
- ``faux``: a filter applied that no acceptable reading has (criterion, place,
  radius) — the grave error, a plausible wrong list;
- ``seuil inventé``: the only wrong filters are thresholds on an indicator the
  sentence named without a value;
- ``ordre ou renvoi faux``: only the sort, the limit or a link to a commune
  page is wrong;
- ``incomplet, dit``: nothing wrong, something missing, and the page says so;
- ``muet``: nothing wrong, something missing or unsaid, and the page is silent.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qsl

from app.recherche.analyse import Lecture
from app.recherche.criteres import INDICATEURS
from app.recherche.lieux import Commune, Referentiel
from app.recherche.territoires import ordre_departement

DATA = Path(__file__).parent / "data"
VERDICTS = (
    "exact",
    "faux",
    "seuil inventé",
    "ordre ou renvoi faux",
    "incomplet, dit",
    "muet",
)
SYMBOLES = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


class Lecteur(Protocol):
    """A way of reading a sentence: the rules analyser, or the model."""

    def __call__(self, phrase: str) -> Lecture: ...


@dataclass(frozen=True)
class Resultat:
    """What the page executes for a sentence, and whether it says something."""

    canon: tuple[str, ...]
    signale: bool
    requete: str


def referentiel_de_test() -> Referentiel:
    """The commune subset the test sentences name (see ``recherche_communes.tsv``)."""
    communes = []
    for ligne in (DATA / "recherche_communes.tsv").read_text("utf-8").splitlines():
        code, nom, departement, population = ligne.split("\t")
        communes.append(Commune(code, nom, departement, int(population)))
    return Referentiel(communes)


def charger_banc() -> list[dict]:
    return json.loads((DATA / "recherche_banc.json").read_text("utf-8"))["phrases"]


def _nombre(texte: str) -> str:
    valeur = Decimal(texte)
    if valeur == valeur.to_integral_value():
        return str(int(valeur))
    return str(valeur.normalize())


def canon_requete(requete: str) -> list[str]:
    """The canonical items of a criteria query string (what the page executes)."""
    sortie: list[str] = []
    deps: list[str] = []
    for cle, valeur in parse_qsl(requete, keep_blank_values=True):
        if cle == "f":
            sortie.append(_canon_critere(valeur))
        elif cle == "dep":
            deps.append(valeur)
        elif cle == "region":
            sortie.append(f"region={valeur}")
        elif cle == "rayon":
            code, km = valeur.split(".")
            sortie.append(f"rayon={code}:{km}")
        elif cle == "tri":
            ind, sens = valeur.split(".")
            sortie.append(f"tri={ind}:{sens}")
        elif cle == "par_page":
            sortie.append(f"limite={valeur}")
    if deps:
        ordre = sorted(dict.fromkeys(deps), key=ordre_departement)
        sortie.append("dep=" + ",".join(ordre))
    return sorted(sortie)


def _canon_critere(valeur: str) -> str:
    ind, op, val = valeur.split(".", 2)
    if op == "between":
        bas, haut = val.split("..")
        return f"{ind}={_nombre(bas)}..{_nombre(haut)}"
    if op == "in":
        return _canon_classes(ind, val.split(","))
    return f"{ind}{SYMBOLES[op]}{_nombre(val)}"


def _canon_classes(indicateur: str, classes: list[str]) -> str:
    """DPE classes from one end of the scale read as a bound (« D or better »)."""
    ordre = INDICATEURS[indicateur].classes
    if indicateur == "dpe_median" and len(classes) > 1:
        if tuple(classes) == ordre[: len(classes)]:
            return f"dpe_median<={classes[-1]}"
        if tuple(classes) == ordre[-len(classes) :]:
            return f"dpe_median>={classes[0]}"
    return f"{indicateur}={','.join(classes)}"


def resultat(lecture: Lecture) -> Resultat:
    """What the page executes for a reading, and whether it says something."""
    requete = "" if lecture.classe == "rien" else lecture.recherche().requete()
    canon = canon_requete(requete)
    if lecture.rayon_a_choisir is not None:
        nom, km = lecture.rayon_a_choisir
        canon.append(f"rayon=?{nom}:{km}")
    if lecture.renvoi_fiche is not None:
        canon.append(f"fiche={lecture.renvoi_fiche.code_insee}")
    for ambiguite in lecture.ambiguites:
        choix = lecture.rayon_a_choisir
        if choix is None or ambiguite.texte != choix[0]:
            canon.append(f"fiche=?{ambiguite.texte}")
    signale = bool(
        lecture.non_compris
        or lecture.propositions
        or lecture.ambiguites
        or lecture.rayon_a_choisir
    )
    return Resultat(tuple(sorted(canon)), signale, requete)


def _cle(item: str) -> str:
    return re.split(r"[<>=]", item, maxsplit=1)[0]


def juger(phrase: dict, res: Resultat) -> str:
    """The verdict of one sentence (see the module docstring)."""
    canon = set(res.canon)
    lectures = phrase["lectures"]
    for lecture in lectures:
        if canon == set(lecture["canon"]) and (res.signale or not lecture["signal"]):
            return "exact"
    union = set().union(*(set(lecture["canon"]) for lecture in lectures))
    faux = canon - union
    # A wrong link to a commune page (« bretagne » is also a commune name) is
    # noise next to the results, not a filter: counted with a wrong sort.
    filtres = [i for i in faux if _cle(i) not in ("tri", "limite", "fiche")]
    inventes = [i for i in filtres if _cle(i) in phrase["vague"]]
    if len(filtres) > len(inventes):
        return "faux"
    if inventes:
        return "seuil inventé"
    if faux:
        return "ordre ou renvoi faux"
    return "incomplet, dit" if res.signale else "muet"


def verdicts(lecteur: Lecteur, banc: list[dict]) -> dict[int, tuple[str, Resultat]]:
    """Sentence id -> (verdict, what the page executes)."""
    sortie = {}
    for phrase in banc:
        res = resultat(lecteur(phrase["q"]))
        sortie[phrase["id"]] = (juger(phrase, res), res)
    return sortie


def noter(lecteur: Lecteur, banc: list[dict]) -> Counter[str]:
    """How many sentences get each verdict."""
    return Counter(v for v, _ in verdicts(lecteur, banc).values())


def expliquer(banc: list[dict], jugees: dict[int, tuple[str, Resultat]], ids) -> str:
    """One line per sentence: verdict, executed URL, first acceptable reading."""
    par_id = {p["id"]: p for p in banc}
    lignes = []
    for i in sorted(ids):
        verdict, res = jugees[i]
        attendu = " ".join(par_id[i]["lectures"][0]["canon"]) or "—"
        lignes.append(
            f"  #{i} {verdict}: {par_id[i]['q']!r}\n"
            f"      executed ?{res.requete} -> {' '.join(res.canon) or '—'}"
            f"{' (said)' if res.signale else ''}\n"
            f"      expected {attendu}"
        )
    return "\n".join(lignes)


def charger_lectures_modele() -> dict[int, dict]:
    """Bench id -> the model's recorded closed-schema output (real run, 2026-12-02)."""
    chemin = DATA / "recherche_banc_lectures_modele.json"
    donnees = json.loads(chemin.read_text("utf-8"))
    return {ligne["id"]: ligne["sortie"] for ligne in donnees["lectures"]}


def transport_rejoue(sorties: dict[str, dict]):
    """A fake provider answering each sentence with its recorded output.

    Built on the SDK's own HTTP library, so the whole client path runs: request,
    response parsing, usage, stop reason. A sentence without a recorded output
    is a server error, which the route turns into the rules' reading.
    """
    import httpx2  # the model's SDK; imported here so the rules bench needs none

    def repondre(requete: httpx2.Request) -> httpx2.Response:
        phrase = json.loads(requete.content)["messages"][0]["content"]
        if phrase not in sorties:
            return httpx2.Response(500, json={"type": "error", "error": {}})
        return httpx2.Response(
            200,
            json={
                "id": "msg_banc",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": json.dumps(sorties[phrase])}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 50, "output_tokens": 150},
            },
        )

    return httpx2.MockTransport(repondre)
