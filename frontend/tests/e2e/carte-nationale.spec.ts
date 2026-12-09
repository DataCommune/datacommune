// Critical E2E tests for `/carte` (04.11-06..08): SSR/prerender isolation, 5 display states,
// loading != zero, outage & rate-limit recovery, contour tile failure recovery, France-wide
// legend counts (commune_plm excluded), click selection without scroll/focus theft, and no-JS view.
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

test.describe('carte nationale — affichage, états et pannes', () => {
	test('le HTML serveur de /carte sert la page SvelteKit sans aucune médiane de fixture', async ({ page }) => {
		const res = await page.request.get('/carte?couche=prix');
		expect(res.status()).toBe(200);
		expect(res.headers()['content-type']).toContain('text/html');
		const html = await res.text();
		expect(html).toContain('Carte des prix et des ventes');
		for (const mediane of ['2840', '2 840', '3250', '3 250', '3450', '3 450']) {
			expect(html).not.toContain(mediane);
		}
	});

	test('départements coloriés au zoom 6, 5 états au zoom 10 et légende France entière hors commune_plm', async ({
		page
	}) => {
		await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');

		await expect(page.locator('.carte-pastille')).toHaveText('Départements');
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();
		await expect(page.locator('path.lieu-hors').first()).toBeAttached();

		// Legend counts departments France-wide: 6 value + 2 hors_couverture (57, 67, 976 -> 3 hors).
		const legende = page.locator('aside.legende');
		await expect(legende).toContainText('France entière');
		await expect(legende).toContainText('hors couverture (livre foncier, Mayotte)');

		// Zoom 10 on Loire-Atlantique: goto #10/47.22/-1.52 loads commune level.
		await page.goto('/carte#10/47.22/-1.52');
		await expect(page.locator('.carte-pastille')).toHaveText(/Communes/);
		await expect(page.locator('path.lieu-classe-5').first()).toBeAttached();
		await expect(page.locator('path.lieu-insuffisant').first()).toBeAttached();
		await expect(page.locator('path.lieu-zero').first()).toBeAttached();
		await expect(page.locator('path.lieu-absent').first()).toBeAttached();

		// In our fixture at z10: 44109 (val), 44001 (val), 75101 (val), 97105 (val) => 4 value communes,
		// NEVER 5 (`commune_plm` 75056 is excluded from counts).
		const comptes = await legende.locator('ul.legende-classes .legende-compte').allInnerTexts();
		const totalAvecValeur = comptes.reduce((acc, s) => acc + Number(s.replace(/\s+/g, '')), 0);
		expect(totalAvecValeur).toBe(4);
	});

	test('chargement différent de zéro : .lieu-attente avant l’arrivée des valeurs', async ({ page }) => {
		const routes = await installerRoutesCarteNationale(page);
		const liberer = routes.bloquerValeurs();
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');

		const cheminAttente = page.locator('path.lieu-attente').first();
		await expect(cheminAttente).toBeAttached();
		const remplissage = await cheminAttente.evaluate((el) => getComputedStyle(el).fill);
		expect(remplissage).toBe('none');
		expect(remplissage).not.toBe('rgb(255, 255, 255)');

		liberer();
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();
		await expect(page.locator('path.lieu-attente')).toHaveCount(0);
	});

	test('panne des valeurs (503) : .lieu-panne, alerte et reprise sur « Recharger les valeurs »', async ({ page }) => {
		const routes = await installerRoutesCarteNationale(page);
		routes.repondreValeurs({ status: 503, body: { detail: 'Indisponible' } });
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');

		await expect(page.locator('path.lieu-panne').first()).toBeAttached();
		await expect(page.locator('path.lieu-classe-4')).toHaveCount(0);
		await expect(page.locator('.cercle-ventes')).toHaveCount(0);

		const alerte = page.locator('.carte-panne-boite[role="alert"]');
		await expect(alerte).toContainText(GABARITS['T-15']);
		const boutonRecharger = alerte.getByRole('button', { name: GABARITS['T-45'] });
		await expect(boutonRecharger).toBeVisible();

		routes.remettreDefauts();
		await boutonRecharger.click();
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();
		await expect(alerte).toHaveCount(0);
	});

	test('échec d’une tuile de contours : message T-43 et reprise par « Recharger les contours »', async ({ page }) => {
		const routes = await installerRoutesCarteNationale(page);
		routes.repondreContours({ status: 503, body: { detail: 'Tuiles indisponibles' } });
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');

		const statut = page.locator('.carte-statut-ligne');
		await expect(statut).toContainText(GABARITS['T-43']);
		const boutonContours = statut.getByRole('button', { name: GABARITS['T-44'] });
		await expect(boutonContours).toBeVisible();

		routes.remettreDefauts();
		await boutonContours.click();
		await expect(page.locator('path.lieu-classe-4').first()).toBeAttached();
	});

	test('limite de débit (429 + Retry-After) : message lisible dans la barre d’état', async ({ page }) => {
		const routes = await installerRoutesCarteNationale(page);
		routes.repondreValeurs({
			status: 429,
			headers: { 'Retry-After': '30' },
			body: { detail: 'Trop de requêtes' }
		});
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte');

		await expect(page.locator('.carte-statut-ligne')).toContainText(/30|patientez|limite|Trop de demandes/i);
	});

	test('toucher un lieu peint .lieu-choisi et remplit le panneau sans voler le focus ni défiler', async ({ page }) => {
		await installerRoutesCarteNationale(page);
		await page.setViewportSize({ width: 1280, height: 900 });
		await page.goto('/carte#10/47.22/-1.55');

		const pathNantes = page.locator('path[data-code="44109"]').first();
		await expect(pathNantes).toBeAttached();
		const scrollAvant = await page.evaluate(() => window.scrollY);
		await pathNantes.dispatchEvent('click');

		await expect(page.locator('path.lieu-choisi').first()).toBeAttached();
		await expect(page.locator('#carte-lieu-titre')).toHaveText('Nantes');
		await expect(page.locator('#carte-lieu-titre')).not.toBeFocused();
		const scrollApres = await page.evaluate(() => window.scrollY);
		expect(scrollApres).toBe(scrollAvant);
		await expect(page.locator('.lieu-panneau')).toContainText('3\u00a0450');
	});

	test('sans JavaScript : T-82 et liens vers /departements et /communes, sans cadre interactif', async ({
		browser
	}) => {
		const contexte = await browser.newContext({ javaScriptEnabled: false });
		try {
			const page = await contexte.newPage();
			await installLocalNetworkGuard(page);
			await page.goto('/carte');

			await expect(page.locator('.carte-sans-js')).toContainText(GABARITS['T-82']);
			await expect(page.locator('.carte-sans-js a[href="/departements"]')).toBeVisible();
			await expect(page.locator('.carte-sans-js a[href="/communes"]')).toBeVisible();
			await expect(page.locator('.carte-cadre')).toBeHidden();
			await expect(page.locator('aside.legende')).toHaveCount(0);
			await expectNoUnexpectedOffLocalRequest(page);
		} finally {
			await contexte.close();
		}
	});
});
