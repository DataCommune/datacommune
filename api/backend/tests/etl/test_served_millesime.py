"""Period of a reimport without ``--millesime`` (KI-D6).

A pipeline that can target a vintage writes its own ``source_period_label``
at every run, None included (plan 02-11). Before KI-D6, ``ban``, ``cadastre``
and ``batiments`` only knew the label of a pinned run: every reimport of the
current edition wrote NULL, and ``/datasets`` showed « inconnue ». The label
is now read on what the producer actually served, never on the import day:

- ``ban``: the day of the ``Last-Modified`` of every file (``latest`` is
  rebuilt every night and has no dated folder);
- ``cadastre``: the dated folder ``latest`` redirects to (as connectivite, C24);
- ``batiments``: the edition named in the URL of every archive downloaded.

Files from two days or folders, or a date the producer does not give: no
label. An archive replay takes the label its record kept (C30), else none.
No network, no database.
"""

from __future__ import annotations

import pytest

from app.config import settings
from app.etl import source_archive as sa
from app.etl_ban.pipeline import BanPipeline
from app.etl_bdtopo.config import BDTOPO_EDITION
from app.etl_bdtopo.pipeline import BdTopoPipeline
from app.etl_cadastre.pipeline import CadastrePipeline

pytestmark = pytest.mark.unit

_DEPARTEMENTS = ("44", "85")
_CADASTRE_S3 = "https://cadastre.s3.rbx.io.cloud.ovh.net:443/etalab-cadastre"


@pytest.fixture
def etl_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "etl_temp_dir", str(tmp_path / "etl_tmp"))
    return tmp_path


# --- ban: the day the producer dated its files -----------------------------------


@pytest.fixture
def ban_download(etl_tmp, monkeypatch, bind_departements):
    """BAN download where each file answers the given Last-Modified."""
    bind_departements(_DEPARTEMENTS, BanPipeline)
    last_modified: dict[str, str | None] = {}
    urls: list[str] = []

    async def fake_verified_download_gz(_client, url, output_path, **kwargs):
        urls.append(url)
        dept = output_path.stem.removeprefix("adresses-")
        kwargs["on_last_modified"](last_modified.get(dept))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("id;code_insee\n", "utf-8")
        return True

    monkeypatch.setattr(
        "app.etl_ban.pipeline.verified_download_gz", fake_verified_download_gz
    )
    return last_modified, urls


def test_ban_latest_is_labelled_with_the_day_of_its_files(ban_download):
    last_modified, urls = ban_download
    last_modified.update(
        {
            "44": "Thu, 03 Dec 2026 01:49:43 GMT",
            "85": "Thu, 03 Dec 2026 01:52:10 GMT",
        }
    )
    pipeline = BanPipeline()

    pipeline.download()

    assert all("/latest/" in url for url in urls)
    assert pipeline.source_period_label == "2026-12-03"


def test_ban_files_of_two_days_name_no_period(ban_download):
    last_modified, _urls = ban_download
    last_modified.update(
        {
            "44": "Wed, 02 Dec 2026 23:59:00 GMT",
            "85": "Thu, 03 Dec 2026 01:52:10 GMT",
        }
    )
    pipeline = BanPipeline()

    pipeline.download()

    assert pipeline.source_period_label is None


@pytest.mark.parametrize("missing", [None, "", "not a date"])
def test_ban_file_without_a_producer_date_names_no_period(ban_download, missing):
    last_modified, _urls = ban_download
    last_modified.update({"44": "Thu, 03 Dec 2026 01:49:43 GMT", "85": missing})
    pipeline = BanPipeline()

    pipeline.download()

    assert pipeline.source_period_label is None


def test_ban_pinned_folder_keeps_its_own_label(ban_download):
    last_modified, urls = ban_download
    last_modified.update(
        {
            "44": "Wed, 17 Jun 2026 14:00:00 GMT",
            "85": "Wed, 17 Jun 2026 14:00:00 GMT",
        }
    )
    pipeline = BanPipeline()
    pipeline.pin_millesime("2026-06-17")

    pipeline.download()

    assert all("/2026-06-17/" in url for url in urls)
    assert pipeline.source_period_label == "2026-06-17"


async def test_the_download_reports_the_last_modified_of_the_body_it_read(tmp_path):
    import gzip

    import httpx

    from app.etl.download import verified_download_gz

    body = gzip.compress(b"id;code_insee\n")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=body,
            headers={"Last-Modified": "Thu, 03 Dec 2026 01:49:43 GMT"},
        )

    seen: list[str | None] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok = await verified_download_gz(
            client,
            "https://example.test/latest/csv/adresses-44.csv.gz",
            tmp_path / "adresses-44.csv",
            on_last_modified=seen.append,
        )

    assert ok is True
    assert seen == ["Thu, 03 Dec 2026 01:49:43 GMT"]


# --- cadastre: the dated folder `latest` leads to --------------------------------


