"""Which reader reads a sentence, and the guards of the model (plan 04.14-09).

Order: the rules analyser when it understands the whole sentence (``entier``);
otherwise the model when the instance turns it on, a key is configured, the
breaker of the day is closed and the visitor's daily quota is not spent;
otherwise the rules. Any failure of the model falls back on the rules, status
200, nothing said to the visitor.

The breaker sums the real cost of each call per UTC day, in memory: its
threshold holds **per process** (reset at restart), so it is the daily budget of
the site divided by the number of API processes (one uvicorn process in the
public stack). The hard bound is the monthly cap set at the provider.

Neither the sentence nor the key is kept or logged: no cache of readings, and
the journal holds counters without content (outcome, reason of the fallback,
latency, cost).
"""

import logging
import time
from datetime import UTC, datetime
from threading import Lock
from typing import Literal

from fastapi import Request

from app.config import settings
from app.middleware import _get_client_ip, cle_visiteur
from app.rate_limit import _check_rate
from app.recherche.analyse import Analyseur, Lecture
from app.recherche.lecture_modele import lecture_depuis_sortie
from app.recherche.lieux import Referentiel
from app.recherche.modele import ClientModele, ModeleIndisponibleError

log = logging.getLogger(__name__)

Lecteur = Literal["regles", "modele"]

QUOTA_PREFIX = "recherche-modele:ip:"
JOUR_S = 86_400
# Shares of the daily threshold logged once a day each.
PALIERS = (0.5, 0.8, 1.0)


class Disjoncteur:
    """Real cost of the model's calls during the current UTC day, this process."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.jour = ""
        self.depense_usd = 0.0
        self._paliers: set[float] = set()

    def _jour(self) -> None:
        aujourd_hui = datetime.now(UTC).date().isoformat()
        if aujourd_hui != self.jour:
            self.jour, self.depense_usd, self._paliers = aujourd_hui, 0.0, set()

    def ouvert(self, seuil_usd: float) -> bool:
        with self._lock:
            self._jour()
            return self.depense_usd >= seuil_usd

    def ajouter(self, cout_usd: float, seuil_usd: float) -> None:
        with self._lock:
            self._jour()
            self.depense_usd += cout_usd
            for palier in PALIERS:
                if palier in self._paliers or self.depense_usd < palier * seuil_usd:
                    continue
                self._paliers.add(palier)
                log.warning(
                    "recherche_modele_budget palier=%d%% depense_usd=%.4f "
                    "seuil_usd=%.2f jour=%s",
                    round(palier * 100),
                    self.depense_usd,
                    seuil_usd,
                    self.jour,
                )


DISJONCTEUR = Disjoncteur()
_client: ClientModele | None = None


def client_modele() -> ClientModele | None:
    """The client of this process, built at first use; None when off or keyless."""
    global _client
    cle = settings.recherche_modele_cle.get_secret_value()
    if not settings.recherche_modele_actif or not cle:
        return None
    if _client is None:
        _client = ClientModele(
            cle, settings.recherche_modele, settings.recherche_modele_delai_s
        )
    return _client


def lecture_par_modele() -> bool:
    """Whether the instance may read a sentence with the model (no key said)."""
    return settings.recherche_modele_actif and bool(
        settings.recherche_modele_cle.get_secret_value()
    )


def _journal(issue: str, latence_s: float = 0.0, cout_usd: float = 0.0) -> None:
    """One line per sentence the model could have read: counters, no content."""
    log.info(
        "recherche_lecture issue=%s latence_ms=%d cout_usd=%.6f",
        issue,
        round(latence_s * 1000),
        cout_usd,
    )


async def lire_phrase(
    phrase: str, request: Request, referentiel: Referentiel
) -> tuple[Lecture, Lecteur]:
    """The reading served for *phrase*, and the reader that made it."""
    regles = Analyseur(referentiel).analyser(phrase)
    if regles.classe == "entier":
        return regles, "regles"
    client = client_modele()
    if client is None:
        return regles, "regles"
    seuil = settings.recherche_modele_budget_jour_usd
    if DISJONCTEUR.ouvert(seuil):
        _journal("disjoncteur")
        return regles, "regles"
    visiteur = cle_visiteur(_get_client_ip(request))
    autorise, _, _ = _check_rate(
        QUOTA_PREFIX + visiteur, settings.recherche_modele_quota_ip_jour, JOUR_S
    )
    if not autorise:
        _journal("quota")
        return regles, "regles"
    debut = time.perf_counter()
    try:
        sortie, usage = await client.lire(phrase)
    except ModeleIndisponibleError as exc:
        cout = exc.usage.cout_usd if exc.usage else 0.0
        DISJONCTEUR.ajouter(cout, seuil)
        _journal(exc.raison, time.perf_counter() - debut, cout)
        return regles, "regles"
    DISJONCTEUR.ajouter(usage.cout_usd, seuil)
    _journal("modele", time.perf_counter() - debut, usage.cout_usd)
    return lecture_depuis_sortie(sortie, phrase, referentiel), "modele"
