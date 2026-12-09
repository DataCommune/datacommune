import { fireEvent, render } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import type { GenerationCarteNationale } from '#lib/api/carte-nationale.ts';
import { ETAT_CARTE_DEFAUT } from '#lib/data/etat-carte.ts';
import MapFilters from './MapFilters.svelte';

const POINTEUR = {
	periode_5ans: { debut: '2021-01-01', fin: '2025-12-31', annee_debut: 2021, annee_fin: 2025 },
	periode_12m: { debut: '2025-06-30', fin: '2026-06-30', annee_debut: null, annee_fin: null },
	periode_dpe: { debut: '2021-07-01', fin: '2026-11-10', annee_debut: null, annee_fin: null },
	seuils: { ventes: 5, dpe: 30 },
	sous_le_seuil: { periode_5ans: 2070, periode_12m: 12214 }
} as unknown as GenerationCarteNationale;

describe('MapFilters', () => {
	it('rend les quatre groupes et le volet « plus tard » sans contrôle désactivé dedans', async () => {
		const onchanger = vi.fn();
		const { getByRole, getByText, container } = render(MapFilters, {
			props: { etat: ETAT_CARTE_DEFAUT, pointeur: POINTEUR, onchanger }
		});

		expect(getByRole('heading', { name: 'Ce que la carte montre' })).toBeTruthy();
		expect(getByText(/12\smois, 12\s214 communes/)).toBeTruthy();

		// Volet « plus tard » : aucun bouton/radio désactivé
		const details = container.querySelector('details.depliant')!;
		expect(details.querySelectorAll('input, button')).toHaveLength(0);
		expect(getByText('Loyer d’annonce au m²')).toBeTruthy();

		await fireEvent.click(getByRole('radio', { name: '12 derniers mois' }));
		expect(onchanger).toHaveBeenCalledWith({ periode: '12m' });
	});

	it('couche DPE : désactive type, période et effectif et affiche T-26 au-dessus des puces', () => {
		const { getByRole, getByText } = render(MapFilters, {
			props: { etat: { ...ETAT_CARTE_DEFAUT, couche: 'dpe' }, pointeur: POINTEUR, onchanger: vi.fn() }
		});
		const typeGroup = getByRole('group', { name: 'Type de bien' }) as HTMLFieldSetElement;
		const periodeGroup = getByRole('group', { name: 'Période' }) as HTMLFieldSetElement;
		const seuilGroup = getByRole('group', { name: 'Effectif minimal' }) as HTMLFieldSetElement;
		expect(typeGroup.disabled).toBe(true);
		expect(periodeGroup.disabled).toBe(true);
		expect(seuilGroup.disabled).toBe(true);
		expect(getByText(/Pour le DPE, ni type de bien ni période à choisir/)).toBeTruthy();
	});

	it('couche ventes : désactive l’effectif minimal avec T-27', () => {
		const { getByRole, getByText } = render(MapFilters, {
			props: { etat: { ...ETAT_CARTE_DEFAUT, couche: 'ventes' }, pointeur: POINTEUR, onchanger: vi.fn() }
		});
		const seuilGroup = getByRole('group', { name: 'Effectif minimal' }) as HTMLFieldSetElement;
		expect(seuilGroup.disabled).toBe(true);
		expect(getByText(/Un nombre de ventes s’affiche dès la première vente/)).toBeTruthy();
	});

	it('seuil relevé à 10 affiche la variante T-09 et bouton de divulgation résumé', async () => {
		const { getByRole, getByText } = render(MapFilters, {
			props: { etat: { ...ETAT_CARTE_DEFAUT, seuil: 10 }, pointeur: POINTEUR, onchanger: vi.fn() }
		});
		expect(getByText(/Seuil relevé par vous/)).toBeTruthy();
		const bascule = getByRole('button', { name: /Filtres\u00a0: Prix médian au m² · Tous · 2021 à 2025/ });
		expect(bascule.getAttribute('aria-expanded')).toBe('false');
		await fireEvent.click(bascule);
		expect(bascule.getAttribute('aria-expanded')).toBe('true');
	});
});
