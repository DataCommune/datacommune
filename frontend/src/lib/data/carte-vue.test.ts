import { describe, expect, it } from 'vitest';
import type { EntiteContour, GenerationCarteNationale, LigneValeurs, ValeursCarteNationale } from '#lib/api/carte-nationale.ts';
import { classeCssLieu, compterLegende, resoudreEtatLieu, trierLieuxTableau, type LieuTableau } from './carte-vue';

function ligne(code: string, n: number, prix: number | null, etat: 'valeur' | 'insuffisant' | 'zero' | 'hors_couverture' = 'valeur'): LigneValeurs {
	return {
		code,
		niveau: code.length <= 3 ? 'departement' : 'commune',
		motif: etat === 'hors_couverture' ? 'livre_foncier' : null,
		tous: { etat, valeur: prix, n: etat === 'hors_couverture' ? null : n },
		maison: { etat, valeur: prix, n: etat === 'hors_couverture' ? null : n },
		appartement: { etat, valeur: prix, n: etat === 'hors_couverture' ? null : n },
		n_rattaches: 0
	};
}

describe('resoudreEtatLieu', () => {
	it('prix médian : seuil relevé à 10 passe 7 ventes en insuffisant', () => {
		const l = ligne('44001', 7, 3250, 'valeur');
		expect(resoudreEtatLieu(l, 'prix', 'tous', 5)).toEqual({ kind: 'valeur', valeur: 3250, n: 7, classe: 5 });
		expect(resoudreEtatLieu(l, 'prix', 'tous', 10)).toEqual({ kind: 'insuffisant', n: 7 });
	});

	it('nombre de ventes : affiché dès 1 vente même si DVF marque insuffisant', () => {
		const l = ligne('44002', 3, null, 'insuffisant');
		expect(resoudreEtatLieu(l, 'ventes', 'tous', 30)).toEqual({ kind: 'valeur', valeur: 3, n: 3, classe: null });
		expect(classeCssLieu({ kind: 'valeur', valeur: 3, n: 3, classe: null }, 'ventes')).toBe('lieu-ventes');
	});

	it('absent, zéro et hors couverture restent distincts', () => {
		expect(resoudreEtatLieu(null, 'prix', 'tous', 5)).toEqual({ kind: 'absent' });
		expect(resoudreEtatLieu(ligne('44004', 0, null, 'zero'), 'prix', 'tous', 5)).toEqual({ kind: 'zero', n: 0 });
		expect(resoudreEtatLieu(ligne('57001', 0, null, 'hors_couverture'), 'prix', 'tous', 5)).toEqual({
			kind: 'hors_couverture',
			motif: 'livre_foncier'
		});
	});
});

describe('compterLegende', () => {
	it('exclut commune_plm du niveau commune et lit contours_sans_valeur du pointeur', () => {
		const valeurs: ValeursCarteNationale = {
			generation: 'g',
			periode: '5ans',
			bornes: { debut: '2021-01-01', fin: '2025-12-31', annee_debut: 2021, annee_fin: 2025 },
			seuil: 5,
			lignes: [
				ligne('44', 100, 2800),
				ligne('44001', 10, 1200),
				{ ...ligne('75056', 1000, 9500), niveau: 'commune_plm' },
				{ ...ligne('75101', 100, 12000), niveau: 'arrondissement' }
			],
			parCle: new Map()
		};
		const pointeur = {
			contours_sans_valeur: { departement: 1, commune: 4, arrondissement: 2 }
		} as unknown as GenerationCarteNationale;

		const comptes = compterLegende(valeurs, pointeur, 'commune', 'prix', 'tous', 5);
		expect(comptes.classes).toEqual([0, 1, 0, 0, 0, 0, 1]);
		expect(comptes.absent).toBe(6);
	});
});

describe('trierLieuxTableau', () => {
	it('trie par défaut valeur décroissante avec les lieux sans valeur à la fin par nom', () => {
		const ent = (code: string): EntiteContour => ({
			type: 'Feature',
			id: code,
			geometry: { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]] },
			properties: { code, niveau: 'commune', nom: code, point: [0.5, 0.5] }
		});
		const lignes: LieuTableau[] = [
			{ code: '01', niveau: 'commune', nom: 'Zeta', etatEffectif: { kind: 'zero', n: 0 }, nRattaches: 0, entite: ent('01') },
			{ code: '02', niveau: 'commune', nom: 'Alpha', etatEffectif: { kind: 'absent' }, nRattaches: 0, entite: ent('02') },
			{ code: '03', niveau: 'commune', nom: 'Beta', etatEffectif: { kind: 'valeur', valeur: 2000, n: 10, classe: 4 }, nRattaches: 0, entite: ent('03') },
			{ code: '04', niveau: 'commune', nom: 'Gamma', etatEffectif: { kind: 'valeur', valeur: 3500, n: 8, classe: 6 }, nRattaches: 0, entite: ent('04') }
		];
		const triees = trierLieuxTableau(lignes, 'valeur', 'desc', (e) => e.kind);
		expect(triees.map((l) => l.nom)).toEqual(['Gamma', 'Beta', 'Alpha', 'Zeta']);
	});
});
