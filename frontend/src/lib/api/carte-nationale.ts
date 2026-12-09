// Client of the national map (04.11-06; contract frozen by 04.11-02 and 04.11-03).
//
// The browser reads these routes itself after hydration on the origin of the site (`/carte/…`,
// relayed to `/v1/carte/…`): no API key, no cookie, and never through a SvelteKit loader so no DVF
// or DPE figure lands in the served HTML (D-20). The paths are constants checked against
// `contracts/openapi.v1.json`.
//
// Every read returns a closed union, never throws at the screen, and invalidates the whole response
// if any row or feature cannot be parsed (SEM-01).
import { secondesRetryAfter } from './client';
import type { GeometrieSurface } from '#lib/components/carte/fabrique-carte.ts';

export const NATIONALE_ZOOM_MIN = 5;
export const NATIONALE_ZOOM_MAX = 13;

export const CHEMIN_GENERATION = '/carte/nationale/generation';
export const CHEMIN_VALEURS = '/carte/nationale/valeurs/{generation}/{periode}.json';
export const CHEMIN_CONTOURS = '/carte/nationale/contours/{version}/{z}/{x}/{y}.json';
export const CHEMINS_CARTE_NATIONALE = [CHEMIN_GENERATION, CHEMIN_VALEURS, CHEMIN_CONTOURS] as const;

export type PeriodeFichier = '5ans' | '12m' | 'dpe';
export type EtatServeur = 'valeur' | 'insuffisant' | 'zero' | 'hors_couverture';
export type NiveauContour = 'departement' | 'commune' | 'arrondissement';
export type NiveauValeur = NiveauContour | 'commune_plm';
export type MotifOrphelin =
	| 'hors_referentiel'
	| 'scission_ou_retablissement'
	| 'sans_passage'
	| 'passage_non_charge';

export interface PeriodeCarte {
	debut: string | null;
	fin: string | null;
	annee_debut: number | null;
	annee_fin: number | null;
}

export interface RattachementCarte {
	code_ancien: string;
	nom_ancien: string | null;
	code_actuel: string;
	n_5ans: number;
	n_12m: number;
	n_dpe: number;
}

export interface OrphelinCarte {
	code: string;
	niveau: NiveauContour;
	nom: string | null;
	motif: MotifOrphelin;
}

export interface GenerationCarteNationale {
	generation: string;
	generation_dvf: string;
	generation_dpe: string;
	publie_le_dvf: string | null;
	publie_le_dpe: string | null;
	version_contours: string;
	periode_5ans: PeriodeCarte;
	periode_12m: PeriodeCarte;
	periode_dpe: PeriodeCarte;
	seuils: { ventes: number; dpe: number };
	sous_le_seuil: { periode_5ans: number; periode_12m: number };
	rattachements: {
		millesime: number | null;
		generation: string | null;
		publie_le: string | null;
		codes: number;
		ventes_5ans: number;
		ventes_12m: number;
		dpe: number;
		liste: RattachementCarte[];
	};
	orphelins: OrphelinCarte[];
	contours_sans_valeur: {
		departement: number;
		commune: number;
		arrondissement: number;
	};
}

export interface MesureLieu {
	etat: EtatServeur;
	valeur: number | null;
	n: number | null;
}

export interface LigneValeurs {
	code: string;
	niveau: NiveauValeur;
	motif: string | null;
	tous: MesureLieu;
	maison?: MesureLieu;
	appartement?: MesureLieu;
	n_rattaches: number | null;
}

export interface ValeursCarteNationale {
	generation: string;
	periode: PeriodeFichier;
	bornes: PeriodeCarte;
	seuil: number;
	lignes: LigneValeurs[];
	/** Indexed by `${niveau}:${code}` (e.g. `departement:44`, `commune:44001`). */
	parCle: ReadonlyMap<string, LigneValeurs>;
}

export interface EntiteContour {
	type: 'Feature';
	id: string;
	geometry: GeometrieSurface;
	properties: {
		code: string;
		niveau: NiveauContour;
		nom: string | null;
		point: [number, number];
	};
}

export interface TuileContours {
	version: string;
	z: number;
	x: number;
	y: number;
	collection: {
		type: 'FeatureCollection';
		features: EntiteContour[];
	};
}

export interface OptionsLectureNationale {
	signal?: AbortSignal;
	fetchImpl?: typeof fetch;
}

export type IssueNationale<T> =
	| { kind: 'ok'; donnees: T }
	| { kind: 'limite'; retryAfter: number | null }
	| { kind: 'panne'; statut: number | null };

export type IssueVersionnee<T> = IssueNationale<T> | { kind: 'perimee' };

type Brut = Record<string, unknown>;

