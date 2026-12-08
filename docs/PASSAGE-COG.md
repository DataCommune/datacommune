# Passage à un nouveau millésime du COG

Procédure écrite le 2026-12-08 pour le COG 2027. Elle vaut pour chaque millésime.

## Ce qui change le 1er janvier, et ce qui ne change pas

- **Rien ne casse le 1er janvier.** Aucun code ne compare le millésime du COG à la date du jour :
  `_KNOWN_COG` (`app/commune/indicator_context.py`) est comparé à la version écrite dans une
  politique d'indicateurs revue, jamais à l'horloge.
- **L'Insee publie le COG de l'année N fin février ou début mars de N** (2026 : 24/02/2026 ;
  2025 : 04/03/2025, d'après les ressources du jeu `58c984b088ee386cdb1261f3` sur data.gouv.fr).
  Le passage ne peut donc pas être fait avant le 1er janvier : les fichiers n'existent pas, et
  leur URL porte un numéro de page que le code ne peut pas deviner.
- **Ce qui signale la publication** : la sonde `cog_passage` de `scripts/veille_amont.py`
  (verdict `plus_recente`, la preuve donne le titre de la ressource ; son URL est celle à
  recopier dans `app/etl_cog/config.py`).

## Ce qui dépend du millésime

| Élément | Où | Comment il suit le millésime |
|---|---|---|
| Table de passage des codes (`cog_passage_communes`) | `app/etl_cog/config.py` : `MILLESIME`, `DATE_MILLESIME`, `DOWNLOAD_URL`, `PAGE_URL` ; pipeline `cog_passage` (`run_etl.py`, par son nom seulement) | Un commit qui change les quatre constantes, puis un import `cog_passage`. Lue par la vue de la carte nationale et la synthèse communale (migration 120). |
| Recodage des ventes DVF à l'import | `app/etl_dvf/codes_communes_actuels.csv`, écrit par `scripts/build_codes_communes_actuels.py` | Le script lit le millésime de `app/etl_cog/config.py`. Le test `test_the_table_is_built_from_the_cog_millesime_of_the_passage` refuse un millésime de configuration sans table régénérée. Les ventes déjà en base ne changent qu'au réimport `dvf`. |
| Anciens noms de communes (détection dans la recherche d'adresse) | `app/ban/anciennes_communes.csv`, écrit par `scripts/build_anciennes_communes.py` | Le script lit le millésime de `app/etl_cog/config.py`. Le CSV ne porte pas son millésime : aucun test ne voit un oubli. À régénérer dans le même commit. |
| Référentiel des communes (`geo_communes`, `geo_departements`) | `scripts/import_geo_boundaries.py`, depuis geo.api.gouv.fr | Aucun millésime épinglé : suit le COG courant du producteur, au moment où l'import est relancé. |
| Indicateurs communaux revus (préproduction) | `_KNOWN_COG` et la politique `COMMUNE_INDICATOR_POLICY` | Épinglés à dessein : une nouvelle référence COG demande une nouvelle décision revue (empreinte de l'extrait de `geo_communes`). Éteint en production (`COMMUNE_INDICATORS_ENABLED=false`). |
| Sources par commune (DVF, DPE, recensement, Filosofi, fiscalité…) | chaque `app/etl_*` | Chacune garde le millésime de son producteur ; la passe des codes les relie aux communes d'aujourd'hui. |

## Ordre du passage (après publication par l'Insee)

1. **Accord d'Ianis pour télécharger** les trois fichiers du millésime (`v_commune_<N>.csv`,
   `v_commune_depuis_1943.csv`, `v_mvt_commune_<N>.csv`), comme le 2026-11-13.
2. **Un commit** : `MILLESIME`, `DATE_MILLESIME`, `DOWNLOAD_URL`, `PAGE_URL` dans
   `app/etl_cog/config.py`, et les deux CSV régénérés (`build_codes_communes_actuels`,
   `build_anciennes_communes`). Relire les nouveaux codes de `MOD` : une valeur hors des listes
   fermées refuse le fichier entier (c'est voulu ; ajouter le code après lecture de la
   documentation Insee, comme `72` en 2026).
3. **Gates** : `scripts/test-postgis.ps1` sans `-Paths` et `scripts/test-backend.ps1`.
4. **CT 102** (base de travail) : déploiement, import `cog_passage`, puis
   `import_geo_boundaries.py` (référentiel au même COG), puis réimport `dvf`. Mesurer avant de
   publier : codes DVF hors `geo_communes`, communes de la carte sans passage.
5. **CT 103** : reclonage depuis le CT 102, sur accord explicite d'Ianis.

## Entre le 1er janvier et le passage

Les communes nouvelles du 1er janvier apparaissent dans les sources qui suivent vite le COG
(BAN, geo.api.gouv.fr) avant que la table de passage les connaisse. Hypothèse non mesurée : un
import isolé de `ban` ou de `geo_communes` pendant cette période peut servir des codes que le
passage et le recodage DVF ignorent encore. À faire : relancer ces imports ensemble, dans
l'ordre ci-dessus, ou mesurer l'écart sur le CT 102 avant de publier.
