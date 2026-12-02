<script lang="ts">
	// The zoom buttons over a map of the site (04.10 UI contract § 2.3, drawn out in 04.11-05): the skin
	// of the site (`.carte-commande`, in `CarteCadre`), nothing of the skin of Leaflet. Their names come
	// from the page; each is disabled at its bound of the map.
	interface Props {
		/** The zoom the buttons follow: the one asked, not the one drawn. */
		zoom: number;
		min: number;
		max: number;
		/** Accessible names of « + » and « − ». */
		nomPlus: string;
		nomMoins: string;
		onzoom: (pas: 1 | -1) => void;
	}

	let { zoom, min, max, nomPlus, nomMoins, onzoom }: Props = $props();
</script>

<div class="carte-zoom">
	<button type="button" class="carte-commande" aria-label={nomPlus} disabled={zoom >= max} onclick={() => onzoom(1)}>
		<span aria-hidden="true">+</span>
	</button>
	<button type="button" class="carte-commande" aria-label={nomMoins} disabled={zoom <= min} onclick={() => onzoom(-1)}>
		<span aria-hidden="true">−</span>
	</button>
</div>

<style>
	/* Controls over the map, skin of the site (§ 2.3): nothing of the skin of Leaflet. */
	.carte-zoom {
		position: absolute;
		top: var(--s2);
		right: var(--s2);
		z-index: 1;
		display: flex;
		flex-direction: column;
		gap: var(--s2);
	}
</style>
