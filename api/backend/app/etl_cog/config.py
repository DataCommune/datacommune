"""The passage of the INSEE codes of communes: source, closed lists, table.

Data source: Insee, Code officiel géographique (COG) au 1er janvier, file of
the events on the communes since 1943 (``v_mvt_commune_<millesime>.csv``),
Licence Ouverte / Open Licence (Etalab). The INSEE presents it as the passage
table of the codes (D-23 of phase 4.11).

The millesime, its date and its URL are constants, never derived from the
year: the page number changes every year, so a new millesime is a commit
(like ``DATE_ARRETE`` of ``app.etl_zonage_abc``). Read by the pipeline
(``app.etl_cog.pipeline``), the resolver (``app.etl_cog.passage``) and the view
of the national map (``app.commune.matview_ddl``), which imports nothing else
of this package.
"""

from datetime import date

import httpx

# -- The millesime ------------------------------------------------------------

MILLESIME = 2026
DATE_MILLESIME = date(2026, 1, 1)
DOWNLOAD_URL = (
    "https://www.insee.fr/fr/statistiques/fichier/8740222/v_mvt_commune_2026.csv"
)
PAGE_URL = "https://www.insee.fr/fr/information/8740222"
# The same files on data.gouv.fr ("Code officiel géographique (COG)", Insee):
# read by the upstream watch (scripts/veille_amont.py) to see a new millesime
# and the URL it is published under, which the code cannot derive.
DATAGOUV_DATASET_ID = "58c984b088ee386cdb1261f3"

# -- Download -------------------------------------------------------------------

DOWNLOAD_TIMEOUT = httpx.Timeout(60.0, read=120.0)
# Attempts on a transport error, a 429 or a 5xx, with an exponential wait: the
# public services were reported unstable on 2026-11-16 (three for zonage_abc).
MAX_RETRIES = 5
# About 1 MB for every event since 1943: far above it is not the file.
MAX_BYTES = 64 * 1024 * 1024

# -- The file -------------------------------------------------------------------

CSV_SEPARATOR = ","
# Compared as is, in this order: another header refuses the file.
EXPECTED_COLUMNS: list[str] = [
    "MOD",
    "DATE_EFF",
    "TYPECOM_AV",
    "COM_AV",
    "TNCC_AV",
    "NCC_AV",
    "NCCENR_AV",
    "LIBELLE_AV",
    "TYPECOM_AP",
    "COM_AP",
    "TNCC_AP",
    "NCC_AP",
    "NCCENR_AP",
    "LIBELLE_AP",
]
# Closed lists of the INSEE: a value outside refuses the whole file, never a
# guess on a new kind of event.
MODS: frozenset[str] = frozenset(
    {"10", "20", "21", "30", "31", "32", "33", "34", "35", "41", "50", "70", "71", "72"}
)
TYPECOMS: frozenset[str] = frozenset({"COM", "COMA", "COMD", "ARM"})
# The only events whose file leaves a side empty: a creation from nothing (MOD
# 20: the communes of a new departement, 1946 and 2011) and a suppression to
# nothing (MOD 30: Saint-Barthélemy and Saint-Martin left the list in 2007).
MODS_SANS_AVANT: frozenset[str] = frozenset({"20"})
MODS_SANS_APRES: frozenset[str] = frozenset({"30"})
# A code of commune: five digits, or 2A / 2B and three digits (Corsica).
CODE_PATTERN = r"(?:\d{2}|2A|2B)\d{3}"

# -- The resolver ---------------------------------------------------------------

# A creation from parts, a restoration, a restoration of a delegated commune:
# an event of one of these kinds touching a code on its chain stops it.
MODS_SCISSION: frozenset[str] = frozenset({"20", "21", "71"})
# A creation of a delegated commune (MOD 72, new in the millesime 2026): the
# commune keeps its code and its territory, only a COMD of its code appears.
# Nothing moves: the resolver reads none of these lines.
MODS_SANS_EFFET: frozenset[str] = frozenset({"72"})
# Never more steps on one chain: beyond, no code is guessed.
MAX_PAS = 50
SCISSION = "scission_ou_retablissement"
SANS_PASSAGE = "sans_passage"
MOTIFS_RESOLVEUR: tuple[str, ...] = (SCISSION, SANS_PASSAGE)

# -- The table ------------------------------------------------------------------

PASSAGE_TABLE = "cog_passage_communes"
# Codes of commune of the file, at least (one per code seen as a commune).
# Measured on the millesime 2026: 8 697 codes from 13 734 lines (COG_CODES of
# plan 04.11-13, 2026-11-16). The file only grows (every event since 1943), so
# a floor about 8 % under it refuses a truncated file, never a later millesime.
MIN_CODES = 8000

# -- Attribution ----------------------------------------------------------------

NOM_SOURCE = "Code officiel géographique, évènements sur les communes"
PRODUCTEUR = "Insee"
LICENCE = "Licence Ouverte / Open Licence (Etalab)"
