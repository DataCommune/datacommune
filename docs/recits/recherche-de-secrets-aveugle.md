# La recherche de secrets qui ne lisait rien

**En une phrase :** l'outil chargé de trouver les mots de passe oubliés dans l'historique du code disait « rien
trouvé » alors qu'il n'avait rien lu ; il échoue désormais quand il n'a rien lu.

## Symptôme

Avant d'ouvrir le dépôt au public, il fallait prouver qu'aucun secret (mot de passe, clé d'API, jeton) ne
traînait dans l'historique. L'outil utilisé, gitleaks, lit chaque commit et cherche des motifs de secrets. Lancé
comme d'habitude, il répondait « no leaks found » et sortait 0 : le vert attendu.

Sa sortie disait aussi `0 commits scanned`. Le dépôt en comptait plus de 2 700.

## Hypothèse

gitleaks ne lit pas les commits lui-même : il lit la sortie de la commande `git log`. Si cette commande échoue
ou ne rend rien, il n'a rien à examiner, et rien examiné se lit « rien trouvé ».

## Mesure

`git log --all`, la commande que gitleaks lance, échouait : `fatal: bad object`. Une seule référence de branche
était en cause, un fichier copié par erreur dans le dossier interne de git, avec un nom en double (`master (1)`).
Toutes les autres branches étaient saines, mais l'échec d'une seule faisait échouer la commande entière.

## Cause

Deux défauts se combinaient. Le premier, local : une référence cassée. Le second, dans l'outil : un historique
illisible est traité comme un historique propre. Le premier se répare en supprimant le fichier. Le second
reviendrait au prochain incident de même forme : une plage de commits qui n'existe pas, par exemple au premier
envoi d'un dépôt neuf, donne aussi zéro commit lu.

## Correctif

La référence cassée a été retirée, et l'historique relu en entier : 2 744 commits lus le 11/11/2026, 60 constats
triés à la main, aucun secret actif. Ce tri porte sur l'historique privé, qui ne sort pas : le dépôt public part
d'un export d'un seul commit, scanné à part.

## Garde

`scripts/secret-scan-commits.sh` enveloppe gitleaks. Il lit le nombre de commits annoncé et sort 1 avec
`SECRET_SCAN_BLIND` quand ce nombre est nul ou absent. Sinon, il imprime `SECRET_SCAN_COMMITS=<n>`.

Son test, `scripts/tests/test-secret-scan-commits.sh`, crée un dépôt jetable et rejoue l'incident. Il vérifie
d'abord que gitleaks seul accepte toujours le scan aveugle : le défaut d'origine est démontré, pas supposé. Puis
il vérifie que la garde refuse une référence cassée et une plage inexistante, et qu'un vrai secret fait toujours
échouer le scan.

Le workflow `.github/workflows/secret-scan.yml` passe par la garde et rejoue son test avec le binaire qu'il vient
d'installer. L'export public (`scripts/export-public.sh`) exige exactement un commit lu et zéro constat.

**La règle qui en sort :** un contrôle qui n'a rien examiné ne prouve rien. Avant de croire un « zéro constat »,
lire combien de choses ont été examinées.

Pour aller plus loin : la méthode complète de recherche de secrets est dans
[DEVELOPPEMENT.md](../DEVELOPPEMENT.md#secret-scan).
