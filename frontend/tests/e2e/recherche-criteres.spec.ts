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
	ANALYSE_RAYON,
	ANALYSE_RAYON_HOMONYME,
	CRITERES_RAYON,
	PHRASE_RAYON,
	PHRASE_RAYON_HOMONYME,
	RESULTAT_RAYON,
	ok,
	requeteSource
} from './fixtures/recherche';
import { CATALOGUE, CATALOGUE_MODELE, CATALOGUE_SANS_REPERE } from './fixtures/catalogue-recherche.ts';

// 04.14-04 — « Chercher des communes par critères », on the synthetic source under exact expectations
// (fail-closed journal checked after each test, no browser request off the loopback):
//   - without JavaScript: a sentence is read by the API, the page redirects to the URL of the criteria
//     (never the sentence), the chips are links, the criteria panel is made of GET forms;
//   - the four states of the mock-up: result, understood in part, no commune (with the extreme of the
//     scope), out of coverage (Moselle), outside the scope (a named commune sends to its fiche);
//   - an outage of the search is said as such, never as « Aucune commune »;
//   - keyboard: field, chips, essentials, first result; at 375 px no horizontal overflow and
//     44 px targets; axe WCAG 2.1 AA without violation.
// 04.14-11 — the criteria panel of variant A, from the catalogue of the API (ambient on the source, or
// configured exactly): an essential and « Tous les critères » are GET forms without JavaScript, the drawer
// holds the focus with it and gives it back; a chip opens its field; DPE classes; a unit in every numeric
// field; examples one line each at 375 px; the mention of the reading by an AI only when served; an outage
// of the catalogue leaves the search.

const TAGS_WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] as const;

type Reply = { status: number; body: unknown };

function analyse(q: string, response: Reply) {
	return { method: 'GET', pathname: '/v1/communes/recherche/analyse', query: { q }, minCalls: 1, maxCalls: 1, responses: [response] };
}

function indicateurs(response: Reply) {
	return { method: 'GET', pathname: '/v1/communes/recherche/indicateurs', query: {}, minCalls: 1, maxCalls: 4, responses: [response] };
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

	test('un essentiel est un formulaire GET qui garde les autres critères', async ({ page, request }) => {
		await configure(request, [
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE)),
			recherche('f=population.gt.5000&f=prix_maison.lt.2000&dep=44', ok(RESULTAT_MAQUETTE))
		]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		const prix = page.getByRole('form', { name: 'Prix d’achat' });
		await page.locator('.affiner summary', { hasText: 'Prix d’achat' }).click();
		await expect(prix.locator('#e-critere-prix_maison-v')).toHaveValue('2500');
		await prix.getByLabel('Maisons, valeur, en euros par mètre carré', { exact: true }).fill('2 000 €');
		await prix.getByRole('button', { name: 'Appliquer' }).click();

		await expect(page).toHaveURL(/\/recherche\?f=population\.gt\.5000&f=prix_maison\.lt\.2000&dep=44$/);
	});

	test('« Tous les critères » est un lien vers la section complète, envoyée en GET', async ({ page, request }) => {
		const apres = 'f=prix_maison.lt.2500&f=loyer_appartement.lte.12&f=population.gt.5000&dep=44';
		await configure(request, [
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE)),
			recherche(apres, ok({ ...RESULTAT_MAQUETTE, requete: apres }))
		]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		await page.getByRole('link', { name: 'Tous les critères · 19' }).click();
		await expect(page).toHaveURL(/#tous-les-criteres$/);
		const section = page.locator('section#tous-les-criteres');
		await expect(section.locator('.champ')).toHaveCount(19);
		// Every numeric field shows its unit as a suffix and says it in its name.
		for (const indicateur of CATALOGUE.indicateurs.filter((i) => i.unite && !i.classes)) {
			const champ = section.locator(`#critere-${indicateur.cle}`);
			await expect(champ.locator('.valeur').first().locator('.unite')).toHaveText(indicateur.unite);
			await expect(champ.locator(`input[name="c.${indicateur.cle}.v"]`)).toHaveAttribute('aria-label', /, en /);
		}
		await expect(section.locator('#critere-prix_maison')).toContainText(/Médiane\s:\s1\s838\s€\/m²/);
		await expect(section.locator('#critere-fibre .repere')).toHaveCount(0);
		// Prix d'achat and Loyers are open; a theme with an active criterion is open too.
		await expect(section.locator('details.theme[open] > summary')).toHaveText([/^Où/, /^Prix d'achat/, /^Loyers/, /^Habitants/]);
		const loyer = section.getByLabel('Appartements, valeur, en euros par mètre carré et par mois');
		await loyer.fill('12');
		// Enter sends the form (its submit button is stuck at the bottom of the section).
		await loyer.press('Enter');

		await expect(page).toHaveURL(/\/recherche\?f=prix_maison\.lt\.2500&f=loyer_appartement\.lte\.12&f=population\.gt\.5000&dep=44$/);
	});

	test('les classes DPE cochées deviennent un critère', async ({ page, request }) => {
		const apres = 'f=prix_maison.lt.2500&f=population.gt.5000&f=dpe_median.in.A%2CB%2CC%2CD&dep=44';
		await configure(request, [
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE)),
			recherche(apres, ok({ ...RESULTAT_MAQUETTE, requete: apres }))
		]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		await page.locator('.affiner summary', { hasText: 'Énergie (DPE)' }).click();
		const dpe = page.getByRole('form', { name: 'Énergie (DPE)' });
		for (const classe of ['A', 'B', 'C', 'D']) await dpe.getByRole('checkbox', { name: classe, exact: true }).check();
		await dpe.getByRole('button', { name: 'Appliquer' }).click();

		await expect(page).toHaveURL(/f=dpe_median\.in\.A%2CB%2CC%2CD&dep=44$/);
	});

	test('sans repère servi, les champs restent, sans médiane', async ({ page, request }) => {
		await configure(request, [indicateurs(ok(CATALOGUE_SANS_REPERE)), recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE))]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		await expect(page.locator('section#tous-les-criteres .champ')).toHaveCount(19);
		await expect(page.locator('section#tous-les-criteres .repere')).toHaveCount(0);
	});

	test('une panne du catalogue laisse la recherche, et le dit', async ({ page, request }) => {
		await configure(request, [
			indicateurs({ status: 503, body: { detail: 'indisponible' } }),
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE))
		]);

		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		await expect(page.getByText('Les critères détaillés sont momentanément indisponibles')).toBeVisible();
		await expect(tableau(page).locator('caption')).toContainText('Communes trouvées');
		await expect(page.locator('.affiner')).toHaveCount(0);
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

