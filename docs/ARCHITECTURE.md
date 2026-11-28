# Architecture

Une page pour voir le système : d'où viennent les données, ce qui les traite, ce qui les sert et où cela tourne.
Quatre schémas, chacun suivi de sa lecture. Le calcul d'un chiffre, étape par étape, est dans
[METHODE.md](METHODE.md). La procédure de l'instance publique est dans
[infra/public/README.md](../infra/public/README.md).

## 1. Contexte

```mermaid
flowchart LR
    P["Producteurs publics<br/>INSEE, DGFiP, ADEME, IGN…"] -->|"fichiers et API ouverts"| DC["DataCommune"]
    DC -->|"site datacommune.fr"| V["Visiteurs"]
    DC -->|"API api.datacommune.fr/v1"| D["Développeurs"]
    DC -.->|"MCP, fermé sur l'instance publique"| A["Agents d'IA"]
```

DataCommune réunit des données publiques, importées ou lues en direct chez le producteur ; chaque valeur garde sa
source, sa période et sa licence. Les visiteurs lisent le site, les développeurs l'interface de programmation (API).
Le Model Context Protocol (MCP), qui ouvre les mêmes lectures aux agents d'IA, est dans le code mais fermé sur
l'instance publique au 27/11/2026.

## 2. Composants

```mermaid
flowchart LR
    I["Imports<br/>Python"] -->|"tables publiées"| DB[("PostgreSQL + PostGIS<br/>tables et vues")]
    API["API FastAPI<br/>/v1 et /mcp"] -->|"lit les données"| DB
    S["Site SvelteKit<br/>rendu côté serveur"] -->|"réseau interne"| API
    C["Caddy"] --> S
    C --> API
```

Les imports (`api/backend/app/etl/` et les dossiers `etl_<source>`) écrivent les données ; l'API (`api/backend/app/`)
les lit et n'écrit que ses propres tables (quotas, journaux). La route `/mcp` rejoue les routes `/v1`, sans lecture
propre ([D-143](DECISIONS.md#décisions-de-phase-412)). Le site (`frontend/`) appelle l'API ; Caddy, le serveur web
placé devant, sert les deux.

## 3. Flux d'un import

```mermaid
flowchart TD
    T["Téléchargement"] --> AR["Archive des fichiers<br/>reçus, par empreinte"]
    AR --> TC["Table candidate"]
    TC --> CTL{"Contrôles"}
    CTL -->|"échec"| OLD["L'ancienne génération<br/>reste servie"]
    CTL -->|"succès"| EC["Échange des tables,<br/>publication journalisée"]
    EC --> VM["Vues matérialisées<br/>recréées et validées"]
    VM -->|"échec"| P503["Réponse 503 jusqu'au<br/>prochain import réussi"]
    VM -->|"succès"| PUB["Génération publiée"]
    AR -.->|"rejeu d'un import réussi"| TC
```

Un import ne remplace la table servie qu'après ses contrôles ; sinon l'ancienne génération reste servie
([D-132](DECISIONS.md#décisions-de-phase-5)). Un échec après l'échange donne une réponse 503 (service indisponible),
jamais un mélange de deux générations. Revenir en arrière, c'est rejouer les fichiers archivés d'un import réussi
(`api/backend/run_etl.py --from-archive`, archive : `api/backend/app/etl/source_archive.py`).

## 4. Déploiement de l'instance publique

```mermaid
flowchart LR
    V["Visiteur"] -->|"HTTPS"| CF["Cloudflare"]
    subgraph H["Hyperviseur Proxmox personnel"]
        subgraph CP["Conteneur public, Docker Compose"]
            TU["cloudflared<br/>(tunnel sortant)"] --> CA["Caddy"]
            CA --> FE["Site"]
            CA --> AP["API"]
            AP --> PG[("PostGIS")]
        end
        W[("Base de travail<br/>(imports)")] -->|"clone ZFS"| PG
    end
    CF <-->|"tunnel"| TU
    CP -.->|"sauvegardes"| B["Proxmox Backup Server,<br/>disque USB"]
```

Le site et l'API tournent sous Docker Compose dans un conteneur de l'hyperviseur ; Cloudflare termine le chiffrement
et joint Caddy par un tunnel ouvert de l'intérieur, sans port entrant. La base publique est un clone ZFS de la base
de travail, où tournent les imports. Sauvegardes : la base avant chaque migration, le conteneur par Proxmox Backup
Server (hors clone, qui se reconstruit depuis la base de travail), un dump sur disque USB avant chaque bascule de la
base nationale.

La décision [D-131](DECISIONS.md#décisions-de-phase-5) prévoit de déplacer l'instance publique sur un serveur
acheté. Au 27/11/2026, ce serveur n'est pas en service : ce schéma décrit l'hyperviseur.

## Choix techniques

| Choix | Pourquoi | Décision |
|---|---|---|
| Publier par échange de tables, avec un journal | Un import raté ou incomplet ne remplace jamais une génération saine | [D-132](DECISIONS.md#décisions-de-phase-5) |
| Le schéma suit le code | Chaque publication migre la base avant la bascule ; l'API refuse de démarrer sur une base qui n'est pas à la bonne version | [R-1](DECISIONS.md#décisions-reprises-au-bilan-du-2026-11-04) |
| Le dépôt public porte la vérité du code | Le script de déploiement refuse un commit absent de la branche publique | [D-135](DECISIONS.md#décisions-de-phase-5) |
| MCP comme enveloppe de `/v1`, pas comme service | Aucun conteneur de plus, les mêmes gardes que l'API | [D-143](DECISIONS.md#décisions-de-phase-412) |
| Intégration continue sur GitHub Actions, PostGIS jetable | Les tests ne dépendent d'aucun serveur personnel et rejouent la commande locale | [Choix techniques](DECISIONS.md#choix-techniques-de-phase-1) |
