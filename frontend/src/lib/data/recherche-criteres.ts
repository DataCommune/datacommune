// The URL of the search by criteria (phase 4.14, CONTEXT § La forme, point 1). The address bar carries
// the criteria (`f=`, `dep=`…), never the sentence: the page reloads, is shared and reads without the
// analyser. Everything here only moves parameters between URLs; no value is computed (D-51).
import { ApiError } from '$lib/api/client';
import type { AnalysePhrase, CommuneNommee, NonCompris, Proposition } from '$lib/api/recherche';
import type { DetailPanne } from '$lib/data/panne';

/** Parameters of `GET /v1/communes/recherche`, the only ones the page forwards. */
export const PARAMETRES_RECHERCHE = ['f', 'dep', 'region', 'tri', 'page', 'par_page'] as const;
const PARAMETRES = new Set<string>(PARAMETRES_RECHERCHE);
// More parameters than the API accepts are refused there (6 criteria, 12 departements, 3 regions).
const MAX_PARAMETRES = 30;
const MAX_LONGUEUR = 64;

/** The search parameters of *url*, in their order, without anything else (sentence, channel). */
export function parametresRecherche(url: URL): URLSearchParams {
	const sp = new URLSearchParams();
	for (const [nom, valeur] of url.searchParams) {
		if (PARAMETRES.has(nom) && valeur.trim() && [...sp.keys()].length < MAX_PARAMETRES) {
			sp.append(nom, valeur.trim().slice(0, MAX_LONGUEUR));
		}
	}
	return sp;
}

/** Whether the URL asks for a search (a criterion, a scope or a sort). */
export function demandeUneRecherche(sp: URLSearchParams): boolean {
	return ['f', 'dep', 'region', 'tri'].some((nom) => sp.has(nom));
}

export function hrefRecherche(sp: URLSearchParams): string {
	const qs = sp.toString();
	return `/recherche${qs ? '?' + qs : ''}`;
}

// The two-argument `has` and `delete` of URLSearchParams are recent (Safari 17): the links are
// recomputed in the browser after hydration, so pairs are compared here.

/** Whether *sp* holds the pair *nom*=*valeur*. */
export function contientParametre(sp: URLSearchParams, nom: string, valeur: string): boolean {
	return sp.getAll(nom).includes(valeur);
}

/** A copy of *sp* without the page and without the pairs *garder* refuses. */
function copieSansPage(sp: URLSearchParams, garder: (nom: string, valeur: string) => boolean = () => true): URLSearchParams {
	const copie = new URLSearchParams();
	for (const [nom, valeur] of sp) if (nom !== 'page' && garder(nom, valeur)) copie.append(nom, valeur);
	return copie;
}

/** The URL without one parameter (a chip removed); back to the first page. */
export function sansParametre(sp: URLSearchParams, nom: string, valeur: string): string {
	return hrefRecherche(copieSansPage(sp, (n, v) => !(n === nom && v === valeur)));
}

/** The URL with one parameter more (a proposal added); back to the first page. */
export function avecParametre(sp: URLSearchParams, nom: string, valeur: string): string {
	const copie = copieSansPage(sp);
	if (!contientParametre(copie, nom, valeur)) copie.append(nom, valeur);
	return hrefRecherche(copie);
}

export function versPage(sp: URLSearchParams, page: number): string {
	const copie = copieSansPage(sp);
	if (page > 1) copie.set('page', String(page));
	return hrefRecherche(copie);
}

// --- « Ajouter un critère »: the fields of the facets, `c.<indicateur>.<op>`, `c.dep`, `c.tri` ---------

const COTE: Record<string, 'haut' | 'bas'> = { lt: 'haut', lte: 'haut', gt: 'bas', gte: 'bas' };

/** « 2 500 », « 9,5 » -> « 2500 », « 9.5 »; anything else is not a number and is dropped. */
function nombreSaisi(texte: string): string | null {
	const valeur = texte.replace(/[\s\u00a0\u202f]/g, '').replace(',', '.');
	return /^\d{1,9}(\.\d{1,4})?$/.test(valeur) ? valeur : null;
}

/**
 * The criteria of a submitted facet form, merged with the criteria it carried; null when the URL
 * holds no facet field. A facet replaces the criterion of the same indicator on the same side
 * (ceiling or floor); an empty facet removes it. `c.dep` empty keeps the scope, `tout` clears it.
 */
export function criteresDepuisFacettes(sp: URLSearchParams): URLSearchParams | null {
	const facettes = [...sp].filter(([nom]) => nom.startsWith('c.'));
	if (facettes.length === 0) return null;
	const remplaces = new Set<string>();
	const ajouts: string[] = [];
	let dep: string | null = null;
	let tri: string | null = null;
	for (const [nom, valeur] of facettes) {
		const [, cle, op] = nom.split('.');
		if (cle === 'dep') {
			dep = valeur.trim();
		} else if (cle === 'tri') {
			tri = valeur.trim();
		} else if (cle && op && COTE[op]) {
			remplaces.add(`${cle}:${COTE[op]}`);
			const nombre = nombreSaisi(valeur);
			if (nombre !== null) ajouts.push(`${cle}.${op}.${nombre}`);
		}
	}
	const sortie = new URLSearchParams();
	for (const critere of sp.getAll('f')) {
		const [cle, op] = critere.split('.');
		if (!(COTE[op] && remplaces.has(`${cle}:${COTE[op]}`))) sortie.append('f', critere);
	}
	for (const critere of ajouts) sortie.append('f', critere);
	if (dep === null || dep === '') {
		for (const nom of ['dep', 'region']) for (const v of sp.getAll(nom)) sortie.append(nom, v);
	} else if (dep !== 'tout') {
		sortie.append('dep', dep);
	}
	if (tri === null) {
		for (const v of sp.getAll('tri')) sortie.append('tri', v);
	} else if (tri !== '') {
		sortie.append('tri', tri);
	}
	return sortie;
}

