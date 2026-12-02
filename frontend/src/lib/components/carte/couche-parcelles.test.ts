// The parcels of a map and their sold marks (04.10, drawn out in 04.11-05): a parcel across two tiles is
// drawn once and leaves with the last tile that carries it; a parcel without a sale has no mark; the
// radius of the marks follows the zoom. Leaflet is a fake `L`, as in `chargeur-carte.test.ts`.
import { describe, expect, it, vi } from 'vitest';
import type { ParcelleCarte } from '#lib/api/carte-parcelles.ts';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
import { coucheParcelles, rayonMarque } from './couche-parcelles';

interface Trace {
	sommets: unknown;
	options: Record<string, unknown>;
	surClic: ((evenement: unknown) => void) | null;
	ajoute: boolean;
	rayon?: number;
}

function fauxL() {
	const traces: Trace[] = [];
	const marques: Trace[] = [];
	const rendus: unknown[] = [];
	const objet = (liste: Trace[], sommets: unknown, options: Record<string, unknown>) => {
		const trace: Trace & Record<string, unknown> = {
			sommets,
			options,
			surClic: null,
			ajoute: false,
			rayon: options.radius as number | undefined,
			on: (type: string, fn: (evenement: unknown) => void) => {
				if (type === 'click') trace.surClic = fn;
				return trace;
			},
			addTo: () => ((trace.ajoute = true), trace),
			remove: () => ((trace.ajoute = false), trace),
			setRadius: (r: number) => ((trace.rayon = r), trace)
		};
		liste.push(trace);
		return trace;
	};
	const L = {
		svg: (options: unknown) => {
			const rendu = { svg: options };
			rendus.push(rendu);
			return rendu;
		},
		polygon: (sommets: unknown, options: Record<string, unknown>) => objet(traces, sommets, options),
		circleMarker: (centre: unknown, options: Record<string, unknown>) => objet(marques, centre, options),
		GeoJSON: { coordsToLatLngs: (coordonnees: unknown) => coordonnees },
		DomEvent: { stopPropagation: vi.fn() }
	};
	return { L: L as unknown as Leaflet & { DomEvent: { stopPropagation: ReturnType<typeof vi.fn> } }, traces, marques, rendus };
}

function parcelle(id: string, ventes: number | null): ParcelleCarte {
	return {
		type: 'Feature',
		id,
		geometry: { type: 'Polygon', coordinates: [[[-3.5002, 46.49986], [-3.4998, 46.49986], [-3.4998, 46.50014], [-3.5002, 46.49986]]] },
		properties: { id_parcelle: id, contenance: 450, etiquette: [-3.5, 46.5], ventes }
	};
}

function monter(zoom = 18) {
	const faux = fauxL();
	const carte = { zoom, getZoom: () => carte.zoom };
	const choisir = vi.fn();
	const nouvelle = vi.fn();
	const couche = coucheParcelles(faux.L, carte as never, { volet: 'parcelles', voletMarques: 'pastilles', choisir, nouvelle });
	return { ...faux, carte, choisir, nouvelle, couche };
}

describe('coucheParcelles', () => {
	it('draws each parcel in its pane with its renderer and class, interactive; a click chooses it, never the map under it', () => {
		const { couche, traces, rendus, choisir, L } = monter();
		const p = parcelle('00000000ZA0001', 0);
		couche.verser('18/1/1', [p], true);
		expect(traces).toHaveLength(1);
		expect(traces[0].options).toEqual({ renderer: rendus[0], pane: 'parcelles', className: 'parcel' });
		expect(rendus[0]).toEqual({ svg: { pane: 'parcelles' } });
		expect(traces[0].ajoute).toBe(true);
		const evenement = { type: 'click' };
		traces[0].surClic!(evenement);
		expect(L.DomEvent.stopPropagation).toHaveBeenCalledWith(evenement);
		expect(choisir).toHaveBeenCalledWith(p);
	});

	it('a parcel across two tiles is drawn once, told once, and leaves with the last tile that carries it', () => {
		const { couche, traces, nouvelle } = monter();
		const p = parcelle('00000000ZA0001', 2);
		couche.verser('18/1/1', [p], true);
		couche.verser('18/1/2', [p], true);
		expect(traces).toHaveLength(1);
		expect(nouvelle).toHaveBeenCalledTimes(1);
		expect(couche.dessinees().map((d) => d.id)).toEqual(['00000000ZA0001']);
		couche.retirer('18/1/1');
		expect(traces[0].ajoute).toBe(true);
		couche.retirer('18/1/2');
		expect(traces[0].ajoute).toBe(false);
		expect(couche.dessinees()).toEqual([]);
	});

	it('a sold mark at the served label point, only from a tile whose sales were read; none for zero or unknown sales', () => {
		const { couche, marques, rendus } = monter(18);
		couche.verser('18/1/1', [parcelle('00000000ZA0001', 0), parcelle('00000000ZA0002', null), parcelle('00000000ZA0003', 1)], true);
		expect(marques).toHaveLength(1);
		expect(marques[0].sommets).toEqual([46.5, -3.5]);
		expect(marques[0].options).toEqual({ renderer: rendus[1], pane: 'pastilles', interactive: false, radius: 5, className: 'parcel-sold-mark' });
		expect(rendus[1]).toEqual({ svg: { pane: 'pastilles' } });
		// Sales not read by the first tile: no mark; read by a second tile: the mark comes, once.
		couche.verser('18/2/2', [parcelle('00000000ZA0004', 3)], false);
		expect(marques).toHaveLength(1);
		couche.verser('18/2/3', [parcelle('00000000ZA0004', 3)], true);
		couche.verser('18/2/4', [parcelle('00000000ZA0004', 3)], true);
		expect(marques).toHaveLength(2);
		// The mark leaves with its parcel.
		couche.retirer('18/1/1');
		expect(marques[0].ajoute).toBe(false);
	});

	it('the radius of the marks follows the zoom as in 4.10: 3 at the widest zoom of the parcels, 5 above', () => {
		expect(rayonMarque(16)).toBe(3);
		expect(rayonMarque(17)).toBe(5);
		expect(rayonMarque(19)).toBe(5);
		const { couche, marques, carte } = monter(16);
		couche.verser('16/1/1', [parcelle('00000000ZA0001', 1)], true);
		expect(marques[0].rayon).toBe(3);
		carte.zoom = 18;
		couche.suivreZoom(18);
		expect(marques[0].rayon).toBe(5);
	});
});
