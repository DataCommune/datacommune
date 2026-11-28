# Documentation de DataCommune

Ce dossier dit comment DataCommune calcule ses chiffres, comment le site est construit et exploité, et comment
le développer. Commencez par la ligne qui vous ressemble.

## Par où commencer

| Je suis… | Je lis d'abord |
|---|---|
| Curieux, recruteur | [Le README du dépôt](../README.md) : ce que fait le site et ce que le dépôt montre |
| Responsable infra ou DevOps | [EXPLOITATION.md](EXPLOITATION.md) (déployer, revenir en arrière, sauvegarder, surveiller), puis [ARCHITECTURE.md](ARCHITECTURE.md) |
| Lecteur de données | [METHODE.md](METHODE.md) : d'où vient un chiffre, comment il est calculé, ce qu'on refuse d'en conclure |
| Développeur | [DEVELOPPEMENT.md](DEVELOPPEMENT.md) (installation, tests, recherche de secrets), puis [CONTRIBUTING.md](../CONTRIBUTING.md) |

## Registres

Ils sont tenus à jour à chaque changement.

- [DECISIONS.md](DECISIONS.md) : les décisions du projet (`D-xx`), avec leur motif, et les invariants.
- [KNOWN-ISSUES.md](KNOWN-ISSUES.md) : les problèmes connus et ouverts (`KI-xx`), rien de masqué.
- [EXPLICATIONS-EN-CLAIR.md](EXPLICATIONS-EN-CLAIR.md) : la phrase simple affichée en tête de chaque détail
  du site, copie de relecture de `frontend/src/lib/data/explications-simples.ts`.

## Récits d'ingénierie

[recits/](recits/README.md) : des problèmes réels, du symptôme à la garde qui empêche leur retour.

## Documents de travail

Ce sont des relevés datés. Ils décrivent le dépôt à un moment donné et ne sont pas réécrits quand le présent
change.

- [REPO-STATE.md](REPO-STATE.md) : l'état du dépôt à sa reprise en septembre 2026, ce qui a été retiré et
  pourquoi.
- [INVENTORY-3394395a.md](INVENTORY-3394395a.md) : la décision prise pour chaque élément du code d'origine
  (garder, adapter, retirer), contrôlée par `scripts/inventory-check.py`.
- `audit-stabilisation-2026-09-08/` et `audit-recentrage-2026-09-10/` : les audits de septembre 2026.
  Des tests lisent leurs fixtures, ils restent donc en place.
