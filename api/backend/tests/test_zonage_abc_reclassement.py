"""A reclassification the file does not publish is not a « non » (I-4).

The list in force since 26 June 2026 has no reclassification column (header
``CODGEO;DEP;LIBGEO;Zonage ABC en vigueur depuis le 26 juin 2026``); the
import of 2026-10-29 wrote ``false`` for its 34 875 communes, Alfortville
included, which that arrêté had just reclassified. The transform now leaves
the cell empty (published NULL), and so does a blank or unreadable cell of a
file that has the column; ``/v1/commune`` then types the null
``not_available`` with its served reason (``app.commune.absences``).
"""

import csv
from pathlib import Path

import pytest

from app.etl_zonage_abc import pipeline as zonage
from app.etl_zonage_abc.pipeline import ZonageAbcPipeline

pytestmark = pytest.mark.unit

EN_TETE_2026 = "CODGEO;DEP;LIBGEO;Zonage ABC en vigueur depuis le 26 juin 2026"


@pytest.fixture
def transformer(tmp_path, monkeypatch):
    monkeypatch.setattr(zonage, "get_download_dir", lambda _name: tmp_path)

    def run(lignes: list[str]) -> dict[str, str]:
        source = tmp_path / "zonage_abc.csv"
        source.write_bytes(("\r\n".join(lignes) + "\r\n").encode("utf-8"))
        sortie = ZonageAbcPipeline().transform(source)
        with Path(sortie).open(encoding="utf-8", newline="") as handle:
            return {r["code_insee"]: r["reclassement"] for r in csv.DictReader(handle)}

    return run


def test_a_file_without_the_column_publishes_no_reclassification(transformer):
    lus = transformer(
        [
            EN_TETE_2026,
            "01001;01;L'Abergement-Clémenciat;C",
            "94002;94;Alfortville;Abis",
        ]
    )

    assert lus == {"01001": "", "94002": ""}


def test_a_blank_or_unreadable_cell_is_not_a_no(transformer):
    lus = transformer(
        [
            "CODGEO;DEP;LIBGEO;Zonage ABC 5 septembre 2025;Reclassement",
            "01001;01;L'Abergement-Clémenciat;C;Oui",
            "01002;01;L'Abergement-de-Varey;C;non",
            "01004;01;Ambérieu-en-Bugey;B2;",
            "01005;01;Ambérieux-en-Dombes;C;?",
        ]
    )

    assert lus == {"01001": "true", "01002": "false", "01004": "", "01005": ""}
