import { describe, it, expect, vi } from 'vitest';
import { ApiError } from './client';
import { analyserPhrase, lireIndicateurs, rechercherCommunes } from './recherche';
import {
	avecParametre,
	criteresDepuisFacettes,
	decoderLecture,
	encoderLecture,
	hrefRecherche,
	parametresRecherche,
	refusDeRecherche,
	sansParametre,
	type LectureMemorisee
} from '#lib/data/recherche-criteres.ts';
import { detailPanne } from '#lib/data/panne.ts';

// Plan 04.14-04, task 1: the client of the search and the pure helpers of the page. The real `api()`
// client runs; only the fetch it is handed is a double, so the URL is observed exactly as sent.

function fetchReturning(status: number, body: unknown, headers: Record<string, string> = {}) {
	return vi.fn(
		async (_input: RequestInfo | URL, _init?: RequestInit) =>
			new Response(JSON.stringify(body), {
				status,
				headers: { 'Content-Type': 'application/json', ...headers }
			})
	);
}

function requested(fetchImpl: ReturnType<typeof fetchReturning>): URL {
	expect(fetchImpl).toHaveBeenCalledTimes(1);
	return new URL(String(fetchImpl.mock.calls[0][0]), 'http://origin.invalid');
}

describe('client', () => {
	it('sends the sentence to the analysis route only', async () => {
		const fetchImpl = fetchReturning(200, { statut: 'ok', donnees: { requete: 'dep=44' } });
		await analyserPhrase('maisons en Loire-Atlantique', fetchImpl);

		const url = requested(fetchImpl);
		expect(url.pathname).toBe('/v1/communes/recherche/analyse');
		expect(url.searchParams.get('q')).toBe('maisons en Loire-Atlantique');
	});

	it('sends repeated criteria as they are, never the sentence', async () => {
		const fetchImpl = fetchReturning(200, { statut: 'ok', donnees: {} });
		const sp = new URLSearchParams('f=prix_maison.lt.2500&f=population.gt.5000&dep=44');
		await rechercherCommunes(sp, fetchImpl);

		const url = requested(fetchImpl);
		expect(url.pathname).toBe('/v1/communes/recherche');
		expect(url.searchParams.getAll('f')).toEqual(['prix_maison.lt.2500', 'population.gt.5000']);
		expect(url.searchParams.get('dep')).toBe('44');
		expect(url.searchParams.has('q')).toBe(false);
	});

	it('types a 503 as an outage, never as an empty answer', async () => {
		const fetchImpl = fetchReturning(
			503,
			{ title: 'Recherche temporairement indisponible', detail: 'Synthèse communale temporairement indisponible.' },
			{ 'Retry-After': '30' }
		);
		const echec = await rechercherCommunes(new URLSearchParams('f=prix_maison.lt.2000'), fetchImpl).catch((e) => e);

		expect(echec).toBeInstanceOf(ApiError);
		expect((echec as ApiError).status).toBe(503);
		expect((echec as ApiError).retryAfter).toBe(30);
		// A generic outage: no typed title, the page keeps its own outage words.
		expect(detailPanne(echec)).toEqual({ statut: 503, titre: null, message: null });
	});
});

describe('URL of the criteria', () => {
	it('keeps the search parameters only, never the sentence', () => {
		const url = new URL('http://site.invalid/recherche?q=maisons&f=prix_maison.lt.2000&src=mail&dep=44&tri=prix_maison.asc');
		const sp = parametresRecherche(url);

		expect(sp.toString()).toBe('f=prix_maison.lt.2000&dep=44&tri=prix_maison.asc');
		expect(hrefRecherche(sp)).toBe('/recherche?f=prix_maison.lt.2000&dep=44&tri=prix_maison.asc');
		expect(hrefRecherche(new URLSearchParams())).toBe('/recherche');
	});

	it('turns the fields of « Ajouter un critère » into criteria, the others kept', () => {
		const sp = new URLSearchParams(
			'f=zone_abc.in.A&f=prix_maison.lt.3000&c.prix_maison.lte=2500&c.population.gt=&c.fibre.gte=90&c.dep=85&c.tri='
		);
		const criteres = criteresDepuisFacettes(sp);

		expect(criteres?.toString()).toBe(
			'f=zone_abc.in.A&f=prix_maison.lte.2500&f=fibre.gte.90&dep=85'
		);
		expect(criteresDepuisFacettes(new URLSearchParams('f=prix_maison.lt.2000'))).toBeNull();
	});

	it('drops a facet value that is not a number rather than sending it', () => {
		const criteres = criteresDepuisFacettes(new URLSearchParams('c.prix_maison.lte=deux%20mille&c.population.gt=5%20000'));

		expect(criteres?.toString()).toBe('f=population.gt.5000');
	});

	it('names the refused parameter of a 422, never the server text', () => {
		const refus = new ApiError(422, 'f : indicateur « x » inconnu', false, 'Critère de recherche invalide');
		const autre = new ApiError(422, "valeur ; DROP", false, null);

		expect(refusDeRecherche(refus)).toBe('f');
		expect(refusDeRecherche(autre)).toBeNull();
		expect(refusDeRecherche(new ApiError(503, 'x'))).toBeNull();
	});
});

