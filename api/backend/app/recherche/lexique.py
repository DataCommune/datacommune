"""Vocabulary of the sentence analyser (plan 04.14-02, CONTEXT § Grammaire).

Everything the analyser recognises is here, in normalised form (lower case,
no accent, apostrophes and hyphens as spaces): indicator phrases, property
types, comparators, units, sort words, the topics the commune synthesis does
not serve with the reason shown to the visitor, and the stop list. The
lexicon grows from the corpus; a word missing here is shown as « non
compris », never guessed.
"""

# Above this, a euro amount said about a property is a total price; at most the
# first bound, a price per m². Measured medians: P90 of houses 3 322 €/m²,
# Paris arrondissements about 8 000 to 15 000 €/m² (D-06, [VI-3]).
EUROS_M2_MAX = 20_000
EUROS_TOTAL_MIN = 30_000
# A homonym at least this many times more populated than the next is read
# without asking, and said (D-05).
HOMONYME_DOMINANT = 10
# A rent said in euros without unit is per m² up to this bound.
LOYER_EUROS_MAX = 200

# Unit family of each searchable key (eur_m2, eur_m2_mois, eur, pct, hab, nb,
# annee): a number binds to an indicator of its family.
FAMILLES: dict[str, str] = {
    "prix_maison": "eur_m2",
    "prix_appartement": "eur_m2",
    "prix_m2": "eur_m2",
    "loyer_maison": "eur_m2_mois",
    "loyer_appartement": "eur_m2_mois",
    "population": "hab",
    "densite": "nb",
    "revenu_median": "eur",
    "pauvrete": "pct",
    "taxe_fonciere": "pct",
    "teom": "pct",
    "vacance": "pct",
    "fibre": "pct",
    "passoires": "pct",
    "ventes": "nb",
    "annee_construction": "annee",
}

# Phrase -> generic indicator (``prix`` and ``loyer`` are resolved by the type
# of property said in the sentence). Matched longest first.
LEXIQUE: dict[str, str] = {
    "prix au m2": "prix",
    "prix du m2": "prix",
    "prix m2": "prix",
    "prix immobilier": "prix",
    "prix": "prix",
    "le m2": "prix",
    "du m2": "prix",
    "au m2": "prix",
    # « au m2 » after a rent is the rent's unit, not a price (bench, 74 and 119).
    "loyer au m2": "loyer",
    "loyers au m2": "loyer",
    "loyer du m2": "loyer",
    "loyer m2": "loyer",
    "loyers": "loyer",
    "loyer": "loyer",
    "louer": "loyer",
    "location": "loyer",
    "habitants": "population",
    "habitant": "population",
    "population": "population",
    "densite": "densite",
    "dense": "densite",
    "denses": "densite",
    "revenu median": "revenu_median",
    "revenus": "revenu_median",
    "revenu": "revenu_median",
    "taux de pauvrete": "pauvrete",
    "pauvrete": "pauvrete",
    "pauvres": "pauvrete",
    "taux de taxe fonciere": "taxe_fonciere",
    "taxe fonciere": "taxe_fonciere",
    "tfpb": "taxe_fonciere",
    "ordures menageres": "teom",
    "teom": "teom",
    "taux de vacance": "vacance",
    "logements vacants": "vacance",
    "vacance": "vacance",
    "vacants": "vacance",
    "fibre optique": "fibre",
    "fibre": "fibre",
    "tres haut debit": "fibre",
    "internet": "fibre",
    "passoires thermiques": "passoires",
    "passoires": "passoires",
    "passoire": "passoires",
    "des dpe sont f ou g": "passoires",
    "dpe f ou g": "passoires",
    "classes f et g": "passoires",
    "ventes": "ventes",
    "transactions": "ventes",
    "mutations": "ventes",
    "construits apres": "annee_construction_apres",
    "construit apres": "annee_construction_apres",
    "construits avant": "annee_construction_avant",
    "construit avant": "annee_construction_avant",
}

