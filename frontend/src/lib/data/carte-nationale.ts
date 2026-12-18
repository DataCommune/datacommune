// Texts, classes and formatting helpers of the national map (04.11 UI-SPEC, « Copywriting Contract »).
//
// `GABARITS` and `VOLET_CARTE_NATIONALE` are the single source of the strings rendered on `/carte`:
// each entry equals the UI-SPEC table character for character, verified by
// `.planning/phases/04.11-carte-nationale/04.11-verifier-textes.mjs`.
//
// Coordinates of overseas bounds live here as numeric constants so no screen file hardcodes a
// department code or territory perimeter (`check-design-gate.mjs` rule `perimetre-en-dur`).
import type { MotifOrphelin, PeriodeCarte, PeriodeFichier } from '#lib/api/carte-nationale.ts';
import { SOURCE_FOND } from './parcel-map';

const NB = String.fromCharCode(0xa0);
const NNB = String.fromCharCode(0x202f);

export const GABARITS = {
	'T-01': 'Carte des prix et des ventes',
	'T-02': 'Prix médian au m²',
	'T-02-v1': 'Ventes de maisons et d’appartements',
	'T-03': 'Nombre de ventes',
	'T-03-v1': 'Cercles proportionnels, pas d’aplat',
	'T-04': 'Part de DPE classés F ou G',
	'T-04-v1': 'Parmi les documents de classe connue',
	'T-05': 'Couches étudiées pour plus tard',
	'T-06': 'Période',
	'T-06-v1': '{annees}',
	'T-06-v2': '12 derniers mois',
	'T-07': `Sur 12${NB}mois, {n_12m} communes de métropole ont moins de 5 ventes. On en compte {n_5ans} {periode}.`,
	'T-08': `Mêmes seuils partout et à toute date${NB}: une couleur veut dire la même chose d’une région à l’autre.`,
	'T-09': 'Une médiane exige au moins 5 ventes. On peut relever ce seuil, jamais le baisser.',
	'T-09-v1': `Seuil relevé par vous${NNB}; la règle publiée reste 5.`,
	'T-10': 'moins de {seuil} ventes',
	'T-10-v1': 'aucune vente retenue',
	'T-10-v2': 'hors couverture (livre foncier, Mayotte)',
	'T-10-v3': 'non renseigné',
	'T-10-v4': 'moins de {seuil_dpe} DPE',
	'T-10-v5': 'aucun DPE de classe connue',
	'T-10-v6': 'hors couverture',
	'T-11': 'Médiane de {n} ventes de {type}, {periode}. Ce sont des ventes passées, pas une estimation.',
	'T-12': 'Pas de médiane sous {seuil} ventes de {type} ({periode}).',
	'T-13': 'En Alsace et en Moselle, les ventes relèvent du livre foncier et ne figurent pas dans DVF.',
	'T-13-v1': 'Mayotte n’est pas couverte par DVF.',
	'T-14': `des {n} DPE de classe connue sont classés F ou G. Ce sont des documents, pas des logements${NB}: un logement peut en avoir plusieurs, beaucoup n’en ont aucun.`,
	'T-15': `Valeurs indisponibles pour l’instant. La source ne répond pas${NNB}; la carte n’affiche aucune couleur plutôt qu’une carte incomplète. Réessayez dans quelques minutes.`,
	'T-16': 'Touchez un département ou une commune pour lire sa valeur, son effectif et sa période.',
	'T-16-v1': 'Le tableau donne les mêmes valeurs pour tous les lieux affichés.',
	'T-17': 'Prix médian au m² des logements vendus',
	'T-18': `Source${NB}: DVF, Demandes de valeurs foncières (DGFiP, Etalab), Licence Ouverte 2.0. Ventes de maisons et d’appartements, hors VEFA, une seule commune par vente${NNB}; une médiane exige au moins 5 ventes. Contours${NB}: geo.api.gouv.fr. Ce sont des ventes passées, pas une estimation.`,
	'T-20': 'Prix médian au m², nombre de ventes et part de DPE classés F ou G, par département et par commune. Chaque valeur dit son effectif, sa période et sa source.',
	'T-21': 'Ce que la carte montre',
	'T-22': 'Type de bien',
	'T-22-v1': 'Tous',
	'T-22-v2': 'Maisons',
	'T-22-v3': 'Appartements',
	'T-23': 'Effectif minimal',
	'T-23-v1': '5 ventes',
	'T-23-v2': '10 ventes',
	'T-23-v3': '30 ventes',
	'T-24': 'Comparer avec',
	'T-24-v1': 'Aucune deuxième carte',
	'T-25': 'Deux cartes côte à côte qui bougent ensemble, plutôt qu’une couleur à deux entrées.',
	'T-26': `Pour le DPE, ni type de bien ni période à choisir${NB}: documents établis {periode_dpe}. Pas de part publiée sous {seuil_dpe} documents de classe connue.`,
	'T-27': `Un nombre de ventes s’affiche dès la première vente${NB}: l’effectif minimal ne s’applique pas.`,
	'T-28': 'Ces couches ne sont pas encore sur la carte.',
	'T-29': 'Loyer d’annonce au m²',
	'T-29-v1': 'Estimations ANIL sur annonces, mention imposée',
	'T-30': 'Taux de taxe foncière',
	'T-30-v1': 'Taux voté, pas un montant payé',
	'T-31': 'Revenu médian',
	'T-31-v1': 'Filosofi 2021, secret statistique sur les petites communes',
	'T-32': 'Locaux raccordables à la fibre',
	'T-32-v1': 'Arcep, mis à jour chaque trimestre',
	'T-33': `Filtres${NB}: {couche} · {type} · {periode}`,
	'T-33-v1': `Filtres${NB}: {couche}`,
	'T-34': 'Chercher une commune ou un département',
	'T-34-v1': 'Commune ou département',
	'T-35': 'Carte',
	'T-35-v1': 'Tableau',
	'T-35-v2': 'Image',
	'T-35-v3': 'Affichage',
	'T-36': '{couche} · {type} · {periode}',
	'T-36-v1': '{couche} · documents de classe connue · {periode_dpe}',
	'T-37': 'maisons et appartements',
	'T-37-v1': 'maisons',
	'T-37-v2': 'appartements',
	'T-38': `Carte de France${NB}: {titre}`,
	'T-38-v1': 'Les flèches déplacent la carte, les touches plus et moins changent le zoom. Le tableau donne les mêmes valeurs.',
	'T-39': 'Chargement de la carte…',
	'T-40': 'Chargement des valeurs…',
	'T-41': 'La carte n’a pas pu être chargée. Le tableau reste disponible.',
	'T-42': 'Recharger la carte',
	'T-43': 'Les contours d’une partie de la carte n’ont pas pu être lus. Ce n’est pas une absence de valeur.',
	'T-44': 'Recharger les contours',
	'T-45': 'Recharger les valeurs',
	'T-46': 'Zoom avant',
	'T-46-v1': 'Zoom arrière',
	'T-47': 'Départements',
	'T-47-v1': 'Communes',
	'T-47-v2': 'Communes · zoomez encore pour voir les parcelles',
	'T-47-v3': 'Parcelles',
	'T-47-v4': 'Communes · quittez la comparaison pour voir les parcelles',
	'T-48': `Niveau${NB}: départements.`,
	'T-48-v1': `Niveau${NB}: communes.`,
	'T-48-v2': `Niveau${NB}: parcelles.`,
	'T-49': 'Outre-mer',
	'T-49-v1': 'Guadeloupe',
	'T-49-v2': 'Martinique',
	'T-49-v3': 'Guyane',
	'T-49-v4': 'La Réunion',
	'T-49-v5': 'Mayotte',
	'T-49-v6': 'Métropole',
	'T-50': 'Prix médian, en € par m²',
	'T-50-v1': 'Nombre de ventes',
	'T-50-v2': 'Part de DPE classés F ou G',
	'T-51': 'moins de {borne}',
	'T-51-v1': '{borne} à {borne_suivante}',
	'T-51-v2': '{borne} et plus',
	'T-52': 'Nombre de {lieux} par classe, France entière.',
	'T-53': '{n} ventes',
	'T-54': 'DVF, DGFiP et Etalab, Licence Ouverte 2.0 · {periode} · publié le {date}',
	'T-54-v1': 'DPE logements existants, ADEME, Licence Ouverte 2.0 · {periode_dpe} · publié le {date}',
	'T-55': 'Replier la légende',
	'T-55-v1': 'Déplier la légende',
	'T-56': `Détail${NB}: sources et limites de la carte`,
	'T-57': 'Sources et limites de la carte',
	'T-58': 'Commune · {code}',
	'T-58-v1': 'Département · {code}',
	'T-58-v2': 'Arrondissement · {code}',
	'T-59': `{valeur}${NB}€/m²`,
	'T-59-v1': '{n} ventes',
	'T-59-v2': '1 vente',
	'T-59-v3': `{part}${NB}%`,
	'T-60': 'Ventes de {type} retenues, {periode}.',
	'T-61': 'Aucune vente',
	'T-61-v1': 'Aucune vente de {type} retenue, {periode}.',
	'T-62': 'Pas de part publiée sous {seuil_dpe} documents de classe connue.',
	'T-62-v1': '{n} DPE',
	'T-62-v2': '1 DPE',
	'T-63': 'Aucun DPE',
	'T-63-v1': 'Aucun DPE de classe connue pour ce lieu.',
	'T-64': 'Ce lieu n’a pas de ligne dans les données publiées.',
	'T-65': `La source ne répond pas pour l’instant${NNB}; aucune valeur n’est affichée plutôt qu’une valeur incomplète.`,
	'T-66': `Deuxième carte${NB}: {valeur}. {phrase}`,
	'T-67': 'Ouvrir la fiche de la commune',
	'T-67-v1': 'Ouvrir la fiche du département',
	'T-67-v2': 'Ouvrir la fiche de l’arrondissement',
	'T-68': `Lieu choisi${NB}: {nom}.`,
	'T-69': 'Lien de cette vue',
	'T-69-v1': 'Copier le lien',
	'T-69-v2': 'Lien copié',
	'T-69-v3': 'Copie impossible',
	'T-70': '{titre} · {n} lieux affichés',
	'T-70-v1': '{titre} · 1 lieu affiché',
	'T-71': 'Lieu',
	'T-71-v1': 'Code',
	'T-71-v2': 'État',
	'T-72': '€ par m²',
	'T-72-v1': 'Ventes',
	'T-72-v2': 'Part F ou G',
	'T-73': 'Ventes retenues',
	'T-73-v1': 'DPE de classe connue',
	'T-74': 'Valeur publiée',
	'T-74-v1': 'Aucune vente',
	'T-74-v2': 'Aucun DPE',
	'T-75': 'Valeurs sans contour sur la carte ({n})',
	'T-75-v1': `Ces codes ont une valeur publiée mais aucun contour dans le référentiel de la carte${NB}: ils n’apparaissent pas sur la carte.`,
	'T-76': 'Pages du tableau',
	'T-77': 'Image de la carte',
	'T-78': `Carte de France métropolitaine par commune${NB}: {titre}. {n_valeur} communes ont une valeur, {n_insuffisant} sont hachurées faute de {seuil} ventes, {n_hors} sont hors couverture.`,
	'T-78-v1': `Carte de France métropolitaine par commune${NB}: {titre}. {n_valeur} communes ont une part publiée, {n_insuffisant} sont hachurées faute de {seuil_dpe} DPE de classe connue.`,
	'T-79': 'France métropolitaine, par commune, {periode}.',
	'T-80': 'Télécharger l’image (PNG)',
	'T-81': 'L’image n’a pas pu être chargée.',
	'T-82': 'La carte et le tableau demandent JavaScript. Les mêmes valeurs se lisent sur les fiches des départements et des communes.',
	'T-83': 'Recharger l’image',
	'T-84': '{annee_debut} à {annee_fin}',
	'T-85': 'de {annee_debut} à {annee_fin}',
	'T-86': 'du {debut} au {fin}',
	'T-87': 'du {debut} au {fin}',
	'T-88': 'Dont {n_rattaches} ventes enregistrées sous l’ancien code de {anciennes}, commune fusionnée.',
	'T-88-v1': 'Dont {n_rattaches} DPE enregistrés sous l’ancien code de {anciennes}, commune fusionnée.',
	'T-88-v2': '… sous les anciens codes de {anciennes}, communes fusionnées.',
	'T-88-v3': '1 vente',
	'T-88-v4': '1 DPE',
	'T-89': `Les ventes et les DPE enregistrés sous le code d’une commune fusionnée sont comptés dans la commune actuelle et son département, d’après les évènements sur les communes du Code officiel géographique de l’Insee ({millesime}). Une commune scindée ou rétablie n’est jamais répartie${NB}: son code reste listé. Sur la carte seulement${NB}: les fiches de la commune et du département ne comptent pas encore ces ventes ni ces DPE, leurs chiffres peuvent donc différer de ceux de la carte.`,
	'T-89-v2': 'commune actuelle absente du référentiel de la carte',
	'T-89-v3': `commune scindée ou rétablie${NB}: chiffres non répartis`,
	'T-89-v4': 'aucune commune actuelle connue de l’Insee ({millesime})',
	'T-89-v5': 'table des codes de l’Insee non chargée'
} as const;

