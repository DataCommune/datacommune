# Récits d'ingénierie

Des problèmes réels, racontés du symptôme à la garde qui empêche leur retour. Chaque récit suit le même plan :
symptôme, hypothèse, mesure, cause, correctif, garde. Chaque garde est un script ou un test de ce dépôt.

| Récit | Le problème | La garde |
|---|---|---|
| [La recherche de secrets qui ne lisait rien](recherche-de-secrets-aveugle.md) | gitleaks annonçait « aucune fuite » après avoir lu zéro commit | `scripts/secret-scan-commits.sh` refuse un scan qui n'a rien lu |
| [La restauration qui mettait toutes les sources en panne](restauration-et-garde-de-publication.md) | après une restauration, la garde de publication refusait toutes les sources | `infra/public/public-reanchor.sql` recale le journal, `STALE 0` exigé |
| [Le tir de charge qui a trouvé deux requêtes trop chères](tir-de-charge.md) | le site saturait à deux consultations d'adresse par seconde | `api/backend/tests/integration/test_fiche_adresse_cout.py` garde la forme des deux requêtes |

L'exploitation au quotidien est décrite dans [EXPLOITATION.md](../EXPLOITATION.md).
