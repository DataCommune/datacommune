// The common pieces of a Leaflet map of the site (04.11-05), drawn out of the parcel map of the address
// fiche (04.10): its options, its panes, its relayed ground, its outlines with a paper edging and the
// zoom the buttons asked. Leaflet is a fake `L` handed to each function, as in `chargeur-carte.test.ts`:
// the functions take it as a parameter and never import the package.
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
import { cleDe, coucheFond, creerVolets, optionsCarte, suivreZoomVise, tracerAvecLisere } from './fabrique-carte';

afterEach(() => {
	vi.restoreAllMocks();
});

type Ecouteur = (evenement: unknown) => void;

/** An object with `on` and `fire`, as the evented objects of Leaflet. */
function evenementiel<T extends object>(base: T) {
	const ecouteurs = new Map<string, Ecouteur[]>();
	return Object.assign(base, {
		on(type: string, fn: Ecouteur) {
			ecouteurs.set(type, [...(ecouteurs.get(type) ?? []), fn]);
			return this;
		},
		fire(type: string, evenement: unknown = {}) {
			for (const fn of ecouteurs.get(type) ?? []) fn(evenement);
		},
		ecoute: (type: string) => (ecouteurs.get(type) ?? []).length
	});
}

const BORNES = { center: [46.5, -3.5] as [number, number], zoom: 18, minZoom: 16, maxZoom: 19 };

describe('optionsCarte (04.10, l. 402-425)', () => {
	it('gives the options of the parcel map, the bounds received', () => {
		const emprise = { bornes: true } as never;
		expect(optionsCarte(false, { ...BORNES, maxBounds: emprise })).toEqual({
			center: [46.5, -3.5],
			zoom: 18,
			minZoom: 16,
			maxZoom: 19,
			zoomSnap: 1,
			zoomDelta: 1,
			maxBounds: emprise,
			maxBoundsViscosity: 1,
			zoomControl: false,
			attributionControl: false,
			dragging: true,
			touchZoom: true,
			doubleClickZoom: true,
			scrollWheelZoom: true,
			keyboard: true,
			boxZoom: false,
			bounceAtZoomLimits: false,
			zoomAnimation: true,
			fadeAnimation: true,
			markerZoomAnimation: true,
			inertia: true,
			preferCanvas: false
		});
	});

	it('a reduced motion turns every animation and the inertia off', () => {
		const options = optionsCarte(true, BORNES);
		expect(options).toMatchObject({ zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false, inertia: false });
	});

	it('without bounds, the map is not held in any', () => {
		expect('maxBounds' in optionsCarte(false, BORNES)).toBe(false);
	});
});

describe('creerVolets', () => {
	it('creates each pane at its rank, hidden from assistive technologies, and hides the tile pane', () => {
		const volets = new Map<string, HTMLElement>([['tilePane', document.createElement('div')]]);
		const carte = {
			createPane: vi.fn((nom: string) => {
				const pane = document.createElement('div');
				volets.set(nom, pane);
				return pane;
			}),
			getPane: (nom: string) => volets.get(nom)
		};
		creerVolets(carte as never, [
			['parcelles', '410'],
			['adresse', '440']
		]);
		expect(carte.createPane.mock.calls.map(([nom]) => nom)).toEqual(['parcelles', 'adresse']);
		expect(volets.get('parcelles')!.style.zIndex).toBe('410');
		expect(volets.get('adresse')!.style.zIndex).toBe('440');
		for (const nom of ['tilePane', 'parcelles', 'adresse']) expect(volets.get(nom)!.getAttribute('aria-hidden')).toBe('true');
	});
});

describe('coucheFond', () => {
	function fauxL() {
		const couches: ReturnType<typeof evenementiel<{ gabarit: string; options: unknown }>>[] = [];
		const L = {
			tileLayer: (gabarit: string, options: unknown) => {
				const couche = evenementiel({ gabarit, options });
				couches.push(couche);
				return couche;
			}
		};
		return { L: L as unknown as Leaflet, couches };
	}

	it('the relayed ground: no Retina doubling, one ring of kept tiles, its class', () => {
		const { L, couches } = fauxL();
		const fond = coucheFond(L, '/carte/fond/{z}/{x}/{y}.png', { minZoom: 16, maxZoom: 19 }, () => {});
		expect(fond).toBe(couches[0]);
		expect(couches[0].gabarit).toBe('/carte/fond/{z}/{x}/{y}.png');
		expect(couches[0].options).toEqual({ minZoom: 16, maxZoom: 19, detectRetina: false, keepBuffer: 1, className: 'carte-fond' });
	});

	it('a tile in outage is marked and said; read again, it is not any more; gone, it is forgotten', () => {
		const { L, couches } = fauxL();
		const suivre = vi.fn();
		coucheFond(L, 'g', { minZoom: 16, maxZoom: 19 }, suivre);
		const tile = document.createElement('img');
		const coords = { z: 18, x: 3, y: 7 };
		couches[0].fire('tileerror', { tile, coords });
		expect(tile.classList.contains('tile-failed')).toBe(true);
		expect(suivre).toHaveBeenLastCalledWith('18/3/7', true);
		couches[0].fire('tileload', { tile, coords });
		expect(tile.classList.contains('tile-failed')).toBe(false);
		expect(suivre).toHaveBeenLastCalledWith('18/3/7', false);
		couches[0].fire('tileerror', { tile, coords });
		couches[0].fire('tileunload', { tile, coords });
		expect(suivre).toHaveBeenLastCalledWith('18/3/7', false);
		expect(suivre).toHaveBeenCalledTimes(4);
	});
});

