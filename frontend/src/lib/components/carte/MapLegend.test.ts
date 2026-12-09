import { fireEvent, render } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import type { GenerationCarteNationale } from '#lib/api/carte-nationale.ts';
import MapLegend from './MapLegend.svelte';

const POINTEUR = {
	publie_le_dvf: '2026-11-14T03:12:45Z',
	publie_le_dpe: '2026-11-13T02:05:10Z',
	periode_dpe: { debut: '2021-07-01', fin: '2026-11-10', annee_debut: null, annee_fin: null },
	seuils: { ventes: 5, dpe: 30 },
	rattachements: { millesime: 2026, liste: [] }
} as unknown as GenerationCarteNationale;

describe('MapLegend', () => {
	it('affiche les 7 classes comptées, les états présents uniquement et ouvre le volet T-57', async () => {
		const { getByText, queryByText, getByRole } = render(MapLegend, {
			props: {
				couche: 'prix',
				niveau: 'departement',
				seuil: 5,
				periodePhrase: 'de 2021 à 2025',
				pointeur: POINTEUR,
				comptes: {
					classes: [1, 10, 25, 30, 15, 10, 5],
					insuffisant: 2,
					zero: 0,
					horsCouverture: 3,
					absent: 0
				},
				panne: false
			}
		});

		expect(getByText('Prix médian, en € par m²')).toBeTruthy();
		expect(getByText('Nombre de départements par classe, France entière.')).toBeTruthy();
		expect(getByText('moins de 5 ventes')).toBeTruthy();
		expect(getByText('hors couverture (livre foncier, Mayotte)')).toBeTruthy();
		expect(queryByText('aucune vente retenue')).toBeNull();

		await fireEvent.click(getByRole('button', { name: 'Détail : sources et limites de la carte' }));
		expect(getByRole('dialog', { name: 'Sources et limites de la carte' })).toBeTruthy();
	});

	it('en panne : retire les classes et affiche T-15 avec la source', () => {
		const { getByText, queryByText } = render(MapLegend, {
			props: {
				couche: 'prix',
				niveau: 'departement',
				seuil: 5,
				periodePhrase: 'de 2021 à 2025',
				pointeur: POINTEUR,
				comptes: {
					classes: [1, 2, 3, 4, 5, 6, 7],
					insuffisant: 1,
					zero: 1,
					horsCouverture: 1,
					absent: 1
				},
				panne: true
			}
		});
		expect(getByText(/Valeurs indisponibles pour l’instant/)).toBeTruthy();
		expect(queryByText('moins de 5 ventes')).toBeNull();
	});
});
