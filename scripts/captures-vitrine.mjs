// Screenshots of the public site for the repository README, and the repository share image.
//
//   cd frontend && node ../scripts/captures-vitrine.mjs [--base https://datacommune.fr]
//
// Run from frontend/: Playwright is resolved from the project's own node_modules, no new
// dependency. Headless Chromium, one isolated context per viewport, read-only visits.
// Only pages of aggregated data are captured (one commune, the commune comparator, the list of
// sources): never an address page, never an individual sale (D-09 of phase 4.13). The home page
// is left out on purpose: its hero shows a real address and the sales count of its parcel.
// Output: docs/images/<page>-<viewport>.png (each at most MAX_BYTES; a larger capture is
// redrawn narrower rather than run through an optimiser the project does not have), then
// docs/images/partage.png, 1280 x 640, rendered from docs/images/partage.html.
// Prints one `CAPTURE <file> <width>x<height> <bytes>` line per image, then `CAPTURES_OK <n>`.
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const require = createRequire(join(process.cwd(), 'package.json'));
const { chromium } = require('@playwright/test');

const here = dirname(fileURLToPath(import.meta.url));
const out = resolve(here, '..', 'docs', 'images');
const MAX_BYTES = 300 * 1024;

const baseArg = process.argv.indexOf('--base');
const base = (baseArg > 0 ? process.argv[baseArg + 1] : 'https://datacommune.fr').replace(/\/$/, '');

const pages = [
	{ name: 'commune', path: '/commune/44109' },
	{ name: 'comparer', path: '/comparer?communes=44109,85191' },
	{ name: 'sources', path: '/datasets' }
];
const viewports = [
	{ name: 'desktop', width: 1440, height: 900, isMobile: false },
	{ name: 'mobile', width: 375, height: 812, isMobile: true }
];

function pngSize(file) {
	const head = readFileSync(file).subarray(16, 24);
	return { width: head.readUInt32BE(0), height: head.readUInt32BE(4) };
}

function report(file) {
	const { width, height } = pngSize(file);
	console.log(`CAPTURE ${file} ${width}x${height} ${statSync(file).size}`);
}

// Refuse what is not essential if the site ever shows a consent banner (it shows none today).
async function refuseOptional(page) {
	const refuse = page.getByRole('button', { name: /tout refuser|refuser/i });
	if (await refuse.count()) await refuse.first().click();
}

async function settle(page) {
	await page.evaluate(() => document.fonts.ready);
	await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
	await page.waitForTimeout(800);
}

// Redraw a too-heavy PNG narrower, in the same browser, until it fits.
async function shrinkToFit(browser, file) {
	let scale = 1;
	while (statSync(file).size > MAX_BYTES && scale > 0.4) {
		scale -= 0.1;
		const { width, height } = pngSize(file);
		const w = Math.round(width * scale);
		const h = Math.round(height * scale);
		const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
		const page = await ctx.newPage();
		const data = readFileSync(file).toString('base64');
		await page.setContent(
			`<body style="margin:0"><img id="i" style="display:block;width:${w}px;height:${h}px" src="data:image/png;base64,${data}"></body>`
		);
		await page.locator('#i').evaluate((img) => img.decode());
		const shot = await page.screenshot({ clip: { x: 0, y: 0, width: w, height: h } });
		await ctx.close();
		// Always redraw from the original capture size, never from a redrawn one.
		writeFileSync(file, shot);
		if (statSync(file).size <= MAX_BYTES) break;
		writeFileSync(file, data, 'base64');
	}
	if (statSync(file).size > MAX_BYTES) throw new Error(`still over ${MAX_BYTES} bytes: ${file}`);
}

mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
let count = 0;
try {
	for (const vp of viewports) {
		const context = await browser.newContext({
			viewport: { width: vp.width, height: vp.height },
			deviceScaleFactor: 1,
			isMobile: vp.isMobile,
			hasTouch: vp.isMobile,
			locale: 'fr-FR',
			timezoneId: 'Europe/Paris',
			colorScheme: 'light',
			reducedMotion: 'reduce'
		});
		for (const p of pages) {
			const page = await context.newPage();
			const response = await page.goto(base + p.path, { waitUntil: 'load', timeout: 60000 });
			if (!response || !response.ok()) throw new Error(`${p.path}: HTTP ${response && response.status()}`);
			await refuseOptional(page);
			await settle(page);
			const file = join(out, `${p.name}-${vp.name}.png`);
			await page.screenshot({ path: file });
			await shrinkToFit(browser, file);
			report(file);
			count += 1;
			await page.close();
		}
		await context.close();
	}

	const share = await browser.newContext({ viewport: { width: 1280, height: 640 }, deviceScaleFactor: 1 });
	const page = await share.newPage();
	await page.goto(pathToFileURL(join(out, 'partage.html')).href, { waitUntil: 'load' });
	await settle(page);
	const file = join(out, 'partage.png');
	await page.screenshot({ path: file });
	await share.close();
	const { width, height } = pngSize(file);
	if (width !== 1280 || height !== 640) throw new Error(`partage.png is ${width}x${height}`);
	report(file);
	count += 1;
} finally {
	await browser.close();
}
console.log(`CAPTURES_OK ${count}`);
