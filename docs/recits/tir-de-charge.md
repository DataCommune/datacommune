# Le tir de charge qui a trouvé deux requêtes trop chères

**En une phrase :** une simulation de visiteurs a montré que le site saturait dès deux consultations d'adresse
par seconde ; deux requêtes en étaient la cause, et des tests vérifient désormais qu'elles restent bon marché.

## Symptôme

La question posée le 02/11/2026 : le serveur public tient-il cent professionnels qui consultent des adresses en
même temps ? Le modèle de demande en déduit 1,7 parcours par seconde en moyenne et 5 en pointe. Un parcours,
c'est chercher une adresse puis ouvrir sa fiche : six requêtes. Le plan de tir est validé avant le premier essai
(`perf/k6/PLAN-TIR.md`) : l'outil k6 simule les visiteurs par paliers, avec pour critère un p95 sous une seconde
(95 % des requêtes plus rapides) et au plus 1 % d'échecs. Premier tir : **1 parcours par seconde** tenu, rupture
à 2, avec des réponses 503 (service indisponible) et des erreurs 500 `out of shared memory`.

## Hypothèse

Le serveur manque-t-il de puissance, de mémoire, de disque ? Ou une partie du code coûte-t-elle trop cher ?

## Mesure

Le chien de garde (`perf/k6/surveille.py`) relève le processeur, la température et les sessions PostgreSQL. Le
conteneur public est à 3,97 cœurs sur 4 dès le premier palier, presque tout dans la base de données ; l'API reste
sous 65 %, le disque attend peu. Les statistiques de PostgreSQL désignent deux requêtes de la fiche adresse, qui
font **63 % du temps de la base** (`perf/k6/RESULTATS-2026-11-02.md`) :

- les arrêts de transport à moins d'un kilomètre (1,8 s par appel) : le filtre de distance ne pouvait pas utiliser
  l'index géographique, et la base parcourait les 365 544 arrêts à chaque fiche ;
- les bâtiments de la parcelle (2,1 s par appel) : la requête lisait les 103 partitions départementales au lieu
  d'une seule, et compilait 1 241 fonctions avant de s'exécuter.

## Cause

Ce n'était pas la taille du serveur : une fiche par seconde suffisait à occuper les quatre cœurs, à cause de deux
requêtes mal formées pour une base nationale. Verrouiller 206 partitions et leurs index remplissait aussi la
table des verrous, d'où les erreurs 500.

## Correctif

- Transports : un rectangle autour du point, qui utilise l'index, filtre d'abord les arrêts.
- Bâtiments : le département est passé en paramètre, la base ne lit plus qu'une partition.
- La recherche nationale de secours a un budget de temps : au-delà, 503 plutôt que dix secondes de base occupée.

Second tir le même soir, même script (`perf/k6/RESULTATS-2026-11-02-TIR2.md`) : **6 parcours par seconde** tenus.
La fiche adresse passe de 3 418 à 603 ms (p95), les deux requêtes à 4,3 et 1,2 ms, plus aucune erreur 500. Après
ce tir, la compilation à la volée (JIT) est coupée sur les connexions de l'API : elle coûtait encore 0,12 s par
appel sur une autre requête.

## Garde

`api/backend/tests/integration/test_fiche_adresse_cout.py`, joué par la CI (`ci-data-contracts.yml`) :

- le rectangle garde exactement les arrêts du calcul exact, à 100 m, 1 km et 5 km, sur sept points dont un pôle ;
- la requête des bâtiments ne verrouille qu'une partition ;
- la recherche de secours répond par une panne au-delà de son budget, et rend les mêmes lignes en deçà ;
- une connexion de l'API ne compile jamais à la volée, quand une connexion ordinaire le fait.

Ces tests gardent la forme des requêtes, pas le débit, qui se mesure par un nouveau tir. Le seuil fixé pour le
serveur acheté est de 10 parcours par seconde ([D-134](../DECISIONS.md#seuils-dacceptation-perf-01)), non mesuré
à ce jour.
