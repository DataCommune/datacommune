"""Reading a sentence by a language model: instructions, closed schema, client.

Half of the hybrid reading decided on 2026-12-01 (D-144 amended): when the rules
do not understand a whole sentence, a model may read it into the closed schema
below. The model never returns a code, a SQL fragment or a URL: only
whitelisted keys, closed operators, numbers and place names, which
:mod:`app.recherche.lecture_modele` validates and resolves before anything is
applied. Instructions and schema were measured on the bench of the cadrage
(126 sentences, real API on 2026-12-02); they are public text, no secret.

Any failure becomes :class:`ModeleIndisponibleError` with a closed reason, built
without the text of the provider's exception (which may quote the request):
neither the sentence nor the key can leave through an error or a log.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any

import anthropic

from app.common.http import CONTEXTE_TLS

# The SDK logs request options (the sentence included) at DEBUG: kept quiet
# whatever the level of the application.
logging.getLogger("anthropic").setLevel(logging.WARNING)

# The provider's address, fixed: an ``ANTHROPIC_BASE_URL`` in the environment
# of the process never sends a visitor's sentence anywhere else.
FOURNISSEUR_URL = "https://api.anthropic.com"

# Measured on 2026-12-02: at most 286 output tokens for a sentence of 200
# characters (the limit of the route); beyond this the JSON is cut (« tronque »).
MAX_TOKENS = 400

# USD per million tokens: input, output, cache write (5 min), cache read
# (provider price list, 2026-11-03). An unknown model is priced as the dearest
# one listed, so the daily breaker never underestimates.
PRIX: dict[str, tuple[float, float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
}
PRIX_INCONNU = max(PRIX.values())

RAISONS = (
    "delai",  # no answer within the configured delay
    "debit",  # rate limited by the provider (429) or overloaded (529)
    "serveur",  # provider error (5xx)
    "connexion",  # network failure before any answer
    "requete",  # request refused (400, 404, 413...): ours to fix
    "cle",  # missing, invalid or unauthorised key (401, 403)
    "refus",  # the model declined (stop_reason refusal)
    "tronque",  # output cut by max_tokens
    "json",  # output that is not the JSON of the schema
)


class ModeleIndisponibleError(Exception):
    """The model gave no usable reading; ``raison`` is one of :data:`RAISONS`.

    ``usage`` is set when the provider answered (and billed the call) but the
    answer is not usable: a refusal, a cut or malformed output.
    """

    def __init__(self, raison: str, usage: "Usage | None" = None):
        if raison not in RAISONS:  # pragma: no cover - programming error
            raise ValueError(raison)
        super().__init__(f"lecture par le modèle indisponible : {raison}")
        self.raison = raison
        self.usage = usage


INDICATEURS: dict[str, str] = {
    "prix_maison": (
        "prix médian au m² des maisons vendues (€/m², 12 derniers mois ; médiane "
        "nationale ≈ 1 840)"
    ),
    "prix_appartement": "prix médian au m² des appartements vendus (€/m² ; ≈ 2 700)",
    "prix_m2": (
        "prix médian au m² de tous les logements vendus, maisons et appartements "
        "confondus (€/m²)"
    ),
    "ventes": "nombre de ventes de logements sur 12 mois",
    "loyer_appartement": (
        "loyer d'annonce au m² des appartements (€/m²/mois, charges comprises ; ≈ 10)"
    ),
    "loyer_maison": "loyer d'annonce au m² des maisons (€/m²/mois)",
    "population": "nombre d'habitants",
    "densite": "habitants par km²",
    "revenu_median": (
        "revenu médian déclaré par unité de consommation (€ par an ; ≈ 22 500)"
    ),
    "pauvrete": "taux de pauvreté (%)",
    "taxe_fonciere": (
        "taux voté de taxe foncière sur le bâti (%, ≈ 40) — un taux, jamais un "
        "montant en euros"
    ),
    "teom": "taux de taxe d'enlèvement des ordures ménagères (%)",
    "taxe_residence_secondaire": (
        "taux de taxe d'habitation, qui ne touche plus que les résidences "
        "secondaires (%)"
    ),
    "zone_abc": (
        "zone ABC du logement : classes Abis, A, B1, B2, C (de la plus tendue à la "
        "moins tendue)"
    ),
    "vacance": "taux de logements vacants du parc privé (%)",
    "fibre": "part des immeubles raccordables à la fibre (%)",
    "passoires": (
        "part des diagnostics de performance énergétique (DPE) classés F ou G, "
        "« passoires thermiques » (%)"
    ),
    "dpe_median": (
        "classe DPE médiane des logements diagnostiqués : classes A à G (A la "
        "meilleure)"
    ),
    "annee_construction": "année de construction médiane des logements diagnostiqués",
}

MOTIFS = (
    "littoral",
    "calme_securite",
    "climat",
    "note_globale",
    "rendement_ou_budget",
    "evolution_des_prix",
    "critere_du_logement",
    "prix_total",
    "zone_tendue",
    "equipement_ou_transport",
    "temps_de_trajet",
    "commune_comme_perimetre",
    "exclusion_de_lieu",
    "annee_choisie",
    "nombre_sans_comparateur",
    "autre",
)
CLASSES = ("Abis", "A", "B1", "B2", "C", "B", "D", "E", "F", "G")

_NOMBRE_OU_NUL = {"anyOf": [{"type": "number"}, {"type": "null"}]}
_INDICATEUR = {"type": "string", "enum": list(INDICATEURS)}


def _objet(proprietes: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": proprietes,
        "required": list(proprietes),
        "additionalProperties": False,
    }


def _ou_nul(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


SCHEMA: dict[str, Any] = _objet(
    {
        "criteres": {
            "type": "array",
            "items": _objet(
                {
                    "texte": {"type": "string"},
                    "indicateur": _INDICATEUR,
                    "op": {
                        "type": "string",
                        "enum": ["lt", "lte", "gt", "gte", "between", "in"],
                    },
                    "valeur": _NOMBRE_OU_NUL,
                    "valeur_max": _NOMBRE_OU_NUL,
                    "classes": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(CLASSES)},
                    },
                }
            ),
        },
        "territoires": {"type": "array", "items": {"type": "string"}},
        "rayon": _ou_nul(
            _objet(
                {
                    "commune": {"type": "string"},
                    "km": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                }
            )
        ),
        "tri": _ou_nul(
            _objet(
                {
                    "indicateur": _INDICATEUR,
                    "sens": {"type": "string", "enum": ["asc", "desc"]},
                }
            )
        ),
        "limite": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "commune_seule": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "non_servi": {
            "type": "array",
            "items": _objet(
                {
                    "texte": {"type": "string"},
                    "motif": {"type": "string", "enum": list(MOTIFS)},
                }
            ),
        },
        "a_preciser": {
            "type": "array",
            "items": _objet(
                {"texte": {"type": "string"}, "indicateur": _ou_nul(_INDICATEUR)}
            ),
        },
    }
)

_LISTE = "\n".join(f"- `{cle}` : {texte}" for cle, texte in INDICATEURS.items())

SYSTEME = f"""Tu lis une phrase tapée par un visiteur de DataCommune, un site de \
données publiques qui permet de chercher des communes françaises par critères. Tu \
la traduis en critères structurés selon le schéma imposé, sans rien inventer. Le \
serveur vérifie et affiche ta lecture au visiteur, qui peut la corriger : une \
lecture prudente et dite vaut mieux qu'une lecture devinée.

