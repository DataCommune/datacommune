// Answers of the search by criteria (phase 4.14) on the synthetic source, shared by the page spec and
// the public-shape sweep. Shapes follow app/recherche/schemas.py; communes and values are synthetic
// figures of the mock-up's kind, no address, no person.

export const PHRASE_MAQUETTE = 'maisons à moins de 2 500 €/m² en Loire-Atlantique, plus de 5 000 habitants';
export const CRITERES_MAQUETTE = 'f=prix_maison.lt.2500&f=population.gt.5000&dep=44';
const FENETRE = '2024-12-31 → 2025-12-31';

const prixMaison = {
	indicateur: 'prix_maison',
	op: 'lt',
	valeur: 2500,
	bornes: null,
	classes: null,
	parametre: 'prix_maison.lt.2500',
	libelle: 'Prix médian des maisons inférieur à 2 500 €/m²',
	unite: '€/m²',
	source: 'dvf',
	plage: { min: 843, max: 5540 }
};
const population = {
	indicateur: 'population',
	op: 'gt',
	valeur: 5000,
	bornes: null,
	classes: null,
	parametre: 'population.gt.5000',
	libelle: 'Population supérieure à 5 000 habitants',
	unite: 'habitants',
	source: 'demographie',
	plage: { min: 87, max: 325070 }
};
const INDICATEURS = {
	prix_maison: { nom: 'prix médian des maisons', unite: '€/m²', source: 'dvf' },
	population: { nom: 'population', unite: 'habitants', source: 'demographie' }
};
const TRI_PRIX = { indicateur: 'prix_maison', sens: 'asc', par_defaut: true, libelle: 'Trié par prix médian des maisons, ordre croissant' };

function commune(code: string, nom: string, prix: number, ventes: number, habitants: number) {
	return {
		code_insee: code,
		nom,
		departement: code.slice(0, 2),
		population: habitants,
		population_annee: 2022,
		valeurs: {
			prix_maison: { valeur: prix, effectif: ventes },
			population: { valeur: habitants, millesime: 2022 }
		}
	};
}

export const ANALYSE_MAQUETTE = {
	criteres: [
		{ indicateur: 'prix_maison', op: 'lt', parametre: 'prix_maison.lt.2500', libelle: prixMaison.libelle, par_defaut: false },
		{ indicateur: 'population', op: 'gt', parametre: 'population.gt.5000', libelle: population.libelle, par_defaut: false }
	],
	perimetre: { departements: [{ code: '44', nom: 'Loire-Atlantique' }], regions: [] },
	tri: null,
	limite: null,
	non_compris: [],
	propositions: [],
	ambiguites: [],
	hypotheses: [],
	renvoi_fiche: null,
	comprise: 'entier',
	requete: CRITERES_MAQUETTE
};

export const RESULTAT_MAQUETTE = {
	criteres: [prixMaison, population],
	indicateurs: INDICATEURS,
	tri: TRI_PRIX,
	resultats: [
		commune('44180', 'Vallons-de-l’Erdre', 1430, 22, 6625),
		commune('44067', 'Guémené-Penfao', 1458, 75, 5242),
		commune('44036', 'Châteaubriant', 1777, 120, 12231)
	],
	total: 3,
	page: 1,
	par_page: 50,
	has_next: false,
	perimetre: { communes: 207, departements: ['44'], departements_hors_couverture: [] },
	ecartees: 203,
	exclues: {
		total: 1,
		par_critere: { prix_maison: { insufficient_sample: 1 }, population: {} },
		hors_couverture: []
	},
	requete: CRITERES_MAQUETTE,
	fenetre_mediane_dvf: FENETRE
};

export const RESULTAT_VIDE = {
	...RESULTAT_MAQUETTE,
	criteres: [{ ...prixMaison, valeur: 800, parametre: 'prix_maison.lt.800', libelle: 'Prix médian des maisons inférieur à 800 €/m²' }],
	indicateurs: { prix_maison: INDICATEURS.prix_maison },
	resultats: [],
	total: 0,
	ecartees: 206,
	exclues: { total: 1, par_critere: { prix_maison: { insufficient_sample: 1 } }, hors_couverture: [] },
	requete: 'f=prix_maison.lt.800&dep=44'
};

export const RESULTAT_MOSELLE = {
	...RESULTAT_VIDE,
	criteres: [{ ...prixMaison, valeur: 2000, parametre: 'prix_maison.lt.2000', libelle: 'Prix médian des maisons inférieur à 2 000 €/m²', plage: null }],
	perimetre: { communes: 725, departements: ['57'], departements_hors_couverture: [] },
	ecartees: 0,
	exclues: {
		total: 725,
		par_critere: { prix_maison: { out_of_coverage: 725 } },
		hors_couverture: [{ indicateur: 'prix_maison', motif: 'source_sans_couverture', departements: ['57'], communes: 725 }]
	},
	requete: 'f=prix_maison.lt.2000&dep=57',
	fenetre_mediane_dvf: null
};

