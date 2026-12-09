// Synthetic national map fixtures for `/carte` E2E specs (04.11-06..08).
//
// No real identifying data (`AGENTS.md`), zero off-local calls: every polygon is an abstract box
// inside its territory, and `installerRoutesCarteNationale` intercepts `/carte/**` (and optionally
// `/v1/communes/search`) after `installLocalNetworkGuard`.
import type { Page, Route } from '@playwright/test';
import { deflateSync } from 'node:zlib';

export const GEN_FIXTURE = '3c9a7e21-5b4d-5f60-8a1b-2c3d4e5f6a7b';
export const VER_CONTOURS = '5f2b8c1e9d4a7036b1e2c3d4f5a6b7c8';

const COLONNES_PRIX = [
	'code',
	'niveau',
	'motif',
	'etat',
	'prix',
	'n',
	'etat_maison',
	'prix_maison',
	'n_maison',
	'etat_appartement',
	'prix_appartement',
	'n_appartement',
	'n_rattaches'
] as const;

const COLONNES_DPE = ['code', 'niveau', 'motif', 'etat', 'part_fg', 'n', 'n_rattaches'] as const;

const SOURCE_DVF = {
	nom: 'Demandes de valeurs foncières (DVF)',
	licence: 'Licence Ouverte 2.0',
	url: 'https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres-geolocalisees',
	producteur: 'DGFiP / Etalab'
};

const SOURCE_DPE = {
	nom: 'DPE des logements existants',
	licence: 'Licence Ouverte 2.0',
	url: 'https://data.ademe.fr/datasets/dpe-v2-logements-existants',
	producteur: 'ADEME'
};

const SOURCE_COG = {
	nom: 'Code officiel géographique, évènements sur les communes',
	licence: 'Licence Ouverte / Open Licence (Etalab)',
	url: 'https://www.insee.fr/fr/information/8740222',
	producteur: 'Insee'
};

const SOURCE_CONTOURS = {
	nom: 'Référentiel des communes, arrondissements et départements (tables geo_communes, geo_arrondissements et geo_departements)',
	licence: 'Non déclarée dans le dépôt (source hors du catalogue)',
	url: 'https://geo.api.gouv.fr',
	producteur: 'geo.api.gouv.fr pour les communes et arrondissements ; dépôt gregoiredavid/france-geojson pour les départements de métropole'
};

export interface GenerationFixtureOptions {
	generation?: string;
	version_contours?: string;
}

export function creerPointerFixture(options: GenerationFixtureOptions = {}) {
	return {
		statut: 'ok',
		donnees: {
			generation: options.generation ?? GEN_FIXTURE,
			generation_dvf: '0b6c3a52-6f2e-4c1d-9a55-3f1e2d4c5b6a',
			generation_dpe: '7d1f0e3c-2b4a-4e8f-8c6d-1a2b3c4d5e6f',
			publie_le_dvf: '2026-11-14T03:12:45Z',
			publie_le_dpe: '2026-11-13T02:05:10Z',
			version_contours: options.version_contours ?? VER_CONTOURS,
			periode_5ans: { debut: '2021-01-01', fin: '2025-12-31', annee_debut: 2021, annee_fin: 2025 },
			periode_12m: { debut: '2025-06-30', fin: '2026-06-30', annee_debut: null, annee_fin: null },
			periode_dpe: { debut: '2021-07-01', fin: '2026-11-10', annee_debut: null, annee_fin: null },
			seuils: { ventes: 5, dpe: 30 },
			sous_le_seuil: { periode_5ans: 2070, periode_12m: 12214 },
			rattachements: {
				millesime: 2026,
				generation: '5e4d3c2b-1a09-4f8e-9d7c-6b5a4f3e2d1c',
				publie_le: '2026-11-16T04:20:00Z',
				codes: 2,
				ventes_5ans: 9,
				ventes_12m: 1,
				dpe: 31,
				liste: [
					{ code_ancien: '44901', nom_ancien: 'Ancienne A', code_actuel: '44001', n_5ans: 6, n_12m: 1, n_dpe: 25 },
					{ code_ancien: '44902', nom_ancien: 'Ancienne B', code_actuel: '44002', n_5ans: 3, n_12m: 0, n_dpe: 6 }
				]
			},
			orphelins: [
				{ code: '13299', niveau: 'arrondissement', nom: null, motif: 'hors_referentiel' },
				{ code: '44995', niveau: 'commune', nom: 'Commune scindée', motif: 'scission_ou_retablissement' },
				{ code: '44996', niveau: 'commune', nom: null, motif: 'passage_non_charge' },
				{ code: '44998', niveau: 'commune', nom: null, motif: 'sans_passage' },
				{ code: '44999', niveau: 'commune', nom: 'Commune fusionnée', motif: 'hors_referentiel' }
			],
			contours_sans_valeur: { departement: 0, commune: 25, arrondissement: 0 }
		},
		meta: { source: [SOURCE_DVF, SOURCE_DPE, SOURCE_COG], resolution: null }
	};
}

