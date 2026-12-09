import { render } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import type { GenerationCarteNationale } from '#lib/api/carte-nationale.ts';
import PlacePanel from './PlacePanel.svelte';

const POINTEUR = {
	seuils: { ventes: 5, dpe: 30 },
	rattachements: {
		millesime: 2026,
		liste: [{ code_ancien: '33901', nom_ancien: 'Ancienne A', code_actuel: '33001', n_5ans: 6, n_12m: 1, n_dpe: 20 }]
	}
} as unknown as GenerationCarteNationale;

describe('PlacePanel', () => {
	it('affiche T-16 sans sélection', () => {
		const { getByText } = render(PlacePanel, {
			props: {
				lieu: null,
				couche: 'prix',
				bien: 'tous',
				seuil: 5,
				periodePhrase: 'de 2021 à 2025',
				pointeur: POINTEUR,
				panne: false
			}
		});
		expect(getByText(/Touchez un département ou une commune/)).toBeTruthy();
	});

	it('affiche prix publié, rattachements T-88 et lien vers la fiche commune', () => {
		const { getByRole, getByText } = render(PlacePanel, {
			props: {
				lieu: {
					code: '33001',
					niveau: 'commune',
					nom: 'Commune A',
					etatEffectif: { kind: 'valeur', valeur: 3250, n: 12, classe: 5 },
					nRattaches: 6
				},
				couche: 'prix',
				bien: 'tous',
				seuil: 5,
				periodePhrase: 'de 2021 à 2025',
				pointeur: POINTEUR,
				panne: false
			}
		});
		expect(getByRole('heading', { name: 'Commune A' })).toBeTruthy();
		expect(getByText('Commune · 33001')).toBeTruthy();
		expect(getByText(/3\s250\s€\/m²/)).toBeTruthy();
		expect(getByText(/Médiane de 12 ventes/)).toBeTruthy();
		expect(getByText(/Dont 6 ventes enregistrées sous l’ancien code de Ancienne A/)).toBeTruthy();
		expect(getByRole('link', { name: 'Ouvrir la fiche de la commune' }).getAttribute('href')).toBe('/commune/33001');
	});

	it('affiche Indisponible + T-65 en panne, et distingue zéro, insuffisant, hors couverture et absent', () => {
		const base = {
			couche: 'prix' as const,
			bien: 'tous' as const,
			seuil: 5 as const,
			periodePhrase: 'de 2021 à 2025',
			pointeur: POINTEUR
		};
		const panne = render(PlacePanel, {
			props: {
				...base,
				panne: true,
				lieu: { code: '33', niveau: 'departement', nom: 'Gironde', etatEffectif: { kind: 'valeur', valeur: 2800, n: 100, classe: 5 }, nRattaches: 0 }
			}
		});
		expect(panne.getByText('Indisponible')).toBeTruthy();
		expect(panne.getByText(/La source ne répond pas/)).toBeTruthy();

		const hors = render(PlacePanel, {
			props: {
				...base,
				panne: false,
				lieu: { code: '57', niveau: 'departement', nom: 'Moselle', etatEffectif: { kind: 'hors_couverture', motif: 'livre_foncier' }, nRattaches: null }
			}
		});
		expect(hors.getByText('Hors couverture')).toBeTruthy();
		expect(hors.getByText(/livre foncier/)).toBeTruthy();
	});
});
