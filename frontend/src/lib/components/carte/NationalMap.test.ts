import { render, waitFor } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
import type { ValeursCarteNationale } from '#lib/api/carte-nationale.ts';
import NationalMap from './NationalMap.svelte';

function fauxLeaflet() {
	const handlers = new Map<string, Array<(...args: any[]) => void>>();
	const layers: any[] = [];
	const carte = {
		getZoom: () => 6,
		getMinZoom: () => 5,
		getMaxZoom: () => 19,
		getCenter: () => ({ lat: 46.6, lng: 2.4 }),
		getBounds: () => ({
			getWest: () => -5,
			getSouth: () => 41,
			getEast: () => 10,
			getNorth: () => 51,
			contains: () => true
		}),
		fitBounds: vi.fn(),
		setView: vi.fn(),
		setZoom: vi.fn(),
		invalidateSize: vi.fn(),
		createPane: () => ({ style: { zIndex: '' }, setAttribute: vi.fn() }),
		getPane: () => ({ setAttribute: vi.fn() }),
		on: (ev: string, fn: (...args: any[]) => void) => {
			handlers.set(ev, [...(handlers.get(ev) ?? []), fn]);
		},
		removeLayer: vi.fn(),
		remove: vi.fn()
	};

	function makePath(options: Record<string, unknown>) {
		const el = document.createElementNS('http://www.w3.org/2000/svg', 'path');
		const p: any = {
			options: { ...options },
			getElement: () => el,
			getBounds: () => ({ isValid: () => false }),
			on: vi.fn(),
			addTo: () => {
				layers.push(p);
				return p;
			},
			remove: vi.fn()
		};
		return p;
	}

	const L: any = {
		map: () => carte,
		svg: (opts: unknown) => opts,
		layerGroup: () => ({
			addTo: () => ({ clearLayers: vi.fn() }),
			clearLayers: vi.fn()
		}),
		tileLayer: () => ({ on: vi.fn(), addTo: vi.fn() }),
		GridLayer: {
			extend: (proto: any) =>
				class {
					on = vi.fn();
					addTo = () => {
						const div = proto.createTile({ z: 6, x: 32, y: 22 }, () => {});
						return div;
					};
				}
		},
		GeoJSON: {
			coordsToLatLngs: (c: unknown) => c
		},
		polygon: (_coords: unknown, opts: Record<string, unknown>) => makePath(opts),
		circleMarker: (_latlng: unknown, opts: Record<string, unknown>) => makePath(opts),
		DomEvent: { stopPropagation: vi.fn() }
	};
	return { L: L as Leaflet, layers };
}

const VALEURS: ValeursCarteNationale = {
	generation: 'g1',
	periode: '5ans',
	bornes: { debut: '2021-01-01', fin: '2025-12-31', annee_debut: 2021, annee_fin: 2025 },
	seuil: 5,
	lignes: [
		{
			code: '33',
			niveau: 'departement',
			motif: null,
			tous: { etat: 'valeur', valeur: 2800, n: 1000 },
			n_rattaches: 0
		},
		{
			code: '23',
			niveau: 'departement',
			motif: null,
			tous: { etat: 'zero', valeur: null, n: 0 },
			n_rattaches: 0
		}
	],
	parCle: new Map()
};
(VALEURS.parCle as Map<string, any>).set('departement:33', VALEURS.lignes[0]);
(VALEURS.parCle as Map<string, any>).set('departement:23', VALEURS.lignes[1]);

const TUILE = {
	statut: 'ok',
	donnees: {
		version: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
		z: 6,
		x: 32,
		y: 22,
		collection: {
			type: 'FeatureCollection',
			features: [
				{
					type: 'Feature',
					id: '33',
					geometry: { type: 'Polygon', coordinates: [[[-1, 44], [0, 44], [0, 45], [-1, 45], [-1, 44]]] },
					properties: { code: '33', niveau: 'departement', nom: 'Gironde', point: [-0.5, 44.5] }
				},
				{
					type: 'Feature',
					id: '23',
					geometry: { type: 'Polygon', coordinates: [[[1, 45], [2, 45], [2, 46], [1, 46], [1, 45]]] },
					properties: { code: '23', niveau: 'departement', nom: 'Creuse', point: [1.5, 45.5] }
				}
			]
		}
	}
};

afterEach(() => {
	vi.restoreAllMocks();
});

