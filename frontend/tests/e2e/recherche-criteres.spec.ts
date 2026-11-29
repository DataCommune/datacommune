import AxeBuilder from '@axe-core/playwright';
import { test, expect, type APIRequestContext, type Page } from '@playwright/test';
import { E2E_SOURCE_ORIGIN } from './fixtures/ports';
import { expectNoUnexpectedOffLocalRequest, installLocalNetworkGuard } from './fixtures/local-network';
import {
	ANALYSE_HORS,
	ANALYSE_MAQUETTE,
	ANALYSE_PARTIELLE,
	CRITERES_MAQUETTE,
	PHRASE_HORS,
	PHRASE_MAQUETTE,
	PHRASE_PARTIELLE,
	RESULTAT_MAQUETTE,
	RESULTAT_MOSELLE,
	RESULTAT_PARTIEL,
	RESULTAT_VIDE,
	ok,
	requeteSource
} from './fixtures/recherche';

// 04.14-04 — « Chercher des communes par critères », on the synthetic source under exact expectations
// (fail-closed journal checked after each test, no browser request off the loopback):
//   - without JavaScript: a sentence is read by the API, the page redirects to the URL of the criteria
//     (never the sentence), the chips are links, « Ajouter un critère » is a GET form;
//   - the four states of the mock-up: result, understood in part, no commune (with the extreme of the
//     scope), out of coverage (Moselle), outside the scope (a named commune sends to its fiche);
//   - an outage of the search is said as such, never as « Aucune commune »;
//   - keyboard: field, chips, « Ajouter un critère », first result; at 375 px no horizontal overflow and
//     44 px targets; axe WCAG 2.1 AA without violation.

const TAGS_WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] as const;

type Reply = { status: number; body: unknown };

function analyse(q: string, response: Reply) {
	return { method: 'GET', pathname: '/v1/communes/recherche/analyse', query: { q }, minCalls: 1, maxCalls: 1, responses: [response] };
}

function recherche(criteres: string, response: Reply, calls = 1) {
	return {
		method: 'GET',
		pathname: '/v1/communes/recherche',
		query: requeteSource(criteres),
		minCalls: calls,
		maxCalls: calls,
		responses: Array.from({ length: calls }, () => response)
	};
}

async function configure(request: APIRequestContext, expectations: unknown[]) {
	const res = await request.post(`${E2E_SOURCE_ORIGIN}/__configure`, { data: { reset: true, expectations } });
	expect(res.ok()).toBe(true);
}

async function expectSourceContractMet(request: APIRequestContext) {
	const res = await request.get(`${E2E_SOURCE_ORIGIN}/__requests`);
	expect(res.ok()).toBe(true);
	const audit = (await res.json()) as { violations: unknown[]; unmetExpectations: unknown[] };
	expect(audit.violations, JSON.stringify(audit.violations)).toEqual([]);
	expect(audit.unmetExpectations, JSON.stringify(audit.unmetExpectations)).toEqual([]);
}

const pastilles = (page: Page) => page.getByRole('list', { name: 'Critères compris' });
const tableau = (page: Page) => page.locator('main table');

async function chercher(page: Page, phrase: string) {
	await page.getByLabel('Votre recherche').fill(phrase);
	await page.locator('form.phrase').getByRole('button', { name: 'Chercher' }).click();
}

test.beforeEach(async ({ page }) => {
	await installLocalNetworkGuard(page);
});

test.afterEach(async ({ page, request }) => {
	await expectSourceContractMet(request);
	expectNoUnexpectedOffLocalRequest(page);
});