test.describe('Rayon autour d’une commune, sans JavaScript', () => {
	test.use({ javaScriptEnabled: false, viewport: { width: 1440, height: 900 } });

	test('« près de Nantes » devient un rayon de 20 km dit « par défaut »', async ({ page, request }) => {
		await configure(request, [analyse(PHRASE_RAYON, ok(ANALYSE_RAYON)), recherche(CRITERES_RAYON, ok(RESULTAT_RAYON))]);

		await page.goto(`/recherche?q=${encodeURIComponent(PHRASE_RAYON)}`);

		await expect(page).toHaveURL(/\/recherche\?f=prix_maison\.lt\.2500&rayon=44109\.20$/);
		const rayon = pastilles(page).locator('li[data-rayon="44109.20"]');
		await expect(rayon).toContainText(/À moins de 20\skm de Nantes \(44\)/);
		await expect(rayon).toContainText('par défaut');
		await expect(rayon.getByRole('link', { name: /Retirer : À moins de 20\skm de Nantes/ })).toHaveAttribute(
			'href',
			'/recherche?f=prix_maison.lt.2500'
		);
	});

	test('un homonyme propose les rayons autour de chacune, sans rien appliquer', async ({ page, request }) => {
		await configure(request, [analyse(PHRASE_RAYON_HOMONYME, ok(ANALYSE_RAYON_HOMONYME))]);

		await page.goto(`/recherche?q=${encodeURIComponent(PHRASE_RAYON_HOMONYME)}`);

		await expect(page).toHaveURL(/\/recherche$/);
		const choix = page.getByRole('region', { name: 'Plusieurs communes portent ce nom' });
		await expect(choix).toContainText('autour de laquelle chercher, à moins de 20 km ?');
		await expect(choix.getByRole('link', { name: /Seine-Saint-Denis \(93\)/ })).toHaveAttribute(
			'href',
			'/recherche?rayon=93066.20'
		);
	});

	test('la facette change la distance du rayon', async ({ page, request }) => {
		await configure(request, [
			recherche(CRITERES_RAYON, ok(RESULTAT_RAYON)),
			recherche('f=prix_maison.lt.2500&rayon=44109.10', ok({ ...RESULTAT_RAYON, requete: 'f=prix_maison.lt.2500&rayon=44109.10' }))
		]);

		await page.goto(`/recherche?${CRITERES_RAYON}`);
		await page.locator('.affiner summary', { hasText: 'Où' }).click();
		const ou = page.getByRole('form', { name: 'Où' });
		await ou.getByLabel('Distance autour de Nantes, en km (1 à 50)').fill('10');
		await ou.getByRole('button', { name: 'Appliquer' }).click();

		await expect(page).toHaveURL(/\/recherche\?f=prix_maison\.lt\.2500&rayon=44109\.10$/);
	});
});

