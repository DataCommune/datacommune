"""The date of the ABC zoning arrêté follows the file actually imported.

``zonage_abc.date_arrete`` is stamped by the import and served as the
vintage of the zoning (``/v1/zonage-abc``, theme ``zonage_abc``). It is a
constant of the ETL, while the file sits behind a fixed data.gouv.fr resource
the ministry replaces: on 2026-11-29 the import of 2026-10-29 had loaded the
list « en vigueur depuis le 26 juin 2026 » (arrêté du 23 juin 2026, JORF du
25 juin 2026) and stamped 2025-09-05, the previous arrêté. The file names its
entry into force in the header of its zone column; the import refuses a file
whose date is not the one the constants pin, and the front names the same
arrêté as the API.
"""

import re
from pathlib import Path

import pytest

from app.etl_zonage_abc import config, pipeline
from app.etl_zonage_abc.pipeline import ZonageAbcPipeline
from app.rapport.libelles import date_fr

pytestmark = pytest.mark.unit

# Header of the producer's file on 2026-11-29 (first line, CRLF as served).
EN_TETE_2026 = "CODGEO;DEP;LIBGEO;Zonage ABC en vigueur depuis le 26 juin 2026\r\n"
LIGNE = "01001;01;L'Abergement-Clémenciat;C\r\n"

FRONT = (
    Path(__file__).resolve().parents[3]
    / "frontend"
    / "src"
    / "lib"
    / "data"
    / "referentiels.ts"
)


def _fichier(tmp_path: Path, en_tete: str) -> Path:
    chemin = tmp_path / "zonage_abc.csv"
    chemin.write_bytes((en_tete + LIGNE).encode("utf-8"))
    return chemin


def test_the_file_of_the_pinned_arrete_is_accepted(tmp_path):
    ZonageAbcPipeline().validate_schema(_fichier(tmp_path, EN_TETE_2026))


def test_a_file_in_force_since_another_date_is_refused(tmp_path):
    ancien = EN_TETE_2026.replace("26 juin 2026", "5 septembre 2025")

    with pytest.raises(ValueError, match="5 septembre 2025"):
        ZonageAbcPipeline().validate_schema(_fichier(tmp_path, ancien))


def test_a_file_that_does_not_say_its_date_is_refused(tmp_path):
    muet = "CODGEO;DEP;LIBGEO;Zonage ABC\r\n"

    with pytest.raises(ValueError, match="en vigueur"):
        ZonageAbcPipeline().validate_schema(_fichier(tmp_path, muet))


def test_first_of_the_month_is_read_as_the_producer_writes_it(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "DATE_EN_VIGUEUR", "2027-07-01")
    en_tete = EN_TETE_2026.replace("26 juin 2026", "1er juillet 2027")

    ZonageAbcPipeline().validate_schema(_fichier(tmp_path, en_tete))


def test_the_arrete_precedes_its_entry_into_force():
    assert config.DATE_ARRETE < config.DATE_EN_VIGUEUR


def test_the_front_names_the_arrete_the_import_stamps():
    texte = FRONT.read_text(encoding="utf-8")
    bloc = texte[texte.index("'zonage_abc.zone'") :]
    explication = re.search(r"explication:\s*'([^']*)'", bloc)
    millesime = re.search(r"millesime: '([^']*)'", bloc)
    assert explication is not None and millesime is not None

    assert f"arrêté du {date_fr(config.DATE_ARRETE)}" in explication.group(1)
    assert millesime.group(1) == config.DATE_ARRETE[:4]
