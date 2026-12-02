// A layer of tiles read by a function (04.10, drawn out in 04.11-05): each tile asks its read with its
// coordinates and the signal of the page; a tile that was not read is never an empty tile, it is marked,
// put in the register of outages and can be asked again; a rate limit gives its delay back. Leaflet is
// a fake `L` whose `GridLayer.extend` keeps the prototype, as in `chargeur-carte.test.ts`.
import { describe, expect, it, vi } from 'vitest';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
import { grilleDeTuiles, type IssueTuile } from './grille-tuiles';

type Ecouteur = (evenement: unknown) => void;

/** `L.GridLayer.extend(proto)`: a class with the prototype given, its options kept, evented. */
function fauxL() {
	class GridLayer {
		options: unknown;
		ecouteurs = new Map<string, Ecouteur[]>();
		constructor(options: unknown) {
			this.options = options;
		}
		on(type: string, fn: Ecouteur) {
			this.ecouteurs.set(type, [...(this.ecouteurs.get(type) ?? []), fn]);
			return this;
		}
		fire(type: string, evenement: unknown) {
			for (const fn of this.ecouteurs.get(type) ?? []) fn(evenement);
		}
		static extend(proto: object) {
			const Fille = class extends GridLayer {};
			Object.assign(Fille.prototype, proto);
			return Fille;
		}
	}
	return { GridLayer } as unknown as Leaflet;
}

interface Lecture<T> {
	coords: { z: number; x: number; y: number };
	signal: AbortSignal;
	repondre: (issue: IssueTuile<T>) => Promise<void>;
}

/** A read whose answers the test gives, one per call, when it wants. */
function lectureManuelle<T>() {
	const lectures: Lecture<T>[] = [];
	const lire = vi.fn(
		(coords: { z: number; x: number; y: number }, signal: AbortSignal) =>
			new Promise<IssueTuile<T>>((resoudre) => {
				lectures.push({
					coords,
					signal,
					// The answer, then the turn of the promise chain of the layer.
					repondre: async (issue) => {
						resoudre(issue);
						await new Promise((r) => setTimeout(r, 0));
					}
				});
			})
	);
	return { lire, lectures };
}

function monter<T>(reglages: { entiere?: (donnees: T) => boolean } = {}) {
	const { lire, lectures } = lectureManuelle<T>();
	const abandon = new AbortController();
	const espions = { verser: vi.fn(), retirer: vi.fn(), suivreEchec: vi.fn(), surLimite: vi.fn() };
	const grille = grilleDeTuiles<T>(fauxL(), { minZoom: 16, maxZoom: 19, className: 'couche-parcelles' }, { lire, signal: abandon.signal, ...espions, ...reglages });
	const couche = grille.couche as unknown as {
		options: unknown;
		createTile: (coords: { z: number; x: number; y: number }, fini: (erreur: Error | undefined, tuile: HTMLElement) => void) => HTMLElement;
		fire: (type: string, evenement: unknown) => void;
	};
	return { grille, couche, lire, lectures, abandon, ...espions };
}

const COORDS = { z: 18, x: 130000, y: 90000 };
const CLE = '18/130000/90000';