interface BoiteGeo {
	code: string;
	niveau: 'departement' | 'commune' | 'arrondissement';
	nom: string;
	ouest: number;
	sud: number;
	est: number;
	nord: number;
}

const DEPARTEMENTS_GEO: BoiteGeo[] = [
	{ code: '44', niveau: 'departement', nom: 'Loire-Atlantique', ouest: -2.2, sud: 46.9, est: -1.1, nord: 47.6 },
	{ code: '35', niveau: 'departement', nom: 'Ille-et-Vilaine', ouest: -2.2, sud: 47.6, est: -1.1, nord: 48.4 },
	{ code: '29', niveau: 'departement', nom: 'Finistère', ouest: -4.7, sud: 47.8, est: -3.5, nord: 48.6 },
	{ code: '57', niveau: 'departement', nom: 'Moselle', ouest: 5.8, sud: 48.6, est: 7.5, nord: 49.5 },
	{ code: '67', niveau: 'departement', nom: 'Bas-Rhin', ouest: 7.1, sud: 48.1, est: 8.1, nord: 49.0 },
	{ code: '75', niveau: 'departement', nom: 'Paris', ouest: 2.25, sud: 48.81, est: 2.42, nord: 48.91 },
	{ code: '971', niveau: 'departement', nom: 'Guadeloupe', ouest: -61.85, sud: 15.8, est: -61.0, nord: 16.55 },
	{ code: '976', niveau: 'departement', nom: 'Mayotte', ouest: 45.0, sud: -13.0, est: 45.3, nord: -12.6 }
];

const COMMUNES_BASE: BoiteGeo[] = [
	// Core 5 states + PLM arrondissement + Alsace/Mayotte visible in zoom 10..13 tiles.
	{ code: '44109', niveau: 'commune', nom: 'Nantes', ouest: -1.62, sud: 47.18, est: -1.48, nord: 47.28 },
	{ code: '44001', niveau: 'commune', nom: 'Commune A', ouest: -1.6, sud: 47.2, est: -1.55, nord: 47.25 },
	{ code: '44002', niveau: 'commune', nom: 'Commune B', ouest: -1.55, sud: 47.2, est: -1.5, nord: 47.25 },
	{ code: '44004', niveau: 'commune', nom: 'Commune Zéro', ouest: -1.5, sud: 47.2, est: -1.45, nord: 47.25 },
	{ code: '44005', niveau: 'commune', nom: 'Commune Absente', ouest: -1.45, sud: 47.2, est: -1.4, nord: 47.25 },
	{ code: '57001', niveau: 'commune', nom: 'Commune Alsace', ouest: 6.1, sud: 49.05, est: 6.2, nord: 49.15 },
	{ code: '75101', niveau: 'arrondissement', nom: 'Paris 1er Arrondissement', ouest: 2.32, sud: 48.855, est: 2.35, nord: 48.87 },
	{ code: '97105', niveau: 'commune', nom: 'Basse-Terre', ouest: -61.75, sud: 15.98, est: -61.7, nord: 16.02 },
	{ code: '97601', niveau: 'commune', nom: 'Mamoudzou', ouest: 45.15, sud: -12.82, est: 45.24, nord: -12.75 }
];

function boitesCommunesSuppl(compte: number): BoiteGeo[] {
	const out: BoiteGeo[] = [];
	for (let i = 0; i < compte; i++) {
		const col = i % 15;
		const row = Math.floor(i / 15);
		const ouest = -1.62 + col * 0.015;
		const sud = 47.14 + row * 0.012;
		out.push({
			code: String(44800 + i + 1),
			niveau: 'commune',
			nom: `Synthétique ${String(i + 1).padStart(3, '0')}`,
			ouest,
			sud,
			est: ouest + 0.012,
			nord: sud + 0.01
		});
	}
	return out;
}

