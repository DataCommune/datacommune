"""Extract the commune subset the search tests need from the full referential.

The sentence analyser of ``/recherche`` only looks a commune name up as a word
sequence of the normalised sentence, possibly behind an article (« la
rochelle »). The communes whose normalised name is such a sequence, with an
article added or removed, and all their homonyms, therefore read every test
sentence exactly as the full referential (about 35 000 communes, not
versioned) does. The test file ``tests/data/recherche_communes.tsv`` is that
subset; this script is its only writer.

Sentences come from the JSON test data (``texte`` of the corpus files, ``q``
of the bench) and from every string literal of the given Python test files,
so the sentences written in the tests are covered too. Output: one commune per
line, ``code<TAB>name<TAB>departement<TAB>population``, sorted by code:
deterministic.

Usage (from ``api/backend``, the full referential exported from the work
base, same columns):

    uv run python -m scripts.sous_referentiel_communes <communes.tsv> \\
        tests/data/recherche_corpus.json tests/data/recherche_corpus_temoin.json \\
        tests/data/recherche_banc.json tests/test_recherche_analyse.py \\
        > tests/data/recherche_communes.tsv
"""

import ast
import json
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

from app.recherche.analyse import _normaliser_phrase
from app.recherche.lieux import normaliser

ARTICLES = ("le", "la", "les", "l")
# Keys that hold a sentence in the JSON test data.
CLES_PHRASE = ("texte", "q")


def _phrases_json(donnees: object) -> Iterator[str]:
    if isinstance(donnees, dict):
        for cle, valeur in donnees.items():
            if cle in CLES_PHRASE and isinstance(valeur, str):
                yield valeur
            else:
                yield from _phrases_json(valeur)
    elif isinstance(donnees, list):
        for element in donnees:
            yield from _phrases_json(element)


def _phrases_python(source: str) -> Iterator[str]:
    for noeud in ast.walk(ast.parse(source)):
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
            yield noeud.value


def phrases(chemins: Iterable[Path]) -> list[str]:
    """Every sentence of the given test files, in file order."""
    sortie: list[str] = []
    for chemin in chemins:
        texte = chemin.read_text("utf-8")
        if chemin.suffix == ".json":
            sortie.extend(_phrases_json(json.loads(texte)))
        elif chemin.suffix == ".py":
            sortie.extend(_phrases_python(texte))
        else:
            raise SystemExit(f"type de fichier non lu : {chemin}")
    return sortie


def sequences(phrase: str) -> set[str]:
    """Word sequences of the sentence as the analyser reads it, articles too."""
    mots = _normaliser_phrase(phrase).split()
    vues: set[str] = set()
    for debut in range(len(mots)):
        for fin in range(debut + 1, len(mots) + 1):
            suite = " ".join(mots[debut:fin])
            vues.add(suite)
            vues.update(f"{article} {suite}" for article in ARTICLES)
            if mots[debut] in ARTICLES and fin > debut + 1:
                vues.add(" ".join(mots[debut + 1 : fin]))
    return vues


def sous_referentiel(lignes: Iterable[str], textes: Iterable[str]) -> list[str]:
    """The referential lines whose normalised name is a sequence of a sentence."""
    voulues: set[str] = set()
    for texte in textes:
        voulues |= sequences(texte)
    gardees = [ligne for ligne in lignes if normaliser(ligne.split("\t")[1]) in voulues]
    return sorted(gardees, key=lambda ligne: ligne.split("\t")[0])


def main(arguments: list[str]) -> int:
    if len(arguments) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    referentiel, *fichiers = (Path(a) for a in arguments)
    lignes = [ligne for ligne in referentiel.read_text("utf-8").splitlines() if ligne]
    for ligne in sous_referentiel(lignes, phrases(fichiers)):
        sys.stdout.buffer.write((ligne + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
