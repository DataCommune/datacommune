"""One October delivery, six national files, the existing replay layout."""

import csv
import gzip
import hashlib
import io
from dataclasses import replace

import pytest

from app.etl.errors import FatalInputError
from app.etl_dvf import pipeline as dvf
from app.etl_dvf.config import COLUMNS_TO_KEEP
from app.scope.model import InstanceScope

pytestmark = pytest.mark.unit


def _csv(day, codes, *, omit=None, broken=False):
    data = io.StringIO()
    header = [c for c in [*COLUMNS_TO_KEEP, "code_departement"] if c != omit]
    writer = csv.DictWriter(data, fieldnames=header, extrasaction="ignore")
    writer.writeheader()
    for i, code in enumerate(codes):
        writer.writerow(
            {
                "code_departement": code[:3] if code.startswith("97") else code[:2],
                "code_commune": "44000" if broken else code,
                "date_mutation": day,
                "id_mutation": f"{day[:4]}-{1 + i // 2}",
                "numero_disposition": f"00000{i}",
                "nom_commune": "Commune, témoin",
            }
        )
    return gzip.compress(data.getvalue().encode(), mtime=0)


@pytest.fixture
def delivery(tmp_path, monkeypatch):
    pipeline = dvf.DvfPipeline()
    pipeline.bind_scope(
        InstanceScope(frozenset({"dvf"}), ("01", "2A", "67", "971", "976"))
    )
    files = {}
    seen = []

    async def download(client, url, path):
        seen.append(url)
        if url not in files:
            return False
        path.write_bytes(files[url])
        return True

    def serve(**options):
        edition = []
        for source in dvf.ANNUAL_FILES:
            day = source.first if source.first[:4] == "2021" else source.last
            args = dict(day=day, codes=["01001", "01001", "44002", "2A001", "97101"])
            if day.startswith("2026"):
                args.update(options)
            payload = files[source.url] = _csv(**args)
            edition.append(replace(source, sha256=hashlib.sha256(payload).hexdigest()))
        monkeypatch.setattr(dvf, "ANNUAL_FILES", tuple(edition))

    monkeypatch.setattr(dvf, "get_download_dir", lambda _: tmp_path)
    monkeypatch.setattr(dvf, "verified_download", download)
    serve()
    return pipeline, files, seen, serve


@pytest.mark.parametrize("pinned", [False, True])
def test_one_complete_edition_split_without_losing_source_lines(
    delivery, tmp_path, pinned
):
    pipeline, files, seen, _ = delivery
    if pinned:
        pipeline.pin_millesime("2026-06")
    paths = pipeline.download()
    assert len(files) == 6 and seen == list(files)
    assert pipeline.source_period_label == "2026-06"
    assert pipeline.min_success_ratio == 1
    assert pipeline.expected_file_count == len(paths) == 18
    assert [pipeline.checkpoint_file_id(path) for path in paths] == [
        f"{year}/{dept}.csv"
        for year in range(2021, 2027)
        for dept in ("01", "2A", "971")
    ]
    assert sorted(p for p in tmp_path.rglob("*") if p.is_file()) == sorted(paths)
    for path in paths:
        pipeline.validate_schema(path)
    source = tmp_path / "raw/2026/01.csv"
    with source.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["numero_disposition"] for row in rows] == ["000000", "000001"]
    assert {row["nom_commune"] for row in rows} == {"Commune, témoin"}
    with pipeline.transform(source).open(encoding="utf-8") as stream:
        transformed = list(csv.DictReader(stream))
    assert len(transformed) == 2
    assert all(r["code_commune"] == "01001" and not r["longitude"] for r in transformed)


def test_missing_national_file_never_counts_as_mirror_pruning(delivery):
    pipeline, files, _, _ = delivery
    files.pop(next(iter(files)))
    with pytest.raises(FatalInputError, match="404"):
        pipeline.download()


def test_replacement_does_not_write_through_an_existing_archive_link(
    delivery, tmp_path
):
    pipeline, _, _, _ = delivery
    old = tmp_path / "archived.csv"
    old.write_text("unchanged", encoding="utf-8")
    target = tmp_path / "raw/2026/01.csv"
    target.parent.mkdir(parents=True)
    target.hardlink_to(old)
    pipeline.download()
    assert old.read_text(encoding="utf-8") == "unchanged"
    assert not old.samefile(target)


def test_a_damaged_department_header_is_rejected_after_partitioning(delivery):
    pipeline, _, _, _ = delivery
    first = pipeline.download()[0]
    first.write_text("id_mutation,code_commune\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        pipeline.validate_schema(first)


def test_future_pin_does_not_fall_back_to_another_release(delivery):
    pipeline, _, seen, _ = delivery
    pipeline.pin_millesime("2099-12")
    with pytest.raises(FatalInputError, match="unknown edition"):
        pipeline.download()
    assert not seen


def test_replaced_national_file_never_enters_an_edition(delivery):
    pipeline, files, _, _ = delivery
    files[next(iter(files))] = _csv("2021-08-03", ["01001"])
    with pytest.raises(FatalInputError, match="SHA-256"):
        pipeline.download()


@pytest.mark.parametrize(
    "change",
    [
        {"day": "2026-07-01"},
        {"day": "2025-12-31"},
        {"day": "2026-02-30"},
        {"codes": []},
        {"codes": ["01002", "97102"]},
        {"omit": "adresse_suffixe"},
        {"omit": "code_departement"},
        {"broken": True},
    ],
)
def test_incomplete_or_inconsistent_part_blocks_publication(change, delivery):
    pipeline, _, _, serve = delivery
    serve(**change)
    with pytest.raises(FatalInputError):
        pipeline.download()
