// Client of the national map (04.11-06). The readers run against the contract examples of
// `contracts/carte/exemples/`, the same files the API tests load.
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import {
	CHEMIN_CONTOURS,
	CHEMIN_GENERATION,
	CHEMIN_VALEURS,
	CHEMINS_CARTE_NATIONALE,
	NATIONALE_ZOOM_MAX,
	NATIONALE_ZOOM_MIN,
	lireGenerationNationale,
	lireTuileContours,
	lireValeursNationales
} from './carte-nationale';

const RACINE = resolve(process.cwd(), '..');
const lire = (chemin: string) => JSON.parse(readFileSync(join(RACINE, chemin), 'utf8'));
const GENERATION = lire('contracts/carte/exemples/generation.json');
const VALEURS = lire('contracts/carte/exemples/valeurs.json');
const TUILE = lire('contracts/carte/exemples/tuile-contours.json');
const CONTRAT = lire('contracts/openapi.v1.json') as { paths: Record<string, unknown> };

function reponse(status: number, body: unknown, headers: Record<string, string> = {}) {
	return new Response(typeof body === 'string' ? body : JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json', ...headers }
	});
}

function fetchRepondant(status: number, body: unknown, headers: Record<string, string> = {}) {
	return vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => reponse(status, body, headers));
}

function retouchee<T>(exemple: T, retouche: (copie: any) => void): T {
	const copie = structuredClone(exemple);
	retouche(copie);
	return copie;
}

describe('chemins et contrat OpenAPI', () => {
	it('chaque chemin du client est `/v1` + lui-même dans contracts/openapi.v1.json', () => {
		expect(CHEMINS_CARTE_NATIONALE).toEqual([CHEMIN_GENERATION, CHEMIN_VALEURS, CHEMIN_CONTOURS]);
		for (const chemin of CHEMINS_CARTE_NATIONALE) {
			expect(chemin.startsWith('/carte/nationale/')).toBe(true);
			expect(Object.keys(CONTRAT.paths), chemin).toContain(`/v1${chemin}`);
		}
		expect(Object.keys(CONTRAT.paths)).not.toContain('/v1/carte/nationale/inconnue');
	});

	it('les bornes de zoom des tuiles de contours sont 5 à 13 (D-22)', () => {
		expect([NATIONALE_ZOOM_MIN, NATIONALE_ZOOM_MAX]).toEqual([5, 13]);
	});

	it('les lecteurs interrogent l’origine du site sans identifiant ni cookie', async () => {
		const fetchGen = fetchRepondant(200, GENERATION);
		await lireGenerationNationale({ fetchImpl: fetchGen });
		expect(fetchGen.mock.calls[0][0]).toBe(CHEMIN_GENERATION);

		const gen = GENERATION.donnees.generation;
		const fetchVal = fetchRepondant(200, VALEURS);
		await lireValeursNationales(gen, '5ans', { fetchImpl: fetchVal });
		expect(fetchVal.mock.calls[0][0]).toBe(`/carte/nationale/valeurs/${gen}/5ans.json`);

		const ver = TUILE.donnees.version;
		const fetchTuile = fetchRepondant(200, TUILE);
		await lireTuileContours(ver, 10, 507, 359, { fetchImpl: fetchTuile });
		expect(fetchTuile.mock.calls[0][0]).toBe(`/carte/nationale/contours/${ver}/10/507/359.json`);

		for (const appel of [fetchGen.mock.calls[0], fetchVal.mock.calls[0], fetchTuile.mock.calls[0]]) {
			const init = appel[1] as RequestInit;
			expect(init.credentials).toBe('omit');
			expect(Object.keys(init.headers as Record<string, string>).map((n) => n.toLowerCase())).toEqual(['accept']);
		}
	});
});

