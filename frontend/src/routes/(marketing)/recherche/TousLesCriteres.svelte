<script lang="ts">
	// « Tous les critères » (plan 04.14-11, variant A): the nineteen criteria in their themes (catalogue of
	// the API) plus « Où », one `GET` form. Without JavaScript it is a section of the page
	// (`#tous-les-criteres`, each field reachable at `#critere-<cle>`); with JavaScript the same form opens
	// in a drawer (`<dialog>` shown modal: focus held inside, Échap closes, full screen under 720 px), the
	// submit button stuck at its bottom, the focus given back to the element that opened it.
	// The dialog is opened by `showModal()` only, never through `open={…}` (patterns: a bound `open` closes
	// a modal dialog silently).
	import { onMount, tick } from 'svelte';
	import type { CatalogueIndicateurs, RayonServi } from '#lib/api/recherche.ts';
	import { criteresActifs, themesDuCatalogue } from '#lib/data/recherche-criteres.ts';
	import ChampCritere from './ChampCritere.svelte';
	import ChampOu from './ChampOu.svelte';

	interface Props {
		criteres: URLSearchParams;
		catalogue: CatalogueIndicateurs;
		rayon: RayonServi | null;
		/** Receives the function that opens the drawer (on a field when given), once mounted. */
		enregistrer?: (ouvrir: (opener: HTMLElement, cle?: string) => void) => void;
	}

	let { criteres, catalogue, rayon, enregistrer }: Props = $props();

	const OUVERTS = new Set(["Prix d'achat", 'Loyers']);
	const themes = $derived(
		themesDuCatalogue(catalogue).map((t) => {
			const cles = t.indicateurs.map((i) => i.cle);
			return { ...t, actifs: criteresActifs(criteres, cles) };
		})
	);
	// Criteria the form shows are rewritten by its fields; scope, radius and sort travel hidden.
	const caches = $derived([...criteres].filter(([nom]) => !['f', 'page', 'dep', 'region', 'rayon'].includes(nom)));
	const perimetre = $derived([...criteres].filter(([nom]) => ['dep', 'region', 'rayon'].includes(nom)));

	let js = $state(false);
	let tiroir: HTMLDialogElement | undefined = $state();
	let ouvreur: HTMLElement | null = null;

	async function ouvrir(opener: HTMLElement, cle?: string) {
		ouvreur = opener;
		if (!tiroir) return;
		tiroir.showModal();
		await tick();
		const cible = cle ? tiroir.querySelector<HTMLElement>(`#critere-${cle}`) : null;
		if (cible) {
			cible.closest('details')?.setAttribute('open', '');
			cible.scrollIntoView({ block: 'center' });
			cible.querySelector<HTMLElement>('input[type=text], input[type=checkbox]')?.focus();
		}
	}

	function rendreLeFocus() {
		ouvreur?.focus();
		ouvreur = null;
	}

	onMount(() => {
		js = true;
		enregistrer?.(ouvrir);
	});
</script>

{#snippet formulaire()}
	<!-- Sent from the drawer, the page navigates on the client: the drawer closes first, never left modal. -->
	<form class="formulaire" action="/recherche" method="get" aria-label="Tous les critères" onsubmit={() => tiroir?.close()}>
		{#each caches as [nom, valeur], i (`${i}-${nom}=${valeur}`)}<input type="hidden" name={nom} value={valeur} />{/each}
		{#each perimetre as [nom, valeur], i (`p${i}-${nom}=${valeur}`)}<input type="hidden" name={nom} value={valeur} />{/each}
		<details class="theme" open>
			<summary>Où</summary>
			<ChampOu {criteres} {rayon} prefixe="t-" />
		</details>
		{#each themes as theme (theme.theme)}
			<details class="theme" open={OUVERTS.has(theme.theme) || theme.actifs > 0}>
				<summary
					>{theme.theme}<span class="detail"
						>{theme.actifs > 0 ? `${theme.actifs} actif${theme.actifs > 1 ? 's' : ''} sur ` : ''}{theme.indicateurs.length}</span
					></summary
				>
				{#each theme.indicateurs as indicateur (indicateur.cle)}
					<ChampCritere {indicateur} {criteres} prefixe="" />
				{/each}
			</details>
		{/each}
		<div class="envoi">
			<button class="bouton-primaire" type="submit">Voir les communes</button>
		</div>
	</form>
{/snippet}

{#if js}
	<dialog class="tiroir" bind:this={tiroir} onclose={rendreLeFocus} aria-labelledby="titre-tous-tiroir">
		<div class="tiroir-tete">
			<h2 id="titre-tous-tiroir">Tous les critères</h2>
			<button class="fermer" type="button" onclick={() => tiroir?.close()}>Fermer</button>
		</div>
		{@render formulaire()}
	</dialog>
{:else}
	<section class="tous" id="tous-les-criteres" aria-labelledby="titre-tous">
		<h2 id="titre-tous">Tous les critères</h2>
		{@render formulaire()}
	</section>
{/if}

<style>
	.tous {
		margin-top: var(--s6);
	}

	h2 {
		margin: 0;
		font-size: 20px;
		line-height: 1.3;
	}

	.formulaire {
		display: grid;
		gap: var(--s2);
		margin-top: var(--s3);
	}

	.theme {
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-paper);
	}

	.theme > summary {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--s2);
		min-height: 48px;
		padding: 0 var(--s4);
		border-radius: var(--radius-control);
		font-weight: 600;
		cursor: pointer;
		list-style: none;
	}

	.theme > summary::-webkit-details-marker {
		display: none;
	}

	.theme > summary::after {
		color: var(--color-muted);
		content: '+';
	}

	.theme[open] > summary::after {
		content: '−';
	}

	.theme > :global(*:not(summary)) {
		margin-right: var(--s4);
		margin-left: var(--s4);
	}

	.detail {
		margin-left: auto;
		color: var(--color-muted);
		font-size: 14px;
		font-weight: 400;
	}

	.envoi {
		position: sticky;
		bottom: 0;
		padding: var(--s3) 0;
		background: var(--color-bg);
	}

	.tiroir {
		box-sizing: border-box;
		width: min(40rem, 100vw);
		max-width: 100vw;
		height: 100dvh;
		max-height: 100dvh;
		margin: 0 0 0 auto;
		padding: var(--s4);
		border: 0;
		background: var(--color-bg);
		color: var(--color-ink);
	}

	.tiroir::backdrop {
		background: color-mix(in srgb, var(--color-ink) 40%, transparent);
	}

	.tiroir-tete {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--s2);
	}

	.fermer {
		min-width: 44px;
		min-height: 44px;
		padding: 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
		cursor: pointer;
	}

	@media (max-width: 719px) {
		.tiroir {
			width: 100vw;
		}
	}
</style>
