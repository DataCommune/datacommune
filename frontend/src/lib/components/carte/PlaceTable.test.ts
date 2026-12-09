import { fireEvent, render } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import type { EntiteContour, GenerationCarteNationale } from '#lib/api/carte-nationale.ts';
import type { LieuTableau } from '#lib/data/carte-vue.ts';
import PlaceTable from './PlaceTable.svelte';

function entite(code: string, nom: string): EntiteContour {
	return {
		type: 'Feature',
		id: code,
		geometry: { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]] },
		properties: { code, niveau: 'commune', nom, point: [0.5, 0.5] }
	};
}

function creerLignes(count: number): LieuTableau[] {
	return Array.from({ length: count }, (_, i) => {
		const code = String(33001 + i).padStart(5, '0');
		return {
			code,
			niveau: 'commune',
			nom: `Commune ${String(i + 1).padStart(3, '0')}`,
			etatEffectif: i === 0 ? { kind: 'zero', n: 0 } : { kind: 'valeur', valeur: 1000 + i * 10, n: 5 + i, classe: 2 },
			nRattaches: 0,
			entite: entite(code, `Commune ${i + 1}`)
		};
	});
}

const POINTEUR = {
	orphelins: [{ code: '33999', niveau: 'commune', nom: null, motif: 'sans_passage' }],
	rattachements: { millesime: 2026, liste: [] }
} as unknown as GenerationCarteNationale;

describe('PlaceTable', () => {
	it('pagine 120 lieux par 50, déplace le focus à la page suivante et affiche les orphelins T-75', async () => {
		const onchoisir = vi.fn();
		const { getByRole, getByText, container } = render(PlaceTable, {
			props: {
				lignes: creerLignes(120),
				couche: 'prix',
				bien: 'tous',
				seuil: 5,
				titreCarte: 'Prix médian · Tous · 2021 à 2025',
				pointeur: POINTEUR,
				valeurs: null,
				chargement: false,
				panne: false,
				tuileEnEchec: false,
				onchoisir,
				onrechargerValeurs: vi.fn(),
				onrechargerContours: vi.fn()
			}
		});

		expect(getByText(/120 lieux affichés/)).toBeTruthy();
		expect(container.querySelectorAll('tbody tr')).toHaveLength(50);
		expect(container.querySelector('tbody tr td:nth-child(3)')?.textContent).toMatch(/2\s190\s€\/m²/);
		expect(container.querySelector('tbody tr td:nth-child(4)')?.textContent?.trim()).toBe('124');
		expect(container.querySelector('tbody tr td:nth-child(5)')?.textContent?.trim()).toBe('Valeur publiée');

		const suivant = getByRole('button', { name: 'Page suivante' });
		await fireEvent.click(suivant);
		const premierBouton = container.querySelector('tbody tr button.tableau-lieu') as HTMLButtonElement;
		expect(document.activeElement).toBe(premierBouton);

		// Orphelins T-75 avec code en repli si nom null
		expect(getByRole('heading', { name: /Valeurs sans contour sur la carte \(1\)/ })).toBeTruthy();
		expect(getByText('aucune commune actuelle connue de l’Insee (2026)')).toBeTruthy();
	});

	it('panne : retire toutes les lignes et affiche T-15 + T-45', () => {
		const { getByRole, queryByRole } = render(PlaceTable, {
			props: {
				lignes: creerLignes(3),
				couche: 'prix',
				bien: 'tous',
				seuil: 5,
				titreCarte: 'Titre',
				pointeur: null,
				valeurs: null,
				chargement: false,
				panne: true,
				tuileEnEchec: false,
				onchoisir: vi.fn(),
				onrechargerValeurs: vi.fn(),
				onrechargerContours: vi.fn()
			}
		});
		expect(queryByRole('table')).toBeNull();
		expect(getByRole('button', { name: 'Recharger les valeurs' })).toBeTruthy();
	});
});
