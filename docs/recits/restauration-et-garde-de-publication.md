# La restauration qui mettait toutes les sources en panne

**En une phrase :** après avoir recopié une base de données intacte, le site déclarait toutes ses sources
indisponibles ; une étape de recalage, contrôlée, suit désormais chaque restauration.

## Symptôme

Le 12/10/2026, la base de travail est copiée vers l'instance publique : copie complète (`pg_dump`), puis
restauration (`pg_restore`). Les tables sont là, les lignes aussi. Pourtant chaque bloc de chaque page affiche
« Indisponible » et l'API répond 503 (service indisponible) pour toutes les sources.

## Hypothèse

Les données ne manquent pas : c'est l'API qui refuse de les servir. Avant chaque lecture, une garde vérifie que
la table lue est bien celle qui a été publiée. Elle compare, pour chaque jeu, la table nommée au journal des
publications et la table présente en base, par leur identifiant interne (OID, attribué par PostgreSQL à la
création d'une table). Cette garde existe pour qu'un import à moitié fait ou une table échangée en douce ne soit
jamais servi ([D-132](../DECISIONS.md#décisions-de-phase-5)).

## Mesure

Pour chaque jeu publié, on compare l'identifiant inscrit au journal (`etl_publications.relation_oids`) et celui de
la table du même nom (`to_regclass()`). Aucun ne correspondait.

## Cause

Une restauration ne recopie pas les tables : elle les recrée, et PostgreSQL leur donne de nouveaux identifiants.
Le journal, restauré tel quel, désignait des tables qui n'existaient plus. La garde faisait exactement son
travail. C'est la procédure de restauration qui ne la prévoyait pas.

## Correctif

Deux voies étaient possibles. Désactiver la garde après une restauration aurait remis le site en ligne, mais
aussi rouvert la porte qu'elle ferme : servir un mélange de deux générations
([I-7](../DECISIONS.md#invariants)). La voie retenue recale le journal.

`infra/public/public-reanchor.sql` prend la dernière publication de chaque jeu et la ré-ancre sur les tables
présentes : dans le journal, il remplace l'ancien identifiant interne de chaque table par celui que PostgreSQL lui a
donné à la restauration. Il ne le fait que si la publication est bien à l'état publié et si toutes les tables qu'elle
nomme existent. Les données ne changent pas, seul le journal. Il imprime `REANCHORED <n>`, puis
`PUBLISHED <n> NOT_PUBLISHED <n> STALE <n>`, où `STALE` compte les tables encore mal ancrées.

## Garde

`infra/public/public-db-restore.sh` joue ce fichier après chaque restauration et après chaque bascule sur un
clone, et exige `STALE 0`. Sinon il s'arrête ; pendant une bascule, il remet l'ancienne base. Le retour arrière
à la main par une copie de la base passe par le même fichier
([infra/public/README.md, § 7](../../infra/public/README.md#7-rollback)).

Trois tests le tiennent :

- `api/backend/tests/integration/test_publication_restore.py` fait une vraie copie puis une vraie restauration
  sur un PostgreSQL jetable. Il vérifie que la garde refuse les anciens identifiants, puis qu'un nouvel import
  valide à nouveau la source. Le défaut d'origine y est reproduit.
- `api/backend/tests/integration/test_public_national_reset.py` joue `public-reanchor.sql` sur une base qui porte
  une publication mal ancrée, et attend `REANCHORED 1` puis `STALE 0`.
- `infra/public/tests/test-public-national-switch.sh` simule deux tables mal ancrées après une bascule et
  attend l'annulation : sortie 82, réglages d'avant remis, aucun déploiement.

**La règle qui en sort :** une garde qui refuse tout n'est pas forcément cassée. Avant de la contourner, chercher
ce qu'elle protège et recaler ce qu'elle compare.