describe('projection des exemples du contrat', () => {
	it('pointeur : traverse la projection sans perdre un champ', async () => {
		const issue = await lireGenerationNationale({ fetchImpl: fetchRepondant(200, GENERATION) });
		expect(issue).toEqual({ kind: 'ok', donnees: GENERATION.donnees });
	});

	it('valeurs DVF : traverse la projection sans perte et expose une carte par code', async () => {
		const issue = await lireValeursNationales(GENERATION.donnees.generation, '5ans', {
			fetchImpl: fetchRepondant(200, VALEURS)
		});
		expect(issue.kind).toBe('ok');
		if (issue.kind !== 'ok') return;
		expect(issue.donnees.generation).toBe(VALEURS.donnees.generation);
		expect(issue.donnees.periode).toBe('5ans');
		expect(issue.donnees.bornes).toEqual(VALEURS.donnees.bornes);
		expect(issue.donnees.seuil).toBe(5);
		expect(issue.donnees.parCle.get('commune:44001')).toEqual({
			code: '44001',
			niveau: 'commune',
			motif: null,
			tous: { etat: 'valeur', valeur: 3250, n: 6 },
			maison: { etat: 'insuffisant', valeur: null, n: 2 },
			appartement: { etat: 'insuffisant', valeur: null, n: 4 },
			n_rattaches: 2
		});
		expect(issue.donnees.parCle.get('departement:57')?.tous).toEqual({
			etat: 'hors_couverture',
			valeur: null,
			n: null
		});
	});

	it('valeurs DPE : projette les colonnes DPE (part_fg, n, n_rattaches)', async () => {
		const dpe = {
			statut: 'ok',
			donnees: {
				generation: GENERATION.donnees.generation,
				periode: 'dpe',
				bornes: GENERATION.donnees.periode_dpe,
				seuil: 30,
				colonnes: ['code', 'niveau', 'motif', 'etat', 'part_fg', 'n', 'n_rattaches'],
				lignes: [
					['44', 'departement', null, 'valeur', 18.4, 12000, 12],
					['44001', 'commune', null, 'insuffisant', null, 19, 1],
					['44004', 'commune', null, 'zero', null, 0, 0]
				]
			}
		};
		const issue = await lireValeursNationales(GENERATION.donnees.generation, 'dpe', {
			fetchImpl: fetchRepondant(200, dpe)
		});
		expect(issue.kind).toBe('ok');
		if (issue.kind !== 'ok') return;
		expect(issue.donnees.periode).toBe('dpe');
		expect(issue.donnees.parCle.get('departement:44')).toEqual({
			code: '44',
			niveau: 'departement',
			motif: null,
			tous: { etat: 'valeur', valeur: 18.4, n: 12000 },
			n_rattaches: 12
		});
		expect(issue.donnees.parCle.get('commune:44004')?.tous).toEqual({
			etat: 'zero',
			valeur: null,
			n: 0
		});
	});

	it('tuile de contours : traverse la projection sans perdre un champ', async () => {
		const issue = await lireTuileContours(TUILE.donnees.version, 10, 507, 359, {
			fetchImpl: fetchRepondant(200, TUILE)
		});
		expect(issue).toEqual({ kind: 'ok', donnees: TUILE.donnees });
	});
});

describe('issues : limite, panne, generation/version perimee', () => {
	it('429 renvoie limite avec son délai Retry-After', async () => {
		const issue = await lireGenerationNationale({
			fetchImpl: fetchRepondant(429, { title: 'Trop de demandes' }, { 'Retry-After': '42' })
		});
		expect(issue).toEqual({ kind: 'limite', retryAfter: 42 });
	});

	it('503, réseau coupé ou corps illisible donnent panne', async () => {
		expect(await lireGenerationNationale({ fetchImpl: fetchRepondant(503, {}) })).toEqual({
			kind: 'panne',
			statut: 503
		});
		expect(
			await lireGenerationNationale({
				fetchImpl: vi.fn(async () => {
					throw new Error('network');
				})
			})
		).toEqual({ kind: 'panne', statut: null });
		expect(await lireGenerationNationale({ fetchImpl: fetchRepondant(200, 'non-json') })).toEqual({
			kind: 'panne',
			statut: 200
		});
	});

	it('une ligne de valeurs illisible invalide tout le fichier (SEM-01)', async () => {
		const cassee = retouchee(VALEURS, (d) => {
			d.donnees.lignes[0][3] = 'etat_inconnu';
		});
		const issue = await lireValeursNationales(GENERATION.donnees.generation, '5ans', {
			fetchImpl: fetchRepondant(200, cassee)
		});
		expect(issue).toEqual({ kind: 'panne', statut: 200 });
	});

	it('404 generation_perimee / version_perimee renvoie perimee', async () => {
		const gen = GENERATION.donnees.generation;
		const issueVal = await lireValeursNationales(gen, '5ans', {
			fetchImpl: fetchRepondant(404, { code: 'generation_perimee', status: 404, title: 'Generation perimee' })
		});
		expect(issueVal).toEqual({ kind: 'perimee' });

		const ver = TUILE.donnees.version;
		const issueTuile = await lireTuileContours(ver, 10, 507, 359, {
			fetchImpl: fetchRepondant(404, { code: 'version_perimee', status: 404, title: 'Version perimee' })
		});
		expect(issueTuile).toEqual({ kind: 'perimee' });
	});
});