/**
 * The parameter a 422 of the search refused (`f`, `dep`…), from the start of its detail; null for any
 * other failure. The server text itself is never rendered (`panne.ts`).
 */
export function refusDeRecherche(err: unknown): string | null {
	if (!(err instanceof ApiError) || err.status !== 422) return null;
	const nom = /^([a-z_]+) : /.exec(err.detail ?? '')?.[1];
	return nom && PARAMETRES.has(nom) ? nom : null;
}

// --- What the analyser read, kept across the redirect to the URL of the criteria ----------------------

/**
 * The reading of a sentence that the URL of the criteria cannot carry (« Non compris », proposals,
 * homonyms, defaults). Kept one read in a cookie of the page, never in a URL; dropped when the
 * criteria of the page are not the ones it was written for.
 */
export interface LectureMemorisee {
	phrase: string;
	requete: string;
	comprise: AnalysePhrase['comprise'];
	non_compris: NonCompris[];
	propositions: Proposition[];
	ambiguites: { texte: string; choix: CommuneNommee[] }[];
	hypotheses: string[];
	renvoi_fiche: CommuneNommee | null;
	/** `f` values read with a default (D-06), said « par défaut » on their chip. */
	par_defaut: string[];
	/** The sentence could not be read: the failure, typed; absent otherwise. */
	panne?: DetailPanne | null;
}

/** Region names by INSEE code, for the chips of the scope (static referential, as `DEPARTEMENTS`). */
export const REGIONS: Record<string, string> = {
	'01': 'Guadeloupe',
	'02': 'Martinique',
	'03': 'Guyane',
	'04': 'La Réunion',
	'06': 'Mayotte',
	'11': 'Île-de-France',
	'24': 'Centre-Val de Loire',
	'27': 'Bourgogne-Franche-Comté',
	'28': 'Normandie',
	'32': 'Hauts-de-France',
	'44': 'Grand Est',
	'52': 'Pays de la Loire',
	'53': 'Bretagne',
	'75': 'Nouvelle-Aquitaine',
	'76': 'Occitanie',
	'84': 'Auvergne-Rhône-Alpes',
	'93': "Provence-Alpes-Côte d'Azur",
	'94': 'Corse'
};

export const COOKIE_LECTURE = 'dc_recherche_lecture';
// A cookie holds about 4 KB; the reading is cut well under it.
const TAILLE_MAX = 3600;

export function lectureDeLAnalyse(phrase: string, analyse: AnalysePhrase): LectureMemorisee {
	return {
		phrase,
		requete: analyse.requete,
		comprise: analyse.comprise,
		non_compris: analyse.non_compris,
		propositions: analyse.propositions,
		ambiguites: analyse.ambiguites,
		hypotheses: analyse.hypotheses,
		renvoi_fiche: analyse.renvoi_fiche,
		par_defaut: analyse.criteres.filter((c) => c.par_defaut).map((c) => c.parametre)
	};
}

const court = (texte: string, n: number): string => (texte.length > n ? `${texte.slice(0, n - 1)}…` : texte);

export function encoderLecture(lecture: LectureMemorisee): string {
	const bornee: LectureMemorisee = {
		...lecture,
		phrase: court(lecture.phrase, 200),
		non_compris: lecture.non_compris.slice(0, 12).map((n) => ({ texte: court(n.texte, 60), raison: court(n.raison, 160) })),
		propositions: lecture.propositions.slice(0, 4),
		ambiguites: lecture.ambiguites.slice(0, 2).map((a) => ({ texte: court(a.texte, 60), choix: a.choix.slice(0, 6) })),
		hypotheses: lecture.hypotheses.slice(0, 3).map((h) => court(h, 200)),
		par_defaut: lecture.par_defaut.slice(0, 6)
	};
	let texte = JSON.stringify(bornee);
	while (encodeURIComponent(texte).length > TAILLE_MAX && bornee.non_compris.length > 0) {
		bornee.non_compris.pop();
		texte = JSON.stringify(bornee);
	}
	return texte;
}

/** The kept reading, when it was written for exactly these criteria; null otherwise. */
export function decoderLecture(texte: string | undefined, sp: URLSearchParams): LectureMemorisee | null {
	if (!texte) return null;
	let lecture: LectureMemorisee;
	try {
		lecture = JSON.parse(texte) as LectureMemorisee;
	} catch {
		return null;
	}
	if (typeof lecture !== 'object' || lecture === null || !Array.isArray(lecture.non_compris)) return null;
	const criteres = new URLSearchParams(sp);
	criteres.delete('page');
	return lecture.requete === criteres.toString() ? lecture : null;
}
