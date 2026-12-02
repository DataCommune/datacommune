// Search of communes by criteria (phase 4.14, plan 04, [VI-1] and [VI-2] taken as recommended until
// Ianis's review). Server-rendered, so the page works without JavaScript:
//   - `?q=<sentence>`: the sentence is read by the API (`/v1/communes/recherche/analyse`), then the page
//     redirects (303) to the URL of the criteria. The sentence never stays in the address bar; what the
//     criteria cannot carry (« Non compris », proposals, homonyms, defaults) is kept for one read in a
//     cookie of this page, dropped when the criteria change;
//   - the fields of the criteria panel (`c.*`, plan 04.14-11) are turned into criteria, then redirected likewise;
//   - criteria in the URL: one read of `/v1/communes/recherche`. Its 503 is an outage of the page
//     (never « Aucune commune »), its 422 names the refused parameter.
// Nothing is computed here (D-51): counts, states, excluded communes and ranges are the API's.
import { redirect } from '@sveltejs/kit';
import {
	analyserPhrase,
	lireIndicateurs,
	rechercherCommunes,
	type CatalogueIndicateurs,
	type ResultatRecherche
} from '#lib/api/recherche.ts';
import { ApiError } from '#lib/api/client.ts';
import { detailPanne, type DetailPanne } from '#lib/data/panne.ts';
import {
	COOKIE_LECTURE,
	criteresDepuisFacettes,
	decoderLecture,
	demandeUneRecherche,
	encoderLecture,
	hrefRecherche,
	lectureDeLAnalyse,
	parametresRecherche,
	refusDeRecherche,
	type LectureMemorisee
} from '#lib/data/recherche-criteres.ts';
import { fetchApiDeChargeur } from '#lib/server/api-route-fetch.ts';
import { markOutage } from '#lib/utils/etat-page.ts';
import type { PageServerLoad } from './$types';

// The (marketing) group is prerendered; a page read from its query string cannot be.
export const prerender = false;

const LONGUEUR_PHRASE = 200;
const DUREE_LECTURE_S = 120;

export type RecherchePageData = {
	/** Search parameters of the URL, as a query string (the page builds its links from it). */
	criteres: string;
	/** The reading of the sentence that led here, when the criteria are still the ones it gave. */
	lecture: LectureMemorisee | null;
	resultat: ResultatRecherche | null;
	/** The failed read, typed; null when it answered. */
	panne: DetailPanne | null;
	/** Parameter a 422 refused (`f`, `dep`…); null otherwise. */
	refus: string | null;
	/** The sentence could not be read (failed analysis): it is given back to the field once. */
	panneAnalyse: DetailPanne | null;
	/**
	 * The nineteen criteria, their themes and benchmarks (plan 04.14-11), read once per render; null when
	 * the catalogue could not be read: the search still works, the panel then says so.
	 */
	catalogue: CatalogueIndicateurs | null;
};

const retryAfterDe = (err: unknown): number | null => (err instanceof ApiError ? err.retryAfter : null);

export const load: PageServerLoad = async ({ url, cookies, setHeaders, request, platform, getClientAddress }): Promise<RecherchePageData> => {
	// The API is called with the direct fetch of the server loaders, which relays the access cookie alone:
	// the cookie of the reading (and any other) never leaves for the API.
	const fetch = fetchApiDeChargeur(request, platform, getClientAddress);
	// Results depend on the query string and the cookie of the reading: never cached, never indexed.
	setHeaders({ 'cache-control': 'no-store', 'x-robots-tag': 'noindex, follow' });
	const options = { path: '/recherche', httpOnly: true, sameSite: 'lax' as const, maxAge: DUREE_LECTURE_S };

	const q = url.searchParams.get('q');
	if (q !== null) {
		const phrase = q.trim().slice(0, LONGUEUR_PHRASE);
		if (!phrase) redirect(303, '/recherche');
		let lecture: LectureMemorisee;
		try {
			lecture = lectureDeLAnalyse(phrase, await analyserPhrase(phrase, fetch));
		} catch (err) {
			// The failure is said on the page of no criteria; the sentence goes back to the field.
			const panne = detailPanne(err);
			cookies.set(COOKIE_LECTURE, encoderLecture({ ...videLecture(phrase), panne }), options);
			redirect(303, '/recherche');
		}
		cookies.set(COOKIE_LECTURE, encoderLecture(lecture), options);
		redirect(303, hrefRecherche(new URLSearchParams(lecture.requete)));
	}

	const depuisFacettes = criteresDepuisFacettes(url.searchParams);
	if (depuisFacettes) redirect(303, hrefRecherche(depuisFacettes));

	const sp = parametresRecherche(url);
	const brut = cookies.get(COOKIE_LECTURE);
	if (brut !== undefined) cookies.delete(COOKIE_LECTURE, { path: '/recherche' });
	const lecture = decoderLecture(brut, sp);
	const panneAnalyse = lecture?.panne ?? null;
	// Read beside the search, never before it: its outage only removes the panel's benchmarks.
	const lectureCatalogue = lireIndicateurs(fetch).catch(() => null);
	const base = { criteres: sp.toString(), lecture, resultat: null, panne: null, refus: null, panneAnalyse };

	if (!demandeUneRecherche(sp)) return { ...base, catalogue: await lectureCatalogue };
	try {
		const [resultat, catalogue] = await Promise.all([rechercherCommunes(sp, fetch), lectureCatalogue]);
		return { ...base, resultat, catalogue };
	} catch (err) {
		const catalogue = await lectureCatalogue;
		const refus = refusDeRecherche(err);
		if (refus) return { ...base, refus, catalogue };
		markOutage(setHeaders, retryAfterDe(err));
		return { ...base, panne: detailPanne(err), catalogue };
	}
};

function videLecture(phrase: string): LectureMemorisee {
	return {
		phrase,
		requete: '',
		comprise: 'rien',
		non_compris: [],
		propositions: [],
		ambiguites: [],
		hypotheses: [],
		renvoi_fiche: null,
		par_defaut: []
	};
}