export const VOLET_CARTE_NATIONALE: readonly { terme: string; valeur: string; url?: string }[] = [
	{
		terme: 'Prix médian',
		valeur:
			'Médiane des prix au m² des ventes de maisons et d’appartements retenues dans DVF sur la période choisie. Une vente qui porte sur plusieurs communes n’est pas comptée. Ce sont des ventes passées, pas une estimation.'
	},
	{
		terme: 'Nombre de ventes',
		valeur: `Ventes retenues sur la période, dessinées en cercles dont l’aire suit le nombre${NB}: un aplat ferait paraître une grande commune plus active qu’une petite.`
	},
	{
		terme: 'Part de DPE F ou G',
		valeur: 'Part des diagnostics de classe connue classés F ou G, parmi les documents établis {periode_dpe}. Ce sont des documents, pas des logements.'
	},
	{
		terme: 'Seuils',
		valeur: 'Pas de médiane sous 5 ventes, pas de part sous {seuil_dpe} documents. Les classes de couleur sont les mêmes partout et à toute date.'
	},
	{
		terme: 'Hors couverture',
		valeur: `En Alsace et en Moselle, les ventes relèvent du livre foncier${NNB}; Mayotte n’est pas couverte par DVF.`
	},
	{
		terme: 'Contours',
		valeur: `Communes et départements de geo.api.gouv.fr. Un lieu dont le code a changé peut avoir une valeur sans contour${NB}: le tableau les liste.`
	},
	{ terme: 'Fond', valeur: 'Plan IGN', url: SOURCE_FOND }
];