function creerEntiteContour(b: BoiteGeo) {
	return {
		type: 'Feature',
		id: b.code,
		geometry: {
			type: 'MultiPolygon',
			coordinates: [
				[
					[
						[b.ouest, b.sud],
						[b.est, b.sud],
						[b.est, b.nord],
						[b.ouest, b.nord],
						[b.ouest, b.sud]
					]
				]
			]
		},
		properties: {
			code: b.code,
			niveau: b.niveau,
			nom: b.nom,
			point: [(b.ouest + b.est) / 2, (b.sud + b.nord) / 2]
		}
	};
}

function empriseTuile(z: number, x: number, y: number) {
	const n = 2 ** z;
	const ouest = (x / n) * 360 - 180;
	const est = ((x + 1) / n) * 360 - 180;
	const lat = (py: number) => {
		const rad = Math.PI - (2 * Math.PI * py) / n;
		return (180 / Math.PI) * Math.atan(0.5 * (Math.exp(rad) - Math.exp(-rad)));
	};
	return { ouest, sud: lat(y + 1), est, nord: lat(y) };
}

function touche(a: { ouest: number; sud: number; est: number; nord: number }, b: BoiteGeo): boolean {
	return a.ouest <= b.est && a.est >= b.ouest && a.sud <= b.nord && a.nord >= b.sud;
}

