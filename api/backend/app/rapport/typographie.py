"""French spacing of the sentences the report serves (D-37).

The themes write their sentences with ordinary spaces (« au point de
l'adresse : 21 m »). This pure function gives them the rule of the site
(``frontend/src/lib/utils/typographie.ts``, same cases, same units):
U+00A0 before « : », U+202F before « ; », « ! », « ? » and inside « »,
U+00A0 between a number and its unit. It only replaces a space that is
already there, so a URL, a time, an identifier or a code stays as it is,
the length of a sentence never changes, and it is idempotent. The report
schema applies it once to its served sentences (``Phrase``), so no theme
has to.
"""

import re

NBSP = "\u00a0"
NNBSP = "\u202f"

# Units that follow a number in the served sentences; « m² » before « m ».
UNITES = (
    "m²",
    "km",
    "m",
    "€",
    "%",
    "mois",
    "ans",
    "habitants",
    "ventes",
    "diagnostics",
    "logements",
    "documents",
)
_NOMBRE_UNITE = re.compile(rf"(\d)[ \u202f]({'|'.join(UNITES)})(?![^\W_])")
_AVANT_DEUX_POINTS = re.compile(r"[ \u202f]:")
_AVANT_PONCTUATION_HAUTE = re.compile(r"[ \u00a0]([;!?])")
_APRES_GUILLEMET = re.compile(r"«[ \u00a0]")
_AVANT_GUILLEMET = re.compile(r"[ \u00a0]»")


def typographie_fr(texte: str) -> str:
    texte = _AVANT_DEUX_POINTS.sub(f"{NBSP}:", texte)
    texte = _AVANT_PONCTUATION_HAUTE.sub(rf"{NNBSP}\1", texte)
    texte = _APRES_GUILLEMET.sub(f"«{NNBSP}", texte)
    texte = _AVANT_GUILLEMET.sub(f"{NNBSP}»", texte)
    return _NOMBRE_UNITE.sub(rf"\1{NBSP}\2", texte)