export type CleGabaritNational = keyof typeof GABARITS;

export function remplirGabarit(cle: CleGabaritNational, valeurs: Record<string, string | number>): string {
	return GABARITS[cle].replace(/\{([^}]+)\}/g, (marque, nom: string) =>
		Object.hasOwn(valeurs, nom) ? String(valeurs[nom]) : marque
	);
}

/** Fixed class thresholds (D-11): 7 classes (`1` to `7`). */
export const BORNES_PRIX = [1000, 1500, 2000, 2500, 3500, 5000] as const;
export const BORNES_DPE = [5, 10, 15, 20, 30, 40] as const;

export type CoucheCarte = 'prix' | 'ventes' | 'dpe';
export type TypeBienCarte = 'tous' | 'maison' | 'appartement';

/** Returns class `1..7` for a value; a threshold belongs to the class starting at that threshold. */
export function classeDeValeur(valeur: number, bornes: readonly number[]): 1 | 2 | 3 | 4 | 5 | 6 | 7 {
	for (let i = 0; i < bornes.length; i++) {
		if (valeur < bornes[i]) return (i + 1) as 1 | 2 | 3 | 4 | 5 | 6 | 7;
	}
	return 7;
}

const entierFormat = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 });
const decimalFormat = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 });
const dateLongueFormat = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });

