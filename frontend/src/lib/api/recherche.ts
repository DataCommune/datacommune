import { api } from './client';

// Client of the search by criteria (phase 4.14). Types mirror app/recherche/schemas.py. The page
// computes nothing (D-51): counts, states, excluded communes, ranges and labels are the API's.

export type EtatAbsence =
	| 'out_of_coverage'
	| 'insufficient_sample'
	| 'not_available'
	| 'not_reported'
	| 'zero_denominator';

export interface Plage {
	min: number;
	max: number;
}

export interface CritereServi {
	indicateur: string;
	op: 'lt' | 'lte' | 'gt' | 'gte' | 'between' | 'in';
	valeur: number | null;
	bornes: number[] | null;
	classes: string[] | null;
	/** Canonical value of the `f` parameter. */
	parametre: string;
	/** The criterion said in French, by the API. */
	libelle: string;
	unite: string;
	source: string;
	/** Lowest and highest value served in the scope; null for a class or without any value. */
	plage: Plage | null;
}

export interface TriServi {
	indicateur: string;
	sens: 'asc' | 'desc';
	par_defaut: boolean;
	libelle: string;
}

export interface IndicateurServi {
	nom: string;
	unite: string;
	source: string;
}

export interface ValeurServie {
	valeur: number | string;
	/** Sales behind a DVF median. */
	effectif?: number;
	millesime?: number;
}

export interface CommuneTrouvee {
	code_insee: string;
	nom: string;
	departement: string;
	population: number | null;
	population_annee: number | null;
	valeurs: Record<string, ValeurServie>;
}

export interface HorsCouvertureRecherche {
	indicateur: string;
	motif: string;
	departements: string[];
	communes: number;
}

export interface ResultatRecherche {
	criteres: CritereServi[];
	indicateurs: Record<string, IndicateurServi>;
	tri: TriServi;
	resultats: CommuneTrouvee[];
	total: number;
	page: number;
	par_page: number;
	has_next: boolean;
	perimetre: {
		communes: number;
		departements: string[];
		departements_hors_couverture: string[];
		/** Radius of the scope ([VI-4]): its commune and its distance; null without one. */
		rayon?: RayonServi | null;
	};
	/** Communes with every value that do not meet a criterion. */
	ecartees: number;
	exclues: {
		total: number;
		par_critere: Record<string, Partial<Record<EtatAbsence, number>>>;
		hors_couverture: HorsCouvertureRecherche[];
	};
	requete: string;
	fenetre_mediane_dvf: string | null;
}

export interface RayonServi {
	code_insee: string;
	nom: string;
	departement: string;
	km: number;
}

export interface NonCompris {
	texte: string;
	raison: string;
}

export interface Proposition {
	libelle: string;
	/** Name of the search parameter to add (`f`, `dep`). */
	parametre: string;
	valeur: string;
}

export interface CommuneNommee {
	code_insee: string;
	nom: string;
	departement: string;
	population: number;
}

export interface CritereLu {
	indicateur: string;
	op: string;
	parametre: string;
	libelle: string;
	par_defaut: boolean;
}

export interface AnalysePhrase {
	criteres: CritereLu[];
	perimetre: { departements: { code: string; nom: string }[]; regions: { code: string; nom: string }[] };
	tri: TriServi | null;
	limite: number | null;
	non_compris: NonCompris[];
	propositions: Proposition[];
	ambiguites: { texte: string; choix: CommuneNommee[] }[];
	hypotheses: string[];
	renvoi_fiche: CommuneNommee | null;
	/** Distance around a commune, read; null otherwise. */
	rayon?: (RayonServi & { par_defaut: boolean; parametre: string }) | null;
	/** Distance around a name several communes bear: chosen among `ambiguites`, never applied. */
	rayon_a_choisir?: { texte: string; km: number } | null;
	comprise: 'entier' | 'partiel' | 'rien';
	/** Query string of the criteria; empty when nothing was understood. Never the sentence. */
	requete: string;
	/** Who read the sentence: the rules of the API, or a language model behind its checks (plan 04.14-09). */
	lecteur?: 'regles' | 'modele';
}

/** Benchmark of an indicator in the served scope; null where it is served nowhere, never a zero. */
export interface RepereServi {
	/** Median of the communes serving a value; null for a class (zone ABC, DPE). */
	mediane: number | null;
	communes_servies: number;
	communes: number;
}

/** One of the nineteen searchable indicators, as `GET /v1/communes/recherche/indicateurs` serves it. */
export interface IndicateurCatalogue {
	cle: string;
	/** Theme of the criteria panel (« Prix d'achat », « Loyers »…), in the order of the response. */
	theme: string;
	/** Short label of a field or a chip (« Maisons », « Fibre »). */
	libelle_court: string;
	/** Full name of the indicator, as the criteria labels say it. */
	nom: string;
	unite: string;
	operateurs: CritereServi['op'][];
	/** Closed vocabulary of a class indicator, from the first class to the last; null for a number. */
	classes: string[] | null;
	/** Plausible range of a value (contract of the fiche fields); null for a class. */
	plage: { min: number | null; max: number | null } | null;
	source: string;
	/** Name and producer of the source, said behind the info button. */
	source_nom: string;
	source_producteur: string;
	repere: RepereServi | null;
}

export interface CatalogueIndicateurs {
	indicateurs: IndicateurCatalogue[];
	/** A sentence may be read by a language model on this instance: said under the field before sending. */
	lecture_par_modele: boolean;
	/** False when the benchmarks could not be read (outage of the synthesis): every `repere` is null. */
	reperes_disponibles: boolean;
}

interface ReponseApi<T> {
	statut: string;
	donnees: T;
}

/** Reads a sentence into criteria (`GET /v1/communes/recherche/analyse`); reads no published data. */
export async function analyserPhrase(q: string, fetchImpl: typeof fetch = fetch): Promise<AnalysePhrase> {
	const sp = new URLSearchParams({ q });
	const res = await api<ReponseApi<AnalysePhrase>>(`/v1/communes/recherche/analyse?${sp}`, {}, fetchImpl);
	return res.donnees;
}

/** Runs whitelisted criteria (`GET /v1/communes/recherche`); *criteres* are the page's own parameters. */
export async function rechercherCommunes(
	criteres: URLSearchParams,
	fetchImpl: typeof fetch = fetch
): Promise<ResultatRecherche> {
	const qs = criteres.toString();
	const res = await api<ReponseApi<ResultatRecherche>>(
		`/v1/communes/recherche${qs ? '?' + qs : ''}`,
		{},
		fetchImpl
	);
	return res.donnees;
}

/** The searchable indicators, their themes and benchmarks (`GET /v1/communes/recherche/indicateurs`). */
export async function lireIndicateurs(fetchImpl: typeof fetch = fetch): Promise<CatalogueIndicateurs> {
	const res = await api<ReponseApi<CatalogueIndicateurs>>('/v1/communes/recherche/indicateurs', {}, fetchImpl);
	return res.donnees;
}