## Les seuls indicateurs servis (une valeur par commune)
{_LISTE}

## Règles de lecture
1. **Un critère = un indicateur de la liste + un opérateur + une \
valeur dite dans la phrase.** Opérateurs : « moins de, sous, inférieur à, < » → \
`lt` ; « plus de, supérieur à, dépasse, au-dessus de, > » → `gt` ; « au plus, \
maximum, max, jusqu'à, pas plus de » → `lte` ; « au moins, minimum, min » → `gte` ; \
« entre a et b », « de a à b » → `between` (`valeur` = a, `valeur_max` = b). Zone \
ABC et classe DPE → `in` avec la liste des classes retenues dans `classes` ; « D ou \
mieux » = A à D, « E ou pire » = E à G ; une négation (« pas en zone X ») garde les \
autres classes. « sans passoires », « pas de passoires » → `passoires` `lte` 0. \
Écris les nombres en entier (« 25k » = 25000, « 1,8k » = 1800, « deux mille » = \
2000) ; pour les champs inutiles, mets `null` ou une liste vide.
2. **Prix** : maisons → `prix_maison`, appartements → \
`prix_appartement`, sans type ou « tous logements » → `prix_m2`. Un montant en \
euros de 30 000 ou plus est le prix total d'un bien : non servi (`prix_total`), \
jamais divisé ni converti. **Loyer** sans type → `loyer_appartement`. « Taxe \
d'habitation » → `taxe_residence_secondaire`. « Taxe foncière en euros » est un \
montant, non servi : seul le taux est connu.
3. **Jamais de seuil inventé.** Un indicateur nommé sans valeur (« \
avec la fibre », « village », « peu de X », « beaucoup de X ») va dans `a_preciser` \
avec son indicateur, sauf s'il exprime clairement un ordre (« le plus de », « le \
plus bas », « le moins cher », « classé par ») : c'est alors un `tri`. Un nombre \
sans comparateur ni indicateur clair va dans `non_servi` \
(`nombre_sans_comparateur`).
4. **Tri** : « pas cher, moins cher, abordable, bon marché » → tri \
croissant sur le prix du type dit (`prix_m2` sans type), **sauf** si un seuil de \
prix est déjà donné : pas de tri alors. « les plus chers » → décroissant. « le plus \
de X, X le plus haut / élevé, classées par X » → décroissant ; « X le plus bas / \
faible, croissant » → croissant. Un seul tri ; un second ordre demandé va dans \
`a_preciser`.
5. **Limite** : « top 20 », « les 10 communes », « 25 premières » → \
`limite`.
6. **Territoires** : recopie dans `territoires` chaque département ou \
région nommé, tel qu'écrit ou en toutes lettres (« 44 », « Vendée », « Bretagne », \
« Auvergne » (ancienne région)). Un nom qui est aussi un mot courant (Cher, Lot, \
Nord, Var…) n'est un département que s'il désigne visiblement un lieu (« dans le \
Cher », « en Lot ») ; « le nord de la France » n'est pas un territoire (`autre`). \
N'invente aucun territoire.
7. **Rayon autour d'une commune** : « à moins de N km de X », « dans \
un rayon de N km de X », « autour de X, N km » → `rayon` avec la commune telle \
qu'écrite (orthographe corrigée) et `km` ; « près de, proche de, autour de, pas \
loin de X » sans distance → `km` = null (le serveur prend 20 km). Une durée (« à 30 \
min de ») est un `temps_de_trajet` non servi : ne la convertis jamais en km.
8. **Une commune nommée comme lieu de la recherche** (« prix à Lille \
», « maison à Angers ») : la recherche porte sur des listes de communes, sa fiche \
répond mieux → mets son nom dans `commune_seule` et ne fais pas de critère sur \
elle. « Hors de X », « sauf X » pour un lieu → `exclusion_de_lieu`, non servi ; \
n'en fais jamais un filtre sur X.
9. **Non servi** : bord de mer, plages, calme, sécurité, délinquance, \
climat, soleil, écoles, commerces, transports, médecins, surface, nombre de pièces \
ou de chambres, jardin, garage, balcon, évolution ou hausse des prix, rendement, \
budget ou salaire, « zone tendue » (ce n'est pas la zone ABC), une année choisie : \
mets les mots concernés dans `non_servi` avec le motif le plus proche. Ne les \
remplace jamais par un indicateur voisin.
10. Lis à travers les fautes de frappe, l'absence d'accents et les \
abréviations (« appart », « hab », « m2 », « k », « e/m2 »). Pour chaque critère, \
`texte` reprend les mots de la phrase qui le portent.

## Exemples
« maison moins de 2000 euros le m2 en vendée » → critère prix_maison \
lt 2000 ; territoires ["Vendée"].
« appart pas cher en loire atlantique » → territoires \
["Loire-Atlantique"] ; tri prix_appartement asc.
« communes près de Saint-Denis avec appart < 3500 » → critère \
prix_appartement lt 3500 ; rayon Saint-Denis, km null.
« dpe moyen D ou mieux en vendée » → critère dpe_median in [A, B, C, \
D] ; territoires ["Vendée"].
« ou acheter une maison a moins de 1500 €/m² avec la fibre » → \
critère prix_maison lt 1500 ; a_preciser « avec la fibre » (fibre).
« maison avec jardin moins de 250000 près de la rochelle » → rayon La \
Rochelle, km null ; non_servi « jardin » (critere_du_logement) et « moins de 250000 \
» (prix_total).
« prix immobilier saint denis » → commune_seule « Saint-Denis ».
« Top 20 des communes avec le plus de ventes en 2025 » → limite 20 ; \
tri ventes desc ; non_servi « en 2025 » (annee_choisie).
"""


@dataclass(frozen=True)
class Usage:
    """Tokens of one call and their cost; no content."""

    entree: int
    sortie: int
    cache_ecrit: int
    cache_lu: int
    cout_usd: float


def cout_usd(modele: str, entree: int, sortie: int, ecrit: int, lu: int) -> float:
    prix = PRIX.get(modele, PRIX_INCONNU)
    return (entree * prix[0] + sortie * prix[1] + ecrit * prix[2] + lu * prix[3]) / 1e6


def requete(modele: str, phrase: str) -> dict[str, Any]:
    """The request body: closed schema, thinking off, cached instructions."""
    return {
        "model": modele,
        "max_tokens": MAX_TOKENS,
        "system": [
            {"type": "text", "text": SYSTEME, "cache_control": {"type": "ephemeral"}}
        ],
        "messages": [{"role": "user", "content": phrase}],
        "output_config": {"format": {"type": "json_schema", "schema": SCHEMA}},
        # A short extraction: no reasoning (allowed on Haiku 5.5 at its default
        # effort, measured on 2026-12-02).
        "thinking": {"type": "disabled"},
    }


def _raison(exc: Exception) -> str:
    """The closed reason of a provider exception, never its text."""
    if isinstance(exc, anthropic.APITimeoutError):
        return "delai"
    if isinstance(exc, anthropic.APIConnectionError):
        return "connexion"
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return "cle"
    if isinstance(exc, anthropic.RateLimitError):
        return "debit"
    if isinstance(exc, anthropic.APIStatusError):
        if exc.status_code == 529:
            return "debit"
        return "serveur" if exc.status_code >= 500 else "requete"
    return "serveur"


class ClientModele:
    """One client of the provider per process: no retry, the configured delay."""

    def __init__(
        self,
        cle: str,
        modele: str,
        delai_s: float,
        http_client: Any | None = None,
    ):
        self.modele = modele
        self._client = anthropic.AsyncAnthropic(
            api_key=cle,
            base_url=FOURNISSEUR_URL,
            max_retries=0,
            timeout=delai_s,
            http_client=http_client
            or anthropic.DefaultAsyncHttpxClient(verify=CONTEXTE_TLS),
        )

    async def lire(self, phrase: str) -> tuple[dict[str, Any], Usage]:
        """The model's closed-schema reading of *phrase*, and what it cost."""
        raison: str | None = None
        try:
            reponse = await self._client.messages.create(**requete(self.modele, phrase))
        except Exception as exc:  # noqa: BLE001 - every failure is a closed reason
            raison = _raison(exc)
        if raison is not None:
            # Raised outside the handler: no chained provider exception, whose
            # text or request may quote the sentence.
            raise ModeleIndisponibleError(raison)
        u = reponse.usage
        usage = Usage(
            entree=u.input_tokens,
            sortie=u.output_tokens,
            cache_ecrit=u.cache_creation_input_tokens or 0,
            cache_lu=u.cache_read_input_tokens or 0,
            cout_usd=cout_usd(
                self.modele,
                u.input_tokens,
                u.output_tokens,
                u.cache_creation_input_tokens or 0,
                u.cache_read_input_tokens or 0,
            ),
        )
        if reponse.stop_reason == "refusal":
            raise ModeleIndisponibleError("refus", usage)
        if reponse.stop_reason == "max_tokens":
            raise ModeleIndisponibleError("tronque", usage)
        texte = next((b.text for b in reponse.content if b.type == "text"), None)
        try:
            sortie = json.loads(texte) if texte else None
        except json.JSONDecodeError:
            sortie = None
        if not isinstance(sortie, dict):
            raise ModeleIndisponibleError("json", usage)
        return sortie, usage

    async def fermer(self) -> None:
        await self._client.close()