export function creerValeursFixture(periode: '5ans' | '12m' | 'dpe', communesSuppl = 0, generation = GEN_FIXTURE) {
	if (periode === 'dpe') {
		const lignes: unknown[][] = [
			['44', 'departement', null, 'valeur', 14.2, 120000, 31],
			['35', 'departement', null, 'valeur', 16.5, 95000, 0],
			['29', 'departement', null, 'valeur', 19.0, 82000, 0],
			['57', 'departement', null, 'valeur', 15.0, 60000, 0],
			['67', 'departement', null, 'valeur', 13.8, 70000, 0],
			['75', 'departement', null, 'valeur', 22.1, 210000, 0],
			['971', 'departement', null, 'valeur', 4.5, 9000, 0],
			['976', 'departement', null, 'valeur', 3.2, 1200, 0],
			['44109', 'commune', null, 'valeur', 18.4, 850, 0],
			['44001', 'commune', null, 'insuffisant', null, 18, 25],
			['44002', 'commune', null, 'zero', null, 0, 6],
			['44004', 'commune', null, 'zero', null, 0, 0],
			['57001', 'commune', null, 'valeur', 12.1, 310, 0],
			['75056', 'commune_plm', null, 'valeur', 22.1, 210000, 0],
			['75101', 'arrondissement', null, 'valeur', 24.5, 1400, 0],
			['97105', 'commune', null, 'valeur', 4.5, 220, 0],
			['97601', 'commune', null, 'insuffisant', null, 12, 0]
		];
		for (let i = 0; i < communesSuppl; i++) {
			lignes.push([String(44800 + i + 1), 'commune', null, 'valeur', 10 + (i % 35), 40 + i, 0]);
		}
		return {
			statut: 'ok',
			donnees: {
				generation,
				periode: 'dpe',
				bornes: { debut: '2021-07-01', fin: '2026-11-10', annee_debut: null, annee_fin: null },
				seuil: 30,
				colonnes: [...COLONNES_DPE],
				lignes
			},
			meta: { source: [SOURCE_DPE, SOURCE_COG], resolution: null }
		};
	}

	const est12m = periode === '12m';
	const facteurPrix = est12m ? 1.05 : 1;
	const lignes: unknown[][] = [
		[
			'44',
			'departement',
			null,
			'valeur',
			Math.round(2840 * facteurPrix),
			est12m ? 11200 : 61234,
			'valeur',
			Math.round(2650 * facteurPrix),
			est12m ? 6200 : 35210,
			'valeur',
			Math.round(3120 * facteurPrix),
			est12m ? 5000 : 26024,
			est12m ? 1 : 2
		],
		[
			'35',
			'departement',
			null,
			'valeur',
			Math.round(3200 * facteurPrix),
			est12m ? 9800 : 52000,
			'valeur',
			Math.round(2900 * facteurPrix),
			est12m ? 5100 : 29000,
			'valeur',
			Math.round(3600 * facteurPrix),
			est12m ? 4700 : 23000,
			0
		],
		[
			'29',
			'departement',
			null,
			'valeur',
			Math.round(2200 * facteurPrix),
			est12m ? 7500 : 41000,
			'valeur',
			Math.round(2150 * facteurPrix),
			est12m ? 5800 : 32000,
			'valeur',
			Math.round(2400 * facteurPrix),
			est12m ? 1700 : 9000,
			0
		],
		['57', 'departement', 'livre_foncier', 'hors_couverture', null, null, 'hors_couverture', null, null, 'hors_couverture', null, null, null],
		['67', 'departement', 'livre_foncier', 'hors_couverture', null, null, 'hors_couverture', null, null, 'hors_couverture', null, null, null],
		[
			'75',
			'departement',
			null,
			'valeur',
			Math.round(9681 * facteurPrix),
			est12m ? 5900 : 29686,
			'valeur',
			11200,
			412,
			'valeur',
			Math.round(9650 * facteurPrix),
			est12m ? 5800 : 29274,
			0
		],
		[
			'971',
			'departement',
			null,
			'valeur',
			Math.round(2350 * facteurPrix),
			est12m ? 800 : 4200,
			'valeur',
			2250,
			2600,
			'valeur',
			2500,
			1600,
			0
		],
		['976', 'departement', 'mayotte', 'hors_couverture', null, null, 'hors_couverture', null, null, 'hors_couverture', null, null, null],
		[
			'44109',
			'commune',
			null,
			'valeur',
			Math.round(3450 * facteurPrix),
			est12m ? 85 : 420,
			'valeur',
			Math.round(3200 * facteurPrix),
			est12m ? 25 : 120,
			'valeur',
			Math.round(3600 * facteurPrix),
			est12m ? 60 : 300,
			0
		],
		[
			'44001',
			'commune',
			null,
			est12m ? 'insuffisant' : 'valeur',
			est12m ? null : 3250,
			est12m ? 2 : 6,
			'insuffisant',
			null,
			2,
			'insuffisant',
			null,
			4,
			est12m ? 1 : 2
		],
		['44002', 'commune', null, 'insuffisant', null, 3, 'insuffisant', null, 3, 'zero', null, 0, 0],
		['44004', 'commune', null, 'zero', null, 0, 'zero', null, 0, 'zero', null, 0, 0],
		['57001', 'commune', 'livre_foncier', 'hors_couverture', null, null, 'hors_couverture', null, null, 'hors_couverture', null, null, null],
		[
			'75056',
			'commune_plm',
			null,
			'valeur',
			Math.round(9681 * facteurPrix),
			est12m ? 5900 : 29686,
			'valeur',
			11200,
			412,
			'valeur',
			Math.round(9650 * facteurPrix),
			est12m ? 5800 : 29274,
			0
		],
		[
			'75101',
			'arrondissement',
			null,
			'valeur',
			Math.round(12500 * facteurPrix),
			est12m ? 105 : 512,
			'insuffisant',
			null,
			1,
			'valeur',
			12480,
			511,
			0
		],
		['97105', 'commune', null, 'valeur', 2100, 420, 'valeur', 2050, 260, 'valeur', 2200, 160, 0],
		['97601', 'commune', 'mayotte', 'hors_couverture', null, null, 'hors_couverture', null, null, 'hors_couverture', null, null, null]
	];

	for (let i = 0; i < communesSuppl; i++) {
		const prix = 950 + ((i * 310) % 4600);
		lignes.push([
			String(44800 + i + 1),
			'commune',
			null,
			'valeur',
			prix,
			12 + (i % 40),
			'valeur',
			prix - 100,
			8 + (i % 20),
			'valeur',
			prix + 120,
			6 + (i % 20),
			0
		]);
	}

	return {
		statut: 'ok',
		donnees: {
			generation,
			periode,
			bornes: est12m
				? { debut: '2025-06-30', fin: '2026-06-30', annee_debut: null, annee_fin: null }
				: { debut: '2021-01-01', fin: '2025-12-31', annee_debut: 2021, annee_fin: 2025 },
			seuil: 5,
			colonnes: [...COLONNES_PRIX],
			lignes
		},
		meta: { source: [SOURCE_DVF, SOURCE_COG], resolution: null }
	};
}

function crc32(bytes: Uint8Array): number {
	let c = 0xffffffff;
	for (const b of bytes) {
		c ^= b;
		for (let i = 0; i < 8; i++) c = (c >>> 1) ^ (c & 1 ? 0xedb88320 : 0);
	}
	return (c ^ 0xffffffff) >>> 0;
}

function chunkPng(type: string, data: Buffer): Buffer {
	const out = Buffer.alloc(12 + data.length);
	out.writeUInt32BE(data.length, 0);
	out.write(type, 4, 4, 'ascii');
	data.copy(out, 8);
	out.writeUInt32BE(crc32(out.subarray(4, 8 + data.length)), 8 + data.length);
	return out;
}

