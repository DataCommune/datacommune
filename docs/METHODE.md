# Méthode : d'où vient un chiffre

Pourquoi croire un chiffre affiché par DataCommune ? Ce document ne fait pas de promesse. Il suit un chiffre réel,
du fichier public au nombre affiché, et nomme pour chaque étape le fichier qui la fait et le test qui échoue si elle
est fausse.

Le lecteur pressé lit les sections 1, 2, 4 et 5. La section 3 sert à vérifier.

## 1. La question

« À quel prix au mètre carré se vendent les appartements à Nantes ? »

## 2. La méthode en six étapes

1. **Une question précise.** Le prix médian au mètre carré des appartements vendus dans une commune, sur douze mois.
2. **Une source publique, avec ses limites.** Les demandes de valeurs foncières (DVF) de la Direction générale des
   finances publiques (DGFiP), publiées par Etalab : des ventes signées chez le notaire, pas des annonces. Le
   producteur ne publie rien pour la Moselle, le Bas-Rhin, le Haut-Rhin et Mayotte.
3. **Une règle de calcul écrite.** Une vente compte une fois, quel que soit son nombre de lignes dans le fichier.
   Seules entrent les ventes d'un seul appartement, avec ses dépendances (cave, parking). Les ventes sur plan, les
   ventes qui mêlent logement et commerce et les ventes à cheval sur deux communes sont écartées. On garde la
   médiane : la moitié des ventes est au-dessus, l'autre au-dessous. Sous 5 ventes, aucun prix n'est affiché.
4. **Un contrôle capable d'échouer.** Chaque règle a un test qui échoue si on la casse (table de la section 3). Un
   import incomplet ou incohérent n'est pas publié : l'ancienne version reste servie.
5. **Un résultat daté, avec son échelle et son état.** Le prix est servi avec sa source, sa période, son échelle (la
   commune) et un état : servi, zéro, manquant, hors couverture ou panne (section 4).
6. **Ce qu'on refuse d'en conclure.** Un prix médian de commune n'est pas le prix d'un logement (section 5).

### Périodes des ventes et des diagnostics

