"""Real trial of the model reading on the search bench, by hand, never in CI.

Every sentence of ``tests/data/recherche_banc.json`` is read by the real client
of :mod:`app.recherche.modele` (the provider is called: it costs money), its
output validated by :func:`app.recherche.lecture_modele.lecture_depuis_sortie`,
then judged as the CI bench judges it: the model alone, and the hybrid of the
route (the rules when they read the whole sentence). The run stops before the
budget is exceeded. Refused under ``CI`` and without a key.

The key is read from ``RECHERCHE_MODELE_CLE`` only: never printed, written or
logged. The raw outputs go to a folder outside the repository, one JSON line per
sentence (id, output or reason of the failure, latency, cost).

Usage (from ``api/backend``):

    uv run python -m scripts.recherche_banc_essai --budget 0.10 --sorties <folder>
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

from app.recherche.analyse import Analyseur, Lecture
from app.recherche.lecture_modele import lecture_depuis_sortie
from app.recherche.modele import ClientModele, ModeleIndisponibleError
from tests.recherche_banc import charger_banc, referentiel_de_test, verdicts

DEPOT = Path(__file__).resolve().parents[3]


def refus(arguments: argparse.Namespace) -> str | None:
    """Why the trial must not run, or None."""
    if os.environ.get("CI"):
        return "jamais en CI : l'essai appelle le fournisseur et coûte"
    if not os.environ.get("RECHERCHE_MODELE_CLE"):
        return "RECHERCHE_MODELE_CLE absente"
    if arguments.budget <= 0 or arguments.budget > 1:
        return "budget entre 0 et 1 $"
    sorties = Path(arguments.sorties).resolve()
    if sorties == DEPOT or DEPOT in sorties.parents:
        return "les sorties brutes vont hors du dépôt"
    return None


async def lire_tout(
    client: ClientModele, banc: list[dict], budget: float
) -> tuple[dict[int, dict], float]:
    """id -> raw record; stops before *budget* (USD) is exceeded."""
    lignes: dict[int, dict] = {}
    total = 0.0
    for phrase in banc:
        if total >= budget:
            break
        debut = time.perf_counter()
        ligne: dict = {"id": phrase["id"]}
        try:
            sortie, usage = await client.lire(phrase["q"])
            ligne.update(sortie=sortie, cout_usd=usage.cout_usd)
        except ModeleIndisponibleError as exc:
            cout = exc.usage.cout_usd if exc.usage else 0.0
            ligne.update(sortie=None, raison=exc.raison, cout_usd=cout)
        ligne["latence_s"] = round(time.perf_counter() - debut, 3)
        total += ligne["cout_usd"]
        lignes[phrase["id"]] = ligne
    return lignes, total


def juger(banc: list[dict], lignes: dict[int, dict]) -> dict[str, Counter[str]]:
    referentiel = referentiel_de_test()
    regles = Analyseur(referentiel).analyser
    joues = [p for p in banc if p["id"] in lignes]
    par_phrase = {p["q"]: lignes[p["id"]]["sortie"] for p in joues}

    def modele(phrase: str) -> Lecture:
        sortie = par_phrase[phrase]
        if sortie is None:
            return Lecture()
        return lecture_depuis_sortie(sortie, phrase, referentiel)

    def hybride(phrase: str) -> Lecture:
        lecture = regles(phrase)
        if lecture.classe == "entier" or par_phrase[phrase] is None:
            return lecture
        return modele(phrase)

    return {
        nom: Counter(v for v, _ in verdicts(lecteur, joues).values())
        for nom, lecteur in (("modele", modele), ("hybride", hybride))
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--budget", type=float, required=True, help="USD, au plus 1")
    parser.add_argument("--sorties", required=True, help="dossier hors du dépôt")
    parser.add_argument("--modele", default="claude-haiku-5-5")
    parser.add_argument("--delai", type=float, default=4.0)
    arguments = parser.parse_args(argv)
    motif = refus(arguments)
    if motif:
        print(f"REFUS {motif}", file=sys.stderr)
        return 2
    banc = charger_banc()
    client = ClientModele(
        os.environ["RECHERCHE_MODELE_CLE"], arguments.modele, arguments.delai
    )
    lignes, total = asyncio.run(lire_tout(client, banc, arguments.budget))
    dossier = Path(arguments.sorties)
    dossier.mkdir(parents=True, exist_ok=True)
    horodatage = time.strftime("%Y%m%d-%H%M%S")
    fichier = dossier / f"essai-{arguments.modele}-{horodatage}.jsonl"
    with fichier.open("w", encoding="utf-8") as sortie:
        for ligne in lignes.values():
            sortie.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    latences = sorted(ligne["latence_s"] for ligne in lignes.values())
    p95 = latences[min(len(latences) - 1, int(0.95 * len(latences)))]
    echecs = Counter(ligne.get("raison") for ligne in lignes.values())
    del echecs[None]
    print(f"ESSAI phrases={len(lignes)}/{len(banc)} cout_usd={total:.4f}")
    print(f"LATENCE mediane_s={statistics.median(latences):.2f} p95_s={p95:.2f}")
    print(f"ECHECS {dict(echecs)}")
    for nom, compte in juger(banc, lignes).items():
        print(f"VERDICTS {nom} {dict(compte)}")
    print(f"SORTIES {fichier}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
