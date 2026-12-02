"""The ``cog_passage`` pipeline: the passage of the INSEE codes of communes.

Downloads the file of the events on the communes of the COG of the millesime
(``app.etl_cog.config``), reads and resolves it (``app.etl_cog.passage``),
loads one row per code seen as a commune into ``cog_passage_communes`` and
swaps it in. Its publication rebuilds the commune chain, whose view of the
national map attaches the codes of merged communes to the commune of today
(D-23 of phase 4.11).

A referential, not a source of data on places: no key of the catalogue, hence
nothing to host (``scope_dataset_keys`` is empty), one national file whatever
the scope. Run by its name only (``run_etl.NAMED_ONLY``): once a year.
"""

from __future__ import annotations

import asyncio
import csv
import logging
from pathlib import Path

import httpx
import psycopg
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.etl.base import BasePipeline
from app.etl.download import IntegrityError, get_download_dir, streaming_download
from app.etl.errors import FatalInputError
from app.etl_cog import config
from app.etl_cog.passage import (
    FichierCogInvalideError,
    lire_fichier,
    resolve_passages,
    verifier_entete,
)

logger = logging.getLogger(__name__)

# Columns of the transformed file, in the order of the COPY.
OUTPUT_COLUMNS: tuple[str, ...] = (
    "code_ancien",
    "code_actuel",
    "chemin",
    "motif",
    "nom_ancien",
    "date_evenement",
    "millesime",
)
FICHIER = "v_mvt_commune.csv"


# Wait between two attempts of the download (replaced by the tests).
ATTENTE = wait_exponential(multiplier=1, min=1, max=60)


class UrlDuMillesimeIntrouvableError(RuntimeError):
    """404 on the URL of the millesime: it moved, the configuration must too."""


class FichierCogRefuseError(FatalInputError):
    """The file is not the file of the INSEE: the import ends, nothing published."""


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=config.DOWNLOAD_TIMEOUT)