test.describe('Avec JavaScript', () => {
	test('clavier seul : champ, pastilles, essentiels, premier résultat', async ({ page, request }) => {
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
				if (el.closest('.affiner')) return 'essentiel';
				if (el.closest('table tbody')) return 'resultat';
				return '';
			});
			if (repere && vus.at(-1) !== repere) vus.push(repere);
			if (repere === 'resultat') break;
		}
		expect(vus).toEqual(['pastille', 'essentiel', 'resultat']);
	});

	test('« Tous les critères » s’ouvre en tiroir : focus dedans, Échap, focus rendu', async ({ page, request }) => {
		await configure(request, [recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE))]);
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);

		const lien = page.getByRole('link', { name: 'Tous les critères · 19' });
		await expect(page.locator('section#tous-les-criteres')).toHaveCount(0);
		await lien.click();
		const tiroir = page.getByRole('dialog', { name: 'Tous les critères' });
		await expect(tiroir).toBeVisible();
		expect(new URL(page.url()).hash).toBe('');
		await expect(tiroir.locator('.champ')).toHaveCount(19);
		await page.keyboard.press('Tab');
		expect(await page.evaluate(() => Boolean(document.activeElement?.closest('dialog[open]')))).toBe(true);
		await page.keyboard.press('Escape');
		await expect(tiroir).toBeHidden();
		await expect(lien).toBeFocused();
	});

	test('une pastille ouvre son champ prérempli, puis se retire', async ({ page, request }) => {
		const apres = 'f=prix_maison.lt.2000&f=population.gt.5000&dep=44';
		await configure(request, [
			recherche(CRITERES_MAQUETTE, ok(RESULTAT_MAQUETTE)),
			recherche(apres, ok({ ...RESULTAT_MAQUETTE, requete: apres })),
			recherche('f=prix_maison.lt.2000&dep=44', ok({ ...RESULTAT_MAQUETTE, requete: 'f=prix_maison.lt.2000&dep=44' }))
		]);
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto(`/recherche?${CRITERES_MAQUETTE}`);
		// Hydrated: the section of « Tous les critères » became the drawer.
		await expect(page.locator('section#tous-les-criteres')).toHaveCount(0);

		await pastilles(page).getByRole('link', { name: /Modifier : Prix médian des maisons/ }).click();
		const tiroir = page.getByRole('dialog', { name: 'Tous les critères' });
		const champ = tiroir.getByLabel('Maisons, valeur, en euros par mètre carré', { exact: true });
		await expect(champ).toBeFocused();
		await expect(champ).toHaveValue('2500');
		await expect(tiroir.locator('#critere-prix_maison').getByRole('radio', { name: 'au plus' })).toBeChecked();
		await champ.fill('2000');
		await tiroir.getByRole('button', { name: 'Voir les communes' }).click();
		await expect(page).toHaveURL(/\/recherche\?f=prix_maison\.lt\.2000&f=population\.gt\.5000&dep=44$/);

		await page.getByRole('link', { name: /Retirer : Population supérieure à 5\s000\shabitants/ }).click();
		await expect(page).toHaveURL(/\/recherche\?f=prix_maison\.lt\.2000&dep=44$/);
	});

	test('la lecture par une IA est dite sous le champ seulement quand l’instance l’active', async ({ page, request }) => {
		await configure(request, [indicateurs(ok(CATALOGUE_MODELE))]);
		await page.goto('/recherche');
		const mention = page.locator('form.phrase .mention-ia');
		await expect(mention).toContainText('lue par une IA (Anthropic)');
		await expect(mention.getByRole('link', { name: 'Ce que nous en faisons' })).toHaveAttribute(
			'href',
			'/confidentialite#recherche-langage-courant'
		);
		await expectSourceContractMet(request);

		await configure(request, [indicateurs(ok(CATALOGUE))]);
		await page.goto('/recherche');
		await expect(page.locator('form.phrase .mention-ia')).toHaveCount(0);
	});

	test('375 px : chaque exemple est une pastille d’une ligne, rien ne déborde', async ({ page, request }) => {
		await configure(request, [indicateurs(ok(CATALOGUE))]);
		await page.setViewportSize({ width: 375, height: 812 });
		await page.goto('/recherche');

		const exemples = page.locator('ul.exemples a');
		await expect(exemples).toHaveCount(3);
		for (const exemple of await exemples.all()) {
			const mesure = await exemple.evaluate((el) => {
				const hauteur = parseFloat(getComputedStyle(el).lineHeight) || 20;
				const texte = el.firstChild ? document.createRange() : null;
				if (texte && el.firstChild) texte.selectNodeContents(el);
				return {
					boites: el.getClientRects().length,
					lignes: texte ? texte.getClientRects().length : 0,
					deborde: el.scrollWidth > el.clientWidth + 1,
					hauteur
				};
			});
			expect(mesure.boites).toBe(1);
			expect(mesure.lignes).toBe(1);
			expect(mesure.deborde).toBe(false);
		}
		const debordement = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
		expect(debordement).toBeLessThanOrEqual(0);
		for (const cible of await page.locator('.affiner > details > summary, .affiner > a.tous, ul.exemples a').all()) {
			expect((await cible.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
		}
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