export function formaterEntier(n: number): string {
	return entierFormat.format(n);
}

export function formaterPourcent(part: number): string {
	return decimalFormat.format(part);
}

export function formaterBorneClasse(indice: number, couche: 'prix' | 'dpe'): string {
	const bornes = couche === 'dpe' ? BORNES_DPE : BORNES_PRIX;
	const unite = couche === 'dpe' ? '%' : '€';
	const fmt = (n: number) => `${entierFormat.format(n)}${NB}${unite}`;
	if (indice === 0) return remplirGabarit('T-51', { borne: fmt(bornes[0]) });
	if (indice >= bornes.length) return remplirGabarit('T-51-v2', { borne: fmt(bornes[bornes.length - 1]) });
	return remplirGabarit('T-51-v1', {
		borne: fmt(bornes[indice - 1]),
		borne_suivante: fmt(bornes[indice])
	});
}

export function accordVentes(n: number): string {
	return n === 1 ? GABARITS['T-59-v2'] : remplirGabarit('T-59-v1', { n: entierFormat.format(n) });
}

export function accordDpe(n: number): string {
	return n === 1 ? GABARITS['T-62-v2'] : remplirGabarit('T-62-v1', { n: entierFormat.format(n) });
}

export function accordLieuxAffiches(titre: string, n: number): string {
	return n === 1
		? remplirGabarit('T-70-v1', { titre })
		: remplirGabarit('T-70', { titre, n: entierFormat.format(n) });
}

