// The URL of the search by criteria (phase 4.14, CONTEXT § La forme, point 1). The address bar carries
// the criteria (`f=`, `dep=`…), never the sentence: the page reloads, is shared and reads without the
// analyser. Everything here only moves parameters between URLs; no value is computed (D-51).
import { ApiError } from '#lib/api/client.ts';
import type {
	AnalysePhrase,
	CatalogueIndicateurs,
	CommuneNommee,
	IndicateurCatalogue,
	NonCompris,
	Proposition
} from '#lib/api/recherche.ts';
import type { DetailPanne } from '#lib/data/panne.ts';

/** Parameters of `GET /v1/communes/recherche`, the only ones the page forwards. */
export const PARAMETRES_RECHERCHE = ['f', 'dep', 'region', 'rayon', 'tri', 'page', 'par_page'] as const;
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
	return ['f', 'dep', 'region', 'rayon', 'tri'].some((nom) => sp.has(nom));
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

// --- The fields of the criteria panel: `c.<cle>.sens|v|v2|in`, `c.<cle>.<op>`, `c.dep`, `c.rayon`, `c.tri` -

const COTE: Record<string, 'haut' | 'bas'> = { lt: 'haut', lte: 'haut', gt: 'bas', gte: 'bas' };

/**
 * « 2 500 », « 9,5 », « 2 500 €/m² » -> « 2500 », « 9.5 », « 2500 »: a unit typed after the number
 * is allowed (the field shows it as a suffix); anything else is not a number and is dropped.
 */
function nombreSaisi(texte: string): string | null {
	const morceaux = /^([\d\s\u00a0\u202f.,]*?)[\s\u00a0\u202f]*([€%a-zA-Z²/.\s\u00a0\u202f]*)$/.exec(texte.trim());
	if (!morceaux) return null;
	const valeur = morceaux[1].replace(/[\s\u00a0\u202f]/g, '').replace(',', '.');
	return /^\d{1,9}(\.\d{1,4})?$/.test(valeur) ? valeur : null;
}

const SENS = new Set(['lt', 'lte', 'gt', 'gte', 'between']);
const CLE = /^[a-z][a-z0-9_]*$/;

/**
 * One criterion field of the panel (plan 04.14-11): `c.<cle>.sens` (a radio: lt, lte, gt, gte,
 * between) with `c.<cle>.v`, and `c.<cle>.v2` for the upper bound of between. It replaces every
 * criterion of its indicator; an empty or unreadable value removes it.
 */
function critereDuChamp(sp: URLSearchParams, cle: string): string | null {
	const sens = sp.get(`c.${cle}.sens`) ?? '';
	const valeur = nombreSaisi(sp.get(`c.${cle}.v`) ?? '');
	if (!SENS.has(sens) || valeur === null) return null;
	if (sens !== 'between') return `${cle}.${sens}.${valeur}`;
	const haut = nombreSaisi(sp.get(`c.${cle}.v2`) ?? '');
	return haut === null ? null : `${cle}.between.${valeur}..${haut}`;
}

/**
 * The criteria of a submitted facet form, merged with the criteria it carried; null when the URL
 * holds no facet field. A facet `c.<cle>.<op>` replaces the criterion of the same indicator on the
 * same side (ceiling or floor); a field `c.<cle>.sens` replaces every criterion of its indicator;
 * the classes of `c.<cle>.in` (repeated, an empty one always sent) replace its list. An empty facet
 * removes its criterion. `c.dep` empty keeps the scope, `tout` clears it.
 */
