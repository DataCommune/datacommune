import { describe, expect, it } from 'vitest';
import {
	BORNES_DPE,
	BORNES_PRIX,
	GABARITS,
	VOLET_CARTE_NATIONALE,
	accordDpe,
	accordLieuxAffiches,
	accordVentes,
	classeDeValeur,
	formaterBorneClasse,
	formaterDateLongue,
	formaterPeriodeDpe,
	formaterPeriodeDvf,
	libelleMotifOrphelin,
	mentionRattachements,
	remplirGabarit
} from './carte-nationale';

describe('classes à seuils fixes (D-11)', () => {
	it('prix : une borne appartient à la classe qui commence par elle', () => {
		expect(BORNES_PRIX).toEqual([1000, 1500, 2000, 2500, 3500, 5000]);
		expect(classeDeValeur(999, BORNES_PRIX)).toBe(1);
		expect(classeDeValeur(1000, BORNES_PRIX)).toBe(2);
		expect(classeDeValeur(1499.9, BORNES_PRIX)).toBe(2);
		expect(classeDeValeur(1500, BORNES_PRIX)).toBe(3);
		expect(classeDeValeur(4999, BORNES_PRIX)).toBe(6);
		expect(classeDeValeur(5000, BORNES_PRIX)).toBe(7);
	});

	it('DPE : 4,9 → 1, 5 → 2, 40 → 7', () => {
		expect(BORNES_DPE).toEqual([5, 10, 15, 20, 30, 40]);
		expect(classeDeValeur(4.9, BORNES_DPE)).toBe(1);
		expect(classeDeValeur(5, BORNES_DPE)).toBe(2);
		expect(classeDeValeur(39.9, BORNES_DPE)).toBe(6);
		expect(classeDeValeur(40, BORNES_DPE)).toBe(7);
	});

	it('libellés des classes de la légende (T-51)', () => {
		expect(formaterBorneClasse(0, 'prix')).toBe('moins de 1\u202f000\u00a0€');
		expect(formaterBorneClasse(1, 'prix')).toBe('1\u202f000\u00a0€ à 1\u202f500\u00a0€');
		expect(formaterBorneClasse(6, 'prix')).toBe('5\u202f000\u00a0€ et plus');
		expect(formaterBorneClasse(0, 'dpe')).toBe('moins de 5\u00a0%');
		expect(formaterBorneClasse(6, 'dpe')).toBe('40\u00a0% et plus');
	});
});

describe('accords et formats de périodes', () => {
	it('uses the actual closed years covered by an October delivery', () => {
		const periode = formaterPeriodeDvf('5ans', { debut: '2022-01-01', fin: '2025-12-31', annee_debut: 2022, annee_fin: 2025 });
		const texte = remplirGabarit('T-07', { n_12m: '21', n_5ans: '12', periode: periode.phrase });
		expect(texte).toContain('de 2022 à 2025');
		expect(texte).not.toContain('cinq ans');
	});
	it('accords singulier / pluriel de T-59, T-62, T-70', () => {
		expect(accordVentes(1)).toBe('1 vente');
		expect(accordVentes(1234)).toBe('1\u202f234 ventes');
		expect(accordDpe(1)).toBe('1 DPE');
		expect(accordDpe(42)).toBe('42 DPE');
		expect(accordLieuxAffiches('Titre', 1)).toBe('Titre · 1 lieu affiché');
		expect(accordLieuxAffiches('Titre', 12)).toBe('Titre · 12 lieux affichés');
	});

	it('formats de périodes T-84 à T-87 et dates', () => {
		expect(
			formaterPeriodeDvf('5ans', { debut: '2021-01-01', fin: '2025-12-31', annee_debut: 2021, annee_fin: 2025 })
		).toEqual({
			puce: '2021 à 2025',
			phrase: 'de 2021 à 2025'
		});
		expect(
			formaterPeriodeDvf('12m', { debut: '2025-06-30', fin: '2026-06-30', annee_debut: null, annee_fin: null })
		).toEqual({
			puce: '12 derniers mois',
			phrase: 'du 30 juin 2025 au 30 juin 2026'
		});
		expect(
			formaterPeriodeDpe({ debut: '2021-07-01', fin: '2026-11-10', annee_debut: null, annee_fin: null })
		).toBe('du 1 juillet 2021 au 10 novembre 2026');
		expect(formaterDateLongue('2026-11-14T03:12:45Z')).toMatch(/14 novembre 2026/);
	});

	it('rattachements COG (T-88, T-89)', () => {
		expect(mentionRattachements(0, 'prix', ['Ancienne A'])).toBeNull();
		expect(mentionRattachements(6, 'prix', ['Ancienne A'])).toBe(
			'Dont 6 ventes enregistrées sous l’ancien code de Ancienne A, commune fusionnée.'
		);
		expect(mentionRattachements(1, 'dpe', ['Ancienne A', 'Ancienne B'])).toBe(
			'Dont 1 DPE enregistré sous les anciens codes de Ancienne A, Ancienne B, communes fusionnées.'
		);
		expect(libelleMotifOrphelin('hors_referentiel', 2026)).toBe('commune actuelle absente du référentiel de la carte');
		expect(libelleMotifOrphelin('sans_passage', 2026)).toBe('aucune commune actuelle connue de l’Insee (2026)');
	});

	it('volet T-57 contient les 7 entrées du contrat et GABARITS exclut T-19', () => {
		expect(VOLET_CARTE_NATIONALE).toHaveLength(7);
		expect('T-19' in GABARITS).toBe(false);
		expect(remplirGabarit('T-01', {})).toBe('Carte des prix et des ventes');
	});
});