@pytest.fixture
def cadastre_download(etl_tmp, monkeypatch, bind_departements):
    bind_departements(_DEPARTEMENTS, CadastrePipeline)
    folders: dict[str, str] = {}

    async def fake_verified_download(_client, url, output_path, **kwargs):
        dept = output_path.name.split("-")[1]
        if dept in folders:
            kwargs["on_final_url"](
                f"{_CADASTRE_S3}/{folders[dept]}/geojson/departements/{dept}/"
                f"{output_path.name}"
            )
        else:
            kwargs["on_final_url"](url)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"{}")
        return True

    monkeypatch.setattr(
        "app.etl_cadastre.pipeline.verified_download", fake_verified_download
    )
    return folders


def test_cadastre_latest_is_labelled_with_the_folder_it_redirects_to(
    cadastre_download,
):
    cadastre_download.update({"44": "2026-09-01", "85": "2026-09-01"})
    pipeline = CadastrePipeline()

    pipeline.download()

    assert pipeline.source_period_label == "2026-09-01"


def test_cadastre_files_from_two_folders_name_no_period(cadastre_download):
    cadastre_download.update({"44": "2026-09-01", "85": "2026-06-01"})
    pipeline = CadastrePipeline()

    pipeline.download()

    assert pipeline.source_period_label is None


def test_cadastre_final_url_without_a_dated_folder_names_no_period(
    cadastre_download,
):
    cadastre_download.update({"44": "2026-09-01"})  # 85 stays on `latest`
    pipeline = CadastrePipeline()

    pipeline.download()

    assert pipeline.source_period_label is None


# --- batiments: the edition named in the URL -------------------------------------


@pytest.fixture
def bdtopo_download(etl_tmp, monkeypatch, bind_departements):
    bind_departements(_DEPARTEMENTS, BdTopoPipeline)
    urls: list[str] = []

    async def fake_download_archive(self, _client, url, archive_path, _dept):
        urls.append(url)
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        archive_path.write_bytes(b"7z")
        return True

    monkeypatch.setattr(BdTopoPipeline, "_download_archive", fake_download_archive)
    return urls


def test_batiments_default_edition_is_the_period_of_the_run(bdtopo_download):
    pipeline = BdTopoPipeline()

    pipeline.download()

    assert bdtopo_download and all(
        url.endswith(f"_{BDTOPO_EDITION}.7z") for url in bdtopo_download
    )
    assert pipeline.source_period_label == BDTOPO_EDITION


def test_batiments_pinned_edition_is_the_period_of_the_run(bdtopo_download):
    pipeline = BdTopoPipeline()
    pipeline.pin_millesime("2026-03-15")

    pipeline.download()

    assert all(url.endswith("_2026-03-15.7z") for url in bdtopo_download)
    assert pipeline.source_period_label == "2026-03-15"


def test_batiments_label_before_any_download_is_none():
    assert BdTopoPipeline().source_period_label is None


# --- archive replay: the label the record kept (C30) -----------------------------


def _replay(tmp_path, dataset: str, relpath: str, record_extra: dict):
    root = tmp_path / "archive"
    root.mkdir()
    (root / sa.SENTINEL_NAME).write_text(sa.SENTINEL_CONTENT + "\n", "utf-8")
    cache = tmp_path / "cache"
    source = cache / relpath
    source.parent.mkdir(parents=True)
    source.write_bytes(b"data\n")
    run_id = "134-20261201T023816Z"
    sa.archive_sources(
        root, dataset, run_id, [source], cache, origin="telechargement", **record_extra
    )
    return sa.load_replay(root, dataset, run_id)


REPLAYS = [
    (BanPipeline, "ban", "raw/adresses-44.csv"),
    (CadastrePipeline, "cadastre", "raw/cadastre-44-parcelles.json.gz"),
    (BdTopoPipeline, "batiments", "raw/bdtopo_44.7z"),
]


@pytest.mark.parametrize("cls, dataset, relpath", REPLAYS)
def test_an_archive_replay_keeps_the_label_of_its_record(
    tmp_path, cls, dataset, relpath
):
    replay = _replay(tmp_path, dataset, relpath, {"source_period_label": "2026-09-15"})
    pipeline = cls()

    pipeline.restore_source_inputs(replay, tmp_path / "restored")

    assert pipeline.source_period_label == "2026-09-15"


@pytest.mark.parametrize("extra", [{}, {"source_period_label": "septembre 2026"}])
@pytest.mark.parametrize("cls, dataset, relpath", REPLAYS)
def test_an_archive_replay_without_a_recorded_label_names_no_period(
    tmp_path, cls, dataset, relpath, extra
):
    """Records of runs 134 (ban), 126 (cadastre), 120 (batiments) carry none:
    nothing is invented, not even the edition the code downloads today."""
    replay = _replay(tmp_path, dataset, relpath, extra)
    pipeline = cls()

    pipeline.restore_source_inputs(replay, tmp_path / "restored")

    assert pipeline.source_period_label is None
