<script lang="ts">
	// « Affiner » (plan 04.14-11, variant A of `maquette/criteres-v2.html`): four essential buttons (Où,
	// Prix d'achat, Loyer, Énergie (DPE)), each a `<details>` holding a plain `GET` form with its own fields
	// and the other parameters as hidden fields, then « Tous les critères · 19 », a link to the complete
	// section (`#tous-les-criteres`) that JavaScript turns into the drawer. A dot of count says how many
	// criteria of an essential are active. The fields and their order come from the catalogue of the API.
	import type { CatalogueIndicateurs, RayonServi } from '#lib/api/recherche.ts';
	import {
		ESSENTIELS,
		criteresActifs,
		indicateursDeLEssentiel,
		parametresAGarder
	} from '#lib/data/recherche-criteres.ts';
	import ChampCritere from './ChampCritere.svelte';
	import ChampOu from './ChampOu.svelte';

	interface Props {
		criteres: URLSearchParams;
		catalogue: CatalogueIndicateurs;
		rayon: RayonServi | null;
		/** Opens the drawer of « Tous les critères » (JavaScript only); the link works without it. */
		ouvrirTout?: (opener: HTMLElement) => void;
	}

	let { criteres, catalogue, rayon, ouvrirTout }: Props = $props();

	const essentiels = $derived(
		ESSENTIELS.map((e) => {
			const indicateurs = indicateursDeLEssentiel(catalogue, e);
			const cles = indicateurs.map((i) => i.cle);
			return { libelle: e.libelle, indicateurs, cles, actifs: criteresActifs(criteres, cles) };
		})
	);
	const nbOu = $derived(criteres.getAll('dep').length + criteres.getAll('region').length + criteres.getAll('rayon').length);
	// Every parameter but the page: `c.dep` decides the scope (empty keeps the carried one, `tout` clears it).
	const garderPourOu = $derived([...criteres].filter(([nom]) => nom !== 'page'));

	function ouvrir(event: MouseEvent) {
		if (!ouvrirTout) return;
		event.preventDefault();
		ouvrirTout(event.currentTarget as HTMLElement);
	}
</script>

<div class="affiner" role="group" aria-label="Affiner la recherche">
	<details class="essentiel" name="essentiels">
		<summary>Où{#if nbOu > 0}<span class="compteur"><span class="sr-only">, actifs :</span> {nbOu}</span>{/if}</summary>
		<form class="pop" action="/recherche" method="get" aria-label="Où">
			{#each garderPourOu as [nom, valeur], i (`${i}-${nom}=${valeur}`)}
				<input type="hidden" name={nom} value={valeur} />
			{/each}
			<ChampOu {criteres} {rayon} prefixe="e-" />
			<button class="bouton-primaire" type="submit">Appliquer</button>
		</form>
	</details>
	{#each essentiels as essentiel (essentiel.libelle)}
		<details class="essentiel" name="essentiels">
			<summary
				>{essentiel.libelle}{#if essentiel.actifs > 0}<span class="compteur"
						><span class="sr-only">, actifs :</span> {essentiel.actifs}</span
					>{/if}</summary
			>
			<form class="pop" action="/recherche" method="get" aria-label={essentiel.libelle}>
				{#each parametresAGarder(criteres, essentiel.cles) as [nom, valeur], i (`${i}-${nom}=${valeur}`)}
					<input type="hidden" name={nom} value={valeur} />
				{/each}
				{#each essentiel.indicateurs as indicateur (indicateur.cle)}
					<ChampCritere {indicateur} {criteres} prefixe="e-" />
				{/each}
				<button class="bouton-primaire" type="submit">Appliquer</button>
			</form>
		</details>
	{/each}
	<a class="essentiel tous" href="#tous-les-criteres" onclick={ouvrir}>Tous les critères · {catalogue.indicateurs.length}</a>
</div>

<style>
	.affiner {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		gap: var(--s2);
		margin-top: var(--s3);
	}

	.essentiel > summary,
	.tous {
		display: inline-flex;
		align-items: center;
		gap: var(--s1);
		min-height: 44px;
		padding: 0 var(--s4);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-weight: 500;
		cursor: pointer;
		list-style: none;
		white-space: nowrap;
	}

	.essentiel > summary::-webkit-details-marker {
		display: none;
	}

	.essentiel[open] > summary {
		border-color: var(--color-accent);
		background: var(--color-accent-doux);
	}

	.tous {
		border-color: var(--color-accent);
		color: var(--color-accent);
		font-weight: 600;
		text-decoration: none;
	}

	.essentiel > summary:focus-visible,
	.tous:focus-visible {
		outline: 2px solid var(--color-focus);
		outline-offset: 2px;
	}

	.compteur {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 22px;
		padding: 0 var(--s1);
		border-radius: var(--radius-badge);
		background: var(--color-accent);
		color: var(--color-paper);
		font-size: 14px;
	}

	.essentiel[open] {
		flex-basis: 100%;
	}

	.pop {
		display: grid;
		gap: var(--s2);
		max-width: 44rem;
		margin-top: var(--s2);
		padding: var(--s2) var(--s4) var(--s4);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-paper);
	}

	.pop button {
		justify-self: start;
	}

	.sr-only {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip: rect(0 0 0 0);
		white-space: nowrap;
	}
</style>
