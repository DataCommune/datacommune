"""Disk cache of the base map tiles, second level after the memory (04.11-04).

Decided on 2026-11-12 (D10 of the framing of the national map): the memory
cache of :mod:`app.carte.tuiles` (64 MiB) holds a few thousand tiles, too few
for the whole of France from zoom 5. Tiles read at the IGN are also kept here,
under ``carte_fond_cache_dossier``, for ``carte_cache_ttl_secondes`` (21 days,
the ``max-age`` the IGN sends), within ``carte_fond_cache_disque_octets``.

- **Off by default**: an empty folder setting means no disk I/O at all; only
  the deployments name a folder (a volume of their own).
- **Path of integers only**: ``{folder}/{z}/{x}/{y}.png``, never a string of
  the visitor; the indices are bounded by :func:`app.carte.tuiles.parametres_wmts`
  before anything is looked up here.
- **Atomic write**: a temporary file of the same folder, then ``os.replace``; a
  reader sees the old tile, the new one, or none.
- **Checked read**: a file that is not a complete 256 x 256 PNG
  (:func:`app.carte.proxy.png_valide`) is removed and absent, so the tile is
  asked again; a file older than the lifetime too. The modification time is the
  write; the access time, set explicitly on each read (``noatime`` mounts never
  update it), is the last read.
- **Bound in bytes**: past the bound, the least recently read files leave until
  the total is at 90 % of it. The total is counted once per process from the
  disk, then followed write by write; the API runs one process.
- **Silent**: any error of the disk is an absence, logged, never an outage.

The I/O runs off the event loop (``asyncio.to_thread``); one lock orders the
writes and the eviction of this process.
"""

import asyncio
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Final

from app.carte.proxy import png_valide
from app.config import settings

logger = logging.getLogger(__name__)

TAILLE_TUILE_PX: Final = 256
SUFFIXE: Final = ".png"
SUFFIXE_TEMPORAIRE: Final = ".tmp"
# Share of the bound the eviction goes down to, so that it does not run again
# at the next write.
CIBLE_EVICTION: Final = 0.9
# A temporary file older than this is the remnant of an interrupted write.
TEMPORAIRE_ABANDONNE_SECONDES: Final = 3600

_VERROU = threading.Lock()
# Total size of the tiles of each folder, as counted by this process.
_TOTAUX: dict[str, int] = {}


def oublier() -> None:
    """Forget the totals: the next write counts the folder again."""
    with _VERROU:
        _TOTAUX.clear()


def _dossier() -> str:
    return settings.carte_fond_cache_dossier


def chemin(dossier: Path, z: int, x: int, y: int) -> Path:
    """``{dossier}/{z}/{x}/{y}.png``, from three integers and nothing else."""
    for indice in (z, x, y):
        if type(indice) is not int:
            raise TypeError("indice de tuile non entier")
    return dossier / str(z) / str(x) / f"{y}{SUFFIXE}"


def _erreur(operation: str, exc: OSError) -> None:
    logger.warning(
        "carte_fond_cache_disque_erreur",
        extra={"operation": operation, "erreur": type(exc).__name__},
    )


def _supprimer(fichier: Path, dossier: str) -> None:
    """Remove *fichier* and take it out of the total; already gone is fine."""
    with _VERROU:
        try:
            taille = fichier.stat().st_size
            fichier.unlink()
        except FileNotFoundError:
            return
        if dossier in _TOTAUX:
            _TOTAUX[dossier] = max(0, _TOTAUX[dossier] - taille)


def lire_sync(z: int, x: int, y: int) -> bytes | None:
    """The kept tile, or ``None``: absent, too old, damaged or unreadable."""
    dossier = _dossier()
    fichier = chemin(Path(dossier), z, x, y)
    try:
        etat = fichier.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        _erreur("lecture", exc)
        return None
    try:
        maintenant = time.time()
        if maintenant - etat.st_mtime > settings.carte_cache_ttl_secondes:
            _supprimer(fichier, dossier)
            return None
        corps = fichier.read_bytes()
        if not png_valide(corps, TAILLE_TUILE_PX):
            _supprimer(fichier, dossier)
            return None
        # The last read, for the eviction; the write time stays the lifetime.
        os.utime(fichier, (maintenant, etat.st_mtime))
    except FileNotFoundError:
        return None  # evicted meanwhile
    except OSError as exc:
        _erreur("lecture", exc)
        return None
    return corps


def _fichiers(racine: Path) -> list[tuple[float, int, Path]]:
    """(last read, size, path) of every tile under *racine*.

    Temporary files left by an interrupted write are removed on the way.
    """
    trouves: list[tuple[float, int, Path]] = []
    limite_temporaire = time.time() - TEMPORAIRE_ABANDONNE_SECONDES
    for parent, _, noms in os.walk(racine):
        for nom in noms:
            fichier = Path(parent) / nom
            try:
                etat = fichier.stat()
                if nom.endswith(SUFFIXE_TEMPORAIRE):
                    if etat.st_mtime < limite_temporaire:
                        fichier.unlink()
                elif nom.endswith(SUFFIXE):
                    trouves.append((etat.st_atime, etat.st_size, fichier))
            except FileNotFoundError:
                continue
    return trouves


def _evincer(racine: Path, cible: int) -> int:
    """Remove the least recently read tiles down to *cible* bytes; the new total."""
    fichiers = sorted(_fichiers(racine), key=lambda f: f[0])
    total = sum(taille for _, taille, _ in fichiers)
    for _, taille, fichier in fichiers:
        if total <= cible:
            break
        fichier.unlink(missing_ok=True)
        total -= taille
    return total


def ecrire_sync(z: int, x: int, y: int, corps: bytes) -> None:
    """Keep *corps*; errors of the disk are logged and swallowed."""
    dossier = _dossier()
    racine = Path(dossier)
    borne = settings.carte_fond_cache_disque_octets
    if len(corps) > borne:
        return
    fichier = chemin(racine, z, x, y)
    with _VERROU:
        try:
            fichier.parent.mkdir(parents=True, exist_ok=True)
            if dossier not in _TOTAUX:
                _TOTAUX[dossier] = sum(t for _, t, _ in _fichiers(racine))
            try:
                ancien = fichier.stat().st_size
            except FileNotFoundError:
                ancien = 0
            descripteur, temporaire = tempfile.mkstemp(
                dir=fichier.parent, suffix=SUFFIXE_TEMPORAIRE
            )
            try:
                with os.fdopen(descripteur, "wb") as flux:
                    flux.write(corps)
                os.replace(temporaire, fichier)
            except BaseException:
                Path(temporaire).unlink(missing_ok=True)
                raise
            total = _TOTAUX[dossier] - ancien + len(corps)
            if total > borne:
                total = _evincer(racine, int(borne * CIBLE_EVICTION))
            _TOTAUX[dossier] = total
        except OSError as exc:
            _TOTAUX.pop(dossier, None)  # counted again at the next write
            _erreur("ecriture", exc)


async def lire(z: int, x: int, y: int) -> bytes | None:
    """:func:`lire_sync` off the event loop; nothing at all when off."""
    if not _dossier():
        return None
    return await asyncio.to_thread(lire_sync, z, x, y)


async def ecrire(z: int, x: int, y: int, corps: bytes) -> None:
    """:func:`ecrire_sync` off the event loop; nothing at all when off."""
    if not _dossier():
        return
    await asyncio.to_thread(ecrire_sync, z, x, y, corps)