export function formaterDateLongue(iso: string | null): string {
	if (!iso) return '—';
	const d = new Date(iso);
	return Number.isNaN(d.getTime()) ? iso : dateLongueFormat.format(d);
}

export function formaterPeriodeDvf(periode: Extract<PeriodeFichier, '5ans' | '12m'>, bornes: PeriodeCarte): { puce: string; phrase: string } {
	if (periode === '5ans') {
		if (bornes.annee_debut === null || bornes.annee_fin === null) {
			return { puce: 'Années complètes', phrase: 'sur les années complètes' };
		}
		const vars = { annee_debut: bornes.annee_debut, annee_fin: bornes.annee_fin };
		return { puce: remplirGabarit('T-84', vars), phrase: remplirGabarit('T-85', vars) };
	}
	const debut = formaterDateLongue(bornes.debut);
	const fin = formaterDateLongue(bornes.fin);
	return { puce: GABARITS['T-06-v2'], phrase: remplirGabarit('T-86', { debut, fin }) };
}

export function formaterPeriodeDpe(bornes: PeriodeCarte): string {
	return remplirGabarit('T-87', { debut: formaterDateLongue(bornes.debut), fin: formaterDateLongue(bornes.fin) });
}

/** T-88: mention of attached former merged communes on the selected place panel. */
export function mentionRattachements(
	nRattaches: number | null,
	couche: CoucheCarte,
	anciennes: readonly string[]
): string | null {
	if (!nRattaches || nRattaches <= 0 || anciennes.length === 0) return null;
	const noms = anciennes.join(', ');
	const plurielCodes = anciennes.length > 1;
	if (couche === 'dpe') {
		let texte: string = remplirGabarit('T-88-v1', { n_rattaches: entierFormat.format(nRattaches), anciennes: noms });
		if (nRattaches === 1) texte = texte.replace(`1 DPE enregistrés`, `1 DPE enregistré`);
		if (plurielCodes) {
			texte = texte.replace('sous l’ancien code de', 'sous les anciens codes de').replace(', commune fusionnée.', ', communes fusionnées.');
		}
		return texte;
	}
	let texte: string = remplirGabarit('T-88', { n_rattaches: entierFormat.format(nRattaches), anciennes: noms });
	if (nRattaches === 1) texte = texte.replace(`1 ventes enregistrées`, `1 vente enregistrée`);
	if (plurielCodes) {
		texte = texte.replace('sous l’ancien code de', 'sous les anciens codes de').replace(', commune fusionnée.', ', communes fusionnées.');
	}
	return texte;
}