TYPES: dict[str, str] = {
    "maisons": "maison",
    "maison": "maison",
    "appartements": "appartement",
    "appartement": "appartement",
    "apparts": "appartement",
    "appart": "appartement",
}

# A threshold the page may propose, never apply, for an indicator said without
# one (« avec la fibre »).
SEUILS_PROPOSES: dict[str, tuple[str, int]] = {"fibre": ("gte", 90)}

# A distance around a commune is a radius ([VI-4], 2026-11-29); these say why
# one could not be read.
RAISON_DISTANCE_SANS_COMMUNE = (
    "distance sans commune reconnue : nommez la commune (« à moins de 20 km de "
    "Nantes »)"
)
RAISON_RAYON_BORNE = "distance de 1 à 50 km autour d'une commune"
RAISON_RAYON_DOUBLE = "une seule distance autour d'une commune par recherche"
RAISON_TRAJET = "temps de trajet : non servi"

# Distance or travel time around a place (rule 3), read before the numbers so
# that « 30 km » never becomes « 30 k » and an orphan « m » (public site,
# 2026-11-29). ``art`` keeps an article that may begin the commune's name.
_KM = r"(?:km|kms|kilometres?)"
_NOMBRE_DUREE = r"(?:une|1|deux|2|demi|quelques|\d+)"
_DUREE = rf"{_NOMBRE_DUREE} ?(?:heures?|h|min|mn|minutes?)"
MOTIF_DISTANCE = (
    rf"\b(?:(?:(?:a )?moins de|dans un rayon de|a) (?P<km>\d+) ?{_KM}"
    r" (?:de|d|du|autour de)"
    r"|(?:pres|proche|autour|a cote|aux alentours|pas loin) (?:de|d|du))"
    r"(?P<art> la| le| les)? "
)
MOTIF_TRAJET = (
    rf"\b(?:(?:a )?moins de? )?(?:a )?{_DUREE} (?:de|d|du)(?P<art> la| le| les)? "
)
# The same without a commune after it: still a distance, still a duration
# (« min » alone is left to the comparators: « 90 % min »).
DISTANCE_SEULE = rf"\b(?:(?:a )?moins de |dans un rayon de |a )?\d+ ?{_KM}\b"
DUREE_SEULE = (
    rf"\b(?:(?:a )?moins de? )?(?:a )?{_NOMBRE_DUREE} ?(?:heures?|minutes?)\b"
    r"(?: de\b)?"
)
SUITE_DISTANCE = rf" (?:a moins de|dans un rayon de) (?P<km>\d+) ?{_KM}\b"

RAISON_COMMUNE = "commune nommée : sa fiche répond mieux qu'une recherche"
RAISON_MOT = "mot non reconnu"

# Negations before a class list or a comparator (cadrage of 2026-12-01): one is
# read the right way round (complement of the classes, opposite comparator);
# two, or one whose reach is not sure (an interval, a property type on the
# way), are said, never applied.
NEGATIONS = frozenset(
    {
        "sauf",
        "hors",
        "ni",
        "sans",
        "pas",
        "non",
        "excepte",
        "exceptee",
        "exceptes",
        "exceptees",
        "exception",
        "dehors",
    }
)
# Words a negation reaches over: « sauf celles de plus de », « ni en zone »,
# « sans taxe d'ordures ménagères », « qui ne sont pas à moins de ». Any other
# word ends its reach: « hors de la région Paris, … pauvreté sous 10 % » keeps
# its condition as said. « ne » goes with « pas »: one negation, not two.
PORTEE_NEGATION = frozenset(
    {
        "a",
        "au",
        "aux",
        "avec",
        "ce",
        "celle",
        "celles",
        "celui",
        "ceux",
        "commune",
        "communes",
        "d",
        "dans",
        "de",
        "des",
        "du",
        "en",
        "est",
        "l",
        "la",
        "le",
        "les",
        "n",
        "ne",
        "ont",
        "qui",
        "sont",
        "taxe",
        "tous",
        "tout",
        "toutes",
        "un",
        "une",
        "ville",
        "villes",
        "y",
    }
)
RAISON_NEGATION = (
    "négation que nous ne savons pas lire sans risque d'en inverser le sens : "
    "dites la condition sans négation"
)
RAISON_CLASSES_EXCLUES = "toutes les classes sont exclues : aucune commune ne répond"