test.describe('Sans JavaScript', () => {
	test.use({ javaScriptEnabled: false, viewport: { width: 1440, height: 900 } });

	test('une phrase devient des critères dans l’URL, jamais la phrase', async ({ page, request }) => {
		await configure(request, [
			analyse(PHRASE_MAQUETTE, ok(ANALYSE_MAQUETTE)),
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE))
		]);

		await page.goto('/recherche');
		await chercher(page, PHRASE_MAQUETTE);

		await expect(page).toHaveURL(/\/recherche\?f=/);
		const url = new URL(page.url());
		expect(url.searchParams.has('q')).toBe(false);
		expect(url.searchParams.getAll('f')).toEqual(['prix_maison.lt.2500', 'population.gt.5000']);
		expect(url.searchParams.get('dep')).toBe('44');

		await expect(page.getByRole('heading', { level: 1, name: 'Chercher des communes par critères' })).toBeVisible();
		await expect(pastilles(page)).toContainText(/Prix médian des maisons inférieur à 2\s500\s€\/m²/);
		await expect(pastilles(page)).toContainText('Département : Loire-Atlantique (44)');
		await expect(pastilles(page)).toContainText('par défaut');
		// The sentence came back to the field from the reading kept across the redirect.
		await expect(page.getByLabel('Votre recherche')).toHaveValue(PHRASE_MAQUETTE);
		await expect(page.getByRole('status').filter({ hasText: 'répondent' })).toContainText(/3\scommunes/);
		await expect(page.getByRole('status').filter({ hasText: 'répondent' })).toContainText(/1\scommune exclue faute de valeur/);
		await expect(tableau(page).locator('caption')).toContainText('Communes trouvées');
		const ligne = tableau(page).locator('tr[data-code-insee="44180"]');
		await expect(ligne.getByRole('rowheader')).toHaveText('Vallons-de-l’Erdre');
		await expect(ligne).toContainText(/1\s430\s€\/m²/);
		await expect(ligne).toContainText(/22\sventes/);
		await expect(page.locator('main details.exclues')).toContainText('« Effectif insuffisant »');
		// The comparison is a JavaScript enhancement: no dead control in the served HTML.
		await expect(page.getByRole('button', { name: /Ajouter à la comparaison/ })).toHaveCount(0);
	});

	test('retirer une pastille est un lien vers l’URL sans ce critère', async ({ page, request }) => {
		await configure(request, [
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE)),
			recherche('f=prix_maison.lt.2500&dep=44', ok({ ...RESULTAT_MAQUETTE, criteres: [RESULTAT_MAQUETTE.criteres[0]], requete: 'f=prix_maison.lt.2500&dep=44' }))
		]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		await page.getByRole('link', { name: /Retirer : Population supérieure à 5\s000\shabitants/ }).click();

		await expect(page).toHaveURL(/\/recherche\?f=prix_maison\.lt\.2500&dep=44$/);
	});

	test('« Ajouter un critère » est un formulaire GET qui garde les autres critères', async ({ page, request }) => {
		await configure(request, [
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE)),
			recherche('f=population.gt.5000&f=prix_maison.lt.2000&dep=44', ok(RESULTAT_MAQUETTE))
		]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		await page.locator('details.ajout-critere summary').click();
		await page.getByLabel('Maisons : prix médian au m², au plus').fill('2 000');
		await page.getByRole('button', { name: 'Afficher' }).click();

		await expect(page).toHaveURL(/\/recherche\?f=population\.gt\.5000&f=prix_maison\.lt\.2000&dep=44$/);
	});

	test('compris en partie : « Non compris » nommé, proposition jamais appliquée', async ({ page, request }) => {
		await configure(request, [
			analyse(PHRASE_PARTIELLE, ok(ANALYSE_PARTIELLE)),
			recherche('dep=85&tri=prix_appartement.asc', ok(RESULTAT_PARTIEL))
		]);

		await page.goto(`/recherche?q=${encodeURIComponent(PHRASE_PARTIELLE)}`);

		await expect(page).toHaveURL(/\/recherche\?dep=85&tri=prix_appartement\.asc$/);
		const nonCompris = page.getByRole('region', { name: 'Non compris' });
		await expect(nonCompris).toContainText('part des immeubles raccordables à la fibre');
		await expect(nonCompris).toContainText('précisez une valeur');
		const ajout = page.getByRole('link', { name: /Ajouter : Part des immeubles raccordables à la fibre/ });
		await expect(ajout).toHaveAttribute('href', '/recherche?dep=85&tri=prix_appartement.asc&f=fibre.gte.90');
		await expect(page.locator('main details.exclues summary')).toContainText(/254\scommunes sans valeur/);
	});

	test('aucune commune : le repère du périmètre est dit', async ({ page, request }) => {
		await configure(request, [recherche('f=prix_maison.lt.800&dep=44', ok(RESULTAT_VIDE))]);

		await page.goto('/recherche?f=prix_maison.lt.800&dep=44');

		await expect(page.getByRole('status').filter({ hasText: 'Aucune commune' })).toBeVisible();
		await expect(page.locator('main')).toContainText(/le plus bas du périmètre est 843\s€\/m²/);
		await expect(page.getByRole('link', { name: /Retirer : Prix médian des maisons inférieur à 800/ }).first()).toBeVisible();
	});

	test('hors couverture : la Moselle est dite, pas une absence de ventes', async ({ page, request }) => {
		await configure(request, [recherche('f=prix_maison.lt.2000&dep=57', ok(RESULTAT_MOSELLE))]);

		await page.goto('/recherche?f=prix_maison.lt.2000&dep=57');

		await expect(page.locator('main details.exclues')).toContainText(/725\s+communes hors couverture \(Moselle\)/);
		await expect(page.locator('main details.exclues')).toContainText('ce n’est pas une absence de ventes');
	});

	test('hors périmètre : une commune nommée renvoie à sa fiche', async ({ page, request }) => {
		await configure(request, [analyse(PHRASE_HORS, ok(ANALYSE_HORS))]);

		await page.goto(`/recherche?q=${encodeURIComponent(PHRASE_HORS)}`);

		await expect(page).toHaveURL(/\/recherche$/);
		await expect(page.locator('main')).toContainText('Nous n’avons trouvé aucun critère de commune dans votre phrase.');
		await expect(page.getByRole('region', { name: 'Non compris' })).toContainText('nous décrivons des communes, pas des biens');
		await expect(page.getByRole('link', { name: 'Ouvrir la fiche de Nantes (44)' })).toHaveAttribute('href', '/commune/44109');
	});

	test('une panne de la recherche n’est jamais « Aucune commune »', async ({ page, request }) => {
		await configure(request, [
			recherche(CRITERES_MAQUETTE, {
				status: 503,
				body: { title: 'Recherche temporairement indisponible', status: 503, detail: 'Synthèse communale temporairement indisponible.' }
			})
		]);

		const reponse = await page.goto(`/recherche?${CRITERES_MAQUETTE}`);

		expect(reponse?.status()).toBe(503);
		await expect(page.getByRole('alert')).toContainText('La recherche est momentanément indisponible');
		await expect(page.locator('main')).not.toContainText('Aucune commune');
		await expect(tableau(page)).toHaveCount(0);
	});
});