describe('reading kept across the redirect', () => {
	const lecture: LectureMemorisee = {
		phrase: 'appart pas cher en vendée avec la fibre',
		requete: 'dep=85&tri=prix_appartement.asc',
		comprise: 'partiel',
		non_compris: [{ texte: 'part des immeubles raccordables à la fibre', raison: 'indicateur sans seuil' }],
		propositions: [{ libelle: 'Fibre', parametre: 'f', valeur: 'fibre.gte.90' }],
		ambiguites: [],
		hypotheses: [],
		renvoi_fiche: null,
		par_defaut: []
	};

	it('is read back only for the criteria it was written for', () => {
		const texte = encoderLecture(lecture);

		expect(decoderLecture(texte, new URLSearchParams('dep=85&tri=prix_appartement.asc'))).toEqual(lecture);
		expect(decoderLecture(texte, new URLSearchParams('dep=44'))).toBeNull();
		expect(decoderLecture('{pas du json', new URLSearchParams())).toBeNull();
		expect(decoderLecture(undefined, new URLSearchParams())).toBeNull();
	});

	it('stays under the size of a cookie whatever the sentence', () => {
		const longue: LectureMemorisee = {
			...lecture,
			phrase: 'x'.repeat(200),
			non_compris: Array.from({ length: 80 }, (_, i) => ({ texte: `mot${i}`, raison: 'mot non reconnu' }))
		};

		expect(encodeURIComponent(encoderLecture(longue)).length).toBeLessThan(3800);
	});
});

describe('links of the chips, without the two-argument URLSearchParams methods', () => {
	it('removes one pair only and keeps the repeated others', () => {
		const sp = new URLSearchParams('f=prix_maison.lt.2500&f=population.gt.5000&dep=44&page=3');

		expect(sansParametre(sp, 'f', 'population.gt.5000')).toBe('/recherche?f=prix_maison.lt.2500&dep=44');
		expect(avecParametre(sp, 'f', 'fibre.gte.90')).toBe(
			'/recherche?f=prix_maison.lt.2500&f=population.gt.5000&dep=44&f=fibre.gte.90'
		);
		expect(avecParametre(sp, 'dep', '44')).toBe('/recherche?f=prix_maison.lt.2500&f=population.gt.5000&dep=44');
	});
});

describe('radius around a commune (plan 04.14-03)', () => {
	it('keeps the radius among the parameters of the search', () => {
		const url = new URL('http://site.invalid/recherche?rayon=33063.30&q=x&dep=33');

		expect(parametresRecherche(url).toString()).toBe('rayon=33063.30&dep=33');
		expect(sansParametre(new URLSearchParams('rayon=33063.30&dep=33'), 'rayon', '33063.30')).toBe(
			'/recherche?dep=33'
		);
	});

	it('changes the distance of the radius from its facet, and removes it when emptied', () => {
		const avant = 'f=prix_maison.lt.2000&rayon=33063.30';

		expect(criteresDepuisFacettes(new URLSearchParams(`${avant}&c.rayon=10`))?.toString()).toBe(
			'f=prix_maison.lt.2000&rayon=33063.10'
		);
		expect(criteresDepuisFacettes(new URLSearchParams(`${avant}&c.rayon=`))?.toString()).toBe(
			'f=prix_maison.lt.2000'
		);
		// Not a whole number of 1 to 50 km: the radius stays as it was, the API never sees it.
		expect(criteresDepuisFacettes(new URLSearchParams(`${avant}&c.rayon=80`))?.toString()).toBe(avant);
		expect(criteresDepuisFacettes(new URLSearchParams(`${avant}&c.tri=`))?.toString()).toBe(avant);
	});
});

describe('catalogue of the criteria (plan 04.14-11)', () => {
	const catalogue = {
		indicateurs: [
			{
				cle: 'prix_maison',
				theme: "Prix d'achat",
				libelle_court: 'Maisons',
				nom: 'prix médian des maisons',
				unite: '€/m²',
				operateurs: ['lt', 'lte', 'gt', 'gte', 'between'],
				classes: null,
				plage: { min: 100, max: 20000 },
				source: 'dvf',
				source_nom: 'Demandes de valeurs foncières (DVF)',
				source_producteur: 'DGFiP / Etalab',
				repere: { mediane: 1838, communes_servies: 20000, communes: 34900 }
			}
		],
		lecture_par_modele: false,
		reperes_disponibles: true
	};

	it('reads the catalogue from its route, with no parameter', async () => {
		const fetchImpl = fetchReturning(200, { statut: 'ok', donnees: catalogue });
		const lu = await lireIndicateurs(fetchImpl);

		expect(requested(fetchImpl).pathname).toBe('/v1/communes/recherche/indicateurs');
		expect(requested(fetchImpl).search).toBe('');
		expect(lu.indicateurs[0].repere?.mediane).toBe(1838);
		expect(lu.lecture_par_modele).toBe(false);
	});

	it('types the outage of the catalogue like any other read', async () => {
		const fetchImpl = fetchReturning(503, { detail: 'indisponible' }, { 'Retry-After': '30' });
		const echec = await lireIndicateurs(fetchImpl).catch((err: unknown) => err);

		expect(echec).toBeInstanceOf(ApiError);
		expect((echec as ApiError).status).toBe(503);
	});
});
