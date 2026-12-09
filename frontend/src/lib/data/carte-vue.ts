// Pure view-state helpers of the national map (04.11-06..08): resolves a place's effective state
// and class under the active layer/type/threshold, computes France-wide legend counts, and lists
// the visible places in the map viewport for the Table tab (same source, never a second fetch).
import type {
	EntiteContour,
	GenerationCarteNationale,
	LigneValeurs,
	NiveauContour,
	ValeursCarteNationale
} from '#lib/api/carte-nationale.ts';
import {
	BORNES_DPE,
	BORNES_PRIX,
	classeDeValeur,
	type CoucheCarte,
	type TypeBienCarte
} from './carte-nationale';
import type { SeuilVentes } from './etat-carte';

export type NiveauAffichage = 'departement' | 'commune';

export type EtatLieuEffectif =
	| { kind: 'valeur'; valeur: number; n: number; classe: 1 | 2 | 3 | 4 | 5 | 6 | 7 | null }
	| { kind: 'insuffisant'; n: number }
	| { kind: 'zero'; n: 0 }
	| { kind: 'hors_couverture'; motif: string | null }
	| { kind: 'absent' };

export interface ComptesLegende {
	classes: [number, number, number, number, number, number, number];
	insuffisant: number;
	zero: number;
	horsCouverture: number;
	absent: number;
}

export interface LieuTableau {
	code: string;
	niveau: NiveauContour;
	nom: string;
	etatEffectif: EtatLieuEffectif;
	nRattaches: number | null;
	entite: EntiteContour;
}

/** Resolves the effective display state of one place under `(couche, bien, seuil)`. */
export function resoudreEtatLieu(
	ligne: LigneValeurs | null,
	couche: CoucheCarte,
	bien: TypeBienCarte,
	seuil: SeuilVentes
): EtatLieuEffectif {
	if (!ligne) return { kind: 'absent' };
	const mesure = couche === 'dpe' ? ligne.tous : (ligne[bien] ?? ligne.tous);
	if (mesure.etat === 'hors_couverture') {
		return { kind: 'hors_couverture', motif: ligne.motif };
	}
	const n = mesure.n ?? 0;
	if (mesure.etat === 'zero' || n === 0) {
		return { kind: 'zero', n: 0 };
	}
	if (couche === 'ventes') {
		// Sales count is displayed from the very first sale (`T-27`), even when DVF marked median as insuffisant.
		return { kind: 'valeur', valeur: n, n, classe: null };
	}
	if (couche === 'dpe') {
		if (mesure.etat === 'insuffisant' || mesure.valeur === null) {
			return { kind: 'insuffisant', n };
		}
		return {
			kind: 'valeur',
			valeur: mesure.valeur,
			n,
			classe: classeDeValeur(mesure.valeur, BORNES_DPE)
		};
	}
	// Prix median: browser can raise threshold above 5 (`D-01`), never lower it.
	if (mesure.etat === 'insuffisant' || n < seuil || mesure.valeur === null) {
		return { kind: 'insuffisant', n };
	}
	return {
		kind: 'valeur',
		valeur: mesure.valeur,
		n,
		classe: classeDeValeur(mesure.valeur, BORNES_PRIX)
	};
}

/** CSS class painted on a contour path for an effective state (UI-SPEC § Color). */
export function classeCssLieu(etat: EtatLieuEffectif, couche: CoucheCarte): string {
	switch (etat.kind) {
		case 'valeur':
			if (couche === 'ventes' || etat.classe === null) return 'lieu-ventes';
			return `lieu-classe-${etat.classe}`;
		case 'insuffisant':
			return 'lieu-insuffisant';
		case 'zero':
			return 'lieu-zero';
		case 'hors_couverture':
			return 'lieu-hors';
		case 'absent':
			return 'lieu-absent';
	}
}

