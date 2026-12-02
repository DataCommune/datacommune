// A layer of tiles read by a function (04.10, drawn out in 04.11-05): the parcels of the address fiche
// today, the outlines and the parcels of the national map tomorrow. Each tile asks its read with its
// coordinates and the signal of the page; a read answers `ok`, `limite` or `panne` and never throws.
//
// A tile that was not read is never an empty tile: it is marked (`tile-failed`), its key enters the
// register of outages of the page, and it can be asked again (`relire`). A rate limit gives its served
// delay back and marks nothing. A tile that left the view, or a page that closed, before its answer
// pours nothing.
//
// Leaflet is handed to the function (`chargerLeaflet`): this file takes only its types from the package.
import type { Coords, DoneCallback, GridLayer, GridLayerOptions, TileEvent } from 'leaflet';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
import { cleDe } from './fabrique-carte';

/** The three outcomes of a read of a tile, never thrown at the screen. */
export type IssueTuile<T> = { kind: 'ok'; donnees: T } | { kind: 'limite'; retryAfter: number | null } | { kind: 'panne' };

export interface ReglagesGrille<T> {
	/** Reads one tile; the signal is that of the page. */
	lire: (coords: Coords, signal: AbortSignal) => Promise<IssueTuile<T>>;
	signal: AbortSignal;
	/** The data of a tile read, by its key `z/x/y`. */
	verser: (cle: string, donnees: T) => void;
	/** The tile left the view: what it brought goes with it. */
	retirer: (cle: string) => void;
	/** The register of outages: a tile enters it (true) or leaves it (false), by its key. */
	suivreEchec: (cle: string, enEchec: boolean) => void;
	/** The served delay of a rate limit; null when the service gives none. */
	surLimite: (retryAfter: number | null) => void;
	/** A tile read whose data are not whole (the sales of its parcels in outage) can be asked again too. */
	entiere?: (donnees: T) => boolean;
}

export interface Grille {
	couche: GridLayer;
	/** Reads a tile in outage again (T-41), without the done callback of Leaflet, already called. */
	relire: (cle: string) => void;
}

export function grilleDeTuiles<T>(L: Leaflet, options: GridLayerOptions, reglages: ReglagesGrille<T>): Grille {
	const { signal } = reglages;
	const entiere = reglages.entiere ?? (() => true);
	/** The tiles of the view, by key: the read of each, asked again by `relire`. */
	const lecteurs = new Map<string, () => void>();
	/** Tiles of the view not read, or read without their whole data. */
	const aRelire = new Set<string>();

	const Couche: new (options: GridLayerOptions) => GridLayer = L.GridLayer.extend({
		createTile(coords: Coords, fini: DoneCallback) {
			const tuile = document.createElement('div');
			const cle = cleDe(coords);
			const lire = (premiere: boolean) =>
				void reglages.lire(coords, signal).then((issue) => {
					// The tile left the view (or the page closed) before its answer: nothing to draw.
					if (signal.aborted || !lecteurs.has(cle)) return;
					if (issue.kind === 'ok') {
						tuile.classList.remove('tile-failed');
						reglages.suivreEchec(cle, false);
						if (entiere(issue.donnees)) aRelire.delete(cle);
						else aRelire.add(cle);
						reglages.verser(cle, issue.donnees);
						if (premiere) fini(undefined, tuile);
						return;
					}
					if (issue.kind === 'limite') reglages.surLimite(issue.retryAfter);
					else {
						tuile.classList.add('tile-failed');
						aRelire.add(cle);
						reglages.suivreEchec(cle, true);
					}
					if (premiere) fini(new Error(issue.kind), tuile);
				});
			lecteurs.set(cle, () => lire(false));
			lire(true);
			return tuile;
		}
	});
	const couche = new Couche(options);
	couche.on('tileunload', (evenement: TileEvent) => {
		const cle = cleDe(evenement.coords);
		lecteurs.delete(cle);
		aRelire.delete(cle);
		reglages.retirer(cle);
	});
	return {
		couche,
		relire: (cle) => {
			if (aRelire.has(cle)) lecteurs.get(cle)?.();
		}
	};
}