def _a_refaire(exc: BaseException) -> bool:
    """A transport error, a 429 (raised as a timeout) or a 5xx: try again.

    ``streaming_download`` retries the transport errors but raises a 5xx at
    once (``raise_for_status``): the producer's own instability is retried
    here, every attempt counted against ``MAX_RETRIES``.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, (httpx.TransportError, IntegrityError))


class CogPassagePipeline(BasePipeline):
    """One national file of a few thousand codes, swapped whole."""

    @property
    def dataset_name(self) -> str:
        return "cog_passage"

    @property
    def expected_columns(self) -> list[str]:
        return config.EXPECTED_COLUMNS

    @property
    def staging_table_name(self) -> str:
        return f"{config.PASSAGE_TABLE}_staging"

    @property
    def production_table_name(self) -> str:
        return config.PASSAGE_TABLE

    @property
    def scope_dataset_keys(self) -> tuple[str, ...]:
        # A referential: no catalogue key to host (run_etl.REFERENTIAL_PIPELINES).
        return ()

    @property
    def has_department_partitions(self) -> bool:
        return False

    @property
    def staging_is_partitioned(self) -> bool:
        return False

    @property
    def required_staging_constraints(self) -> tuple[str, ...]:
        return ("PRIMARY KEY (code_ancien)",)

    @property
    def source_period_label(self) -> str | None:
        return str(config.MILLESIME)

    @property
    def min_staging_rows(self) -> int:
        # Read at call time: the national floor of the configuration.
        return config.MIN_CODES

    # -- staging: a plain copy of the production table ---------------------------

    def create_staging_table(self, dsn: str) -> None:
        with psycopg.connect(dsn) as conn:
            conn.execute(f"DROP TABLE IF EXISTS {self.staging_table_name} CASCADE")
            conn.execute(
                f"CREATE TABLE {self.staging_table_name} "
                f"(LIKE {self.production_table_name} INCLUDING ALL EXCLUDING INDEXES)"
            )

    # -- stages ----------------------------------------------------------------

    def download(self) -> list[Path]:
        return asyncio.run(self._async_download())

    async def _async_download(self) -> list[Path]:
        raw_dir = get_download_dir(self.dataset_name) / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        output_path = raw_dir / FICHIER
        delivered = False
        async with _client() as client:
            # One request per attempt (max_retries=1 below): the attempts and
            # their exponential wait are counted here only.
            async for essai in AsyncRetrying(
                retry=retry_if_exception(_a_refaire),
                stop=stop_after_attempt(config.MAX_RETRIES),
                wait=ATTENTE,
                reraise=True,
            ):
                with essai:
                    delivered = await streaming_download(
                        client,
                        config.DOWNLOAD_URL,
                        output_path,
                        max_retries=1,
                        max_bytes=config.MAX_BYTES,
                    )
        if not delivered:
            raise UrlDuMillesimeIntrouvableError(
                f"404 sur l'URL du millésime {config.MILLESIME} "
                f"({config.DOWNLOAD_URL}) : l'Insee a déplacé le fichier, "
                "la configuration doit suivre"
            )
        return [output_path]

    def validate_schema(self, file_path: Path) -> None:
        with file_path.open(encoding="utf-8-sig", newline="") as flux:
            entete = next(csv.reader(flux, delimiter=config.CSV_SEPARATOR), [])
        try:
            verifier_entete(entete)
        except FichierCogInvalideError as exc:
            raise FichierCogRefuseError(str(exc)) from exc

    def transform(self, file_path: Path) -> Path:
        try:
            evenements = lire_fichier(file_path)
        except FichierCogInvalideError as exc:
            # Never one skipped file among others: the import ends (D-122).
            raise FichierCogRefuseError(str(exc)) from exc
        resolutions = resolve_passages(evenements)
        sortie = get_download_dir(self.dataset_name) / "transformed" / "passage.csv"
        sortie.parent.mkdir(parents=True, exist_ok=True)
        with sortie.open("w", encoding="utf-8", newline="") as flux:
            ecrivain = csv.writer(flux)
            ecrivain.writerow(OUTPUT_COLUMNS)
            for r in resolutions:
                ecrivain.writerow(
                    [
                        r.code_ancien,
                        r.code_actuel or "",
                        "{" + ",".join(r.chemin) + "}",
                        r.motif or "",
                        r.nom_ancien or "",
                        r.date_evenement.isoformat() if r.date_evenement else "",
                        config.MILLESIME,
                    ]
                )
        logger.info(
            "Resolved %d codes of the COG %d", len(resolutions), config.MILLESIME
        )
        return sortie

    def stage(self, file_path: Path) -> int:
        colonnes = ", ".join(OUTPUT_COLUMNS)
        with psycopg.connect(self.get_sync_dsn()) as conn:
            with (
                conn.cursor() as cur,
                cur.copy(
                    f"COPY {self.staging_table_name} ({colonnes}) "
                    "FROM STDIN WITH (FORMAT csv, HEADER true)"
                ) as copy,
                file_path.open("rb") as flux,
            ):
                copy.write(flux.read())
            ligne = conn.execute(
                f"SELECT count(*) FROM {self.staging_table_name}"
            ).fetchone()
        lignes = int(ligne[0]) if ligne else 0
        logger.info("Staged %d codes", lignes)
        return lignes

    # Production index (migration 118) and its column spec; the staging twin is
    # derived by staging_index_name, the swap renames it back.
    STAGING_INDEX_SPECS: tuple[tuple[str, str], ...] = (
        (f"idx_{config.PASSAGE_TABLE}_code_actuel", "(code_actuel)"),
    )

    def swap(self) -> None:
        dsn = self.get_sync_dsn()
        with psycopg.connect(dsn) as conn:
            for canonical, spec in self.STAGING_INDEX_SPECS:
                name = self.staging_index_name(canonical)
                conn.execute(f"DROP INDEX IF EXISTS {name}")
                conn.execute(f"CREATE INDEX {name} ON {self.staging_table_name} {spec}")
        self.swap_tables(dsn)
        self.register_old_table(dsn, f"{self.production_table_name}_old")


from app.etl.registry import registry  # noqa: E402

registry.register(CogPassagePipeline)
