import { fireEvent, render } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import ShareLink from './ShareLink.svelte';

describe('ShareLink', () => {
	it('affiche l’adresse complète et annonce la copie réussie ou refusée (T-69)', async () => {
		const url = 'https://datacommune.fr/carte?couche=prix&bien=tous&periode=5ans&seuil=5';
		const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('denied'));
		Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });

		const { getByRole, getByText } = render(ShareLink, { props: { url } });
		expect(getByText(url)).toBeTruthy();

		const bouton = getByRole('button', { name: 'Copier le lien' });
		await fireEvent.click(bouton);
		expect(writeText).toHaveBeenCalledWith(url);
		expect(getByRole('status').textContent).toBe('Lien copié');

		await fireEvent.click(bouton);
		expect(getByRole('status').textContent).toBe('Copie impossible');
	});
});
