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

RAISON_RAYON = (
    "distance autour d'une commune : pas encore servie ; la recherche se fait "
    "par département ou par région"
)
RAISON_COMMUNE = "commune nommée : sa fiche répond mieux qu'une recherche"
RAISON_MOT = "mot non reconnu"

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
        r"\b(?:une|1|deux|2|demi) (?:heure|h) de\b|\bminutes? de\b",
        "temps de trajet : non servi",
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
    (r"\bhors [a-z]+\b", "exclusion d'une commune : pas encore possible"),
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

NOMBRE = r"\d+(?:[ .]\d{3})*(?:[.,]\d+)?\s?k?"
UNITE = (
    r"(?:\s?(?:€|eur(?:os?)?|e)(?:\s?(?:/|par|le|du|au)?\s?(?:m2|metre carre|mois))?"
    r"|\s?(?:/\s?)?m2|\s?%|\s?pour ?cent|\s?(?:hab(?:itants?)?)\b|\s?km\b)?"
)

# Sort words: pattern, direction, target (``prix``: a price; ``avant`` /
# ``apres``: the nearest indicator before / after; else a key itself).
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
)