let cachedPng: Buffer | null = null;
function pngGris(cote = 256): Buffer {
	if (cote === 256 && cachedPng) return cachedPng;
	const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
	const ihdr = Buffer.alloc(13);
	ihdr.writeUInt32BE(cote, 0);
	ihdr.writeUInt32BE(cote, 4);
	ihdr[8] = 8;
	ihdr[9] = 0;
	const ligne = Buffer.alloc(1 + cote, 240);
	ligne[0] = 0;
	const brut = Buffer.concat(Array.from({ length: cote }, () => ligne));
	const buf = Buffer.concat([signature, chunkPng('IHDR', ihdr), chunkPng('IDAT', deflateSync(brut)), chunkPng('IEND', Buffer.alloc(0))]);
	if (cote === 256) cachedPng = buf;
	return buf;
}

export interface ReponseConfig {
	status: number;
	body?: unknown;
	headers?: Record<string, string>;
}

export interface RoutesCarteNationale {
	demandes: {
		generation: string[];
		valeurs: string[];
		contours: string[];
		parcelles: string[];
		fond: string[];
		ventes: string[];
		recherche: string[];
	};
	repondreGeneration(r: ReponseConfig | (() => ReponseConfig)): void;
	repondreValeurs(r: ReponseConfig | ((periode: string) => ReponseConfig)): void;
	repondreContours(r: ReponseConfig | ((z: number, x: number, y: number) => ReponseConfig)): void;
	repondreParcelles(r: ReponseConfig | ((z: number, x: number, y: number) => ReponseConfig)): void;
	bloquerValeurs(): () => void;
	remettreDefauts(): void;
}

export interface InstallerCarteNationaleOptions {
	communesSuppl?: number;
	recherches?: Record<string, unknown[]>;
}

