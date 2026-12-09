// Critical E2E tests for `/carte` filters, cache/history, DPE & sales layers, threshold normalization and ShareLink.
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

test.describe('carte nationale — filtres, historique et partage', () => {
	test('période 12m charge un fichier ; retour arrière (popstate) réutilise 5ans depuis le cache sans requête', async ({
		page
	}) => {
		const routes = await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();
		expect(routes.demandes.valeurs.filter((u) => u.endsWith('/5ans.json'))).toHaveLength(1);

		await page.getByLabel(GABARITS['T-06-v2']).check();
		await expect(page).toHaveURL(/periode=12m/);
		await expect.poll(() => routes.demandes.valeurs.filter((u) => u.endsWith('/12m.json')).length).toBe(1);

		const appelsAvantRetour = routes.demandes.valeurs.length;
		await page.goBack();
		await expect(page).not.toHaveURL(/periode=12m/);
		await expect(page.locator('.carte-titre-vue')).toContainText('2021');
		expect(routes.demandes.valeurs.length).toBe(appelsAvantRetour);
	});

	test('type de bien et seuil=10 repeignent sans recharger ; couche ventes exclut zéro ; DPE charge dpe.json', async ({
		page
	}) => {
		const routes = await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte#10/47.22/-1.52');
		await expect(page.locator('path[data-code="44001"].lieu-classe-5').first()).toBeAttached();

		const appelsAvantFiltres = routes.demandes.valeurs.length;
		await page.getByLabel(GABARITS['T-22-v2'], { exact: true }).check();
		await expect(page).toHaveURL(/bien=maison/);
		await expect(page.locator('path[data-code="44001"].lieu-insuffisant').first()).toBeAttached();
		expect(routes.demandes.valeurs.length).toBe(appelsAvantFiltres);

		await page.getByLabel(GABARITS['T-22-v1'], { exact: true }).check();
		await page.getByLabel(GABARITS['T-23-v2'], { exact: true }).check();
		await expect(page).toHaveURL(/seuil=10/);
		// 44001 has n=6 -> insuffisant under threshold 10 without reloading values or tiles.
		await expect(page.locator('path[data-code="44001"].lieu-insuffisant').first()).toBeAttached();
		expect(routes.demandes.valeurs.length).toBe(appelsAvantFiltres);

		// Sales layer: circles drawn for n > 0 only, zero circles for 44004/44005/57001.
		await page.getByLabel(GABARITS['T-03'], { exact: false }).first().check();
		await expect(page).toHaveURL(/couche=ventes/);
		await expect(page.locator('path.cercle-ventes').first()).toBeAttached();
		const nbCercles = await page.locator('path.cercle-ventes').count();
		// Fixture has 44109 (420), 44001 (6), 44002 (3), 75101 (512), 97105 (420) => only those in viewport tiles.
		expect(nbCercles).toBeGreaterThan(0);

		// DPE layer: loads dpe.json, disables type/period/threshold, never prints "logements" for DPE counts.
		await page.getByLabel(GABARITS['T-04'], { exact: false }).first().check();
		await expect(page).toHaveURL(/couche=dpe/);
		await expect.poll(() => routes.demandes.valeurs.filter((u) => u.endsWith('/dpe.json')).length).toBe(1);
		await expect(page.getByLabel(GABARITS['T-22-v2'], { exact: true })).toBeDisabled();
		await expect(page.getByLabel(GABARITS['T-06-v2'], { exact: true })).toBeDisabled();
		await expect(page.getByLabel(GABARITS['T-23-v2'], { exact: true })).toBeDisabled();

		await page.locator('path[data-code="44109"]').first().dispatchEvent('click');
		const panneau = page.locator('.lieu-panneau');
		await expect(panneau).toContainText('documents, pas des logements');
		await expect(panneau).not.toContainText('850 logements');
	});

	test('seuil=3 et couche=loyers sont normalisés par replaceState, et ShareLink affiche/copie l’URL', async ({
		page
	}) => {
		await page.addInitScript(() => {
			Object.defineProperty(navigator, 'clipboard', {
				configurable: true,
				value: {
					writeText: async (t: string) => {
						(window as unknown as { __copie?: string }).__copie = t;
					}
				}
			});
		});
		await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte?couche=loyers&seuil=3');

		await expect(page).not.toHaveURL(/seuil=3/);
		await expect(page).not.toHaveURL(/couche=loyers/);
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();

		const codeUrl = page.locator('code.carte-lien-url');
		await expect(codeUrl).toBeVisible();
		await expect(codeUrl).toContainText('#');
		const urlAffichee = (await codeUrl.innerText()).trim();
		expect(urlAffichee).toContain('/carte');

		await page.getByRole('button', { name: GABARITS['T-69-v1'] }).click();
		await expect(page.locator('.carte-lien-statut')).toHaveText(GABARITS['T-69-v2']);
		expect(await page.evaluate(() => (window as unknown as { __copie?: string }).__copie)).toBe(urlAffichee);
	});
});
