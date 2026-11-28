# Journal des étapes

Le dépôt public a été ouvert sans historique : ce journal donne la trajectoire que ses premiers commits ne
montrent pas. Une entrée par grande étape, la plus récente en tête, datée sur le dépôt de travail.

## 1.0.0 — 28/11/2026 — La vitrine du dépôt

- Le README se lit du produit à l'ingénierie ; la méthode, l'architecture, l'exploitation et trois récits
  d'ingénierie sont écrits pour un lecteur extérieur, dans [docs/](docs/README.md).
- Chaque chiffre du README est mesuré par `scripts/mesures-depot.py`, et le workflow Docs Guard échoue s'il dérive.
  L'intégration continue tourne sur une image épinglée, `ubuntu-24.04`.

## 16/11/2026 — Ouverture du code

- Le code est publié sous licence `AGPL-3.0-or-later`, contributions signées `Signed-off-by` (DCO, Developer
  Certificate of Origin). Le dépôt public est un export contrôlé du dépôt de travail : chemins privés exclus,
  secrets et données réelles refusés.

## 15/11/2026 — Serveur MCP

- Un serveur MCP (Model Context Protocol) donne aux agents d'IA les réponses de l'API `/v1`, avec les mêmes
  états : servi, zéro, manquant, hors couverture, panne. Il est fermé sur l'instance publique.

## 07/11/2026 — Lisibilité

- Après une première refonte de lecture en ligne le 30/10, le site prend une nouvelle charte et une nouvelle page
  d'accueil. La fiche se lit du plus utile au plus précis : chaque ligne en vue, son détail derrière un bouton.

## 02/11/2026 — La France entière

- Le site sert toutes les communes de France, et non plus deux départements.

## 22/10/2026 — Fidélité DVF

- Les ventes du fichier DVF (Demandes de valeurs foncières) sont reconstruites sur toutes leurs lignes, locaux
  dédoublonnés, commune et adresse cohérentes, pour que les ventes affichées suivent le fichier du producteur.

## 21/10/2026 — Préparation nationale

- Les imports et l'API passent à l'échelle de la France entière, avec une base et un pic d'import réduits,
  mesurés avant et après sur les mêmes départements.

## 12/10/2026 — Mise en ligne et adresses

- <https://datacommune.fr> est en service, sur la Loire-Atlantique et la Vendée.
- La fiche d'adresse arrive. Le diagnostic de performance énergétique (DPE) y est présenté comme un document
  rattaché à une adresse, sans le confondre avec le bâtiment ni avec le logement.

## 30/09/2026 — Communes et interface

- Un visiteur trouve une commune, lit sa fiche dans l'ordre attendu et la compare à une autre, sur mobile comme
  sur ordinateur.

## 26/09/2026 — Données réparées et rejouables

- 27 jeux de données publics sont importés par des modules corrigés, servis ou déclarés hors couverture.
  Chaque import peut être rejoué depuis les fichiers du producteur, archivés dès le premier passage.

## 19/09/2026 — Reprise du code

- Le code du dépôt d'origine (commit `3394395a`, 10/09/2026) est copié sans historique, trié, puis remis au vert ;
  ce qui a été retiré et ce qui reste faux est écrit. Détail : [Provenance](README.md#provenance).
