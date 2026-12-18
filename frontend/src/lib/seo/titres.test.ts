import { describe, expect, it } from 'vitest';
import { titreCommune, titreDepartement, titrePage } from './titres';
import { COMMUNE_DPE_15 } from '#lib/data/__fixtures__/commune-indicateurs-dpe-15.ts';
import { communeKpis } from '#lib/data/commune-kpi.ts';
import type { CommuneSynthese } from '#lib/api/commune.ts';

const title = (values: Partial<CommuneSynthese> = {}, name = 'Nantes', department: string | null = '44') => {
	const commune = { ...COMMUNE_DPE_15, ...values };
	return titreCommune(name, department, commune, communeKpis(commune));
};

describe('titres des pages de territoire', () => {
	it('names the commune, its departement and what the fiche serves', () => {
		expect(title()).toBe('Nantes (44) : prix au m², loyers estimés et DPE — DataCommune');
		expect(title({}, 'Ajaccio', '2A')).toBe('Ajaccio (2A) : prix au m², loyers estimés et DPE — DataCommune');
	});

	it('only advertises available topics, even when a price lacks a period or is withheld', () => {
		expect(title({ fenetre_mediane_dvf: null })).toBe('Nantes (44) : loyers estimés et DPE — DataCommune');
		expect(title({ prix_m2_median_maison: null, prix_m2_median_appartement: null, loyer_m2_maison: null }))
			.toBe('Nantes (44) : DPE — DataCommune');
		const noDpe = { indicateurs_dpe: null, dpe_median: null, dpe_passoires_pct: null };
		expect(title({ ...noDpe, loyer_m2_maison: null })).toBe('Nantes (44) : prix au m² — DataCommune');
		expect(title({ ...noDpe, fenetre_mediane_dvf: null, loyer_m2_maison: null }))
			.toBe('Nantes (44) : données locales — DataCommune');
	});

	it('keeps the plain name when the fiche serves no figure, or without a departement', () => {
		expect(titreCommune('Nantes', '44', null, [])).toBe('Nantes — DataCommune');
		expect(title({}, 'Commune INSEE 99999', null)).toBe('Commune INSEE 99999 : prix au m², loyers estimés et DPE — DataCommune');
	});

	it('keeps the departement title as served before', () => {
		expect(titreDepartement('Loire-Atlantique', '44')).toBe('Loire-Atlantique (44), chiffres clés du département — DataCommune');
		expect(titrePage('Comparer des communes')).toBe('Comparer des communes — DataCommune');
	});
});
