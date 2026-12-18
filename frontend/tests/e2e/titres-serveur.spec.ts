// The <title> of the public pages as the server renders it, the HTML a search engine reads before any
// script runs (bug seen in production on 2026-11-12: /commune/44109 served `<title>DataCommune</title>`
// while its og:title said « Nantes — DataCommune », so every commune showed the same title in results).
//
// The cause was in Svelte's server renderer: a page holding a `bind:` on a child component is rendered in
// a settle loop on a copied renderer, whose path in the tree is wrong, so its <title> lost to the default of
// the root layout. Only the built server showed it: the dev server these specs run on, and the browser after
// hydration, had the right title. The built server is proven by scripts/served-titles.test.mjs and the cause
// is guarded at compile time by src/routes/titre-serveur.test.ts. These specs lock, on the server HTML (never
// `document.title`), the searchable title of a served commune fiche and one own <title> on every public page.
import { test, expect } from '@playwright/test';
import { configureSsrSource } from './fixtures/bien-ssr-source';
import { COMMUNE_FLAT_85047_WITH_DVF_WINDOW } from './fixtures/commune-indicators';
import { PAGES_PUBLIQUES } from './fixtures/pages-publiques';

const titres = (html: string) => [...html.matchAll(/<title>([^<]*)<\/title>/g)].map((m) => m[1]);

const NANTES = { ...COMMUNE_FLAT_85047_WITH_DVF_WINDOW, code_insee: '44109', nom_commune: 'Nantes', code_departement: '44', code_region: '52' };

test.describe('titres au rendu serveur', () => {
	test('home: the server title names the three topics before any search', async ({ request }) => {
		const response = await request.get('/');
		expect(response.status()).toBe(200);
		expect(titres(await response.text())).toEqual(['DataCommune — Prix au m², loyers et DPE par commune']);
	});

	test('a fiche without a dated median never promises a price', async ({ page }) => {
		const source = await configureSsrSource(page.request, [{
			method: 'GET', pathname: '/v1/commune', query: { code_insee: '44109' }, minCalls: 1, maxCalls: 1,
			responses: [{ status: 200, body: { statut: 'ok', donnees: [{ ...NANTES, fenetre_mediane_dvf: null }], meta: { source: [] } } }]
		}]);
		const response = await page.request.get('/commune/44109');
		expect(response.status()).toBe(200);
		expect(titres(await response.text())).toEqual(['Nantes (44) : loyers estimés et DPE — DataCommune']);
		await source.assert();
	});

	test('a local price and an area rent stay separate in the server HTML and structured data', async ({ page }) => {
		const flat = {
			code_insee: '44109', type_habitat: 'appartement', type_prediction: 'maille',
			annee: NANTES.annee_loyers, trimestre_reference: 3, charges_comprises: true, meuble: false,
			surface_reference_m2: 52, surface_piece_reference_m2: 22, id_zone: '1',
			loyer_m2: NANTES.loyer_m2_appartement, loyer_m2_bas: 7, loyer_m2_haut: 12,
			nb_observations_commune: 0, nb_observations_maille: 125, r2_ajuste: 0.8
		};
		const body = { statut: 'ok', donnees: [{ ...NANTES, loyers_appartement: flat }],
			meta: { source: [{ nom: 'Fixture', licence: 'Licence Ouverte 2.0' }] } };
		const source = await configureSsrSource(page.request, [{
			method: 'GET', pathname: '/v1/commune', query: { code_insee: '44109' }, minCalls: 1, maxCalls: 1,
			responses: [{ status: 200, body }]
		}]);
		const response = await page.request.get('/commune/44109');
		expect(response.status()).toBe(200);
		const html = await response.text();
		const [title] = titres(html);
		expect(title).toContain('prix au m², loyers estimés et DPE');
		expect(html).toContain(`property="og:title" content="${title}"`);
		expect(html).toContain(`name="twitter:title" content="${title}"`);
		const visible = html.split('data-faq-question="loyers"')[1].split('</details>')[0];
		expect(visible).toContain('aucune observation dans la commune');
		expect(visible).toContain('125 observations dans la zone');
		const schemas = [...html.matchAll(/<script type="application\/ld\+json">([^<]+)<\/script>/g)].map((m) => JSON.parse(m[1]));
		const faq = schemas.find((s) => s['@type'] === 'FAQPage');
		const rent = faq.mainEntity.find((q: { name: string }) => q.name.includes('loyers'));
		expect(visible).toContain(rent.acceptedAnswer.text);
		expect(schemas.find((s) => s['@type'] === 'Dataset').license).toBe('https://www.data.gouv.fr/pages/legal/licences/etalab-2.0');
		await source.assert();
	});

	test('/commune/44109 : le HTML serveur porte le titre de la commune, une seule fois', async ({ page }) => {
		const source = await configureSsrSource(page.request, [
			{
				method: 'GET',
				pathname: '/v1/commune',
				query: { code_insee: '44109' },
				minCalls: 1,
				maxCalls: 1,
				responses: [{ status: 200, body: { statut: 'ok', donnees: [NANTES], meta: { source: [] } } }]
			}
		]);
		const reponse = await page.request.get('/commune/44109');
		expect(reponse.status()).toBe(200);
		expect(titres(await reponse.text())).toEqual(['Nantes (44) : prix au m², loyers estimés et DPE — DataCommune']);
		await source.assert();
	});

	// Every public page: one <title> of its own in the server HTML, never the bare default of the layout.
	for (const publique of PAGES_PUBLIQUES.filter((p) => p.id !== 'introuvable')) {
		test(`${publique.id} : un seul <title>, propre à la page`, async ({ page }) => {
			await configureSsrSource(page.request, publique.source());
			const reponse = await page.request.get(publique.chemin);
			const lus = titres(await reponse.text());
			expect(lus, publique.chemin).toHaveLength(1);
			expect(lus[0], publique.chemin).not.toBe('DataCommune');
		});
	}
});
