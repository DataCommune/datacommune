"""04.11-04: the disk cache of the base map tiles (D10 of 2026-11-12).

No network (the IGN is replaced by respx) and no disk but the temporary folders
of pytest. What is proven here: off by default without any I/O, a tile read
back identical, the lifetime, a damaged file forgotten and asked again, the
bound in bytes with the least recently read files leaving first, a disk error
that never becomes an outage, and the order memory, disk, IGN.
"""

import asyncio
import os
import time
from pathlib import Path

import httpx
import pytest
import respx

from app.carte import cache_disque, proxy, tuiles
from app.config import settings
from app.rate_limit import _bucket_windows, _buckets
from tests.test_carte_proxy import png_uni

pytestmark = pytest.mark.unit

WMTS = "https://data.geopf.fr/wmts"
EN_TETE_PNG = {"Content-Type": "image/png"}
Z, X, Y = 5, 15, 11
TUILE = png_uni(256, 256)


def tuile_de_taille(octets: int) -> bytes:
    """A valid 256 x 256 PNG of exactly *octets* bytes."""
    return png_uni(256, 256, remplissage=octets - len(TUILE) - 12)


def _vider() -> None:
    tuiles.CACHE.clear()
    tuiles.ECHECS.clear()
    tuiles.EN_COURS.clear()
    proxy.CACHE.clear()
    _buckets.clear()
    _bucket_windows.clear()
    cache_disque.oublier()


@pytest.fixture(autouse=True)
def etat_propre():
    _vider()
    yield
    _vider()


@pytest.fixture()
def dossier(tmp_path, monkeypatch) -> Path:
    racine = tmp_path / "carte-fond"
    monkeypatch.setattr(settings, "carte_fond_cache_dossier", str(racine))
    return racine


@pytest.fixture()
def ign():
    with respx.mock(assert_all_called=False) as mock:
        yield mock.get(WMTS).respond(200, content=TUILE, headers=EN_TETE_PNG)


def _fichiers(racine: Path) -> list[Path]:
    return sorted(p for p in racine.rglob("*") if p.is_file())


def _total(racine: Path) -> int:
    return sum(p.stat().st_size for p in _fichiers(racine))


# --- Settings and path ----------------------------------------------------------


def test_the_settings_are_the_planned_ones():
    defauts = {nom: champ.default for nom, champ in type(settings).model_fields.items()}

    # Off unless a deployment names the folder (D10 of 2026-11-12).
    assert defauts["carte_fond_cache_dossier"] == ""
    assert defauts["carte_fond_cache_disque_octets"] == 4 * 1024**3
    # The lifetime is the one of the IGN header, as for the memory cache.
    assert defauts["carte_cache_ttl_secondes"] == 21 * 24 * 3600


def test_the_path_is_made_of_the_three_indices_only(dossier):
    chemin = cache_disque.chemin(dossier, Z, X, Y)

    assert chemin == dossier / "5" / "15" / "11.png"
    assert chemin.resolve().is_relative_to(dossier.resolve())


@pytest.mark.parametrize("indices", [("5", 1, 1), (5, 1.5, 1), (True, 1, 1)])
def test_the_path_refuses_anything_but_integers(dossier, indices):
    with pytest.raises(TypeError):
        cache_disque.chemin(dossier, *indices)


# --- Off ------------------------------------------------------------------------


async def test_off_by_default_without_any_disk_io(tmp_path, monkeypatch, ign):
    monkeypatch.setattr(settings, "carte_fond_cache_dossier", "")
    monkeypatch.chdir(tmp_path)

    def interdit(*_args, **_kwargs):
        raise AssertionError("aucune entree ni sortie sur le disque")

    monkeypatch.setattr(cache_disque, "lire_sync", interdit)
    monkeypatch.setattr(cache_disque, "ecrire_sync", interdit)

    assert await cache_disque.lire(Z, X, Y) is None
    await cache_disque.ecrire(Z, X, Y, TUILE)
    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE

    assert ign.call_count == 1
    assert list(tmp_path.rglob("*")) == []


# --- Read and write -------------------------------------------------------------


async def test_a_written_tile_is_read_back_identical(dossier):
    await cache_disque.ecrire(Z, X, Y, TUILE)

    assert await cache_disque.lire(Z, X, Y) == TUILE
    assert _fichiers(dossier) == [dossier / "5" / "15" / "11.png"]


async def test_a_tile_older_than_the_lifetime_is_absent_and_removed(dossier):
    await cache_disque.ecrire(Z, X, Y, TUILE)
    chemin = cache_disque.chemin(dossier, Z, X, Y)
    vieux = time.time() - settings.carte_cache_ttl_secondes - 60
    os.utime(chemin, (vieux, vieux))

    assert await cache_disque.lire(Z, X, Y) is None
    assert not chemin.exists()


@pytest.mark.parametrize(
    "contenu",
    [TUILE[:-20], b"pas une image", b"", png_uni(448, 448)],
    ids=["tronque", "pas_un_png", "vide", "mauvaise_taille"],
)
async def test_a_damaged_file_is_absent_removed_and_asked_again(dossier, ign, contenu):
    chemin = cache_disque.chemin(dossier, Z, X, Y)
    chemin.parent.mkdir(parents=True)
    chemin.write_bytes(contenu)

    assert await cache_disque.lire(Z, X, Y) is None
    assert not chemin.exists()

    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE
    assert ign.call_count == 1
    # Asked again, then kept again.
    assert chemin.read_bytes() == TUILE


async def test_no_temporary_file_is_left_after_a_write(dossier):
    await cache_disque.ecrire(Z, X, Y, TUILE)
    await cache_disque.ecrire(Z, X, Y, TUILE)

    assert [p.name for p in _fichiers(dossier)] == ["11.png"]


