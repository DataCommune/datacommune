// The parcels of a map and their sold marks (04.10, drawn out in 04.11-05), poured tile by tile by a
// grid (`grilleDeTuiles`). The layers are SVG paths styled by classes and tokens (`.parcel`,
// `.parcel-sold-mark`, rules of `CarteCadre`), never by colours handed to Leaflet. Nothing is written
// on the map: no popup, no tooltip, no price.
//
// A parcel across several tiles is drawn once and leaves with the last tile that carries it. A click
// on a parcel chooses it (*choisir*); a parcel drawn for the first time is told to the page
// (*nouvelle*), which knows what it means to it (the parcel of the address, for the fiche).
//
// Leaflet is handed to the function (`chargerLeaflet`): this file takes only its types from the package.
import type { CircleMarker, Map as CarteLeaflet, Polygon } from 'leaflet';
import { ZOOM_MIN, type ParcelleCarte } from '#lib/api/carte-parcelles.ts';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
import { sommetsDe } from './fabrique-carte';

/** Diameter of a sold mark: 10 px, 6 px at the widest zoom where the parcels are the smallest. */
export const rayonMarque = (z: number) => (z <= ZOOM_MIN ? 3 : 5);

export interface CoucheParcelles {
	/** The parcels of a tile; *ventesLues*: its sales were read, so its sold marks can be drawn. */
	verser: (cle: string, parcelles: ParcelleCarte[], ventesLues: boolean) => void;
	/** The tile left the view: its parcels go, unless another tile of the view carries them. */
	retirer: (cle: string) => void;
	/** The zoom reached: the radius of the marks follows it. */
	suivreZoom: (zoom: number) => void;
	/** The parcels drawn now, in no order. */
	dessinees: () => ParcelleCarte[];
}

export function coucheParcelles(
	L: Leaflet,
	carte: CarteLeaflet,
	reglages: { volet: string; voletMarques: string; choisir: (p: ParcelleCarte) => void; nouvelle?: (p: ParcelleCarte) => void }
): CoucheParcelles {
	const rendu = L.svg({ pane: reglages.volet });
	const renduMarques = L.svg({ pane: reglages.voletMarques });
	const dessinees = new Map<string, { parcelle: ParcelleCarte; trace: Polygon; tuiles: Set<string>; marque: CircleMarker | null }>();
	const parTuile = new Map<string, string[]>();

	/** The sold mark of a parcel, at its served label point; only from a tile whose sales were read. */
	function marquer(p: ParcelleCarte, entree: { marque: CircleMarker | null }) {
		if (entree.marque || (p.properties.ventes ?? 0) < 1) return;
		const [lon, lat] = p.properties.etiquette;
		entree.marque = L.circleMarker([lat, lon], {
			renderer: renduMarques,
			pane: reglages.voletMarques,
			interactive: false,
			radius: rayonMarque(carte.getZoom()),
			className: 'parcel-sold-mark'
		}).addTo(carte);
	}

	return {
		verser(cle, parcelles, ventesLues) {
			parTuile.set(cle, parcelles.map((p) => p.id));
			for (const p of parcelles) {
				const connue = dessinees.get(p.id);
				if (connue) {
					connue.tuiles.add(cle);
					if (ventesLues) marquer(p, connue);
					continue;
				}
				const trace = L.polygon(sommetsDe(L, p.geometry), { renderer: rendu, pane: reglages.volet, className: 'parcel' });
				trace.on('click', (evenement) => {
					L.DomEvent.stopPropagation(evenement);
					reglages.choisir(p);
				});
				trace.addTo(carte);
				const entree = { parcelle: p, trace, tuiles: new Set([cle]), marque: null };
				dessinees.set(p.id, entree);
				if (ventesLues) marquer(p, entree);
				reglages.nouvelle?.(p);
			}
		},
		retirer(cle) {
			for (const id of parTuile.get(cle) ?? []) {
				const connue = dessinees.get(id);
				if (!connue) continue;
				connue.tuiles.delete(cle);
				if (connue.tuiles.size > 0) continue;
				connue.trace.remove();
				connue.marque?.remove();
				dessinees.delete(id);
			}
			parTuile.delete(cle);
		},
		suivreZoom(zoom) {
			for (const { marque } of dessinees.values()) marque?.setRadius(rayonMarque(zoom));
		},
		dessinees: () => [...dessinees.values()].map((entree) => entree.parcelle)
	};
}
