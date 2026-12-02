// The frame of a map of the site (04.10, drawn out in 04.11-05): one tab stop, a named group with its
// description, no text inside the container of Leaflet; the page's own content after it. The frame
// carries the rules of Leaflet, of the ground, of the tiles in outage, of the parcels and of the
// commands; the dialog of the address fiche keeps only those of the address.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { render } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { describe, expect, it } from 'vitest';
import CarteCadre from './CarteCadre.svelte';

const style = (chemin: string) => /<style>([\s\S]*)<\/style>/.exec(readFileSync(resolve(process.cwd(), chemin), 'utf8'))![1];
const selecteurs = (css: string) =>
	[...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{/g)].map(([, s]) => s.trim().replace(/\s+/g, ' ')).filter((s) => !s.startsWith('@'));

describe('CarteCadre', () => {
	it('the frame, its map container named and described, then the content of the page', () => {
		const contenu = createRawSnippet(() => ({ render: () => '<p class="avis">Chargement</p>' }));
		const { container } = render(CarteCadre, { nom: 'Carte des parcelles autour du 1 rue Test', description: 'Déplacez la carte.', children: contenu });
		const cadre = container.querySelector('.carte-cadre')!;
		expect(cadre).not.toBeNull();
		const [vue, description, avis] = [...cadre.children] as HTMLElement[];
		expect(vue.className).toContain('carte-vue');
		expect(vue.getAttribute('role')).toBe('group');
		expect(vue.getAttribute('aria-label')).toBe('Carte des parcelles autour du 1 rue Test');
		expect(vue.childNodes).toHaveLength(0);
		expect(description.id).toBe(vue.getAttribute('aria-describedby'));
		expect(description.className).toContain('sr-only');
		expect(description.textContent).toBe('Déplacez la carte.');
		expect(avis.textContent).toBe('Chargement');
	});

	it('gives the map container to the page', () => {
		let vue: HTMLDivElement | undefined;
		render(CarteCadre, {
			nom: 'Carte',
			description: 'Description',
			get vue() {
				return vue;
			},
			set vue(element) {
				vue = element;
			}
		});
		expect(vue?.classList.contains('carte-vue')).toBe(true);
	});

	it('carries the rules of Leaflet, of the ground, of the tiles in outage, of the parcels and of the commands', () => {
		const regles = selecteurs(style('src/lib/components/carte/CarteCadre.svelte'));
		for (const attendue of [
			'.carte-cadre :global(.leaflet-container)',
			'.carte-cadre :global(.carte-fond .leaflet-tile:not(.tile-failed))',
			'.carte-cadre :global(.tile-failed)',
			'.carte-cadre :global(.parcel)',
			'.carte-cadre :global(.parcel:hover)',
			'.carte-cadre :global(.parcel-sold-mark)',
			'.carte-cadre :global(.parcel-casing)',
			'.carte-cadre :global(.parcel-casing-selected)',
			'.carte-cadre :global(.parcel-casing-group)',
			'.carte-cadre :global(.parcel-group)',
			'.carte-cadre :global(.parcel-selected)',
			'.carte-cadre :global(.carte-commande)'
		]) {
			expect(regles).toContain(attendue);
		}
		// Nothing of an address.
		expect(regles.filter((s) => /address|adresse/.test(s))).toEqual([]);
	});

	it('the dialog of the address fiche keeps only the rules of the address over the map', () => {
		const regles = selecteurs(style('src/lib/components/adresse/carte/ParcelMapDialog.svelte'));
		const surLaCarte = regles.filter((s) => /leaflet|tile-failed|\.parcel\b|\.parcel-|carte-fond|carte-commande(?!\.carte-retour)/.test(s));
		expect(surLaCarte.length).toBeGreaterThan(0);
		expect(surLaCarte.filter((s) => !/address|adresse/.test(s))).toEqual([]);
	});
});