describe('NationalMap', () => {
	it('chargement ≠ zéro : les contours en attente portent .lieu-attente, jamais .lieu-zero', async () => {
		const { L, layers } = fauxLeaflet();
		vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(TUILE), { status: 200 })));

		render(NationalMap, {
			props: {
				couche: 'prix',
				bien: 'tous',
				seuil: 5,
				titreCarte: 'Prix médian · Tous · 2021 à 2025',
				versionContours: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
				valeurs: null,
				chargementValeurs: true,
				panneValeurs: false,
				limiteValeurs: undefined,
				vueInitiale: null,
				codeSelectionne: null,
				onchoisir: vi.fn(),
				onchoisirparcelle: vi.fn(),
				onvuechange: vi.fn(),
				onrechargervaleurs: vi.fn(),
				onversionperimee: vi.fn(),
				charger: async () => L
			}
		});

		await waitFor(() => expect(layers.length).toBe(2));
		for (const p of layers) {
			expect(p.options.className).toContain('lieu-attente');
			expect(p.options.className).not.toContain('lieu-zero');
		}
	});

	it('panne : retire toutes les couleurs et cercles et affiche T-15 + T-45', async () => {
		const { L, layers } = fauxLeaflet();
		vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(TUILE), { status: 200 })));

		const { getByRole } = render(NationalMap, {
			props: {
				couche: 'ventes',
				bien: 'tous',
				seuil: 5,
				titreCarte: 'Nombre de ventes · Tous · 2021 à 2025',
				versionContours: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
				valeurs: VALEURS,
				chargementValeurs: false,
				panneValeurs: true,
				limiteValeurs: undefined,
				vueInitiale: null,
				codeSelectionne: null,
				onchoisir: vi.fn(),
				onchoisirparcelle: vi.fn(),
				onvuechange: vi.fn(),
				onrechargervaleurs: vi.fn(),
				onversionperimee: vi.fn(),
				charger: async () => L
			}
		});

		await waitFor(() => expect(layers.length).toBe(2));
		for (const p of layers) {
			expect(p.options.className).toContain('lieu-panne');
			expect(p.options.className).not.toContain('cercle-ventes');
		}
		expect(getByRole('alert')).toBeTruthy();
		expect(getByRole('button', { name: 'Recharger les valeurs' })).toBeTruthy();
	});

	it('couche ventes : dessine un cercle pour n > 0 et aucun cercle pour zéro (D-14)', async () => {
		const { L, layers } = fauxLeaflet();
		vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(TUILE), { status: 200 })));

		render(NationalMap, {
			props: {
				couche: 'ventes',
				bien: 'tous',
				seuil: 5,
				titreCarte: 'Nombre de ventes · Tous · 2021 à 2025',
				versionContours: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
				valeurs: VALEURS,
				chargementValeurs: false,
				panneValeurs: false,
				limiteValeurs: undefined,
				vueInitiale: null,
				codeSelectionne: null,
				onchoisir: vi.fn(),
				onchoisirparcelle: vi.fn(),
				onvuechange: vi.fn(),
				onrechargervaleurs: vi.fn(),
				onversionperimee: vi.fn(),
				charger: async () => L
			}
		});

		await waitFor(() => expect(layers.some((p) => p.options.className === 'cercle-ventes')).toBe(true));
		const cercles = layers.filter((p) => p.options.className === 'cercle-ventes');
		expect(cercles).toHaveLength(1);
	});

	it('Leaflet introuvable affiche T-41 et T-42', async () => {
		const { getByText, getByRole } = render(NationalMap, {
			props: {
				couche: 'prix',
				bien: 'tous',
				seuil: 5,
				titreCarte: 'Titre',
				versionContours: null,
				valeurs: null,
				chargementValeurs: false,
				panneValeurs: false,
				limiteValeurs: undefined,
				vueInitiale: null,
				codeSelectionne: null,
				onchoisir: vi.fn(),
				onchoisirparcelle: vi.fn(),
				onvuechange: vi.fn(),
				onrechargervaleurs: vi.fn(),
				onversionperimee: vi.fn(),
				charger: async () => {
					throw new Error('leaflet missing');
				}
			}
		});

		await waitFor(() => expect(getByText(/La carte n’a pas pu être chargée/)).toBeTruthy());
		expect(getByRole('button', { name: 'Recharger la carte' })).toBeTruthy();
	});
});