# Topics people ask about that the commune synthesis does not serve, with the
# reason shown to them. Read first: their words are never bound to anything.
HORS_SUJET: tuple[tuple[str, str], ...] = (
    (
        r"\b(?:bord de (?:la )?mer|pres de la mer|pas loin de la mer|la mer"
        r"|littoral|plages?|cote)\b",
        "littoral : non servi",
    ),
    (
        r"\b(?:calmes?|securi\w*|delinquance|insecurite|bruit)\b",
        "calme, sécurité : non servis par commune",
    ),
    (r"\b(?:ensoleille\w*|soleil|climat|meteo)\b", "climat : non servi"),
    (
        r"\b(?:dynamiques?|bon vivre|il fait bon vivre|familles?|familial\w*"
        r"|agreables?)\b",
        "note globale d'un lieu : nous ne notons pas les communes",
    ),
    (
        r"\b(?:rendement(?: locatif)?|rentab\w*)\b",
        "rendement : un calcul d'estimation, que nous ne faisons pas",
    ),
    (
        r"\b(?:baisse|hausse|ont le plus baisse|ont le plus augmente|evolution"
        r"|augmente)\b",
        "évolution des prix : pas encore cherchable",
    ),
    (
        r"\b(?:jardin|balcon|terrasse|piscine|garage|t[1-6]|f[1-6]"
        r"|\d+ (?:chambres?|pieces?))\b",
        "critère d'un logement : nous décrivons des communes, pas des biens",
    ),
    (
        r"\bzone tendue\b",
        "« zone tendue » (taxe sur les logements vacants) : liste pas encore "
        "cherchable",
    ),
    (
        r"\b(?:ecoles?|colleges?|lycees?|creches?|medecins?|commerces?|gares?"
        r"|transports?)\b",
        "équipement nommé : pas encore cherchable par type",
    ),
    (
        r"\bsalaire\b",
        "capacité d'achat d'un ménage : une estimation, que nous ne faisons pas",
    ),
    # « hors zone C », « hors de la zone A »: a negated class list, read with
    # the vocabularies (complement of the classes), not an excluded commune.
    (
        r"\bhors (?!(?:(?:de|d|des|du|la|le|les|l|en|dans) )*"
        r"(?:zones?|dpe|classe|etiquette)\b)[a-z]+\b",
        "exclusion d'une commune : pas encore possible",
    ),
    (
        r"\ben (?:19|20)\d\d\b",
        "année choisie : les prix portent sur les 12 derniers mois connus",
    ),
)

STOP = frozenset(
    [
        "a",
        "au",
        "aux",
        "avec",
        "c",
        "ce",
        "cela",
        "ces",
        "cest",
        "commune",
        "communes",
        "de",
        "des",
        "du",
        "d",
        "dans",
        "en",
        "est",
        "et",
        "il",
        "j",
        "je",
        "l",
        "la",
        "le",
        "les",
        "leur",
        "ma",
        "mes",
        "moi",
        "mon",
        "ne",
        "nous",
        "on",
        "ou",
        "pour",
        "qu",
        "que",
        "qui",
        "quoi",
        "s",
        "sa",
        "se",
        "ses",
        "son",
        "sont",
        "sur",
        "t",
        "te",
        "tu",
        "un",
        "une",
        "vers",
        "villes",
        "ville",
        "y",
        "ont",
        "the",
        "acheter",
        "achat",
        "habiter",
        "vivre",
        "trouver",
        "cherche",
        "chercher",
        "recherche",
        "veux",
        "voudrais",
        "aimerais",
        "me",
        "ai",
        "avoir",
        "quelles",
        "quels",
        "quelle",
        "quel",
        "liste",
        "toutes",
        "tous",
        "tout",
        "france",
        "pays",
        "endroit",
        "endroits",
        "secteur",
        "coin",
        "zone",
        "lieu",
        "lieux",
        "petites",
        "petite",
        "grandes",
        "grande",
        "taux",
        "classees",
        "classes",
        "classement",
        "par",
        "trie",
        "triees",
        "tries",
        "pas",
        "trop",
        "tres",
        "plutot",
        "bien",
        "moyen",
        "sans",
        "median",
        "mediane",
        "ceux",
        "celles",
        "dont",
        "donc",
        "si",
        "plus",
        "moins",
        "etre",
        "ete",
    ]
)

