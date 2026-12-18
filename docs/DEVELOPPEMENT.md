# Développer DataCommune

Ce document s'adresse à qui veut installer DataCommune et jouer ses tests sur sa machine. Il décrit le poste du mainteneur : Windows 11 avec PowerShell 7, où tous les scripts `scripts/*.ps1` sont joués. La CI tourne sous Linux (Ubuntu 24.04, workflows de `.github/workflows/`).

**Sous Linux ou macOS.** La CI joue les mêmes suites sous Ubuntu 24.04, mais en appelant les outils directement (pytest, vitest, Playwright) ; seuls le harnais PostGIS (`api/backend/scripts/run_contract_integration.ps1`) et `scripts/tests/test-resource-isolation.ps1` y tournent sous PowerShell 7. Les autres `scripts/*.ps1` ne sont testés que sous Windows, et `scripts/serve-recette.ps1` dépend de Windows (objet job). Sous Linux, les étapes des workflows font foi ; macOS n'est testé nulle part.

C'est **la** procédure du projet. [AGENTS.md](../AGENTS.md) et [CONTRIBUTING.md](../CONTRIBUTING.md) y renvoient ; ne pas en créer une seconde.

## Prérequis

Windows 11, PowerShell 7, Python 3.12, uv, Node 22, Docker Desktop, git.

```powershell
pwsh -NoProfile -File scripts/check-toolchain.ps1
```

Le script imprime une ligne `TOOL <nom> <version>` par outil plus trois lignes d'état Docker, et sort 0. Versions relevées sur le poste du mainteneur (Windows 11) le 20/09/2026 : python 3.12.10, uv 0.11.3, node 22.23.0, npm 10.9.8, pwsh 7.6.6, git 2.54.0, docker 29.1.3, docker compose 5.0.0-desktop.1, gitleaks 8.29.1.

L'interrupteur optionnel `-RequireD` exige en plus que le disque de Docker Desktop soit sur `D:`. **Il sort 1 sur le poste du mainteneur, par construction** : Docker Desktop y reste sur `C:`, par dérogation à la décision [D-13](DECISIONS.md#décisions-de-phase-1) qui le voulait sur `D:` — la relocalisation a été tentée, a échoué sur Docker Desktop 29.1.3, et a été annulée. Seules les données PostgreSQL de DataCommune vont sur `D:`. Ce code de retour 1 est l'état attendu ici, pas un défaut à corriger.

## Checkout et environnement

```powershell
uv sync --locked --group dev          # depuis api/backend
npm ci                                # depuis frontend
npx playwright install chromium       # depuis frontend, sans --with-deps sur Windows
```

Les dépendances sont résolues par `uv.lock` et `package-lock.json` : aucune résolution libre. Aucun fichier `.env` n'est versionné ; `api/.env.example` et `frontend/.env.example` servent de gabarits. Les secrets restent hors du dépôt.

## Données isolées

Les tests PostGIS passent par un harnais **jetable** (`api/backend/scripts/run_contract_integration.ps1`) : image épinglée `postgis/postgis:17-3.5` (digest relevé le 20/09/2026 : `sha256:09e171a1b5604d8ff22528eab3429b6d1237af4b629c239123a31b2deedff8dd`), répertoire de données en tmpfs, port éphémère publié sur `127.0.0.1` seulement, conteneur détruit dans un `finally`. Aucune base partagée ; chaque projet est enregistré avant `up`, puis nettoyé dans le `finally`, y compris après un démarrage partiel. Un arrêt brutal du processus parent ou du poste peut empêcher le `finally` : le manifeste imprimé permet une récupération ciblée ensuite.

Les tests hors intégration refusent les connexions psycopg non simulées pendant les fixtures, le test et son nettoyage. Une tentative fait échouer le test, même si le code applicatif intercepte les exceptions ordinaires. Les tests peuvent installer leurs doubles ; les tests PostgreSQL déclarés conservent leur opt-in et leur harnais. Cette garde ne couvre pas les imports avant exécution, les alias déjà capturés, les sous-processus ou les autres pilotes. Les tests de géométrie cadastre sont dans la suite PostGIS jetable ; une connexion défaillante du harnais fait échouer leur contrôle.

La pile de développement `api/docker-compose.yml` garde ses données dans un volume Docker nommé.

## Commandes