export const PHRASE_PARTIELLE = 'appart pas cher en vendée avec la fibre';
export const ANALYSE_PARTIELLE = {
	criteres: [],
	perimetre: { departements: [{ code: '85', nom: 'Vendée' }], regions: [] },
	tri: { indicateur: 'prix_appartement', sens: 'asc', par_defaut: false, libelle: 'Trié par prix médian des appartements, ordre croissant' },
	limite: null,
	non_compris: [
		{
			texte: 'part des immeubles raccordables à la fibre',
			raison: 'indicateur sans seuil : précisez une valeur (une valeur vous est proposée)'
		}
	],
	propositions: [
		{ libelle: 'Part des immeubles raccordables à la fibre d’au moins 90 %', parametre: 'f', valeur: 'fibre.gte.90' }
	],
	ambiguites: [],
	hypotheses: [],
	renvoi_fiche: null,
	comprise: 'partiel',
	requete: 'dep=85&tri=prix_appartement.asc'
};
export const RESULTAT_PARTIEL = {
	...RESULTAT_MAQUETTE,
	criteres: [],
	indicateurs: { prix_appartement: { nom: 'prix médian des appartements', unite: '€/m²', source: 'dvf' } },
	tri: { ...ANALYSE_PARTIELLE.tri },
	resultats: [
		{
			code_insee: '85092',
			nom: 'Fontenay-le-Comte',
			departement: '85',
			population: 13806,
			population_annee: 2022,
			valeurs: { prix_appartement: { valeur: 1296, effectif: 42 } }
		}
	],
	total: 1,
	perimetre: { communes: 255, departements: ['85'], departements_hors_couverture: [] },
	ecartees: 0,
	exclues: { total: 254, par_critere: { prix_appartement: { insufficient_sample: 23, not_reported: 231 } }, hors_couverture: [] },
	requete: 'dep=85&tri=prix_appartement.asc'
};

export const PHRASE_HORS = 'appartement T3 avec balcon à Nantes';
export const ANALYSE_HORS = {
	criteres: [],
	perimetre: { departements: [], regions: [] },
	tri: null,
	limite: null,
	non_compris: [
		{ texte: 't3', raison: 'critère d’un logement : nous décrivons des communes, pas des biens' },
		{ texte: 'balcon', raison: 'critère d’un logement : nous décrivons des communes, pas des biens' },
		{ texte: 'nantes', raison: 'commune nommée : sa fiche répond mieux qu’une recherche' }
	],
	propositions: [],
	ambiguites: [],
	hypotheses: [],
	renvoi_fiche: { code_insee: '44109', nom: 'Nantes', departement: '44', population: 325070 },
	comprise: 'rien',
	requete: ''
};

export const ok = (donnees: unknown) => ({ status: 200, body: { statut: 'ok', donnees } });

/** Query of `/v1/communes/recherche` as the synthetic source records it (repeated keys joined by `|`). */
export function requeteSource(criteres: string): Record<string, string> {
	const sp = new URLSearchParams(criteres);
	const record: Record<string, string> = {};
	for (const nom of new Set(sp.keys())) record[nom] = sp.getAll(nom).join('|');
	return record;
}

// Radius around a commune (plan 04.14-03).
export const PHRASE_RAYON = 'maisons à moins de 2 500 €/m² près de Nantes';
export const CRITERES_RAYON = 'f=prix_maison.lt.2500&rayon=44109.20';
const NANTES = { code_insee: '44109', nom: 'Nantes', departement: '44', km: 20 };
export const ANALYSE_RAYON = {
	...ANALYSE_MAQUETTE,
	criteres: [ANALYSE_MAQUETTE.criteres[0]],
	perimetre: { departements: [], regions: [] },
	rayon: { ...NANTES, par_defaut: true, parametre: '44109.20' },
	rayon_a_choisir: null,
	requete: CRITERES_RAYON
};
export const RESULTAT_RAYON = {
	...RESULTAT_MAQUETTE,
	criteres: [RESULTAT_MAQUETTE.criteres[0]],
	indicateurs: { prix_maison: RESULTAT_MAQUETTE.indicateurs.prix_maison },
	perimetre: { communes: 62, departements: ['44'], departements_hors_couverture: [], rayon: NANTES },
	requete: CRITERES_RAYON
};
export const PHRASE_RAYON_HOMONYME = 'communes près de Saint-Denis';
export const ANALYSE_RAYON_HOMONYME = {
	...ANALYSE_HORS,
	non_compris: [],
	ambiguites: [
		{
			texte: 'saint denis',
			choix: [
				{ code_insee: '97411', nom: 'Saint-Denis', departement: '974', population: 155634 },
				{ code_insee: '93066', nom: 'Saint-Denis', departement: '93', population: 149077 }
			]
		}
	],
	renvoi_fiche: null,
	rayon: null,
	rayon_a_choisir: { texte: 'saint denis', km: 20 },
	comprise: 'rien',
	requete: ''
};
