// URL state of the national map (04.11 UI-SPEC § 2.8, D-16): pure parsing, normalisation and
// serialisation. An unknown value falls back to the default; an adjustable threshold under 5 or
// between steps is always rounded UP to the next valid step (5, 10, 30), never down.
import type { CoucheCarte, TypeBienCarte } from './carte-nationale';

export type PeriodeDvf = '5ans' | '12m';
export type SeuilVentes = 5 | 10 | 30;

export interface VueCarte {
	zoom: number;
	lat: number;
	lon: number;
}

export interface EtatCarte {
	couche: CoucheCarte;
	bien: TypeBienCarte;
	periode: PeriodeDvf;
	seuil: SeuilVentes;
	/** Preserved passively in the URL if passed; comparison UI is deferred after 04.11-08. */
	avec: CoucheCarte | null;
	lieu: string | null;
	vue: VueCarte | null;
}

export const COUCHES_CARTE: readonly CoucheCarte[] = ['prix', 'ventes', 'dpe'];
export const BIENS_CARTE: readonly TypeBienCarte[] = ['tous', 'maison', 'appartement'];
export const PERIODES_DVF: readonly PeriodeDvf[] = ['5ans', '12m'];
export const SEUILS_VENTES: readonly SeuilVentes[] = [5, 10, 30];

export const ETAT_CARTE_DEFAUT: EtatCarte = {
	couche: 'prix',
	bien: 'tous',
	periode: '5ans',
	seuil: 5,
	avec: null,
	lieu: null,
	vue: null
};

const CODE_LIEU_RE = /^[0-9A-Za-z]{2,5}$/;
const HASH_VUE_RE = /^#(\d{1,2})\/(-?\d+(?:\.\d+)?)\/(-?\d+(?:\.\d+)?)$/;

/** Normalises a threshold parameter upwards to `[5, 10, 30]`, never below 5. */
export function normaliserSeuil(brut: string | null): { valeur: SeuilVentes; corrige: boolean } {
	if (brut === null) return { valeur: 5, corrige: false };
	if (!/^\d+$/.test(brut)) return { valeur: 5, corrige: true };
	const n = Number(brut);
	if (n === 5 || n === 10 || n === 30) return { valeur: n, corrige: false };
	if (n < 5) return { valeur: 5, corrige: true };
	if (n <= 10) return { valeur: 10, corrige: true };
	return { valeur: 30, corrige: true };
}

function lireHashVue(hash: string): { vue: VueCarte | null; corrige: boolean } {
	if (!hash || hash === '#') return { vue: null, corrige: false };
	const m = HASH_VUE_RE.exec(hash);
	if (!m) return { vue: null, corrige: true };
	const zoom = Math.round(Number(m[1]));
	const lat = Number(m[2]);
	const lon = Number(m[3]);
	if (
		!Number.isFinite(zoom) ||
		zoom < 5 ||
		zoom > 19 ||
		!Number.isFinite(lat) ||
		lat < -90 ||
		lat > 90 ||
		!Number.isFinite(lon) ||
		lon < -180 ||
		lon > 180
	) {
		return { vue: null, corrige: true };
	}
	const vue: VueCarte = {
		zoom,
		lat: Math.round(lat * 1000) / 1000,
		lon: Math.round(lon * 1000) / 1000
	};
	return { vue, corrige: false };
}

function lireEnum<T extends string>(brut: string | null, valides: readonly T[], defaut: T): { valeur: T; corrige: boolean } {
	if (brut === null) return { valeur: defaut, corrige: false };
	if ((valides as readonly string[]).includes(brut)) return { valeur: brut as T, corrige: false };
	return { valeur: defaut, corrige: true };
}

/** Reads and validates the URL parameters and hash of `/carte`. Never called during SSR/prerender. */
export function lireEtatCarte(url: URL): { etat: EtatCarte; modifie: boolean } {
	const sp = url.searchParams;
	let modifie = false;

	const c = lireEnum(sp.get('couche'), COUCHES_CARTE, ETAT_CARTE_DEFAUT.couche);
	if (c.corrige) modifie = true;

	const b = lireEnum(sp.get('bien'), BIENS_CARTE, ETAT_CARTE_DEFAUT.bien);
	if (b.corrige) modifie = true;

	const p = lireEnum(sp.get('periode'), PERIODES_DVF, ETAT_CARTE_DEFAUT.periode);
	if (p.corrige) modifie = true;

	const s = normaliserSeuil(sp.get('seuil'));
	if (s.corrige) modifie = true;

	const avecBrut = sp.get('avec');
	let avec: CoucheCarte | null = null;
	if (avecBrut !== null) {
		if ((COUCHES_CARTE as readonly string[]).includes(avecBrut) && avecBrut !== c.valeur) {
			avec = avecBrut as CoucheCarte;
		} else {
			modifie = true;
		}
	}

	const lieuBrut = sp.get('lieu');
	let lieu: string | null = null;
	if (lieuBrut !== null) {
		if (CODE_LIEU_RE.test(lieuBrut)) {
			lieu = lieuBrut;
		} else {
			modifie = true;
		}
	}

	const v = lireHashVue(url.hash);
	if (v.corrige) modifie = true;

	return {
		etat: {
			couche: c.valeur,
			bien: b.valeur,
			periode: p.valeur,
			seuil: s.valeur,
			avec,
			lieu,
			vue: v.vue
		},
		modifie
	};
}

/** Formats the full canonical `/carte?...#z/lat/lon` URL (all explicit parameters included for ShareLink). */
export function ecrireUrlEtat(base: URL, etat: EtatCarte): string {
	const sp = new URLSearchParams();
	sp.set('couche', etat.couche);
	sp.set('bien', etat.bien);
	sp.set('periode', etat.periode);
	sp.set('seuil', String(etat.seuil));
	if (etat.avec && etat.avec !== etat.couche) sp.set('avec', etat.avec);
	if (etat.lieu) sp.set('lieu', etat.lieu);
	const hash = etat.vue ? `#${etat.vue.zoom}/${etat.vue.lat.toFixed(3)}/${etat.vue.lon.toFixed(3)}` : '';
	return `${base.origin}${base.pathname}?${sp.toString()}${hash}`;
}

/** Relative path + query + hash for `$app/navigation` `pushState` / `replaceState`. */
export function cheminEtat(pathname: string, etat: EtatCarte): string {
	const sp = new URLSearchParams();
	sp.set('couche', etat.couche);
	sp.set('bien', etat.bien);
	sp.set('periode', etat.periode);
	sp.set('seuil', String(etat.seuil));
	if (etat.avec && etat.avec !== etat.couche) sp.set('avec', etat.avec);
	if (etat.lieu) sp.set('lieu', etat.lieu);
	const hash = etat.vue ? `#${etat.vue.zoom}/${etat.vue.lat.toFixed(3)}/${etat.vue.lon.toFixed(3)}` : '';
	return `${pathname}?${sp.toString()}${hash}`;
}