const objet = (v: unknown): Brut | null => (v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Brut) : null);
const texte = (v: unknown): string | null => (typeof v === 'string' ? v : null);
const nombre = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const entier = (v: unknown): number | null => (typeof v === 'number' && Number.isInteger(v) && v >= 0 ? v : null);

function nulOu<T>(v: unknown, lire: (v: unknown) => T | null): T | null | undefined {
	if (v === null || v === undefined) return null;
	return lire(v) ?? undefined;
}

function etatDe<E extends string>(v: unknown, connus: readonly E[]): E | null {
	return typeof v === 'string' && (connus as readonly string[]).includes(v) ? (v as E) : null;
}

function tous<T>(v: unknown, lire: (item: unknown) => T | null, minimum = 0): T[] | null {
	if (!Array.isArray(v) || v.length < minimum) return null;
	const lus: T[] = [];
	for (const item of v) {
		const lu = lire(item);
		if (lu === null) return null;
		lus.push(lu);
	}
	return lus;
}

function projeterPeriode(brut: unknown): PeriodeCarte | null {
	const p = objet(brut);
	if (!p) return null;
	const debut = nulOu(p.debut, texte);
	const fin = nulOu(p.fin, texte);
	const anneeDebut = nulOu(p.annee_debut, entier);
	const anneeFin = nulOu(p.annee_fin, entier);
	if (debut === undefined || fin === undefined || anneeDebut === undefined || anneeFin === undefined) return null;
	return { debut, fin, annee_debut: anneeDebut, annee_fin: anneeFin };
}

function projeterRattachement(brut: unknown): RattachementCarte | null {
	const r = objet(brut);
	if (!r) return null;
	const codeAncien = texte(r.code_ancien);
	const nomAncien = nulOu(r.nom_ancien, texte);
	const codeActuel = texte(r.code_actuel);
	const n5 = entier(r.n_5ans);
	const n12 = entier(r.n_12m);
	const ndpe = entier(r.n_dpe);
	if (!codeAncien || nomAncien === undefined || !codeActuel || n5 === null || n12 === null || ndpe === null) return null;
	return { code_ancien: codeAncien, nom_ancien: nomAncien, code_actuel: codeActuel, n_5ans: n5, n_12m: n12, n_dpe: ndpe };
}

const MOTIFS_ORPHELINS = ['hors_referentiel', 'scission_ou_retablissement', 'sans_passage', 'passage_non_charge'] as const;
const NIVEAUX_CONTOURS = ['departement', 'commune', 'arrondissement'] as const;
const NIVEAUX_VALEURS = ['departement', 'commune', 'commune_plm', 'arrondissement'] as const;
const ETATS_SERVIS = ['valeur', 'insuffisant', 'zero', 'hors_couverture'] as const;

function projeterOrphelin(brut: unknown): OrphelinCarte | null {
	const o = objet(brut);
	if (!o) return null;
	const code = texte(o.code);
	const niveau = etatDe(o.niveau, NIVEAUX_CONTOURS);
	const nom = nulOu(o.nom, texte);
	const motif = etatDe(o.motif, MOTIFS_ORPHELINS);
	if (!code || !niveau || nom === undefined || !motif) return null;
	return { code, niveau, nom, motif };
}

function projeterGeneration(brut: unknown): GenerationCarteNationale | null {
	const d = objet(brut);
	if (!d) return null;
	const generation = texte(d.generation);
	const generationDvf = texte(d.generation_dvf);
	const generationDpe = texte(d.generation_dpe);
	const publieDvf = nulOu(d.publie_le_dvf, texte);
	const publieDpe = nulOu(d.publie_le_dpe, texte);
	const versionContours = texte(d.version_contours);
	const p5 = projeterPeriode(d.periode_5ans);
	const p12 = projeterPeriode(d.periode_12m);
	const pdpe = projeterPeriode(d.periode_dpe);
	const seuils = objet(d.seuils);
	const sousSeuil = objet(d.sous_le_seuil);
	const ratt = objet(d.rattachements);
	const sansVal = objet(d.contours_sans_valeur);
	if (
		!generation ||
		!generationDvf ||
		!generationDpe ||
		publieDvf === undefined ||
		publieDpe === undefined ||
		!versionContours ||
		!p5 ||
		!p12 ||
		!pdpe ||
		!seuils ||
		!sousSeuil ||
		!ratt ||
		!sansVal
	) {
		return null;
	}
	const seuilVentes = entier(seuils.ventes);
	const seuilDpe = entier(seuils.dpe);
	const sous5 = entier(sousSeuil.periode_5ans);
	const sous12 = entier(sousSeuil.periode_12m);
	const millesime = nulOu(ratt.millesime, entier);
	const rattGen = nulOu(ratt.generation, texte);
	const rattPub = nulOu(ratt.publie_le, texte);
	const codes = entier(ratt.codes);
	const v5 = entier(ratt.ventes_5ans);
	const v12 = entier(ratt.ventes_12m);
	const vdpe = entier(ratt.dpe);
	const liste = tous(ratt.liste, projeterRattachement);
	const orphelins = tous(d.orphelins, projeterOrphelin);
	const svDep = entier(sansVal.departement);
	const svCom = entier(sansVal.commune);
	const svArr = entier(sansVal.arrondissement);
	if (
		seuilVentes === null ||
		seuilDpe === null ||
		sous5 === null ||
		sous12 === null ||
		millesime === undefined ||
		rattGen === undefined ||
		rattPub === undefined ||
		codes === null ||
		v5 === null ||
		v12 === null ||
		vdpe === null ||
		!liste ||
		!orphelins ||
		svDep === null ||
		svCom === null ||
		svArr === null
	) {
		return null;
	}
	return {
		generation,
		generation_dvf: generationDvf,
		generation_dpe: generationDpe,
		publie_le_dvf: publieDvf,
		publie_le_dpe: publieDpe,
		version_contours: versionContours,
		periode_5ans: p5,
		periode_12m: p12,
		periode_dpe: pdpe,
		seuils: { ventes: seuilVentes, dpe: seuilDpe },
		sous_le_seuil: { periode_5ans: sous5, periode_12m: sous12 },
		rattachements: {
			millesime,
			generation: rattGen,
			publie_le: rattPub,
			codes,
			ventes_5ans: v5,
			ventes_12m: v12,
			dpe: vdpe,
			liste
		},
		orphelins,
		contours_sans_valeur: { departement: svDep, commune: svCom, arrondissement: svArr }
	};
}

