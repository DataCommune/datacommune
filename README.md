# DataCommune

**Les données publiques d'une commune française, réunies sur une page, chaque chiffre avec sa source et sa date.**
Le site est en service : <https://datacommune.fr>.

[![Site](https://img.shields.io/badge/site-datacommune.fr-355b50)](https://datacommune.fr) [![Licence](https://img.shields.io/badge/licence-AGPL--3.0--or--later-355b50)](LICENSE) [![CI API](https://github.com/DataCommune/datacommune/actions/workflows/ci-api.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/ci-api.yml) [![CI Data Contracts](https://github.com/DataCommune/datacommune/actions/workflows/ci-data-contracts.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/ci-data-contracts.yml) [![CI Frontend](https://github.com/DataCommune/datacommune/actions/workflows/ci-frontend.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/ci-frontend.yml)
[![Docs Guard](https://github.com/DataCommune/datacommune/actions/workflows/docs-garde.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/docs-garde.yml) [![Secret Scan](https://github.com/DataCommune/datacommune/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/secret-scan.yml) [![Security Audit](https://github.com/DataCommune/datacommune/actions/workflows/security-audit.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/security-audit.yml) [![DCO](https://github.com/DataCommune/datacommune/actions/workflows/dco.yml/badge.svg)](https://github.com/DataCommune/datacommune/actions/workflows/dco.yml)

![La fiche de Nantes sur datacommune.fr : prix médians au mètre carré, tendance sur cinq ans, classe énergétique médiane, toutes les valeurs à l'échelle de la commune](docs/images/commune-desktop.png)

> **In English.** Open public data about a French commune on one page, every figure with its source, date and
> scale; the repository applies the same rule to itself, each claim tied to a test or a public CI job. Built and run
> by one person, Ianis Puichaud, with AI agents (Claude Code, Codex) writing code under checks that can fail. Code
> under AGPL-3.0-or-later. Documentation in French; issues and pull requests in English are welcome.

## En 30 secondes

- **Le problème.** Les données publiques sur une commune existent (ventes immobilières, diagnostics énergétiques,
  risques naturels, population), mais elles sont éparpillées chez des dizaines de producteurs, dans des formats et
  à des échelles différentes, et rarement datées à l'écran.
- **La réponse.** DataCommune les importe, les contrôle et les affiche par commune et par adresse, chaque valeur
  avec sa source, sa période et son échelle. Quand une donnée manque, le site le dit au lieu d'écrire zéro.
- **Pour qui.** Un habitant, un futur acheteur ou locataire qui veut comprendre une commune ; un journaliste, une
  collectivité ou un développeur qui réutilise ces chiffres. Ni estimation d'un bien, ni note globale d'un lieu.

## Ce que ce projet démontre

Un service public conçu, construit et exploité par une seule personne, en production sur <https://datacommune.fr>.

- **Conception produit** : une page qui se lit du plus utile au plus précis, et des refus écrits.
- **Ingénierie de données** : des imports reprenables qui publient d'un seul bloc, sans mélange de deux versions.
- **Exploitation** : déploiement par commit avec retour arrière, sauvegardes, restauration mesurée, tir de charge.
- **Sécurité de la chaîne** : recherche de secrets, audit des dépendances, export public contrôlé.
- **Méthode** : chaque décision écrite avec son motif, chaque affirmation reliée à une preuve qui peut échouer.

## Chiffres clés

| Chiffre | Ce qu'il compte |
|---|---|
| <!-- mesure:sources_servies -->40<!-- /mesure --> | jeux de données publics servis, listés sur <https://datacommune.fr/datasets> |
| <!-- mesure:modules_import -->23<!-- /mesure --> | modules d'import, chacun contrôlé avant publication |
| <!-- mesure:migrations -->116<!-- /mesure --> | migrations du schéma de la base, versionnées |
| plus de <!-- mesure:tests_python -->5 900<!-- /mesure --> | tests Python ; plus de <!-- mesure:fichiers_tests_site -->200<!-- /mesure --> fichiers de tests du site et <!-- mesure:fichiers_tests_navigateur -->78<!-- /mesure --> parcours dans un navigateur |
| <!-- mesure:workflows -->7<!-- /mesure --> | workflows d'intégration continue publics, sur des machines hébergées par GitHub |
| <!-- mesure:decisions -->33<!-- /mesure --> | décisions écrites avec leur motif, dans [docs/DECISIONS.md](docs/DECISIONS.md) |
| plus de <!-- mesure:lignes_python -->270 000<!-- /mesure --> | lignes de Python, et plus de <!-- mesure:lignes_typescript -->100 000<!-- /mesure --> de TypeScript |

Chaque chiffre est produit par `python scripts/mesures-depot.py`. Le workflow `docs-garde.yml` échoue si un chiffre
affiché dépasse sa mesure ou tombe sous 90 % de celle-ci : ils sont arrondis vers le bas, jamais gonflés.

## Comment ça marche

```mermaid
flowchart LR
    P["Producteurs publics<br/>INSEE, DGFiP, ADEME, IGN…"] --> I["Imports Python<br/>contrôlés"]
    I -->|"publication d'un seul bloc"| DB[("PostgreSQL<br/>+ PostGIS")]
    DB --> API["API FastAPI<br/>/v1"]
    API --> S["Site SvelteKit<br/>datacommune.fr"]
    API --> M["Serveur MCP<br/>pour agents"]
```

Les imports écrivent dans une table candidate, qui ne remplace la table servie qu'après ses contrôles. L'API lit la
base ; le site l'appelle. Caddy sert les deux, sous Docker Compose, derrière un tunnel Cloudflare sortant. Schémas
détaillés et choix techniques : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## La méthode

- **Source, date, échelle.** Chaque valeur dit d'où elle vient, quelle période elle couvre et pour quel lieu elle
  vaut : le point d'une adresse, le quartier ou la commune entière.
- **Cinq états.** Une valeur est servie, zéro, manquante (avec son motif), hors couverture ou en panne. Une absence
  n'est jamais affichée comme un zéro.
- **Une règle écrite et un test qui échoue.** Par exemple, sous 5 ventes, aucun prix médian n'est publié.
- **Ce qu'on ne montre pas.** Pas d'estimation d'un bien, pas de prix sur une vente isolée, pas de nom d'acheteur,
  pas de note globale : <https://datacommune.fr/ce-que-nous-ne-montrons-pas>.

Un chiffre suivi du fichier public à la page, étape par étape : [docs/METHODE.md](docs/METHODE.md).

## Les preuves

| Affirmation | Preuve |
|---|---|
| Un import incomplet n'est jamais publié ; l'ancienne version reste servie | `api/backend/tests/integration/test_cor20_publication.py`, job `postgis-integration` de CI Data Contracts |
| Une absence n'est jamais servie comme un zéro | `api/backend/tests/integration/test_commune_absences_http.py`, même job |
| Sous 5 ventes, aucun prix n'est publié | `api/backend/tests/test_dvf_couverture.py`, CI API |
| Le déploiement refuse un commit absent du dépôt public | `infra/public/tests/test-public-deploy.sh`, joué par `api/backend/tests/test_public_deploy_doubles.py`, CI API |
| Après une restauration de la base, les sources sont de nouveau servies (`STALE 0`) | `api/backend/tests/integration/test_public_national_reset.py`, CI Data Contracts |
| Aucun secret publié, et un scan qui n'a lu aucun commit échoue | `scripts/secret-scan-commits.sh`, `scripts/tests/test-secret-scan-commits.sh`, Secret Scan |
| Le dépôt public est un export contrôlé : chemins privés exclus, motifs privés, secrets et données réelles refusés | `scripts/export-public.sh`, `scripts/public-paths.sh`, `scripts/check-real-data.py`, testé par Secret Scan |
| Chaque dépendance vulnérable est corrigée ou portée en exception datée | `api/backend/scripts/validate_dependency_audit.py`, Security Audit |
| Chaque chiffre de ce README est mesuré | `python scripts/mesures-depot.py --verifier README.md`, Docs Guard |
| Chaque commit d'une pull request est signé | `scripts/check-signed-off.sh`, DCO |

**Exploitation en bref.** Un déploiement par commit : il refuse un commit absent du dépôt public, copie la base,
arrête l'API, migre le schéma en une seule transaction, redémarre puis vérifie la santé et le commit servi. Si la
nouvelle version échoue, la précédente est relancée quand le schéma le permet ; sinon le script nomme la copie à
restaurer. La restauration est scriptée et testée. Détail et preuves : [docs/EXPLOITATION.md](docs/EXPLOITATION.md).
Trois problèmes réels, du symptôme à la garde : [docs/recits/](docs/recits/README.md).

## Essayer

- Le site : <https://datacommune.fr>, par exemple la fiche de [Nantes](https://datacommune.fr/commune/44109).
- Une commune en JSON, sans compte ni clé : `curl https://datacommune.fr/commune/44109.json`
- L'API : référence sur <https://api.datacommune.fr/docs>, conditions d'accès sur <https://datacommune.fr/developpeurs>.
- Le serveur MCP (Model Context Protocol) pour agents d'IA, fermé sur l'instance publique : [docs/DEVELOPPEMENT.md](docs/DEVELOPPEMENT.md#serveur-mcp-agents).

## Comment ce projet est construit

Ianis Puichaud cadre, décide et vérifie. Des agents d'IA (Claude Code, Codex) écrivent du code et de la
documentation, sous des contrôles qui peuvent échouer : tests, CI, gardes de publication. Les décisions et les
preuves sont publiques : [docs/DECISIONS.md](docs/DECISIONS.md), en commençant par
[dix décisions qui comptent](docs/DECISIONS.md#dix-décisions-qui-comptent).

## Héberger, développer, contribuer

- **Héberger une instance** : [infra/public/README.md](infra/public/README.md) (Docker Compose, Caddy, tunnel
  Cloudflare) et [docs/EXPLOITATION.md](docs/EXPLOITATION.md). Les valeurs d'une machine vont dans des fichiers
  `*.local.env` ignorés par git. L'import de la France entière demande environ 150 Go et une journée.
- **Lancer en local** : Python 3.12 avec uv, Node 22, Docker et PowerShell 7 ; toutes les suites par
  `pwsh -NoProfile -File scripts/test-all.ps1` ; procédure complète dans [docs/DEVELOPPEMENT.md](docs/DEVELOPPEMENT.md).
- **Contribuer** : pull request vers `master`, chaque commit signé `Signed-off-by` ; voir
  [CONTRIBUTING.md](CONTRIBUTING.md) et le [code de conduite](CODE_OF_CONDUCT.md).
- **Signaler une erreur de donnée** : une issue « Écart de donnée », ou signalement@datacommune.fr. Une faille :
  [SECURITY.md](SECURITY.md), sans issue. Problèmes connus : [docs/KNOWN-ISSUES.md](docs/KNOWN-ISSUES.md).
  Toute la documentation : [docs/](docs/README.md).

## Ce que contient ce dépôt

`api/` (API, imports, migrations), `frontend/` (site), `contracts/` (contrat OpenAPI et exemples de réponses),
`infra/` (déploiement d'une instance, sans valeur de machine), `docs/` et `scripts/` (tests et contrôles).
**Aucune donnée n'est redistribuée ici** : le dépôt contient le code qui télécharge et importe les jeux publics, pas
les jeux eux-mêmes. Les fixtures de test sont synthétiques ou anonymisées.

## Données et licences

- **Code** : GNU Affero General Public License v3.0 ou toute version ultérieure (`AGPL-3.0-or-later`,
  [LICENSE](LICENSE)). Une instance modifiée et accessible en ligne doit offrir son code source à ses utilisateurs.
- **Données** : elles gardent la licence de leur producteur, le plus souvent la Licence Ouverte 2.0 ; les gares
  SNCF sont sous ODbL. Liste jeu par jeu : <https://datacommune.fr/datasets> et [api/LICENSES.md](api/LICENSES.md).
  Les ventes DVF ne doivent jamais servir à réidentifier des personnes ni être indexées par un moteur de recherche.

## Provenance

Le code de ce dépôt reprend le commit `3394395a32e9a778c89930ad7544406da265163e` (branche `dev`, 10/09/2026) du
dépôt d'origine du projet, non public, copié sans historique le 19/09/2026, puis retravaillé. Le dépôt public a été
ouvert sans historique : son premier commit nomme le commit du dépôt de travail dont il est l'arbre.
Les grandes étapes depuis la reprise, datées : [CHANGELOG.md](CHANGELOG.md).

## Qui

**Ianis Puichaud**, seul mainteneur. Site : <https://puichaud.com> ; LinkedIn :
<https://www.linkedin.com/in/ianispuichaud>. Le contact passe par le site.