test.describe('Avec JavaScript', () => {
	test('clavier seul : champ, pastilles, « Ajouter un critère », premier résultat', async ({ page, request }) => {
		await configure(request, [recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE))]);
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);

		await page.getByLabel('Votre recherche').focus();
		const vus: string[] = [];
		for (let i = 0; i < 25; i += 1) {
			await page.keyboard.press('Tab');
			const repere = await page.evaluate(() => {
				const el = document.activeElement;
				if (!el) return '';
				if (el.closest('ul[aria-label="Critères compris"]')) return 'pastille';
				if (el.matches('details.ajout-critere > summary')) return 'ajout';
				if (el.closest('table tbody')) return 'resultat';
				return '';
			});
			if (repere && vus.at(-1) !== repere) vus.push(repere);
			if (repere === 'resultat') break;
		}
		expect(vus).toEqual(['pastille', 'ajout', 'resultat']);
	});

	test('375 px : une carte par commune, aucun débordement, cibles de 44 px, axe sans violation', async ({ page, request }) => {
		await configure(request, [recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE))]);
		await page.setViewportSize({ width: 375, height: 812 });
		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);

		await expect(page.locator('main ul.cartes > li')).toHaveCount(3);
		await expect(tableau(page)).toBeHidden();
		const debordement = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
		expect(debordement).toBeLessThanOrEqual(0);
		for (const cible of await pastilles(page).getByRole('link').all()) {
			const boite = await cible.boundingBox();
			expect(boite?.height ?? 0).toBeGreaterThanOrEqual(44);
			expect(boite?.width ?? 0).toBeGreaterThanOrEqual(44);
		}
		const axe = await new AxeBuilder({ page }).withTags([...TAGS_WCAG]).include('main').analyze();
		expect(axe.violations, JSON.stringify(axe.violations, null, 2)).toEqual([]);
	});
});
