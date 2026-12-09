// Critical E2E tests for `/carte` table, search, overseas jumps and high-zoom parcels (04.11-06..07).
import { test, expect } from '@playwright/test';
import { GABARITS } from '../../src/lib/data/carte-nationale';
import { installerRoutesCarteNationale } from './fixtures/carte-nationale';
import { expectNoUnexpectedOffLocalRequest, installLocalNetworkGuard } from './fixtures/local-network';

test.beforeEach(async ({ page }) => {
	await installLocalNetworkGuard(page);
});

test.afterEach(async ({ page }) => {
	await expectNoUnexpectedOffLocalRequest(page);
});

test.describe('carte nationale — tableau, recherche et zooms 14–19', () => {
	test('onglet Tableau : mêmes valeurs sans requête supplémentaire, tri, pagination à 50, orphelins et retour carte', async ({
		page
	}) => {
		const routes = await installerRoutesCarteNationale(page, { communesSuppl: 120 });
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte#10/47.22/-1.55');
		await expect(page.locator('path.lieu-classe-5').first()).toBeAttached();

		const appelsValeursAvant = routes.demandes.valeurs.length;
		await page.getByRole('tab', { name: GABARITS['T-35-v1'] }).click();
		const tableau = page.locator('#panneau-onglet-tableau table.carte-tableau');
		await expect(tableau).toBeVisible();
		expect(routes.demandes.valeurs.length).toBe(appelsValeursAvant);

		// 3 pages at 50 rows/page (125+ places in view).
		await expect(page.locator('#panneau-onglet-tableau tbody tr')).toHaveCount(50);
		const navPages = page.locator('#panneau-onglet-tableau nav');
		await navPages.getByRole('button', { name: 'Page suivante', exact: true }).click();
		await expect(page.locator('#panneau-onglet-tableau tbody tr')).toHaveCount(50);
		await expect(page.locator('#panneau-onglet-tableau tbody button.tableau-lieu').first()).toBeFocused();
		await navPages.getByRole('button', { name: 'Page suivante', exact: true }).click();
		expect(await page.locator('#panneau-onglet-tableau tbody tr').count()).toBeLessThan(50);
		expect(await page.locator('#panneau-onglet-tableau tbody tr').count()).toBeGreaterThanOrEqual(20);

		// Sort by lieu toggles ascending/descending.
		await page.getByRole('button', { name: GABARITS['T-71'] }).click();
		const premierNom = await page.locator('#panneau-onglet-tableau tbody tr').first().locator('td').first().innerText();
		await page.getByRole('button', { name: GABARITS['T-71'] }).click();
		const deuxiemeNom = await page.locator('#panneau-onglet-tableau tbody tr').first().locator('td').first().innerText();
		expect(deuxiemeNom).not.toBe(premierNom);

		// Orphans section T-75 is present.
		await expect(page.locator('#panneau-onglet-tableau')).toContainText('Valeurs sans contour sur la carte (5)');

		// Clicking a place row returns to Carte and focuses the place panel title.
		await page.locator('#panneau-onglet-tableau tbody tr button.tableau-lieu').first().click();
		await expect(page.locator('#panneau-onglet-carte')).toBeVisible();
		await expect(page.locator('#carte-lieu-titre')).toBeFocused();
		expect(page.url()).not.toContain('/commune/');
	});

	test('recherche CommuneSearch : commune à zoom 11 et département statique sans nouvelle requête', async ({
		page
	}) => {
		const routes = await installerRoutesCarteNationale(page, {
			recherches: {
				nantes: [
					{
						code_insee: '44109',
						nom: 'Nantes',
						code_postal: '44000',
						departement: '44',
						population: 320732,
						population_annee: 2022,
						population_source: 'demographie',
						hebergement: { etat: 'heberge', motif: null, departements: ['44'] },
						lat: 47.22,
						lon: -1.55
					}
				]
			}
		});
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();

		const champ = page.getByRole('combobox', { name: GABARITS['T-34'] });
		await champ.fill('Nantes');
		await page.getByRole('option', { name: /Nantes/ }).first().click();

		await expect(page.locator('#carte-lieu-titre')).toHaveText('Nantes');
		await expect(page.locator('.carte-pastille')).toHaveText(/Communes/);
		expect(page.url()).not.toContain('/commune/');

		await champ.fill('Loire-At');
		await page.getByRole('option', { name: /Loire-Atlantique/ }).first().click();
		await expect(page.locator('#carte-lieu-titre')).toHaveText('Loire-Atlantique');
	});

	test('boutons Outre-mer / Métropole : recentrage de la vue', async ({ page }) => {
		await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');
		await expect(page.locator('.carte-pastille')).toHaveText('Départements');

		await page.getByRole('button', { name: GABARITS['T-49-v1'] }).click();
		await expect(page).toHaveURL(/#[^/]+\/1[56]\.\d+\/-61\.\d+/);

		await page.getByRole('button', { name: GABARITS['T-49-v6'] }).click();
		await expect(page).toHaveURL(/#[^/]+\/4\d\.\d+\//);
	});

	test('zooms 14–15 réutilisent z13, zoom 16 affiche les parcelles sans appel ventes (V-RELAIS hors V1)', async ({
		page
	}) => {
		const routes = await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte#14/47.22/-1.55');

		await expect(page.locator('.carte-pastille')).toHaveText(GABARITS['T-47-v2']);
		expect(routes.demandes.contours.every((c) => /\/13\/\d+\/\d+\.json$/.test(c))).toBe(true);

		// Go to zoom 16: parcel layer renders without calling /carte/parcelles/.../ventes.
		await page.goto('/carte#16/47.2185/-1.5515');
		await expect(page.locator('.carte-pastille')).toHaveText(GABARITS['T-47-v3']);
		await expect(page.locator('path.parcel').first()).toBeAttached();
		expect(routes.demandes.parcelles.length).toBeGreaterThan(0);

		await page.locator('path.parcel').first().dispatchEvent('click');
		await expect(page.locator('.lieu-panneau')).toContainText(/4 ventes|Aucune vente/);
		expect(routes.demandes.ventes).toEqual([]);
	});
});