describe('grilleDeTuiles', () => {
	it('the layer keeps the options given; each tile created asks its read with its coordinates and the signal of the page', () => {
		const { couche, lire, lectures, abandon } = monter();
		expect(couche.options).toEqual({ minZoom: 16, maxZoom: 19, className: 'couche-parcelles' });
		const tuile = couche.createTile(COORDS, vi.fn());
		expect(tuile.tagName).toBe('DIV');
		expect(lire).toHaveBeenCalledTimes(1);
		expect(lectures[0].coords).toBe(COORDS);
		expect(lectures[0].signal).toBe(abandon.signal);
	});

	it('read: the data are poured by key, the tile loses its outage mark and leaves the register, Leaflet is told it is done', async () => {
		const { couche, lectures, verser, suivreEchec } = monter<{ n: number }>();
		const fini = vi.fn();
		const tuile = couche.createTile(COORDS, fini);
		tuile.classList.add('tile-failed');
		await lectures[0].repondre({ kind: 'ok', donnees: { n: 3 } });
		expect(verser).toHaveBeenCalledWith(CLE, { n: 3 });
		expect(tuile.classList.contains('tile-failed')).toBe(false);
		expect(suivreEchec).toHaveBeenCalledWith(CLE, false);
		expect(fini).toHaveBeenCalledWith(undefined, tuile);
	});

	it('outage: the tile is marked and its key enters the register; nothing is poured; Leaflet is told the error', async () => {
		const { couche, lectures, verser, suivreEchec, surLimite } = monter();
		const fini = vi.fn();
		const tuile = couche.createTile(COORDS, fini);
		await lectures[0].repondre({ kind: 'panne' });
		expect(tuile.classList.contains('tile-failed')).toBe(true);
		expect(suivreEchec).toHaveBeenCalledWith(CLE, true);
		expect(verser).not.toHaveBeenCalled();
		expect(surLimite).not.toHaveBeenCalled();
		expect(fini.mock.calls[0][0]).toBeInstanceOf(Error);
		expect(fini.mock.calls[0][1]).toBe(tuile);
	});

	it('rate limit: the served delay is given back, the tile is not marked and enters no register', async () => {
		const { couche, lectures, verser, suivreEchec, surLimite } = monter();
		const tuile = couche.createTile(COORDS, vi.fn());
		await lectures[0].repondre({ kind: 'limite', retryAfter: 30 });
		expect(surLimite).toHaveBeenCalledWith(30);
		expect(tuile.classList.contains('tile-failed')).toBe(false);
		expect(suivreEchec).not.toHaveBeenCalled();
		expect(verser).not.toHaveBeenCalled();
	});

	it('a tile that left the view before its answer: nothing is poured, the page is told it left', async () => {
		const { couche, lectures, verser, retirer, suivreEchec } = monter();
		couche.createTile(COORDS, vi.fn());
		couche.fire('tileunload', { coords: COORDS });
		expect(retirer).toHaveBeenCalledWith(CLE);
		await lectures[0].repondre({ kind: 'ok', donnees: {} });
		expect(verser).not.toHaveBeenCalled();
		expect(suivreEchec).not.toHaveBeenCalled();
	});

	it('the page closed (signal aborted) before the answer: nothing is poured', async () => {
		const { couche, lectures, verser, abandon } = monter();
		couche.createTile(COORDS, vi.fn());
		abandon.abort();
		await lectures[0].repondre({ kind: 'ok', donnees: {} });
		expect(verser).not.toHaveBeenCalled();
	});

	it('relire reads again a tile in outage only, without telling Leaflet twice', async () => {
		const { grille, couche, lire, lectures, verser } = monter<{ n: number }>();
		const fini = vi.fn();
		couche.createTile(COORDS, fini);
		couche.createTile({ z: 18, x: 1, y: 2 }, vi.fn());
		await lectures[0].repondre({ kind: 'panne' });
		await lectures[1].repondre({ kind: 'ok', donnees: { n: 1 } });
		grille.relire('18/1/2');
		expect(lire).toHaveBeenCalledTimes(2);
		grille.relire(CLE);
		expect(lire).toHaveBeenCalledTimes(3);
		expect(lectures[2].coords).toBe(COORDS);
		await lectures[2].repondre({ kind: 'ok', donnees: { n: 2 } });
		expect(verser).toHaveBeenLastCalledWith(CLE, { n: 2 });
		expect(fini).toHaveBeenCalledTimes(1);
		// Read now: it is not asked again.
		grille.relire(CLE);
		expect(lire).toHaveBeenCalledTimes(3);
	});

	it('a tile read but not whole (its sales in outage) can be read again; a tile gone cannot', async () => {
		const { grille, couche, lire, lectures } = monter<{ entiere: boolean }>({ entiere: (d) => d.entiere });
		couche.createTile(COORDS, vi.fn());
		await lectures[0].repondre({ kind: 'ok', donnees: { entiere: false } });
		grille.relire(CLE);
		expect(lire).toHaveBeenCalledTimes(2);
		await lectures[1].repondre({ kind: 'ok', donnees: { entiere: true } });
		grille.relire(CLE);
		expect(lire).toHaveBeenCalledTimes(2);
		couche.createTile({ z: 18, x: 5, y: 5 }, vi.fn());
		await lectures[2].repondre({ kind: 'panne' });
		couche.fire('tileunload', { coords: { z: 18, x: 5, y: 5 } });
		grille.relire('18/5/5');
		expect(lire).toHaveBeenCalledTimes(3);
	});
});