| Commande | Ce qu'elle joue |
|---|---|
| `pwsh -NoProfile -File scripts/test-backend.ps1 [-Paths <chemins>] [-SkipLint]` | ruff, contrat sémantique, audit des artefacts golden, pytest (mêmes `--ignore` et `-m` que la CI) |
| `pwsh -NoProfile -File scripts/tests/test-resource-isolation.ps1` | contrats de propriété des ressources avec toutes les commandes de service interceptées ; aucun service réel, rapports sous `reports/reliability-lot0/` ; même contrôle requis par `ci-data-contracts` |
| `pwsh -NoProfile -File scripts/test-postgis.ps1 [-Paths <chemins>]` | tests d'intégration via le harnais jetable |
| `pwsh -NoProfile -File scripts/test-frontend.ps1 [-Gate all\|gates\|check\|unit\|build]` | gates node, type-check, vitest, build + prerender |
| `pwsh -NoProfile -File scripts/test-e2e.ps1 [-Specs <specs>] [-Matrix]` | specs `critical` de `frontend/e2e-manifest.json` sur Chromium ; `-Matrix` ajoute Firefox et WebKit |
| `pwsh -NoProfile -File scripts/test-all.ps1 [-Matrix] [-FailFast]` | les quatre suites dans l'ordre, puis l'arrêt des ressources |
| `pwsh -NoProfile -File scripts/test-recette.ps1 [-ApiTarget <url>] [-Grep <motif>]` | recette sur **données réelles** (`frontend/tests/recette/`, hors gate) : Playwright headless contre l'API visée par `-ApiTarget`, par défaut la base de travail du mainteneur, ouverte par un script de son dépôt privé ; clé de la séance dans `PUBLIC_DC_API_KEY` ; imprime `RECETTE ok` |
| `pwsh -NoProfile -File scripts/serve-recette.ps1 [-LanHost <ipv4>] [-ApiTarget <url>] [-ResolveOnly]` | sert la recette du mainteneur sur **une** adresse privée du poste, port alloué à cette exécution, jusqu'à Ctrl+C ; sans `-LanHost`, l'unique interface LAN candidate, refus si aucune ou plusieurs, jamais une interface tunnel/VPN ; imprime `RECETTE host …` puis l'URL à ouvrir sur le téléphone ; `-ResolveOnly` s'arrête après `RECETTE host` ; nettoyage de cette invocation en `finally` ; tout ce qu'il lance vit dans un objet job Windows fermé avec lui et il s'arrête à la fin du processus qui l'a lancé : `RECETTE stop listeners=0` en fin d'invocation, sortie non nulle si un écouteur reste sur `<ip>:<port>` ; preuve : `pwsh -NoProfile -File scripts/tests/test-serve-recette-stop.ps1` |
| `uv run python -m app.scope set --datasets … --departements …` | depuis `api/backend`, **avant tout import** : écrit le périmètre hébergé en base (seule source de périmètre des imports et de l'API) ; signale les verrous de schéma dépassés (`SCOPE warning`) |
| `uv run python -m app.scope show` | depuis `api/backend` : périmètre hébergé en base et verrous de schéma |

Les tests web tournent uniquement par runner Playwright headless en contexte isolé : jamais de navigateur personnel, jamais d'interface graphique, jamais de CDP sur une session existante.

## Services et arrêt

```powershell
pwsh -NoProfile -File scripts/stop-resources.ps1 -RunManifest <chemin-imprime-run.json>
```

Arrête uniquement les projets et processus inscrits dans ce manifeste, après vérification de leur identité. Sans manifeste, refuse tout nettoyage. Le créateur du run assure le nettoyage final ; un script enfant transmet `-RunManifest` et ne nettoie que ses propres ressources. Les projets `dc-verify-<run>-<projet>` sont indépendants de l'ancien nettoyage `dc-contract-test-*`. Les serveurs locaux utilisent deux ports distincts alloués dans 15000–24999 et 25000–34999, hors des plages réservées par Windows (`netsh int ipv4 show excludedportrange protocol=tcp`) ; 5173 et 4174 sont refusés ; le démarrage refuse un port occupé et Playwright ne réutilise aucun serveur. Les PID sont vérifiés avec leur date de création et la commande réellement observée, jamais avec le seul port. Les erreurs d'inspection ou d'arrêt rendent le run en échec ; un nettoyage déjà terminé reste idempotent.

Le manifeste et les logs serveur sont sous `%TEMP%/dc-test-runs/<run>/`. Chaque nouveau run supprime les registres qui ne possèdent rien depuis un jour et les runs arrêtés depuis sept jours ; un run en échec ou encore propriétaire est conservé. Les traces, captures et rapports Playwright locaux sont séparés par run, invocation et passe (`chromium`/`matrix`) dans ce répertoire. Les configurations directes de CI Linux conservent le cycle de vie Playwright, avec ports par défaut 15173/14174 et `--strictPort` ; la procédure locale Windows passe par les runners ci-dessus. Après une interruption brutale, conserver le chemin `TEST_RUN ... manifest=...` et utiliser la commande ciblée ci-dessus ; elle ne recherche aucune ressource tierce.

**Règle : les ressources créées sont arrêtées après chaque contrôle.** Le nettoyage vérifie l’absence des conteneurs et processus enregistrés pour cette invocation ; les ressources d’une autre exécution restent intactes.

## Imports

**DVF du premier semestre 2026.** Le choix par défaut et `--millesime 2026-06` visent la même
[livraison du 20 octobre 2026](https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres-geolocalisees).
Le millésime désigne le dernier mois couvert. Le producteur corrige aussi les ventes passées et
ses identifiants changent entre deux livraisons. Remplacer ensemble les six références et leurs
empreintes dans `api/backend/app/etl_dvf/annual.py` à la livraison suivante. Conserver les anciens
imports par le rejeu de leur archive. Les anciens millésimes par département restent accessibles
via le chemin historique si le producteur les conserve.

Chaque import télécharge les fichiers nationaux, même pour une instance restreinte. Il vérifie
le format gzip et le SHA-256 avant de décompresser, puis répartit les lignes des départements
hébergés dans `raw/AAAA/dept.csv`. Ces fichiers de traitement servent au rejeu. Ils gardent les
colonnes, les valeurs et l'ordre des lignes de chaque département. Le conteneur gzip national
est temporaire. Un fichier manquant, une empreinte différente, un département manquant dans
une année ou un écart de lignes au chargement interrompt la publication.

**Reprise après interruption.** Le checkpoint v2 lie les fichiers et leurs empreintes à la source, au millésime et aux départements. Un ancien checkpoint, des entrées différentes, une table temporaire absente ou un stock incohérent déclenchent une reconstruction du candidat temporaire. Une interruption pendant un chargement ou un filtre laisse une intention persistée : la reprise reconstruit aussi ce candidat, afin de ne pas répéter un chargement déjà commité. Le stock publié reste soumis aux gates habituelles. `total_rows_loaded` et les gates comptent le stock candidat après filtre ; les étapes `stage:*` décrivent les chargements de la seule invocation. Ces contrôles ajoutent une relecture des fichiers et des recomptages ; leurs coûts aux volumes nationaux restent à mesurer.

**Génération précédente.** La candidate est créée journalisée et publiée telle quelle, sans réécriture ; les tables plates sont non journalisées et, pour ARCEP, BD TOPO, cadastre et DPE, supprimées avant la construction des index. Après une publication réussie, la table `<table>_old` du jeu est supprimée dans la même transaction que la réparation des vues matérialisées ; si cette réparation échoue, rien n'est supprimé et la publication reste acquise. Il n'y a donc plus de retour arrière instantané par `_old` : on revient à une génération antérieure en rejouant son import (`run_etl --from-archive` pour les pipelines qui l'acceptent, sinon téléchargement du millésime nommé). Les `_old` laissées par du code antérieur se purgent par `python -m app.scheduler.run_job purge-old-tables` (sans délai, même règle de transaction).

**BD TOPO.** Le téléchargement rend les `.7z` du producteur (`bdtopo_<dept>.7z`), archivés tels quels. Chaque département est ensuite listé par `7z l -slt` (refus avant écriture : chemin absolu ou remontant, lien, taille déclarée au-delà de `ETL_MAX_DECOMPRESSED_BYTES`, zéro ou plusieurs `.gpkg`), extrait par le `7z` natif (paquet Debian `7zip` de l'image) dans `<cache>/work/<dept>/`, contrôlé (colonnes de la couche `batiment`), compté (`Feature Count` d'`ogrinfo`, étape `count:producer_features_<dept>` du run) et chargé ; l'extraction et le `.7z` sont supprimés dès le département chargé : un seul GPKG sur disque à la fois. Le rejeu `--from-archive` lie les objets vérifiés au lieu de les copier (`SourceReplay.link`) et se déroule comme un téléchargement ; un record ancien (premiers imports de Loire-Atlantique et de Vendée, GPKG archivés) charge le GPKG lié tel quel, sans extraction ni conversion. Un lien retiré ne touche jamais l'objet. Pics de `/etl_tmp` et durées : pas encore mesurés.

**Archives DPE.** Une génération archivée conserve le manifeste original, les quatre CSV de traitement et leurs preuves JSON : métadonnées, pages et éventuelles partitions. À la restauration, un répertoire privé reçoit les fichiers ; les chemins du manifeste sont adaptés uniquement en mémoire. Ses octets, la génération et les versions sources restent conservés. Une ancienne archive contenant seulement les CSV ne suffit pas et est refusée avant le journal d’import, la création du candidat et la reprise du checkpoint. Le répertoire privé est libéré en fin d’exécution. Ce mécanisme n’établit pas la disponibilité des archives historiques : vérifier le run choisi avant une reconstruction.

## Rapports

`test-all.ps1` termine après nettoyage par une ligne `RESULT backend=<PASS|FAIL> postgis=<…> frontend=<…> e2e=<…> cleanup=<PASS|FAIL>`. Les artefacts Playwright du runner local sont sous le répertoire du manifeste décrit ci-dessus ; la CI directe conserve `frontend/playwright-report/` et `frontend/test-results/`. Ces artefacts ne sont pas des preuves versionnées.

Deux mesures versionnées, en lecture seule, sans dépendance hors stdlib :

```powershell
python scripts/doc-code-ratio.py                              # ratio documentation / code
python scripts/inventory-check.py docs/INVENTORY-3394395a.md  # inventaire décidé ↔ arbre
```

La première imprime un JSON détaillé puis une ligne `RATIO doc/code=… at <sha>` (décision [D-11](DECISIONS.md#décisions-de-phase-1) : un plafond non mesuré n'en est pas un) ; la seconde imprime `INVENTORY ok: <n> rows (…)` et sort 1 en listant les écarts. Leurs résultats au SHA de référence sont recopiés dans `docs/REPO-STATE.md`.

Une preuve nomme la commande, le SHA du dépôt, les versions d'outils et les entrées. Contrôle local, CI et déploiement sont trois registres distincts et ne se déduisent pas l'un de l'autre.

## Secret scan

gitleaks 8.29.1, installé hors du dépôt. Le contrôle porte sur **ce qui est publié** — l'historique suivi et le contenu qu'un `push` livre — et non sur l'arbre de travail. C'est la méthode suivie avant chaque publication ; sur l'export public, les deux contrôles doivent sortir 0 avant tout distant public ; l'état de l'historique privé est donné plus bas.

```powershell
$gl = $env:GITLEAKS ?? (Get-Command gitleaks -ErrorAction Stop).Source   # variable GITLEAKS, sinon le PATH

# 1. Historique suivi : tous les commits du dépôt, par le script qui refuse un scan aveugle
#    (Git Bash ; GITLEAKS_BIN désigne le binaire s'il n'est pas dans le PATH).
bash scripts/secret-scan-commits.sh --config .gitleaks.toml --log-opts="--all"

# 2. Contenu publié : ce que `git archive HEAD` livre, extrait puis scanné. Doit sortir 0.
$tmp = Join-Path $env:TEMP ("dc-archive-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp -Force | Out-Null
try {
  git archive --format=tar HEAD | tar -x -C $tmp
  Push-Location $tmp          # obligatoire : les [[allowlists]] sont ancrées (`^`) sur des
  & $gl dir . --config .gitleaks.toml --redact --no-banner   # chemins relatifs à la racine
  Pop-Location
} finally { Remove-Item -Recurse -Force $tmp }
```

**Un scan qui n'a lu aucun commit ne prouve rien.** gitleaks lit la sortie de `git log` ; si `git log` échoue ou ne rend rien, il annonce `0 commits scanned`, « no leaks found », et sort 0. C'est arrivé jusqu'au 2026-11-10 : une référence cassée (`.git/refs/heads/master (1)`, copie de fichier) faisait échouer `git log --all`, et tout l'historique passait pour propre sans avoir été lu. `scripts/secret-scan-commits.sh` enveloppe `gitleaks git .` et sort 1 avec `SECRET_SCAN_BLIND` quand le nombre de commits scannés est nul ou absent ; sinon il imprime `SECRET_SCAN_COMMITS=<n>`. Le workflow `secret-scan.yml` passe par lui, et rejoue son test (`bash scripts/tests/test-secret-scan-commits.sh` : dépôt jetable, référence cassée, plage inexistante, vrai constat) avec le binaire qu'il vient d'installer. Avant de croire un « 0 constat », lire le nombre de commits : `git log --all >/dev/null; echo $?` doit rendre 0.

État de l'historique du dépôt de travail privé au 2026-11-11 (gitleaks 8.30.1, configuration du dépôt, `--log-opts="--all"`) : 2 744 commits scannés, **60 constats**, donc sortie 1. 51 sont dans les notes de pilotage du projet, qui ne sont pas publiées, 9 dans deux fichiers de test ; le tri du 2026-11-10 n'y a trouvé aucun secret actif (empreintes de fichiers, exemples de documentation, sentinelles de test). Cet historique ne sort pas : le dépôt public part d'un export d'un seul commit, scanné à part (`scripts/export-public.sh`), qui doit annoncer `1 commits scanned` et 0 constat.

**`gitleaks dir .` sur l'arbre de travail sort 1, et c'est l'état attendu ici — pas un défaut à corriger.** Dès que vous avez lancé `test-frontend.ps1 -Gate all`, le répertoire **non suivi** `frontend/build/` existe et produit **86 constats**, tous sur le même placeholder de documentation `X-API-Key` rendu dans les pages d'exemple. Aucun fichier suivi n'est concerné : `git ls-files frontend/build` rend 0 ligne et `frontend/.gitignore` l'exclut. C'est **[KI-P7](KNOWN-ISSUES.md#registre-déploiement)** des problèmes connus, ouvert et non masqué : **ne pas élargir l'allowlist à `build/`** pour le faire taire, cela aveuglerait le scanner sur tout répertoire de build.

Une entrée `[[allowlists]]` est toujours bornée à un chemin, une règle et une valeur exacte, avec sa date et son motif.

## Serveur MCP (agents)

L'API porte aussi un serveur [MCP](https://modelcontextprotocol.io) pour les assistants et agents :
`POST /mcp` (HTTP en streaming, sans état, réponses JSON). Sept outils en lecture seule
(`chercher_adresse`, `chercher_commune`, `lire_adresse`, `comparer_adresses`, `lire_commune`,
`comparer_communes`, `lister_jeux_de_donnees`) rejouent les routes `/v1` (`themes` limite une commune ou une
comparaison à certaines sources) ; chaque valeur rendue porte sa source, sa date,
son échelle et un état parmi `servi`, `zero`, `manquant`, `hors_couverture`, `panne` (seuls les deux premiers
portent une valeur). Ce n'est pas un service à part : il tourne dans le conteneur de l'API.

| Réglage | Défaut | Effet |
|---|---|---|
| `MCP_ENABLED` | `false` | `true` ouvre `/mcp` ; fermé, la route répond 404. |
| `MCP_ORIGINES` | `[]` | Origines admises en plus de `CORS_ORIGINS` quand un client envoie un en-tête `Origin` (un agent côté serveur n'en envoie pas). |
| `ANON_RATE_LIMIT_PER_IP_MINUTE`, `ANON_RATE_LIMIT_PER_IP_DAY` | `120`, `2000` | Plafonds par visiteur d'un appel d'outil, partagés avec la lecture `/v1` sans clé. |
| `RATE_LIMIT_PER_IP` | `120` | Plafond global par IP, qui compte chaque `POST /mcp`. |
| `TRUST_PROXY_HEADERS` | `false` | Derrière un mandataire de confiance, l'IP du visiteur est lue dans `CF-Connecting-IP` ou `X-Forwarded-For`. |

La lecture MCP se fait sans clé, quel que soit `KEYLESS_ACCESS_ENABLED`. Pour une instance : mettre
`MCP_ENABLED=true` dans l'environnement de l'API (variable, ou fichier `.env` qu'elle lit), puis
donner à un client MCP l'adresse de l'API suivie de `/mcp` (par exemple `http://localhost:8000/mcp`,
connecteur « HTTP en streaming »). Derrière Caddy, la route publique est `handle /mcp` dans
`api/Caddyfile.public` ; dans la pile publique, `MCP_ENABLED` est un littéral de
`api/docker-compose.public.yml`.