export async function installerRoutesCarteNationale(
	page: Page,
	options: InstallerCarteNationaleOptions = {}
): Promise<RoutesCarteNationale> {
	const communesSuppl = options.communesSuppl ?? 0;
	const supplGeo = boitesCommunesSuppl(communesSuppl);
	const demandes: RoutesCarteNationale['demandes'] = {
		generation: [],
		valeurs: [],
		contours: [],
		parcelles: [],
		fond: [],
		ventes: [],
		recherche: []
	};

	const defautGen: ReponseConfig | (() => ReponseConfig) = { status: 200, body: creerPointerFixture() };
	const defautVal: ReponseConfig | ((periode: string) => ReponseConfig) = (p) => ({
		status: 200,
		body: creerValeursFixture(p as '5ans' | '12m' | 'dpe', communesSuppl)
	});
	const defautContours: ReponseConfig | ((z: number, x: number, y: number) => ReponseConfig) = (z, x, y) => {
		const box = empriseTuile(z, x, y);
		const sources = z <= 9 ? DEPARTEMENTS_GEO : [...COMMUNES_BASE, ...supplGeo, ...DEPARTEMENTS_GEO];
		const features = sources.filter((b) => touche(box, b)).map(creerEntiteContour);
		return {
			status: 200,
			body: {
				statut: 'ok',
				donnees: {
					version: VER_CONTOURS,
					z,
					x,
					y,
					collection: { type: 'FeatureCollection', features }
				},
				meta: { source: [SOURCE_CONTOURS], resolution: null }
			}
		};
	};

	let genMode: ReponseConfig | (() => ReponseConfig) = defautGen;
	let valMode: ReponseConfig | ((periode: string) => ReponseConfig) = defautVal;
	let contourMode: ReponseConfig | ((z: number, x: number, y: number) => ReponseConfig) = defautContours;
	let parcellesMode: ReponseConfig | ((z: number, x: number, y: number) => ReponseConfig) = () => ({
		status: 200,
		body: {
			statut: 'ok',
			donnees: {
				parcelles: { etat: 'value', motif: null },
				ventes: { etat: 'value', motif: null, periode: '2021-2025', annee_debut: 2021 },
				cadastre_millesime: '2026-07',
				collection: {
					type: 'FeatureCollection',
					features: [
						{
							type: 'Feature',
							id: '44109000AB0001',
							geometry: {
								type: 'MultiPolygon',
								coordinates: [[[[ -1.552, 47.218 ], [ -1.551, 47.218 ], [ -1.551, 47.219 ], [ -1.552, 47.219 ], [ -1.552, 47.218 ]]]]
							},
							properties: { id_parcelle: '44109000AB0001', contenance: 450, etiquette: [-1.5515, 47.2185], ventes: 4 }
						},
						{
							type: 'Feature',
							id: '44109000AB0002',
							geometry: {
								type: 'MultiPolygon',
								coordinates: [[[[ -1.551, 47.218 ], [ -1.55, 47.218 ], [ -1.55, 47.219 ], [ -1.551, 47.219 ], [ -1.551, 47.218 ]]]]
							},
							properties: { id_parcelle: '44109000AB0002', contenance: 612, etiquette: [-1.5505, 47.2185], ventes: 0 }
						}
					]
				}
			}
		}
	});

	let valeursGate: Array<() => void> = [];
	let valeursBloquees = false;

	const envoyer = async (route: Route, cfg: ReponseConfig, contentType = 'application/json') => {
		if (cfg.body instanceof Buffer) {
			await route.fulfill({ status: cfg.status, headers: cfg.headers, contentType, body: cfg.body });
			return;
		}
		await route.fulfill({
			status: cfg.status,
			headers: cfg.headers,
			contentType,
			body: JSON.stringify(cfg.body ?? {})
		});
	};

	await page.route('**/carte/**', async (route) => {
		const url = new URL(route.request().url());
		const path = url.pathname;
		if (path === '/carte/nationale/generation') {
			demandes.generation.push(path);
			const cfg = typeof genMode === 'function' ? genMode() : genMode;
			await envoyer(route, cfg);
			return;
		}
		const mVal = path.match(/^\/carte\/nationale\/valeurs\/[^/]+\/(5ans|12m|dpe)\.json$/);
		if (mVal) {
			demandes.valeurs.push(path);
			if (valeursBloquees) {
				await new Promise<void>((res) => valeursGate.push(res));
			}
			const cfg = typeof valMode === 'function' ? valMode(mVal[1]) : valMode;
			await envoyer(route, cfg);
			return;
		}
		const mCont = path.match(/^\/carte\/nationale\/contours\/[^/]+\/(\d+)\/(\d+)\/(\d+)\.json$/);
		if (mCont) {
			demandes.contours.push(path);
			const cfg = typeof contourMode === 'function' ? contourMode(+mCont[1], +mCont[2], +mCont[3]) : contourMode;
			await envoyer(route, cfg);
			return;
		}
		if (/^\/carte\/parcelles\/.*ventes/.test(path)) {
			demandes.ventes.push(path);
			await route.fulfill({ status: 404, body: '' });
			return;
		}
		const mParc = path.match(/^\/carte\/parcelles\/(\d+)\/(\d+)\/(\d+)$/);
		if (mParc) {
			demandes.parcelles.push(path);
			const cfg = typeof parcellesMode === 'function' ? parcellesMode(+mParc[1], +mParc[2], +mParc[3]) : parcellesMode;
			await envoyer(route, cfg);
			return;
		}
		if (/^\/carte\/fond\/\d+\/\d+\/\d+\.png$/.test(path)) {
			demandes.fond.push(path);
			await route.fulfill({ status: 200, contentType: 'image/png', body: pngGris(256) });
			return;
		}
		await route.continue();
	});

	if (options.recherches) {
		await page.route('**/v1/communes/search**', async (route) => {
			const url = new URL(route.request().url());
			const q = (url.searchParams.get('q') ?? '').toLowerCase();
			demandes.recherche.push(url.search);
			const clef = Object.keys(options.recherches!).find((k) => q.includes(k.toLowerCase()));
			const donnees = clef ? options.recherches![clef] : [];
			await route.fulfill({
				status: 200,
				contentType: 'application/json',
				body: JSON.stringify({ statut: 'ok', donnees })
			});
		});
	}

	return {
		demandes,
		repondreGeneration(r) {
			genMode = r;
		},
		repondreValeurs(r) {
			valMode = r;
		},
		repondreContours(r) {
			contourMode = r;
		},
		repondreParcelles(r) {
			parcellesMode = r;
		},
		bloquerValeurs() {
			valeursBloquees = true;
			return () => {
				valeursBloquees = false;
				const enAttente = valeursGate.splice(0);
				for (const res of enAttente) res();
			};
		},
		remettreDefauts() {
			genMode = defautGen;
			valMode = defautVal;
			contourMode = defautContours;
			valeursBloquees = false;
			for (const res of valeursGate.splice(0)) res();
		}
	};
}