/** France-wide legend counts for the active level (`commune` includes `arrondissement`, excludes `commune_plm`). */
export function compterLegende(
	valeurs: ValeursCarteNationale,
	pointeur: GenerationCarteNationale | null,
	niveau: NiveauAffichage,
	couche: CoucheCarte,
	bien: TypeBienCarte,
	seuil: SeuilVentes
): ComptesLegende {
	const classes: [number, number, number, number, number, number, number] = [0, 0, 0, 0, 0, 0, 0];
	let insuffisant = 0;
	let zero = 0;
	let horsCouverture = 0;

	for (const ligne of valeurs.lignes) {
		const correspond =
			niveau === 'departement'
				? ligne.niveau === 'departement'
				: ligne.niveau === 'commune' || ligne.niveau === 'arrondissement';
		if (!correspond) continue;

		const etat = resoudreEtatLieu(ligne, couche, bien, seuil);
		switch (etat.kind) {
			case 'valeur':
				if (etat.classe !== null) classes[etat.classe - 1]++;
				break;
			case 'insuffisant':
				insuffisant++;
				break;
			case 'zero':
				zero++;
				break;
			case 'hors_couverture':
				horsCouverture++;
				break;
		}
	}

	const sansValeur = pointeur?.contours_sans_valeur;
	const absent = sansValeur
		? niveau === 'departement'
			? sansValeur.departement
			: sansValeur.commune + sansValeur.arrondissement
		: 0;

	return { classes, insuffisant, zero, horsCouverture, absent };
}

/** Checks whether `[lon, lat]` lies within a `[ouest, sud, est, nord]` bounding box, or geometry touches it. */
export interface EmpriseVue {
	ouest: number;
	sud: number;
	est: number;
	nord: number;
}

function anneauToucheVue(anneau: readonly unknown[], vue: EmpriseVue): boolean {
	let minLon = Infinity;
	let maxLon = -Infinity;
	let minLat = Infinity;
	let maxLat = -Infinity;
	for (const pt of anneau as readonly [number, number][]) {
		const [lon, lat] = pt;
		if (lon < minLon) minLon = lon;
		if (lon > maxLon) maxLon = lon;
		if (lat < minLat) minLat = lat;
		if (lat > maxLat) maxLat = lat;
	}
	return maxLon >= vue.ouest && minLon <= vue.est && maxLat >= vue.sud && minLat <= vue.nord;
}

export function contourDansLaVue(entite: EntiteContour, vue: EmpriseVue): boolean {
	const [lon, lat] = entite.properties.point;
	if (lon >= vue.ouest && lon <= vue.est && lat >= vue.sud && lat <= vue.nord) return true;
	const geom = entite.geometry;
	if (geom.type === 'Polygon') {
		return (geom.coordinates as readonly unknown[][]).some((a) => anneauToucheVue(a, vue));
	}
	return (geom.coordinates as readonly unknown[][][]).some((poly) => poly.some((a) => anneauToucheVue(a, vue)));
}

export type ColonneTriTableau = 'lieu' | 'code' | 'valeur' | 'effectif' | 'etat';
export type SensTriTableau = 'asc' | 'desc';

/** Default sort: descending by numeric value, places without a value at the end ordered by name. */
export function trierLieuxTableau(
	lignes: readonly LieuTableau[],
	colonne: ColonneTriTableau,
	sens: SensTriTableau,
	libelleEtatFn: (e: EtatLieuEffectif) => string
): LieuTableau[] {
	const mult = sens === 'asc' ? 1 : -1;
	const cmpNom = (a: LieuTableau, b: LieuTableau) => a.nom.localeCompare(b.nom, 'fr');

	return [...lignes].sort((a, b) => {
		if (colonne === 'lieu') return mult * cmpNom(a, b);
		if (colonne === 'code') return mult * a.code.localeCompare(b.code, 'fr');
		if (colonne === 'etat') {
			const c = libelleEtatFn(a.entite ? a.etatEffectif : a.etatEffectif).localeCompare(
				libelleEtatFn(b.etatEffectif),
				'fr'
			);
			return c !== 0 ? mult * c : cmpNom(a, b);
		}
		if (colonne === 'effectif') {
			const na = a.etatEffectif.kind === 'valeur' || a.etatEffectif.kind === 'insuffisant' ? a.etatEffectif.n : a.etatEffectif.kind === 'zero' ? 0 : null;
			const nb = b.etatEffectif.kind === 'valeur' || b.etatEffectif.kind === 'insuffisant' ? b.etatEffectif.n : b.etatEffectif.kind === 'zero' ? 0 : null;
			if (na === null && nb === null) return cmpNom(a, b);
			if (na === null) return 1;
			if (nb === null) return -1;
			return na !== nb ? mult * (na - nb) : cmpNom(a, b);
		}
		// colonne === 'valeur'
		const va = a.etatEffectif.kind === 'valeur' ? a.etatEffectif.valeur : null;
		const vb = b.etatEffectif.kind === 'valeur' ? b.etatEffectif.valeur : null;
		if (va === null && vb === null) return cmpNom(a, b);
		if (va === null) return 1;
		if (vb === null) return -1;
		return va !== vb ? mult * (va - vb) : cmpNom(a, b);
	});
}