export function criteresDepuisFacettes(sp: URLSearchParams): URLSearchParams | null {
	const facettes = [...sp].filter(([nom]) => nom.startsWith('c.'));
	if (facettes.length === 0) return null;
	const remplaces = new Set<string>();
	const remplacesTout = new Set<string>();
	const ajouts: string[] = [];
	const classes = new Map<string, string[]>();
	let dep: string | null = null;
	let rayonKm: string | null = null;
	let tri: string | null = null;
	for (const [nom, valeur] of facettes) {
		const [, cle, op] = nom.split('.');
		if (cle === 'rayon') {
			rayonKm = valeur.trim();
		} else if (cle === 'dep') {
			dep = valeur.trim();
		} else if (cle === 'tri') {
			tri = valeur.trim();
		} else if (!cle || !CLE.test(cle)) {
			continue;
		} else if (op === 'in') {
			const liste = classes.get(cle) ?? [];
			if (/^[A-Za-z0-9]{1,4}$/.test(valeur.trim()) && !liste.includes(valeur.trim())) liste.push(valeur.trim());
			classes.set(cle, liste);
		} else if (op === 'sens' && !remplacesTout.has(cle)) {
			remplacesTout.add(cle);
			const critere = critereDuChamp(sp, cle);
			if (critere) ajouts.push(critere);
		} else if (op && COTE[op]) {
			remplaces.add(`${cle}:${COTE[op]}`);
			const nombre = nombreSaisi(valeur);
			if (nombre !== null) ajouts.push(`${cle}.${op}.${nombre}`);
		}
	}
	for (const [cle, liste] of classes) {
		remplacesTout.add(cle);
		if (liste.length > 0) ajouts.push(`${cle}.in.${liste.join(',')}`);
	}
	const sortie = new URLSearchParams();
	for (const critere of sp.getAll('f')) {
		const [cle, op] = critere.split('.');
		if (remplacesTout.has(cle)) continue;
		if (!(COTE[op] && remplaces.has(`${cle}:${COTE[op]}`))) sortie.append('f', critere);
	}
	for (const critere of ajouts) sortie.append('f', critere);
	if (dep === null || dep === '') {
		for (const nom of ['dep', 'region']) for (const v of sp.getAll(nom)) sortie.append(nom, v);
	} else if (dep !== 'tout') {
		sortie.append('dep', dep);
	}
	// The facet only changes the distance of the radius: its commune comes from the sentence.
	const rayon = sp.get('rayon');
	if (rayon) {
		const [code] = rayon.split('.');
		if (rayonKm === null || !/^\d{1,2}$/.test(rayonKm) || Number(rayonKm) < 1 || Number(rayonKm) > 50) {
			if (rayonKm !== '') sortie.append('rayon', rayon);
		} else {
			sortie.append('rayon', `${code}.${Number(rayonKm)}`);
		}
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
	/** The radius was « près de X »: 20 km by default, said on its chip. */
	rayon_par_defaut?: boolean;
	/** A radius around a name several communes bear: its choices link to the radius. */
	rayon_a_choisir?: { texte: string; km: number } | null;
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
		par_defaut: analyse.criteres.filter((c) => c.par_defaut).map((c) => c.parametre),
		rayon_par_defaut: analyse.rayon?.par_defaut ?? false,
		rayon_a_choisir: analyse.rayon_a_choisir ?? null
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

// --- Panel of the criteria, variant A (plan 04.14-11) --------------------------------------------------
// Themes, labels, units, operators and benchmarks come from the catalogue of the API: only the grouping
// of the four essentials and the default direction of a new field are written here.

/** The essentials after « Où », in their order (Ianis's reading order: price, rent, DPE). */
export const ESSENTIELS: { libelle: string; theme?: string; cles?: string[] }[] = [
	{ libelle: 'Prix d’achat', theme: "Prix d'achat" },
	{ libelle: 'Loyer', theme: 'Loyers' },
	{ libelle: 'Énergie (DPE)', cles: ['dpe_median', 'passoires'] }
];

/** Direction a new field starts with when no criterion is set: the one people mostly mean. */
const SENS_NATUREL: Record<string, 'lte' | 'gte'> = {
	ventes: 'gte',
	fibre: 'gte',
	revenu_median: 'gte',
	population: 'gte',
	annee_construction: 'gte'
};

/** The indicators of the catalogue grouped by theme, themes in the order of the response. */
export function themesDuCatalogue(catalogue: CatalogueIndicateurs): { theme: string; indicateurs: IndicateurCatalogue[] }[] {
	const themes: { theme: string; indicateurs: IndicateurCatalogue[] }[] = [];
	for (const indicateur of catalogue.indicateurs) {
		const dernier = themes.at(-1);
		if (dernier?.theme === indicateur.theme) dernier.indicateurs.push(indicateur);
		else themes.push({ theme: indicateur.theme, indicateurs: [indicateur] });
	}
	return themes;
}

/** The indicators an essential opens. */
export function indicateursDeLEssentiel(
	catalogue: CatalogueIndicateurs,
	essentiel: (typeof ESSENTIELS)[number]
): IndicateurCatalogue[] {
	return catalogue.indicateurs.filter((i) =>
		essentiel.cles ? essentiel.cles.includes(i.cle) : i.theme === essentiel.theme
	);
}

export interface EtatCritere {
	/** `lt`, `lte`, `gt`, `gte` or `between`; the default direction when no criterion is set. */
	sens: string;
	valeur: string;
	valeur2: string;
	classes: string[];
	actif: boolean;
}

/** What the URL holds for one indicator, as its field shows it (a floor and a ceiling read as « entre »). */
export function etatDuCritere(criteres: URLSearchParams, cle: string): EtatCritere {
	let bas: [string, string] | null = null;
	let haut: [string, string] | null = null;
	for (const parametre of criteres.getAll('f')) {
		const [k, op, ...reste] = parametre.split('.');
		if (k !== cle) continue;
		const valeur = reste.join('.');
		if (op === 'in') return { sens: 'in', valeur: '', valeur2: '', classes: valeur.split(','), actif: true };
		if (op === 'between') {
			const [a, b] = valeur.split('..');
			return { sens: 'between', valeur: a ?? '', valeur2: b ?? '', classes: [], actif: true };
		}
		if (COTE[op] === 'bas') bas = [op, valeur];
		if (COTE[op] === 'haut') haut = [op, valeur];
	}
	if (bas && haut) return { sens: 'between', valeur: bas[1], valeur2: haut[1], classes: [], actif: true };
	const lu = haut ?? bas;
	if (lu) return { sens: lu[0], valeur: lu[1], valeur2: '', classes: [], actif: true };
	return { sens: SENS_NATUREL[cle] ?? 'lte', valeur: '', valeur2: '', classes: [], actif: false };
}

/** How many criteria of these indicators the URL holds (the count of an essential or a theme). */
export function criteresActifs(criteres: URLSearchParams, cles: string[]): number {
	return cles.filter((cle) => etatDuCritere(criteres, cle).actif).length;
}

/** The parameters a panel must carry unchanged: every one but the criteria of its own indicators. */
export function parametresAGarder(criteres: URLSearchParams, cles: string[]): [string, string][] {
	return [...criteres].filter(([nom, valeur]) => {
		if (nom === 'page') return false;
		if (nom !== 'f') return true;
		return !cles.includes(valeur.split('.')[0]);
	});
}
