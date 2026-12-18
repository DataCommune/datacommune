"""Upstream watch: is what DataCommune serves behind what its producers publish?

One table, source by source: the edition served (last successful import, its
source files and period label), what the producer publishes now (edition
label, date, size), a verdict and the proof (URL and field read). Imports run
on their own on the work base CT 102 (D-146, infra/pve02/dc-import-auto.sh,
which reads this watch every night) and stay manual towards production: this
watch is what tells that a producer moved.

Only light reads: HTTP HEAD, catalogue APIs (data.gouv.fr, ADEME data-fair,
Géoplateforme Atom feed, Insee Melodi catalogue), never a source file. The
URLs are the ETL's own (``app.etl_*.config``), read with the ETL's client
(httpx, default agent; the ANFR download headers for ``antennes``).

Inputs:

- ``--servi FILE``: snapshot of the work base, the JSON array printed by the
  read-only query of ``--sql`` (last successful run per dataset: start,
  duration, period label, source file names and sizes). Without it, only the
  production dates of ``/v1/health`` are known: size and label comparisons
  become date comparisons.
- ``--sante URL``: public ``/v1/health`` (production import dates); ``""``
  skips it.

Verdicts: ``a_jour``, ``plus_recente`` (newer edition, label or date),
``non_comparable`` (nothing comparable was read), ``inconnu`` (the read
failed), ``direct`` (a live source: served as the producer answers).
What it cannot see: a law or decree that changes a rule, a third-party list
that does not follow it, an edition published under a new URL or resource
the probe does not name (the ETL would not read it either).

    python -m scripts.veille_amont --sql                       # the snapshot query
    python -m scripts.veille_amont --servi snap.json --out etat.md [--json]

Writes nothing but ``--out`` (stdout without it). Exit codes: 0 every
compared source is up to date; 1 at least one is behind or unknown; 2 usage.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from app.etl_antennes import config as antennes
from app.etl_arcep import config as arcep
from app.etl_ban import config as ban
from app.etl_bdnb import config as bdnb
from app.etl_bdtopo import config as bdtopo
from app.etl_cadastre import config as cadastre
from app.etl_cog import config as cog
from app.etl_copropriete import config as copropriete
from app.etl_demographie import config as demographie
from app.etl_equipements import config as equipements
from app.etl_fiscalite import config as fiscalite
from app.etl_loyers import config as loyers
from app.etl_majic_pm import config as majic_pm
from app.etl_monuments import config as monuments
from app.etl_permis import config as permis
from app.etl_rnb_liens import config as rnb_liens
from app.etl_scolaire import config as scolaire
from app.etl_vacance import config as vacance
from app.etl_zonage_abc import config as zonage_abc

SANTE_URL = "https://api.datacommune.fr/v1/health"
DATAGOUV_RESOURCE = "https://www.data.gouv.fr/api/2/datasets/resources/{rid}/"
DATAGOUV_DATASET = "https://www.data.gouv.fr/api/1/datasets/{ref}/"
MELODI_CATALOGUE = "https://api.insee.fr/melodi/catalog/all"
BDTOPO_ATOM = (
    "https://data.geopf.fr/telechargement/resource/BDTOPO?zone=D001&format=GPKG"
)
ADEME_DATASET = "https://data.ademe.fr/data-fair/api/v1/datasets/{ref}"
TIMEOUT = httpx.Timeout(60.0, connect=10.0)

# Read-only snapshot of the work base (SELECT only).
SQL_SERVI = """\
BEGIN READ ONLY;
SELECT json_agg(r ORDER BY r.dataset) FROM (
  SELECT DISTINCT ON (e.dataset_name)
         e.dataset_name AS dataset, e.started_at, e.total_duration_seconds,
         m.source_period_label,
         (SELECT json_agg(json_build_object('name', f->>'name',
                                            'bytes', (f->>'bytes')::bigint))
            FROM jsonb_array_elements(e.source_files) f) AS source_files
    FROM etl_runs e LEFT JOIN dataset_metadata m USING (dataset_name)
   WHERE e.status = 'success'
   ORDER BY e.dataset_name, e.started_at DESC) r;
