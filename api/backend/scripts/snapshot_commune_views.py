"""Write the frozen copy of the commune view chain into a snapshot migration.

A migration never imports the application (tests/test_migrations_never_import_app.py),
so the migration that changes the chain carries a copy of
``commune_synthese_statements()`` and ``COMMUNE_VIEW_NAMES``;
tests/test_commune_view_migration_snapshot.py fails on any difference. This
script writes that copy instead of retyping it: it replaces, in the given
migration, everything from the ``VIEW_NAMES`` assignment to the end of the
``STATEMENTS`` tuple, then formats the file with ruff.

Only for a migration that has not left its branch: a migration applied
somewhere is never edited (see the docstring of app/commune/matview_ddl.py).

From api/backend:
    uv run python -m scripts.snapshot_commune_views \
        migrations/versions/117_carte_nationale.py
"""

import argparse
import ast
import subprocess
import sys
from pathlib import Path

from app.commune.matview_ddl import COMMUNE_VIEW_NAMES, commune_synthese_statements

_DEBUT = "VIEW_NAMES: tuple[str, ...] = ("
_ENONCES = "STATEMENTS: tuple[str, ...] = ("


def _litteral(enonce: str) -> str:
    """A Python literal whose value is *enonce*, as the migrations write it."""
    if "\\" in enonce or '"""' in enonce:
        raise ValueError("statement not writable as a plain literal")
    if "\n" in enonce:
        return f'"""{enonce}"""'
    return '"' + enonce.replace('"', '\\"') + '"'


def bloc() -> str:
    """The ``VIEW_NAMES`` and ``STATEMENTS`` assignments of the application."""
    noms = "".join(f'    "{nom}",\n' for nom in COMMUNE_VIEW_NAMES)
    enonces = "".join(f"    {_litteral(e)},\n" for e in commune_synthese_statements())
    return (
        f"{_DEBUT}\n{noms})\n\n"
        "# Frozen copy of commune_synthese_statements() at this revision.\n"
        f"{_ENONCES}\n{enonces})\n"
    )


def remplacer(texte: str) -> str:
    """*texte* with its frozen copy replaced by the one of the application."""
    lignes = texte.splitlines(keepends=True)
    debut = fin = None
    for noeud in ast.parse(texte).body:
        if isinstance(noeud, ast.AnnAssign) and isinstance(noeud.target, ast.Name):
            if noeud.target.id == "VIEW_NAMES":
                debut = noeud.lineno - 1
            elif noeud.target.id == "STATEMENTS":
                fin = noeud.end_lineno
    if debut is None or fin is None or fin <= debut:
        raise ValueError("VIEW_NAMES then STATEMENTS not found")
    # The file keeps its own line endings.
    nouveau = bloc().replace("\n", "\r\n") if "\r\n" in texte else bloc()
    return "".join(lignes[:debut]) + nouveau + "".join(lignes[fin:])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("migration", type=Path)
    chemin = parser.parse_args(argv).migration
    texte = chemin.read_bytes().decode("utf-8")
    chemin.write_bytes(remplacer(texte).encode("utf-8"))
    return subprocess.call(["ruff", "format", str(chemin)])


if __name__ == "__main__":
    sys.exit(main())