function projeterMesure(etatBrut: unknown, valBrut: unknown, nBrut: unknown): MesureLieu | null {
	const etat = etatDe(etatBrut, ETATS_SERVIS);
	if (!etat) return null;
	const valeur = nulOu(valBrut, nombre);
	const n = nulOu(nBrut, entier);
	if (valeur === undefined || n === undefined) return null;
	if (etat === 'valeur' && (valeur === null || n === null)) return null;
	return { etat, valeur, n };
}

const COLONNES_DVF = [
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
];
const COLONNES_DPE = ['code', 'niveau', 'motif', 'etat', 'part_fg', 'n', 'n_rattaches'];

function memesColonnes(lu: unknown, attendu: readonly string[]): boolean {
	return Array.isArray(lu) && lu.length === attendu.length && attendu.every((c, i) => lu[i] === c);
}

function projeterValeurs(brut: unknown): ValeursCarteNationale | null {
	const d = objet(brut);
	if (!d) return null;
	const generation = texte(d.generation);
	const periode = etatDe(d.periode, ['5ans', '12m', 'dpe'] as const);
	const bornes = projeterPeriode(d.bornes);
	const seuil = entier(d.seuil);
	if (!generation || !periode || !bornes || seuil === null || !Array.isArray(d.lignes)) return null;

	const estDpe = periode === 'dpe';
	if (!memesColonnes(d.colonnes, estDpe ? COLONNES_DPE : COLONNES_DVF)) return null;

	const lignes: LigneValeurs[] = [];
	const parCle = new Map<string, LigneValeurs>();

	for (const r of d.lignes) {
		if (!Array.isArray(r) || r.length !== (estDpe ? COLONNES_DPE.length : COLONNES_DVF.length)) return null;
		const code = texte(r[0]);
		const niveau = etatDe(r[1], NIVEAUX_VALEURS);
		const motif = nulOu(r[2], texte);
		if (!code || !niveau || motif === undefined) return null;

		let ligne: LigneValeurs;
		if (estDpe) {
			const tousMesure = projeterMesure(r[3], r[4], r[5]);
			const nRattaches = nulOu(r[6], entier);
			if (!tousMesure || nRattaches === undefined) return null;
			ligne = { code, niveau, motif, tous: tousMesure, n_rattaches: nRattaches };
		} else {
			const tousMesure = projeterMesure(r[3], r[4], r[5]);
			const maison = projeterMesure(r[6], r[7], r[8]);
			const appartement = projeterMesure(r[9], r[10], r[11]);
			const nRattaches = nulOu(r[12], entier);
			if (!tousMesure || !maison || !appartement || nRattaches === undefined) return null;
			ligne = { code, niveau, motif, tous: tousMesure, maison, appartement, n_rattaches: nRattaches };
		}
		lignes.push(ligne);
		parCle.set(`${niveau}:${code}`, ligne);
	}

	return { generation, periode, bornes, seuil, lignes, parCle };
}

function position(v: unknown): [number, number] | null {
	if (!Array.isArray(v) || v.length !== 2) return null;
	const [lon, lat] = [nombre(v[0]), nombre(v[1])];
	return lon === null || lat === null ? null : [lon, lat];
}