ROLLBACK;
"""

LIBELLES = {
    "a_jour": "à jour",
    "plus_recente": "édition plus récente disponible",
    "non_comparable": "non comparable",
    "inconnu": "inconnu",
    "direct": "lu en direct",
}


def _rid(url: str) -> str:
    """Resource id of a data.gouv.fr stable link ``…/datasets/r/<rid>``."""
    return url.rstrip("/").rsplit("/", 1)[-1]


def _match(motif: str, texte: str | None) -> str | None:
    found = re.search(motif, texte or "")
    return found.group(1) if found else None


def _date(valeur: str | None) -> datetime | None:
    """ISO 8601 or RFC 1123 (HTTP) date, as an aware UTC datetime."""
    if not valeur:
        return None
    try:
        lue = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    except ValueError:
        try:
            lue = parsedate_to_datetime(valeur)
        except (TypeError, ValueError):
            return None
    return lue if lue.tzinfo else lue.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Sonde:
    """How one served dataset is compared with its producer.

    kind: ``head``, ``datagouv_resource``, ``datagouv_dataset``, ``datafair``,
        ``atom``, ``melodi`` or ``direct_resource`` (a live source).
    fichier: served source file whose size is the producer's file size.
    edition: served edition label, read in the snapshot row (or the code).
    motif: regex whose group 1 is the producer's edition label.
    """

    dataset: str
    kind: str
    url: str
    fichier: str | None = None
    edition: Callable[[dict], str | None] | None = None
    motif: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    note: str | None = None


@dataclass
class Amont:
    edition: str | None = None
    date: datetime | None = None
    taille: int | None = None
    preuve: str = ""


def _label(row: dict) -> str | None:
    return row.get("source_period_label") or None


def _file_year(motif: str, prefix: str = "") -> Callable[[dict], str | None]:
    """Edition read in the name of the first served file matching *motif*."""

    def read(row: dict) -> str | None:
        for item in row.get("source_files") or []:
            if found := _match(motif, item.get("name")):
                return prefix + found
        return None

    return read


def _constant(value: str) -> Callable[[dict], str | None]:
    """Edition the code downloads (no label recorded by the import)."""
    return lambda _row: value


SONDES: tuple[Sonde, ...] = (
    Sonde(
        "ban",
        "head",
        f"{ban.BAN_BASE_URL}/adresses-01.csv.gz",
        note="tailles non comparables (servi décompressé) : date seule",
    ),
    Sonde(
        "cadastre",
        "head",
        f"{cadastre.CADASTRE_BASE_URL}/01/cadastre-01-parcelles.json.gz",
        fichier="cadastre-01-parcelles.json.gz",
        motif=r"etalab-cadastre/([0-9]{4}-[0-9]{2}-[0-9]{2})/",
    ),
    Sonde(
        "dvf",
        "datagouv_dataset",
        DATAGOUV_DATASET.format(ref="demandes-de-valeurs-foncieres-geolocalisees"),
        motif=r"full-([0-9]{4}(?:-s[12])?)\.csv\.gz",
        note="lit geo-dvf (Etalab) ; l'édition DGFiP brute peut être plus récente",
    ),
    Sonde("dpe", "datafair", ADEME_DATASET.format(ref="dpe03existant")),
    Sonde(
        "loyers",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=loyers.CSV_RESOURCES["appartement"]),
        fichier="appartement.csv",
    ),
    Sonde(
        "batiments",
        "atom",
        BDTOPO_ATOM,
        edition=_constant(bdtopo.BDTOPO_EDITION),
        motif=r"_D001_([0-9]{4}-[0-9]{2}-[0-9]{2})$",
    ),
    Sonde(
        "monuments",
        "head",
        monuments.MONUMENTS_CSV_URL,
        fichier="merimee.csv",
    ),
    Sonde(
        "connectivite",
        "head",
        arcep.ELIGIBILITE_URL.format(dept="01"),
        fichier="actuel_01.csv.gz",
        edition=_label,
        motif=r"/([0-9]{4}_T[1-4])/departement/",
    ),
    Sonde(
        "scolaire",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=_rid(scolaire.CARTE_SCOLAIRE_CSV_URL)),
    ),
    Sonde(
        "transports",
        "datagouv_dataset",
        DATAGOUV_DATASET.format(ref="arrets-de-transport-en-france"),
        fichier="arrets.csv",
        motif=r"(gtfs.stops.france.export)",
    ),
    Sonde(
        "foncier_pm",
        "datagouv_dataset",
        majic_pm.DATASET_API_URL,
        edition=_file_year(r"^PM_([0-9]{2})_", prefix="20"),
        motif=r"(?i)parcelles.*situation ([0-9]{4})",
    ),
    Sonde(
        "fiscalite",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=_rid(fiscalite.DOWNLOAD_URL)),
    ),
    Sonde(
        "zonage_abc",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=_rid(zonage_abc.DOWNLOAD_URL)),
        fichier="zonage_abc.csv",
    ),
    Sonde(
        "revenus",
        "melodi",
        MELODI_CATALOGUE,
        motif="DS_FILOSOFI_CC",
        edition=_file_year(r"^FILO([0-9]{4})_"),
    ),
    Sonde(
        "demographie",
        "melodi",
        MELODI_CATALOGUE,
        motif="DS_POPULATIONS_REFERENCE",
        edition=_constant(
            _match(r"-([0-9]{4})_csv", demographie.DOWNLOAD_URL_LOGEMENT)
        ),
        note=(
            "trois fichiers Insee (populations légales, logement, structure) "
            "au même millésime"
        ),
    ),
    Sonde(
        "copropriete",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=_rid(copropriete.DOWNLOAD_URL)),
        fichier="rnic.csv",
    ),
    Sonde(
        "antennes",
        "head",
        antennes.DOWNLOAD_URL,
        fichier="anfr_antennes.csv",
        headers=antennes.DOWNLOAD_HEADERS,
    ),
    Sonde(
        "equipements",
        "melodi",
        MELODI_CATALOGUE,
        motif="DS_BPE",
        edition=_constant(equipements.SOURCE_VINTAGE),
        note=(
            "une republication du même millésime (même URL, sans Last-Modified) "
            "n'est pas vue"
        ),
    ),
    Sonde(
        "vacance",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=_rid(vacance.DOWNLOAD_URL)),
        fichier="lovac_communes.csv",
    ),
    Sonde(
        "rnb_liens",
        "head",
        rnb_liens.RNB_EXPORT_URL_TEMPLATE.format(dept="01"),
        fichier="RNB_01.csv.zip",
    ),
    Sonde(
        "bdnb_batiment_parcelle",
        "datagouv_dataset",
        bdnb.DATAGOUV_DATASET_URL,
        edition=lambda row: (_label(row) or "").replace(".", "-") or None,
        motif=bdnb.MILLESIME_IN_URL_RE,
    ),
    Sonde(
        "permis",
        "datagouv_resource",
        DATAGOUV_RESOURCE.format(rid=_rid(permis.DOWNLOAD_URL)),
        fichier="sitadel_permis.csv",
        note="en quarantaine (COR-07)",
    ),
    Sonde(
        "cog_passage",
        "datagouv_dataset",
        DATAGOUV_DATASET.format(ref=cog.DATAGOUV_DATASET_ID),
        edition=_label,
        motif=r"v_mvt_commune_([0-9]{4})\.csv",
        note=(
            "nouveau millésime : MILLESIME, DATE_MILLESIME et les deux URL de "
            "app.etl_cog.config, puis les tables dérivées (docs/PASSAGE-COG.md)"
        ),
    ),
    Sonde(
        "encadrement_communes",
        "direct_resource",
        DATAGOUV_RESOURCE.format(rid="8249b6fe-db2c-42d2-875a-7efa1e083377"),
        note="liste tierce : ne suit pas d'elle-même une loi ou un arrêté",
    ),
)


def _get_json(client: httpx.Client, url: str) -> dict | list:
    reponse = client.get(url)
    reponse.raise_for_status()
    return reponse.json()


def _lire_head(client: httpx.Client, sonde: Sonde) -> Amont:
    reponse = client.head(sonde.url, headers=sonde.headers)
    reponse.raise_for_status()
    longueur = reponse.headers.get("content-length")
    return Amont(
        edition=_match(sonde.motif, str(reponse.url)) if sonde.motif else None,
        date=_date(reponse.headers.get("last-modified")),
        taille=int(longueur) if longueur else None,
        preuve=f"HEAD {reponse.url} : Last-Modified, Content-Length",
    )


def _lire_resource(client: httpx.Client, sonde: Sonde) -> Amont:
    resource = _get_json(client, sonde.url).get("resource") or {}
    return Amont(
        edition=_match(sonde.motif, resource.get("title")) if sonde.motif else None,
        date=_date(resource.get("last_modified")),
        taille=resource.get("filesize"),
        preuve=(
            f"{sonde.url} : resource.last_modified, filesize ({resource.get('title')})"
        ),
    )


def _lire_dataset(client: httpx.Client, sonde: Sonde) -> Amont:
    """Newest resource whose title or URL matches the motif (edition, then date)."""
    candidats = []
    for resource in _get_json(client, sonde.url).get("resources") or []:
        texte = f"{resource.get('title')} {resource.get('url')}"
        if sonde.motif and re.search(sonde.motif, texte):
            candidats.append((_match(sonde.motif, texte) or "", resource))
    if not candidats:
        return Amont(
            preuve=f"{sonde.url} : aucune ressource ne correspond à {sonde.motif}"
        )
    a_edition = sonde.edition is not None
    edition, resource = max(
        candidats,
        key=lambda c: (c[0] if a_edition else "", c[1].get("last_modified") or ""),
    )
    return Amont(
        edition=edition if a_edition else None,
        date=_date(resource.get("last_modified")),
        taille=resource.get("filesize"),
        preuve=(
            f"{sonde.url} : resources[].title/url, last_modified "
            f"({resource.get('title')})"
        ),
    )


def _lire_datafair(client: httpx.Client, sonde: Sonde) -> Amont:
    meta = _get_json(client, sonde.url)
    return Amont(
        date=_date(meta.get("dataUpdatedAt")),
        preuve=f"{sonde.url} : dataUpdatedAt, count={meta.get('count')}",
    )


def _lire_atom(client: httpx.Client, sonde: Sonde) -> Amont:
    reponse = client.get(sonde.url)
    reponse.raise_for_status()
    editions = []
    for entree in re.findall(r"<entry>.*?</entry>", reponse.text, re.S):
        titre = _match(r"<title>(.*?)</title>", entree)
        if edition := _match(sonde.motif or "", titre):
            editions.append((edition, _match(r"<updated>(.*?)</updated>", entree)))
    if not editions:
        return Amont(preuve=f"{sonde.url} : aucune entrée ne correspond")
    edition, mise_a_jour = max(editions)
    return Amont(
        edition=edition,
        date=_date(mise_a_jour),
        preuve=f"{sonde.url} : entry/title, entry/updated",
    )


class _Melodi:
    """The Melodi catalogue (1.5 MB) is read once per run."""

    def __init__(self) -> None:
        self.catalogue: list | None = None

    def __call__(self, client: httpx.Client, sonde: Sonde) -> Amont:
        if self.catalogue is None:
            self.catalogue = _get_json(client, sonde.url)
        for jeu in self.catalogue:
            if jeu.get("identifier") == sonde.motif:
                fin = (jeu.get("temporal") or {}).get("endPeriod") or ""
                return Amont(
                    edition=fin[:4] or None,
                    date=_date(jeu.get("issued")),
                    preuve=f"{sonde.url} : {sonde.motif} temporal.endPeriod, issued",
                )
        return Amont(preuve=f"{sonde.url} : {sonde.motif} absent du catalogue")


def _taille_servie(row: dict | None, fichier: str | None) -> int | None:
    if not row or not fichier:
        return None
    for item in row.get("source_files") or []:
        if item.get("name") == fichier:
            return item.get("bytes")
    return None


def verdict(
    amont: Amont, edition: str | None, taille: int | None, importe: datetime | None
) -> str:
    """Edition labels first, then sizes of the same file, then dates."""
    if amont.edition and edition:
        return "plus_recente" if amont.edition > edition else "a_jour"
    if amont.taille is not None and taille is not None:
        if amont.taille == taille:
            return "a_jour"
        if amont.date and importe and amont.date > importe:
            return "plus_recente"
        return "non_comparable"
    if amont.date and importe:
        return "plus_recente" if amont.date > importe else "a_jour"
    return "non_comparable"


def _fmt_date(valeur: datetime | None) -> str:
    return valeur.astimezone(UTC).strftime("%Y-%m-%d") if valeur else "—"


def _duree(row: dict | None) -> str:
    secondes = (row or {}).get("total_duration_seconds")
    if not secondes:
        return "—"
    minutes = round(secondes / 60)
    return (
        f"{minutes // 60} h {minutes % 60:02d}"
        if minutes >= 60
        else f"{max(minutes, 1)} min"
    )


def _ligne(
    dataset: str,
    code: str,
    servi: tuple[str | None, datetime | None, int | None],
    amont: Amont,
    row: dict | None,
    notes: list[str],
) -> dict:
    edition, importe, taille = servi
    return {
        "dataset": dataset,
        "verdict": code,
        "servi": {"edition": edition, "importe": _fmt_date(importe), "taille": taille},
        "amont": {
            "edition": amont.edition,
            "date": _fmt_date(amont.date),
            "taille": amont.taille,
        },
        "preuve": amont.preuve,
        "reimport": _duree(row),
        "notes": notes,
    }


def veiller(
    client: httpx.Client,
    servi: dict[str, dict],
    sante: dict[str, datetime],
    sondes: tuple[Sonde, ...] = SONDES,
) -> list[dict]:
    """One line per probe, plus the served datasets no probe covers."""
    lecteurs = {
        "head": _lire_head,
        "datagouv_resource": _lire_resource,
        "direct_resource": _lire_resource,
        "datagouv_dataset": _lire_dataset,
        "datafair": _lire_datafair,
        "atom": _lire_atom,
        "melodi": _Melodi(),
    }
    lignes = []
    for sonde in sondes:
        row = servi.get(sonde.dataset)
        importe = _date((row or {}).get("started_at")) or sante.get(sonde.dataset)
        edition = sonde.edition(row or {}) if sonde.edition else None
        taille = _taille_servie(row, sonde.fichier)
        try:
            amont = lecteurs[sonde.kind](client, sonde)
            code = (
                "direct"
                if sonde.kind == "direct_resource"
                else verdict(amont, edition, taille, importe)
            )
        except (httpx.HTTPError, ValueError, KeyError, AttributeError) as exc:
            amont, code = Amont(preuve=f"{sonde.url} : {type(exc).__name__}"), "inconnu"
        notes = [sonde.note] if sonde.note else []
        publie = sante.get(sonde.dataset)
        if publie and importe and (importe - publie).days >= 1:
            notes.append(
                f"base de travail importée le {_fmt_date(importe)}, "
                f"production du {_fmt_date(publie)}"
            )
        lignes.append(
            _ligne(sonde.dataset, code, (edition, importe, taille), amont, row, notes)
        )
    sondes_jeux = {s.dataset for s in sondes}
    lignes.extend(
        _ligne(
            dataset,
            "non_comparable",
            (_label(row), _date(row.get("started_at")), None),
            Amont(preuve="aucune sonde déclarée"),
            row,
            [],
        )
        for dataset, row in sorted(servi.items())
        if dataset not in sondes_jeux
    )
    return lignes


def _cellule(edition: str | None, date: str, taille: int | None) -> str:
    morceaux = [
        edition or "",
        date if date != "—" else "",
        f"{taille} o" if taille else "",
    ]
    return " · ".join(m for m in morceaux if m) or "—"


def markdown(lignes: list[dict], lu_le: datetime) -> str:
    sortie = [
        f"Relevé du {lu_le.strftime('%Y-%m-%d %H:%M')} UTC "
        "(`scripts/veille_amont.py`).",
        "",
        "| Jeu | Servi (édition · import · taille) | Amont (édition · date · taille) "
        "| Verdict | Preuve | Dernier import |",
        "|---|---|---|---|---|---|",
    ]
    for ligne in lignes:
        servi, amont = ligne["servi"], ligne["amont"]
        preuve = "; ".join([ligne["preuve"], *ligne["notes"]]).replace("|", "\\|")
        servi_txt = _cellule(servi["edition"], servi["importe"], servi["taille"])
        amont_txt = _cellule(amont["edition"], amont["date"], amont["taille"])
        sortie.append(
            f"| `{ligne['dataset']}` | {servi_txt} | {amont_txt} "
            f"| {LIBELLES[ligne['verdict']]} | {preuve} | {ligne['reimport']} |"
        )
    return "\n".join(sortie) + "\n"


def lire_servi(chemin: Path | None) -> dict[str, dict]:
    if chemin is None:
        return {}
    rows = json.loads(chemin.read_text(encoding="utf-8")) or []
    return {row["dataset"]: row for row in rows}


def lire_sante(client: httpx.Client, url: str) -> dict[str, datetime]:
    if not url:
        return {}
    corps = _get_json(client, url)
    return {
        d["nom"]: lue
        for d in corps.get("datasets_status") or []
        if (lue := _date(d.get("derniere_maj")))
    }


def main(
    argv: list[str] | None = None, transport: httpx.BaseTransport | None = None
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sql", action="store_true", help="print the snapshot query")
    parser.add_argument("--servi", type=Path, help="snapshot JSON of the work base")
    parser.add_argument(
        "--sante", default=SANTE_URL, help="public /v1/health ('' skips)"
    )
    parser.add_argument("--out", type=Path, help="output file (stdout without it)")
    parser.add_argument("--json", action="store_true", help="JSON instead of Markdown")
    args = parser.parse_args(argv)
    if args.sql:
        sys.stdout.write(SQL_SERVI)
        return 0
    if args.servi is not None and not args.servi.is_file():
        parser.error(f"--servi : fichier absent ({args.servi})")
    servi = lire_servi(args.servi)
    with httpx.Client(
        timeout=TIMEOUT, follow_redirects=True, transport=transport
    ) as client:
        try:
            sante = lire_sante(client, args.sante)
        except (httpx.HTTPError, ValueError):
            sante = {}
        lignes = veiller(client, servi, sante, SONDES)
    texte = (
        json.dumps(lignes, ensure_ascii=False, indent=2) + "\n"
        if args.json
        else markdown(lignes, datetime.now(UTC))
    )
    if args.out:
        args.out.write_text(texte, encoding="utf-8")
    else:
        sys.stdout.write(texte)
    en_retard = {"plus_recente", "inconnu"}
    return 1 if any(ligne["verdict"] in en_retard for ligne in lignes) else 0


if __name__ == "__main__":
    sys.exit(main())
