// The zoom buttons of a map of the site (04.10 UI contract § 2.3, drawn out in 04.11-05): two buttons in
// the skin of the site, named by the page, disabled at the bounds of the map.
import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import ZoomControls from './ZoomControls.svelte';

const props = (zoom: number, onzoom = vi.fn()) => ({ zoom, min: 16, max: 19, nomPlus: 'Zoomer', nomMoins: 'Dézoomer', onzoom });

describe('ZoomControls', () => {
	it('two buttons of the map commands, named by the page, the glyphs hidden from assistive technologies', () => {
		const { container } = render(ZoomControls, props(18));
		const boutons = [...container.querySelectorAll('button')];
		expect(boutons).toHaveLength(2);
		expect(boutons.every((b) => b.type === 'button' && b.classList.contains('carte-commande'))).toBe(true);
		expect(boutons.map((b) => b.getAttribute('aria-label'))).toEqual(['Zoomer', 'Dézoomer']);
		expect(boutons.map((b) => b.querySelector('span[aria-hidden="true"]')?.textContent)).toEqual(['+', '−']);
		expect(boutons.every((b) => !b.disabled)).toBe(true);
	});

	it('calls the function received with 1 or −1', async () => {
		const onzoom = vi.fn();
		render(ZoomControls, props(18, onzoom));
		await fireEvent.click(screen.getByRole('button', { name: 'Zoomer' }));
		await fireEvent.click(screen.getByRole('button', { name: 'Dézoomer' }));
		expect(onzoom.mock.calls).toEqual([[1], [-1]]);
	});

	it('« + » is disabled at the widest zoom, « − » at the narrowest', async () => {
		const { rerender } = render(ZoomControls, props(19));
		expect(screen.getByRole('button', { name: 'Zoomer' }).hasAttribute('disabled')).toBe(true);
		expect(screen.getByRole('button', { name: 'Dézoomer' }).hasAttribute('disabled')).toBe(false);
		await rerender(props(16));
		expect(screen.getByRole('button', { name: 'Zoomer' }).hasAttribute('disabled')).toBe(false);
		expect(screen.getByRole('button', { name: 'Dézoomer' }).hasAttribute('disabled')).toBe(true);
	});
});