# Comparators, in matching order, with their operator.
COMPARATEURS: tuple[tuple[str, str], ...] = (
    (r"pas plus de|au plus|jusqu a|maximum|max", "lte"),
    (r"au moins|minimum|min", "gte"),
    (
        r"moins de|moins que|moins chers? que|moins cheres? que|inferieure? a"
        r"|inferieurs? a|en dessous de|sous les|sous|<",
        "lt",
    ),
    (
        r"plus de|plus que|superieure? a|superieurs? a|au dessus de|depasse"
        r"|depassent|>",
        "gt",
    ),
)

# A thousand suffix is a word of its own: never the « k » of « km ».
NOMBRE = r"\d+(?:[ .]\d{3})*(?:[.,]\d+)?(?:\s?k\b)?"
UNITE = (
    r"(?:\s?(?:€|eur(?:os?)?|e)(?:\s?(?:/|par|le|du|au)?\s?(?:m2|metre carre|mois))?"
    r"|\s?(?:/\s?)?m2|\s?%|\s?pour ?cent|\s?(?:hab(?:itants?)?)\b"
    r"|\s?(?:km|kms|kilometres?)\b)?"
)

# Sort words: pattern, direction, target (``prix``: a price; ``avant`` /
# ``apres``: the nearest indicator before / after; ``voisin``: the nearest on
# either side; else a key itself). Read in sentence order, the last one wins:
# « triées par loyer croissant » is an ascending sort.
TRIS: tuple[tuple[str, str, str], ...] = (
    (
        r"\b(?:les? |la )?moins chers?e?s?\b|\bpas (?:trop |tres )?chers?e?s?\b"
        r"|\bbon marche\b|\babordables?\b",
        "asc",
        "prix",
    ),
    (r"\b(?:les? |la )?plus chers?e?s?\b", "desc", "prix"),
    # Two synonyms seen in the witness after its single pass (plan 04.14-02).
    (r"\b(?:les? |la )?plus denses?\b", "desc", "densite"),
    (
        r"\b(?:avec )?(?:la |le )?plus forte? (?:part|proportion|taux) (?:de|d|des)\b",
        "desc",
        "apres",
    ),
    (r"\b(?:avec )?le plus de\b", "desc", "apres"),
    (r"\b(?:les? |la )?plus (?:bas|basse|faible|faibles)\b", "asc", "avant"),
    (
        r"\b(?:les? |la )?plus (?:haut|haute|eleve|elevee|eleves|fort|forte)\b",
        "desc",
        "avant",
    ),
    (
        r"\b(?:classees?|triees?|classement des communes|classement) par\b",
        "desc",
        "apres",
    ),
    # Once the sort reaches the URL, a direction left unread would be executed
    # the wrong way round (cadrage of 2026-12-01, bench 119).
    # « par » is left to « classées par », read first; alone it is a stop word.
    (r"\b(?:ordre )?croissant\b", "asc", "voisin"),
    (r"\b(?:ordre )?decroissant\b", "desc", "voisin"),
)
