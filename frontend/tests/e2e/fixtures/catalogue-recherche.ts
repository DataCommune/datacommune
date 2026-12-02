// Answer of `GET /v1/communes/recherche/indicateurs` (plan 04.14-10) on the synthetic source: the nineteen
// criteria in their themes, with synthetic benchmarks. Shapes follow app/recherche/schemas.py. Imported by
// the source server (its ambient answer) and by the specs; no import of its own, so `node
// --experimental-strip-types` loads it as it is.

type Op = 'lt' | 'lte' | 'gt' | 'gte' | 'between' | 'in';

const NOMBRE: Op[] = ['lt', 'lte', 'gt', 'gte', 'between'];

function chiffre(
	cle: string,
	theme: string,
	libelle_court: string,
	nom: string,
	unite: string,
	source: string,
	plage: [number, number],
	mediane: number | null
) {
	return {
		cle,
		theme,
		libelle_court,
		nom,
		unite,
		operateurs: NOMBRE,
		classes: null,
		plage: { min: plage[0], max: plage[1] },
		source,
		source_nom: `Source ${source}`,
		source_producteur: 'Producteur public',
		repere: mediane === null ? null : { mediane, communes_servies: 1200, communes: 1500 }
	};
}

function classes(cle: string, theme: string, libelle_court: string, nom: string, source: string, liste: string[]) {
	return {
		cle,
		theme,
		libelle_court,
		nom,
		unite: '',
		operateurs: ['in'] as Op[],
		classes: liste,
		plage: null,
		source,
		source_nom: `Source ${source}`,
		source_producteur: 'Producteur public',
		repere: { mediane: null, communes_servies: 1400, communes: 1500 }
	};
}

const PRIX = "Prix d'achat";
const LOYERS = 'Loyers';
const ENERGIE = 'Énergie et logement';
const HABITANTS = 'Habitants';
const IMPOTS = 'Impôts locaux';

export const CATALOGUE = {
	indicateurs: [
		chiffre('prix_maison', PRIX, 'Maisons', 'prix médian des maisons', '€/m²', 'dvf', [100, 20000], 1838),
		chiffre('prix_appartement', PRIX, 'Appartements', 'prix médian des appartements', '€/m²', 'dvf', [100, 30000], 2692),
		chiffre('prix_m2', PRIX, 'Tous logements', 'prix médian des logements (maisons et appartements)', '€/m²', 'dvf', [100, 30000], 1950),
		chiffre('ventes', PRIX, 'Ventes sur 12 mois', 'nombre de ventes de logements sur 12 mois', '', 'dvf', [0, 50000], 14),
		chiffre('loyer_appartement', LOYERS, 'Appartements', "loyer d'annonce des appartements", '€/m²/mois', 'loyers', [1, 60], 10),
		chiffre('loyer_maison', LOYERS, 'Maisons', "loyer d'annonce des maisons", '€/m²/mois', 'loyers', [1, 60], 8.6),
		classes('zone_abc', LOYERS, 'Zone ABC', 'zone ABC', 'zonage_abc', ['Abis', 'A', 'B1', 'B2', 'C']),
		classes('dpe_median', ENERGIE, 'DPE médian', 'classe DPE médiane', 'dpe', ['A', 'B', 'C', 'D', 'E', 'F', 'G']),
		chiffre('passoires', ENERGIE, 'Passoires (DPE F ou G)', 'part des DPE classés F ou G', '%', 'dpe', [0, 100], 16.7),
		chiffre('annee_construction', ENERGIE, 'Année de construction', 'année de construction médiane des logements diagnostiqués', '', 'dpe', [1800, 2030], 1975),
		chiffre('vacance', ENERGIE, 'Logements vacants', 'taux de logements vacants du parc privé', '%', 'vacance', [0, 100], 8.1),
		chiffre('fibre', ENERGIE, 'Fibre', 'part des immeubles raccordables à la fibre', '%', 'connectivite', [0, 100], null),
		chiffre('population', HABITANTS, 'Population', 'population', 'habitants', 'demographie', [0, 3000000], 480),
		chiffre('densite', HABITANTS, 'Densité', 'densité', 'hab./km²', 'demographie', [0, 30000], 41),
		chiffre('revenu_median', HABITANTS, 'Revenu médian', 'revenu médian par unité de consommation', '€ par an', 'revenus', [5000, 80000], 22500),
		chiffre('pauvrete', HABITANTS, 'Pauvreté', 'taux de pauvreté', '%', 'revenus', [0, 100], 12.3),
		chiffre('taxe_fonciere', IMPOTS, 'Taxe foncière', 'taux de taxe foncière sur le bâti', '%', 'fiscalite', [0, 100], 40.1),
		chiffre('teom', IMPOTS, 'Ordures ménagères (TEOM)', "taux de taxe d'enlèvement des ordures ménagères", '%', 'fiscalite', [0, 40], 11.2),
		chiffre('taxe_residence_secondaire', IMPOTS, 'Résidences secondaires', "taux de taxe d'habitation des résidences secondaires", '%', 'fiscalite', [0, 100], 15.4)
	],
	lecture_par_modele: false,
	reperes_disponibles: true
};

/** The catalogue with the reading by a model announced (plan 04.14-11, mention under the field). */
export const CATALOGUE_MODELE = { ...CATALOGUE, lecture_par_modele: true };

/** The catalogue when the synthesis could not be read: every benchmark absent. */
export const CATALOGUE_SANS_REPERE = {
	...CATALOGUE,
	indicateurs: CATALOGUE.indicateurs.map((i) => ({ ...i, repere: null })),
	reperes_disponibles: false
};
