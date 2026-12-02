<script lang="ts">
	// « Où » of the panel (plan 04.14-11): a departement, or the distance of the radius read in the
	// sentence. Fields `c.dep` and `c.rayon`, read by `criteresDepuisFacettes` (empty `c.dep` keeps the
	// scope, `tout` clears it; an empty distance removes the radius). Moved from « Ajouter un critère ».
	import type { RayonServi } from '#lib/api/recherche.ts';
	import { DEPARTEMENTS } from '#lib/data/departements.ts';

	interface Props {
		criteres: URLSearchParams;
		rayon: RayonServi | null;
		/** Prefix of the ids: « Où » lives in an essential and in « Tous les critères ». */
		prefixe: string;
	}

	let { criteres, rayon, prefixe }: Props = $props();

	const departement = $derived(criteres.getAll('dep').length === 1 && !criteres.has('region') ? criteres.get('dep')! : '');
	const perimetreActuel = $derived(!departement && (criteres.has('dep') || criteres.has('region')));
</script>

<div class="ou">
	<div class="ligne">
		<label for="{prefixe}c-dep">Département</label>
		<select id="{prefixe}c-dep" name="c.dep" value={departement || (perimetreActuel ? '' : 'tout')}>
			{#if perimetreActuel}<option value="">Périmètre actuel</option>{/if}
			<option value="tout">Toute la France</option>
			{#each DEPARTEMENTS as d (d.code)}
				<option value={d.code}>{d.nom} ({d.code})</option>
			{/each}
		</select>
	</div>
	<div class="ligne">
		{#if rayon}
			<label for="{prefixe}c-rayon">Distance autour de {rayon.nom}, en km (1 à 50)</label>
			<input id="{prefixe}c-rayon" name="c.rayon" value={rayon.km} inputmode="numeric" autocomplete="off" />
		{:else}
			<p class="aide">Autour d’une commune : écrivez-la dans la phrase (« à moins de 20 km de Nantes »).</p>
		{/if}
	</div>
</div>

<style>
	.ou {
		display: grid;
		gap: var(--s3);
		padding: var(--s3) 0;
	}

	.ligne {
		display: grid;
		min-width: 0;
		gap: var(--s1);
	}

	label {
		font-weight: 600;
	}

	select {
		width: 100%;
	}

	select,
	input {
		box-sizing: border-box;
		max-width: 100%;
		min-height: 44px;
		padding: 0 var(--s2);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
	}

	input {
		width: 7rem;
	}

	.aide {
		margin: 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.5;
	}
</style>