/** T-89 motifs for orphan codes in the table. */
export function libelleMotifOrphelin(motif: MotifOrphelin, millesime: number | null): string {
	switch (motif) {
		case 'hors_referentiel':
			return GABARITS['T-89-v2'];
		case 'scission_ou_retablissement':
			return GABARITS['T-89-v3'];
		case 'sans_passage':
			return remplirGabarit('T-89-v4', { millesime: millesime ?? '—' });
		case 'passage_non_charge':
			return GABARITS['T-89-v5'];
	}
}

/** Name of the detail button in the legend (`SourceButton` prepends « Détail : »). */
export const LIBELLE_DETAIL_CARTE = GABARITS['T-56'].slice(`Détail${NB}: `.length);

/** Metropolitan France opening bounds `[southWest, northEast]` (UI-SPEC § 2.3). */
export const EMPRISE_METROPOLE: readonly [[number, number], [number, number]] = [
	[41.3, -5.2],
	[51.1, 9.6]
];

/** Bounding boxes for quick jumps (`T-49`), kept as numeric constants outside screens. */
export const TERRITOIRES_CARTE: ReadonlyArray<{
	id: string;
	cle: CleGabaritNational;
	emprise: readonly [[number, number], [number, number]];
}> = [
	{ id: 'metropole', cle: 'T-49-v6', emprise: EMPRISE_METROPOLE },
	{ id: 'guadeloupe', cle: 'T-49-v1', emprise: [[15.8, -61.85], [16.55, -61.0]] },
	{ id: 'martinique', cle: 'T-49-v2', emprise: [[14.35, -61.25], [14.9, -60.78]] },
	{ id: 'guyane', cle: 'T-49-v3', emprise: [[2.1, -54.65], [5.8, -51.6]] },
	{ id: 'reunion', cle: 'T-49-v4', emprise: [[-21.4, 55.2], [-20.85, 55.85]] },
	{ id: 'mayotte', cle: 'T-49-v5', emprise: [[-13.02, 45.0], [-12.62, 45.32]] }
];

/** Proportional circle reference constants for the sales count layer (04.11-08). */
export const CERCLE_REF_DEPARTEMENT = { nRef: 10_000, rRef: 28 } as const;
export const CERCLE_REF_COMMUNE = { nRef: 1_000, rRef: 14 } as const;
export const CERCLES_LEGENDE = [100, 1_000, 10_000] as const;

export function rayonCercleVentes(n: number, niveau: 'departement' | 'commune' | 'arrondissement'): number {
	const { nRef, rRef } = niveau === 'departement' ? CERCLE_REF_DEPARTEMENT : CERCLE_REF_COMMUNE;
	return Math.max(2, rRef * Math.sqrt(n / nRef));
}

export function libelleTypeBienPhrase(bien: TypeBienCarte): string {
	if (bien === 'maison') return GABARITS['T-37-v1'];
	if (bien === 'appartement') return GABARITS['T-37-v2'];
	return GABARITS['T-37'];
}

export function libelleTypeBienFiltre(bien: TypeBienCarte): string {
	if (bien === 'maison') return GABARITS['T-22-v2'];
	if (bien === 'appartement') return GABARITS['T-22-v3'];
	return GABARITS['T-22-v1'];
}

export function libelleCouche(couche: CoucheCarte): string {
	if (couche === 'ventes') return GABARITS['T-03'];
	if (couche === 'dpe') return GABARITS['T-04'];
	return GABARITS['T-02'];
}

export function titreCarte(
	couche: CoucheCarte,
	bien: TypeBienCarte,
	periodeLabel: string,
	periodeDpe: string
): string {
	if (couche === 'dpe') {
		return remplirGabarit('T-36-v1', { couche: libelleCouche(couche), periode_dpe: periodeDpe });
	}
	return remplirGabarit('T-36', {
		couche: libelleCouche(couche),
		type: libelleTypeBienFiltre(bien),
		periode: periodeLabel
	});
}