La [livraison DVF d'octobre 2026](https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres-geolocalisees)
couvre les ventes du 1er juillet 2021 au 30 juin 2026. Les prix sur douze mois vont du 30 juin 2025
au 30 juin 2026 inclus. La courbe annuelle et la carte des années complètes utilisent 2022 à 2025.
Le second semestre 2021 et le premier semestre 2026 restent dans l'historique des ventes.

Le champ `contexte_dpe` de la fiche donne deux effectifs et les dates extrêmes d'établissement
des diagnostics correspondants. La classe médiane et la part F/G utilisent les diagnostics
classés de A à G (`classe`). L'année médiane de construction utilise ceux qui précisent cette année
(`construction`). Un même logement peut avoir plusieurs diagnostics. Les documents retirés ou
désactivés sont exclus. Un diagnostic sans date reste dans l'effectif et compte aussi dans
`dates_etablissement_inconnues`. Les dates dépendent de la commune et de l'indicateur.

## 3. La vie d'un chiffre

> Cette section s'adresse aux lecteurs techniques : elle donne, pour chaque étape, le fichier qui la fait et le
> test qui la vérifie. Sans elle, les sections 4 à 6 se lisent seules.

Le schéma suit le chiffre du fichier public jusqu'à l'interface de programmation (API) qui le sert, puis jusqu'à la
page.

```mermaid
flowchart LR
    A["Fichiers DVF<br/>(data.gouv.fr)"] --> B["Téléchargement<br/>et archive"]
    B --> C["Une ligne<br/>par vente"]
    C --> D["Contrôles"]
    D --> E["Publication<br/>d'un seul bloc"]
    E --> F["Médiane<br/>par commune"]
    F --> G["API /v1/commune"]
    G --> H["Page et fichier<br/>/commune/44109.json"]
```

### Le chiffre suivi

Lu le 27/11/2026 sur [`/commune/44109.json`](https://datacommune.fr/commune/44109.json), le fichier public de la
page de Nantes :

| Champ | Valeur |
|---|---|
| `prix_m2_median_appartement` | 3 385 €/m² |
| `nb_mutations_12m_appartement` | 3 996 ventes d'appartements retenues |
| `fenetre_mediane_dvf` | du 31/12/2024 au 31/12/2025 : les douze mois qui finissent à la dernière vente de la base |
| Source | DVF, DGFiP / Etalab, Licence Ouverte 2.0, dernier import réussi le 31/10/2026 |
| État de la page | `fiche` (servie) |

Ce chiffre changera au prochain import. La méthode, elle, reste celle de la table ci-dessous.

### Étape par étape

Les chemins partent de la racine du dépôt. Les tests Python sont nommés depuis `api/backend`, ceux du site depuis
`frontend`.

| Étape | Ce qui la fait | Test qui la prouve | Ce que le test refuse |
|---|---|---|---|
| 1. Télécharger et vérifier les fichiers DVF | `api/backend/app/etl/download.py`, `api/backend/app/etl_dvf/pipeline.py` et `annual.py` | `tests/etl/test_dvf_annual.py` et `tests/test_etl.py::TestGzipIntegrity::test_truncated_gzip` | un fichier tronqué, absent, remplacé ou incomplet |
| 2. Archiver les fichiers de traitement par département | `api/backend/app/etl/source_archive.py` | `tests/etl/test_source_archive.py::test_existing_object_of_same_size_but_other_content_is_never_reused` et `tests/integration/test_dvf_archive_replay.py::test_a_record_of_a_run_that_did_not_succeed_is_refused_before_any_write` | un fichier archivé remplacé par un contenu différent ou le rejeu d'un import qui n'avait pas réussi |
| 3. Reprendre un import interrompu | `api/backend/app/etl/checkpoint.py` | `tests/etl/test_resume_contract.py::test_changed_source_bytes_with_same_name_rebuilds` ; `tests/etl/test_resume_contract.py::test_etl02_both_dvf_years_survive_resume` | une reprise sur un fichier qui a changé sous le même nom ; une année perdue à la reprise |
| 4. Une ligne par vente, et sa classe | `api/backend/app/etl_dvf/reconstruction.py`, `api/backend/app/etl_dvf/qualification.py` | `tests/test_dvf_qualification.py::test_prix_compte_une_fois` ; `tests/test_dvf_qualification.py::test_pornichet_non_attribuable` ; `tests/test_dvf_qualification.py::test_vefa_avec_surface_reste_hors_stats` | un prix multiplié par le nombre de lignes d'une vente ; un prix au m² calculé pour une vente qui mêle logements et commerce ; une vente sur plan dans les statistiques |
| 5. Contrôler avant de publier | `api/backend/app/etl/runner.py` (plancher de lignes), `api/backend/app/etl/publication_validation.py`, `api/backend/app/validation/validators/dvf.py` | `tests/etl/test_runner.py::TestGate01MinRowCount::test_base_default_applies_fallback_floor` ; `tests/integration/test_validator_dvf.py::test_a_loss_of_fourteen_percent_fails` | une table presque vide mise à la place de la table servie ; une perte de 14 % des lignes lues |
| 6. Publier d'un seul bloc | `api/backend/app/etl/publication.py` | `tests/etl/test_cor20_publication.py::test_required_failure_does_not_advance_success_metadata` ; `tests/integration/test_cor20_publication.py::test_failure_after_swap_is_never_served_and_next_run_restarts` | un import en échec daté comme réussi ; un mélange d'ancienne et de nouvelle version servi au lieu d'une réponse 503 (service indisponible) |
| 7. Calculer la médiane par commune | `api/backend/app/commune/matview_ddl.py` (requête SQL, le langage de la base de données, de la vue `v_commune_dvf`), `api/backend/app/dvf/couverture.py` (seuil de 5 ventes) | `tests/integration/test_dvf_numeric_chain.py::test_raw_reconstruction_sql_and_http_share_independent_oracle` ; `tests/test_matview_metadata.py::test_commune_dvf_excludes_multi_commune_mutations` ; `tests/test_dvf_couverture.py::test_commune_strictement_sous_le_seuil_est_insuffisante` | une médiane qui diffère du calcul fait à la main sur sept lignes brutes (le test utilise des maisons, la règle SQL est la même pour les appartements) ; une vente à cheval sur deux communes ; une médiane publiée sous le seuil |
| 8. Servir la valeur par l'API | `api/backend/app/commune/router.py` (`/v1/commune`), `api/backend/app/commune/absences.py` | `tests/integration/test_commune_absences_http.py::test_dvf_median_threshold_edge_is_served_as_a_typed_absence` | à 4 ventes d'appartements, un prix servi, ou une absence servie sans son état et son motif |
| 9. Publier le fichier de la page | `frontend/src/routes/(marketing)/commune/[code].json/+server.ts` | `src/routes/(marketing)/commune/[code].json/server.test.ts` : « sert la synthèse lue pour la page, ses sources, sa licence et son lien », « hors couverture : 200, l'état et son motif, aucune donnée — jamais un zéro », « panne de la synthèse : 503 problem+json, jamais un objet vide ni mis en cache » | une valeur sans sa source ni sa licence ; une absence de couverture écrite zéro ; une panne rendue comme un objet vide |
| 10. Afficher la valeur | `frontend/src/routes/(marketing)/commune/[code]/+page.svelte` | `src/routes/(marketing)/commune/[code]/page.test.ts` : « keeps each value with its field id, its served state and its unit » | une valeur affichée sans son unité ni son état |
| 11. L'expliquer en une phrase | `frontend/src/lib/data/explications-simples.ts` (copie de relecture : [EXPLICATIONS-EN-CLAIR.md](EXPLICATIONS-EN-CLAIR.md)) | `src/lib/data/explications-simples.test.ts` : « chaque champ couvert a sa phrase, et seulement eux » | un champ affiché sans sa phrase « En clair » |

Trous connus, écrits plutôt que cachés :

- Le test de bout en bout de l'étape 7 calcule la médiane des maisons. Pour les appartements, le seuil et l'état
  passent par l'API dans le test de l'étape 8, mais la valeur de la médiane n'y est comparée à aucun calcul fait à la
  main.
- Le texte exact de la phrase « En clair » est relu par une personne ; le test vérifie seulement qu'elle existe et
  qu'elle suit la règle de rédaction.

### Vérifier soi-même

Depuis la racine du dépôt (PowerShell 7, procédure complète dans [DEVELOPPEMENT.md](DEVELOPPEMENT.md)) :

```powershell
pwsh -NoProfile -File scripts/test-backend.ps1 -SkipLint -Paths tests/test_dvf_qualification.py
pwsh -NoProfile -File scripts/test-postgis.ps1 -Paths tests/integration/test_commune_absences_http.py
pwsh -NoProfile -File scripts/test-frontend.ps1 -Gate unit
```

Pour voir un test échouer, cassez la règle qu'il garde. Passez par exemple `SEUIL_ND_COMMUNE` de 5 à 4 dans
`api/backend/app/dvf/couverture.py` : `tests/test_dvf_couverture.py::test_commune_strictement_sous_le_seuil_est_insuffisante`
échoue, car une médiane sur 4 ventes deviendrait publiable.

## 4. Les cinq états d'une valeur

Une valeur absente n'est jamais affichée comme un zéro. Chaque valeur porte un état parmi cinq. C'est l'invariant
[I-4](DECISIONS.md#invariants) (« zéro, non couvert, non renseigné et panne sont quatre états »), complété par l'état
servi dans la décision [D-143](DECISIONS.md#décisions-de-phase-412).

| État | Ce que le site écrit | Exemple |
|---|---|---|
| Servi | la valeur, sa source et sa période | Nantes, appartements : 3 385 €/m² (section 3). |
| Zéro | « 0 » | Une commune où aucune maison ne s'est vendue en douze mois compte 0 vente. C'est un compte, pas un oubli. |
| Manquant | « Non publié », avec le motif | Sous 5 ventes, le prix n'est pas publié : il désignerait des ventes précises. À Nantes, le 27/11/2026, le nombre de propriétaires personnes morales est non publié : « Identifiants SIREN incomplets dans les droits fonciers chargés » (le SIREN est le numéro d'une entreprise). |
| Hors couverture | « Hors couverture » | DVF ne couvre pas la Moselle, le Bas-Rhin ni le Haut-Rhin, où les ventes relèvent du livre foncier. Une commune de ces départements n'a pas de prix, et le site ne l'écrit jamais zéro. |
| Panne | « Source indisponible » | La lecture a échoué. L'API répond 503 avec un motif ; le site le dit en tête, sans page vide ni mélange d'ancienne et de nouvelle version. |

Le site ajoute « Sans objet » quand un critère ne concerne pas le lieu, par exemple une obligation qui ne s'applique
pas à la commune.

## 5. Ce que nous refusons de conclure

- **Pas d'estimation d'un bien.** Un prix médian de commune est un repère. Il ne dit pas ce que vaut un appartement
  précis : l'étage, l'état, la rue et la surface changent tout.
- **Pas de prix sur une vente isolée.** Sur une parcelle qui ne compte qu'une vente récente, le prix désigne un bien
  et son acheteur : il n'est pas affiché. Les noms d'acheteurs et de vendeurs ne sont jamais montrés.
- **Pas de note globale.** Aucune note ni aucun classement d'un lieu : une note mêlerait des sources d'échelles et
  de dates différentes, et cacherait ce qu'elle pèse.

La liste complète, avec la base légale de chaque refus :
[Ce que nous ne montrons pas](https://datacommune.fr/ce-que-nous-ne-montrons-pas).

## 6. Signaler un écart

Une valeur vous semble fausse ou différente de sa source ? Ouvrez une issue
[« Écart de donnée »](https://github.com/DataCommune/datacommune/issues/new?template=ecart-donnee.yml) : la page, la
source affichée sous la valeur, ce qui est affiché et ce que vous attendiez, avec un lien vers la source si possible.
Pour une adresse de particulier, donnez seulement la commune et le thème.