# --- Bound in bytes ---------------------------------------------------------------


async def test_beyond_the_bound_the_least_recently_read_files_leave(
    dossier, monkeypatch
):
    taille = 30_000
    borne = 10 * taille
    monkeypatch.setattr(settings, "carte_fond_cache_disque_octets", borne)
    image = tuile_de_taille(taille)
    debut = time.time() - 1000
    for i in range(10):
        await cache_disque.ecrire(Z, i, 0, image)
        # Older reads first: file i was last read at debut + i.
        os.utime(cache_disque.chemin(dossier, Z, i, 0), (debut + i, debut + i))
        assert _total(dossier) <= borne
    # File 0, the oldest, is read now: it becomes the most recent.
    assert await cache_disque.lire(Z, 0, 0) == image

    await cache_disque.ecrire(Z, 10, 0, image)

    total = _total(dossier)
    assert total <= 0.9 * borne
    restants = {int(p.parent.name) for p in _fichiers(dossier)}
    # Down to 90 %: nine files, the two least recently read left.
    assert restants == {0, 3, 4, 5, 6, 7, 8, 9, 10}


async def test_the_total_never_exceeds_the_bound_after_a_write(dossier, monkeypatch):
    borne = 200_000
    monkeypatch.setattr(settings, "carte_fond_cache_disque_octets", borne)
    for i in range(40):
        await cache_disque.ecrire(Z, i % 32, i // 32, tuile_de_taille(20_000 + i * 97))
        assert _total(dossier) <= borne


async def test_the_bound_counts_what_is_already_on_disk(dossier, monkeypatch):
    # A restarted service finds the files of the previous one.
    taille = 30_000
    monkeypatch.setattr(settings, "carte_fond_cache_disque_octets", 3 * taille)
    image = tuile_de_taille(taille)
    for i in range(3):
        await cache_disque.ecrire(Z, i, 0, image)
    cache_disque.oublier()

    await cache_disque.ecrire(Z, 3, 0, image)

    assert _total(dossier) <= 3 * taille


async def test_a_tile_larger_than_the_bound_is_not_kept(dossier, monkeypatch):
    monkeypatch.setattr(settings, "carte_fond_cache_disque_octets", len(TUILE) - 1)

    await cache_disque.ecrire(Z, X, Y, TUILE)

    assert _fichiers(dossier) == []


# --- Disk errors are absences, never an outage ------------------------------------


async def test_a_write_error_still_serves_the_tile(tmp_path, monkeypatch, ign, caplog):
    # A folder that cannot be created: a file stands where it should be.
    bloque = tmp_path / "fichier"
    bloque.write_bytes(b"x")
    monkeypatch.setattr(settings, "carte_fond_cache_dossier", str(bloque / "sous"))

    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE
    assert ign.call_count == 1
    assert "carte_fond_cache_disque_erreur" in caplog.text
    assert await cache_disque.lire(Z, X, Y) is None


async def test_a_read_error_is_an_absence(dossier, monkeypatch, caplog):
    await cache_disque.ecrire(Z, X, Y, TUILE)

    def panne(*_args, **_kwargs):
        raise PermissionError("refus")

    monkeypatch.setattr(Path, "read_bytes", panne)

    assert await cache_disque.lire(Z, X, Y) is None
    assert "carte_fond_cache_disque_erreur" in caplog.text


# --- Order: memory, disk, IGN -------------------------------------------------------


async def test_a_tile_in_memory_does_not_read_the_disk(dossier, monkeypatch, ign):
    tuiles.CACHE[(Z, X, Y)] = TUILE

    def interdit(*_args, **_kwargs):
        raise AssertionError("disque lu")

    monkeypatch.setattr(cache_disque, "lire_sync", interdit)

    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE
    assert ign.call_count == 0


async def test_a_tile_on_disk_does_not_call_the_ign_and_goes_up_to_memory(dossier, ign):
    await cache_disque.ecrire(Z, X, Y, TUILE)

    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE

    assert ign.call_count == 0
    assert tuiles.CACHE[(Z, X, Y)] == TUILE
    # Nor does it spend a token of the upstream budget.
    assert tuiles.AMONT_BUCKET not in _buckets


async def test_a_tile_read_at_the_ign_is_kept_on_disk(dossier, ign):
    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE

    assert cache_disque.chemin(dossier, Z, X, Y).read_bytes() == TUILE
    tuiles.CACHE.clear()
    assert await tuiles.obtenir_tuile(Z, X, Y) == TUILE
    assert ign.call_count == 1


async def test_concurrent_requests_on_a_disk_tile_share_one_read(
    dossier, monkeypatch, ign
):
    await cache_disque.ecrire(Z, X, Y, TUILE)
    lectures = []
    vraie = cache_disque.lire_sync

    def comptee(*args):
        lectures.append(args)
        time.sleep(0.05)
        return vraie(*args)

    monkeypatch.setattr(cache_disque, "lire_sync", comptee)

    corps = await asyncio.gather(*(tuiles.obtenir_tuile(Z, X, Y) for _ in range(5)))

    assert corps == [TUILE] * 5
    assert len(lectures) == 1
    assert ign.call_count == 0


async def test_a_failure_at_the_ign_writes_nothing(dossier):
    with respx.mock(assert_all_called=False) as mock:
        mock.get(WMTS).mock(return_value=httpx.Response(500))
        with pytest.raises(proxy.CarteAmontIndisponibleError):
            await tuiles.obtenir_tuile(Z, X, Y)

    assert not dossier.exists() or _fichiers(dossier) == []