const anneau = (v: unknown) => tous(v, position, 4);
const polygone = (v: unknown) => tous(v, anneau, 1);

function projeterGeometrieContour(brut: unknown): GeometrieSurface | null {
	const g = objet(brut);
	if (g?.type === 'Polygon') {
		const coordinates = polygone(g.coordinates);
		return coordinates ? { type: 'Polygon', coordinates } : null;
	}
	if (g?.type === 'MultiPolygon') {
		const coordinates = tous(g.coordinates, polygone, 1);
		return coordinates ? { type: 'MultiPolygon', coordinates } : null;
	}
	return null;
}

function projeterEntiteContour(brut: unknown): EntiteContour | null {
	const f = objet(brut);
	const p = objet(f?.properties);
	if (!f || !p || f.type !== 'Feature') return null;
	const code = texte(p.code);
	const niveau = etatDe(p.niveau, NIVEAUX_CONTOURS);
	const nom = nulOu(p.nom, texte);
	const point = position(p.point);
	const geometry = projeterGeometrieContour(f.geometry);
	if (!code || !niveau || nom === undefined || !point || !geometry || f.id !== code) return null;
	return { type: 'Feature', id: code, geometry, properties: { code, niveau, nom, point } };
}

function projeterTuileContours(brut: unknown): TuileContours | null {
	const d = objet(brut);
	const collection = objet(d?.collection);
	if (!d || collection?.type !== 'FeatureCollection') return null;
	const version = texte(d.version);
	const z = entier(d.z);
	const x = entier(d.x);
	const y = entier(d.y);
	const features = tous(collection.features, projeterEntiteContour, 0);
	if (!version || z === null || x === null || y === null || !features) return null;
	return { version, z, x, y, collection: { type: 'FeatureCollection', features } };
}

async function lire<T, R = never>(
	chemin: string,
	projeter: (donnees: unknown) => T | null,
	options: OptionsLectureNationale,
	refus?: (statut: number, code: string | null) => R | null
): Promise<IssueNationale<T> | R> {
	const fetchImpl = options.fetchImpl ?? fetch;
	let reponse: Response;
	try {
		reponse = await fetchImpl(chemin, { signal: options.signal, credentials: 'omit', headers: { accept: 'application/json' } });
	} catch {
		return { kind: 'panne', statut: null };
	}
	if (reponse.status === 429) return { kind: 'limite', retryAfter: secondesRetryAfter(reponse) };
	if (!reponse.ok) {
		const code = refus ? texte(objet(await reponse.json().catch(() => null))?.code) : null;
		return (refus ? refus(reponse.status, code) : null) ?? { kind: 'panne', statut: reponse.status };
	}
	const corps = objet(await reponse.json().catch(() => null));
	const donnees = corps ? projeter(corps.donnees) : null;
	return donnees ? { kind: 'ok', donnees } : { kind: 'panne', statut: reponse.status };
}

/** Reads the pointer of the national map (current generation, contour version, periods, orphans). */
export function lireGenerationNationale(options: OptionsLectureNationale = {}): Promise<IssueNationale<GenerationCarteNationale>> {
	return lire(CHEMIN_GENERATION, projeterGeneration, options);
}

/** Reads the national values file for a period under its `generation` UUID. */
export function lireValeursNationales(
	generation: string,
	periode: PeriodeFichier,
	options: OptionsLectureNationale = {}
): Promise<IssueVersionnee<ValeursCarteNationale>> {
	const chemin = CHEMIN_VALEURS.replace('{generation}', encodeURIComponent(generation)).replace('{periode}', encodeURIComponent(periode));
	return lire(chemin, projeterValeurs, options, (statut, code): IssueVersionnee<ValeursCarteNationale> | null =>
		statut === 404 && code === 'generation_perimee' ? { kind: 'perimee' } : null
	);
}

/** Reads one contour tile for zooms 5 to 13 under `version_contours`. */
export function lireTuileContours(
	version: string,
	z: number,
	x: number,
	y: number,
	options: OptionsLectureNationale = {}
): Promise<IssueVersionnee<TuileContours>> {
	const chemin = CHEMIN_CONTOURS.replace('{version}', encodeURIComponent(version))
		.replace('{z}', String(z))
		.replace('{x}', String(x))
		.replace('{y}', String(y));
	return lire(chemin, projeterTuileContours, options, (statut, code): IssueVersionnee<TuileContours> | null =>
		statut === 404 && code === 'version_perimee' ? { kind: 'perimee' } : null
	);
}

/** Looks up the value row matching a contour feature `(niveau, code)`. */
export function valeurPourContour(
	valeurs: ValeursCarteNationale,
	niveau: NiveauContour,
	code: string
): LigneValeurs | null {
	return valeurs.parCle.get(`${niveau}:${code}`) ?? null;
}
