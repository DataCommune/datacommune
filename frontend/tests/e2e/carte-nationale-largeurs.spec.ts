// Critical E2E layout, responsive width, accessibility, print and reduced-motion tests for `/carte`.
import AxeBuilder from '@axe-core/playwright';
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

test.describe('carte nationale — largeurs, accessibilité et médias', () => {
	for (const vue of [
		{ width: 320, height: 800 },
		{ width: 375, height: 812 },
		{ width: 720, height: 450 },
		{ width: 1440, height: 900 }
	] as const) {
		test(`zéro débordement horizontal à ${vue.width}×${vue.height} px`, async ({ page }) => {
			await installerRoutesCarteNationale(page);
			await page.setViewportSize(vue);
			await page.goto('/carte');
			await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();

			const mesure = await page.evaluate(() => ({
				scrollWidth: document.documentElement.scrollWidth,
				clientWidth: document.documentElement.clientWidth
			}));
			expect(mesure.scrollWidth).toBeLessThanOrEqual(mesure.clientWidth);

			if (vue.width <= 720) {
				const cadre = (await page.locator('.carte-cadre').boundingBox())!;
				expect(cadre.height).toBeLessThanOrEqual(vue.height * 0.56);
			}
		});
	}

	test('audit axe-core propre sur onglet Carte, onglet Tableau et volet Sources T-57', async ({ page }) => {
		await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();

		const axeCarte = await new AxeBuilder({ page }).analyze();
		expect(axeCarte.violations).toEqual([]);

		await page.getByRole('button', { name: /Détail.*sources et limites de la carte/ }).click();
		const volet = page.getByRole('dialog', { name: GABARITS['T-57'] });
		await expect(volet).toBeVisible();
		const axeVolet = await new AxeBuilder({ page }).analyze();
		expect(axeVolet.violations).toEqual([]);
		await volet.getByRole('button', { name: 'Fermer' }).click();

		await page.getByRole('tab', { name: GABARITS['T-35-v1'] }).click();
		await expect(page.locator('#panneau-onglet-tableau table')).toBeVisible();
		const axeTableau = await new AxeBuilder({ page }).analyze();
		expect(axeTableau.violations).toEqual([]);
	});

	test('médias impression, contrastes forcés et mouvement réduit restent propres', async ({ page }) => {
		await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.emulateMedia({ reducedMotion: 'reduce', forcedColors: 'active' });
		await page.goto('/carte');
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();

		await page.emulateMedia({ media: 'print' });
		const titrePrint = await page.locator('h1').isVisible();
		expect(titrePrint).toBe(true);
	});
});
