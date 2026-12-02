// The common pieces of a Leaflet map of the site, drawn out of the parcel map of the address fiche
// (04.10) for the national map (04.11-05): the options of the map, its panes, the relayed ground, an
// outline with a paper edging and the zoom asked by the buttons. Nothing here knows an address.
//
// Leaflet is handed to each function (`chargerLeaflet`, a classic script asked again by T-39): this
// file takes only its types from the package.
import type {
	Coords,
	LayerGroup,
	LatLngExpression,
	Map as CarteLeaflet,
	MapOptions,
	Polygon,
	Renderer,
	TileEvent,
	TileLayer,
	TileLayerOptions
} from 'leaflet';
import type { Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';

/** Where the map opens and how far it goes; without `maxBounds`, the map is held in no bounds. */
export type BornesCarte = Required<Pick<MapOptions, 'center' | 'zoom' | 'minZoom' | 'maxZoom'>> & Pick<MapOptions, 'maxBounds'>;

/** A polygon or a multipolygon of GeoJSON, as the API serves them. */
export type GeometrieSurface =
	| { type: 'Polygon'; coordinates: readonly unknown[] }
	| { type: 'MultiPolygon'; coordinates: readonly unknown[] };

/**
 * The options of a map of the site: whole zoom steps, none of the skin of Leaflet (its own controls and
 * attribution are not drawn), every gesture but the box zoom, and no animation under a reduced motion.
 */
export function optionsCarte(reduit: boolean, bornes: BornesCarte): MapOptions {
	return {
		center: bornes.center,
		zoom: bornes.zoom,
		minZoom: bornes.minZoom,
		maxZoom: bornes.maxZoom,
		zoomSnap: 1,
		zoomDelta: 1,
		...(bornes.maxBounds ? { maxBounds: bornes.maxBounds } : {}),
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
		zoomAnimation: !reduit,
		fadeAnimation: !reduit,
		markerZoomAnimation: !reduit,
		inertia: !reduit,
		preferCanvas: false
	};
}

/**
 * The panes of the map, each at its rank (`[name, z-index]`, bottom to top). The drawing is for the eye
 * only: what it shows is said by the lines and the panel of the page, so every pane, the tiles
 * included, is hidden from assistive technologies.
 */
export function creerVolets(carte: CarteLeaflet, volets: ReadonlyArray<readonly [string, string]>) {
	for (const [nom, rang] of volets) {
		const pane = carte.createPane(nom);
		pane.style.zIndex = rang;
		pane.setAttribute('aria-hidden', 'true');
	}
	carte.getPane('tilePane')?.setAttribute('aria-hidden', 'true');
}

/** The key of a tile, `z/x/y`: the registers of tiles in outage are kept by it. */
export const cleDe = (coords: Coords) => `${coords.z}/${coords.x}/${coords.y}`;

/**
 * The ground: same origin, no Retina doubling and one ring of kept tiles (traffic of the relay). A tile
 * in outage keeps its box, marked; Leaflet already gives each tile an empty `alt`. *suivre* is told each
 * tile that enters or leaves the outage, by its key. The layer is returned, not added.
 */
export function coucheFond(
	L: Leaflet,
	gabarit: string,
	zooms: Required<Pick<TileLayerOptions, 'minZoom' | 'maxZoom'>>,
	suivre: (cle: string, enEchec: boolean) => void
): TileLayer {
	const fond = L.tileLayer(gabarit, { minZoom: zooms.minZoom, maxZoom: zooms.maxZoom, detectRetina: false, keepBuffer: 1, className: 'carte-fond' });
	fond.on('tileerror', (evenement: TileEvent) => {
		evenement.tile.classList.add('tile-failed');
		suivre(cleDe(evenement.coords), true);
	});
	fond.on('tileload', (evenement: TileEvent) => {
		evenement.tile.classList.remove('tile-failed');
		suivre(cleDe(evenement.coords), false);
	});
	fond.on('tileunload', (evenement: TileEvent) => suivre(cleDe(evenement.coords), false));
	return fond;
}

/** The rings of a served surface, as Leaflet draws them. */
export const sommetsDe = (L: Leaflet, geometrie: GeometrieSurface) =>
	L.GeoJSON.coordsToLatLngs(geometrie.coordinates as unknown[], geometrie.type === 'Polygon' ? 1 : 2) as LatLngExpression[][];

/**
 * An outline over the map: a paper edging under the stroke keeps it readable on any ground. Two
 * polygons in *couche*, the edging (`parcel-casing` and *lisere*) first, never interactive.
 */
export function tracerAvecLisere(
	L: Leaflet,
	couche: LayerGroup,
	geometrie: GeometrieSurface,
	trace: { renderer: Renderer; pane: string; classes: string; lisere: string }
): Polygon[] {
	return [`parcel-casing ${trace.lisere}`, trace.classes].map((className) =>
		L.polygon(sommetsDe(L, geometrie), { renderer: trace.renderer, pane: trace.pane, interactive: false, className }).addTo(couche)
	);
}

/**
 * The zoom asked by the buttons and not reached yet: Leaflet drops a zoom asked during its animation.
 * Returns the step of a button: one step per click, however fast the clicks, bounded by the map; the
 * buttons follow the zoom asked (*surCible*), not the one drawn. *surZoom* is told the zoom reached.
 */
export function suivreZoomVise(
	carte: CarteLeaflet,
	element: HTMLElement,
	suivi: { surCible: (zoom: number) => void; surZoom: (zoom: number) => void }
): (pas: 1 | -1) => void {
	let zoomVise: number | null = null;
	// A gesture on the map itself (wheel, double click, pinch, keys) supersedes the zoom the buttons
	// queued: without this, the end of the queue took the map back and undid a wheel that came between
	// two steps (seen in Firefox and WebKit, matrix of 04.10-10).
	for (const geste of ['wheel', 'dblclick', 'pointerdown', 'keydown']) {
		element.addEventListener(geste, () => (zoomVise = null), { capture: true, passive: true });
	}
	carte.on('zoomend', () => {
		// A click during the animation was dropped by Leaflet: the zoom asked last is reached now.
		if (zoomVise !== null && carte.getZoom() !== zoomVise) {
			carte.setZoom(zoomVise);
			return;
		}
		zoomVise = null;
		suivi.surZoom(carte.getZoom());
	});
	return (pas) => {
		const cible = Math.min(carte.getMaxZoom(), Math.max(carte.getMinZoom(), (zoomVise ?? carte.getZoom()) + pas));
		zoomVise = cible;
		suivi.surCible(cible);
		carte.setZoom(cible);
	};
}