describe('cleDe', () => {
	it('the key of a tile is z/x/y', () => {
		expect(cleDe({ z: 16, x: 31000, y: 22000 } as never)).toBe('16/31000/22000');
	});
});

describe('tracerAvecLisere', () => {
	it('draws a paper edging, then the outline, in the pane and renderer given, never interactive', () => {
		const traces: { sommets: unknown; options: Record<string, unknown>; ajouteA: unknown }[] = [];
		const L = {
			GeoJSON: { coordsToLatLngs: vi.fn((coordonnees: unknown, profondeur: number) => ({ coordonnees, profondeur })) },
			polygon: (sommets: unknown, options: Record<string, unknown>) => {
				const trace = { sommets, options, ajouteA: null as unknown, addTo: (groupe: unknown) => ((trace.ajouteA = groupe), trace) };
				traces.push(trace);
				return trace;
			}
		} as unknown as Leaflet;
		const groupe = { groupe: true } as never;
		const rendu = { rendu: true } as never;
		const geometrie = { type: 'MultiPolygon' as const, coordinates: [[[[-3.5, 46.5]]]] };
		const rendus = tracerAvecLisere(L, groupe, geometrie, { renderer: rendu, pane: 'surcouche', classes: 'parcel-selected', lisere: 'parcel-casing-selected' });
		expect(rendus).toHaveLength(2);
		expect(traces.map((t) => t.options)).toEqual([
			{ renderer: rendu, pane: 'surcouche', interactive: false, className: 'parcel-casing parcel-casing-selected' },
			{ renderer: rendu, pane: 'surcouche', interactive: false, className: 'parcel-selected' }
		]);
		expect(traces.every((t) => t.ajouteA === groupe)).toBe(true);
		// A multipolygon is read two levels deep, a polygon one.
		expect(traces[0].sommets).toEqual({ coordonnees: geometrie.coordinates, profondeur: 2 });
		tracerAvecLisere(L, groupe, { type: 'Polygon', coordinates: [[[-3.5, 46.5]]] }, { renderer: rendu, pane: 'p', classes: 'c', lisere: 'l' });
		expect(traces[2].sommets).toMatchObject({ profondeur: 1 });
	});
});

describe('suivreZoomVise', () => {
	function fausseCarte(depart = 18) {
		const carte = evenementiel({
			actuel: depart,
			getZoom: () => carte.actuel,
			getMinZoom: () => 16,
			getMaxZoom: () => 19,
			setZoom: vi.fn((z: number) => carte)
		});
		return carte;
	}

	it('one step per click however fast: the buttons follow the zoom asked, bounded, not the one drawn', () => {
		const carte = fausseCarte(18);
		const surCible = vi.fn();
		const zoomer = suivreZoomVise(carte as never, document.createElement('div'), { surCible, surZoom: () => {} });
		zoomer(-1);
		zoomer(-1);
		zoomer(-1);
		expect(carte.setZoom.mock.calls.map(([z]) => z)).toEqual([17, 16, 16]);
		expect(surCible.mock.calls.map(([z]) => z)).toEqual([17, 16, 16]);
		zoomer(1);
		zoomer(1);
		zoomer(1);
		zoomer(1);
		expect(carte.setZoom.mock.calls.at(-1)![0]).toBe(19);
	});

	it('a click dropped during the animation: the zoom asked last is reached at its end, then said', () => {
		const carte = fausseCarte(18);
		const surZoom = vi.fn();
		const zoomer = suivreZoomVise(carte as never, document.createElement('div'), { surCible: () => {}, surZoom });
		zoomer(-1);
		zoomer(-1);
		// Leaflet ended at 17: the second step was dropped.
		carte.actuel = 17;
		carte.fire('zoomend');
		expect(carte.setZoom).toHaveBeenLastCalledWith(16);
		expect(surZoom).not.toHaveBeenCalled();
		carte.actuel = 16;
		carte.fire('zoomend');
		expect(surZoom).toHaveBeenCalledWith(16);
	});

	it('a gesture on the map itself supersedes the zoom the buttons queued', () => {
		const carte = fausseCarte(18);
		const element = document.createElement('div');
		const surZoom = vi.fn();
		const zoomer = suivreZoomVise(carte as never, element, { surCible: () => {}, surZoom });
		zoomer(1);
		element.dispatchEvent(new Event('wheel'));
		carte.actuel = 17;
		carte.fire('zoomend');
		expect(carte.setZoom).toHaveBeenCalledTimes(1);
		expect(surZoom).toHaveBeenCalledWith(17);
		// The next click starts from the zoom drawn.
		zoomer(1);
		expect(carte.setZoom).toHaveBeenLastCalledWith(18);
	});
});
