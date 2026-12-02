<script lang="ts">
	// The frame of a map of the site (04.10 UI contract § 2.3, drawn out in 04.11-05): the container of
	// Leaflet, one tab stop and a named group with its description, then what the page puts over the map
	// (commands, notices). No text lives in the container of Leaflet.
	//
	// The frame carries the rules every map of the site shares: the skin of Leaflet is not rendered, the
	// ground is desaturated, a tile in outage keeps its box, the parcels and their sold marks, the group
	// sold together, the selection and the commands over the map. A page sizes the frame and draws its own
	// layers (the address of the fiche) by its own rules.
	import type { Snippet } from 'svelte';

	interface Props {
		/** Accessible name of the map. */
		nom: string;
		/** What the map shows and how to move it, said to assistive technologies. */
		description: string;
		/** The container of Leaflet, given to the page. */
		vue?: HTMLDivElement;
		children?: Snippet;
	}

	let { nom, description, vue = $bindable(), children }: Props = $props();

	const id = $props.id();
	const descriptionId = `${id}-description`;
</script>

<div class="carte-cadre">
	<!-- One tab stop, a named group; no text lives in the container of Leaflet. -->
	<div class="carte-vue" role="group" aria-label={nom} aria-describedby={descriptionId} bind:this={vue}></div>
	<p id={descriptionId} class="sr-only">{description}</p>
	{@render children?.()}
</div>

<style>
	/* `isolation` keeps the panes of Leaflet (z-index up to 1000) under what the page puts above the frame. */
	.carte-cadre {
		position: relative;
		isolation: isolate;
		background: var(--color-soft);
	}

	/* Its own stacking context: the controls, its siblings, stay above every pane of Leaflet. */
	.carte-vue {
		position: relative;
		z-index: 0;
		height: 100%;
	}

	/* Controls over the map, skin of the site (§ 2.3): nothing of the skin of Leaflet. */
	.carte-cadre :global(.carte-commande) {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		box-sizing: border-box;
		min-width: 44px;
		height: 44px;
		padding: 0;
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-accent);
		font-size: 20px;
		font-weight: 600;
		line-height: 1;
		cursor: pointer;
	}

	.carte-cadre :global(.carte-commande:hover:not(:disabled)) {
		background: var(--color-accent-doux);
	}

	.carte-cadre :global(.carte-commande:disabled) {
		background: var(--color-soft);
		color: var(--color-muted);
		cursor: default;
	}

	/* Leaflet: its skin is not rendered. The container takes the ground and the type of the site, and
	   its focus ring is drawn inside the frame. */
	.carte-cadre :global(.leaflet-container) {
		background: var(--color-soft);
		font-family: inherit;
		font-size: inherit;
		line-height: inherit;
		outline-offset: -3px;
	}

	/* Ground desaturated like the picture of the fiche (C10): colour only says what we add. */
	.carte-cadre :global(.carte-fond .leaflet-tile:not(.tile-failed)) {
		filter: grayscale(1) contrast(0.92);
	}

	/* A tile in outage keeps its box: a dashed edge on the outage ground, never a mute grey area. */
	.carte-cadre :global(.tile-failed) {
		background: var(--color-panne-fond);
		outline: 1px dashed var(--color-danger);
		outline-offset: -1px;
	}

	/* Layers: classes on the SVG paths of Leaflet, coloured by tokens. A style declaration wins over the
	   presentation attributes Leaflet writes on each path. */
	.carte-cadre :global(.parcel) {
		fill: var(--color-paper);
		fill-opacity: 0;
		stroke: var(--color-neutre);
		stroke-opacity: 1;
		stroke-width: 1px;
		cursor: pointer;
	}

	@media (hover: hover) and (pointer: fine) {
		.carte-cadre :global(.parcel:hover) {
			stroke: var(--color-ink);
			stroke-width: 2px;
		}
	}

	.carte-cadre :global(.parcel-sold-mark) {
		fill: var(--color-prix-encre);
		fill-opacity: 1;
		stroke: var(--color-paper);
		stroke-opacity: 1;
		stroke-width: 2px;
		pointer-events: none;
	}

	.carte-cadre :global(.parcel-casing) {
		fill: none;
		stroke: var(--color-paper);
		stroke-opacity: 1;
	}

	.carte-cadre :global(.parcel-casing-selected) {
		stroke-width: 6px;
	}

	.carte-cadre :global(.parcel-casing-group) {
		stroke-width: 6px;
		pointer-events: none;
	}

	/* Sold together: a dashed outline and a pale fill of the Price category, never the colour alone; a
	   touch goes through to the parcel under it. */
	.carte-cadre :global(.parcel-group) {
		fill: var(--color-prix-fond);
		fill-opacity: 0.7;
		stroke: var(--color-prix-encre);
		stroke-opacity: 1;
		stroke-width: 3px;
		stroke-dasharray: 8 6;
		pointer-events: none;
	}

	.carte-cadre :global(.parcel-selected) {
		fill: var(--color-accent-doux);
		fill-opacity: 0.75;
		stroke: var(--color-ink);
		stroke-opacity: 1;
		stroke-width: 3px;
	}
</style>
