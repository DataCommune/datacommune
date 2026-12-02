<script lang="ts">
	// One criterion of the panel (plan 04.14-11, variant A): its short label, the site's info button
	// (definition, unit, source), an explicit direction (au plus / au moins / entre) and a value whose unit
	// is a suffix in the field and is said in its accessible name; classes (zone ABC, DPE) are boxes in the
	// colours of the site's DPE scale. Everything comes from the catalogue of the API; the field writes
	// `c.<cle>.sens` and `c.<cle>.v` (`c.<cle>.v2`), or `c.<cle>.in`, read by `criteresDepuisFacettes`.
	// « entre » shows its second bound by CSS alone (`:has`), so it works without JavaScript.
	import type { IndicateurCatalogue } from '#lib/api/recherche.ts';
	import IconInfo from '#lib/components/ds/icons/IconInfo.svelte';
	import { etatDuCritere } from '#lib/data/recherche-criteres.ts';

	interface Props {
		indicateur: IndicateurCatalogue;
		criteres: URLSearchParams;
		/** Prefix of the ids: the same criterion lives in an essential and in « Tous les critères ». */
		prefixe: string;
	}

	let { indicateur, criteres, prefixe }: Props = $props();

	const NBSP = String.fromCharCode(0xa0);
	const UNITES_DITES: Record<string, string> = {
		'€/m²': 'en euros par mètre carré',
		'€/m²/mois': 'en euros par mètre carré et par mois',
		'%': 'en pourcentage',
		habitants: 'en habitants',
		'hab./km²': 'en habitants par kilomètre carré',
		'€ par an': 'en euros par an'
	};
	const CLASSES_AFFICHEES: Record<string, string> = { Abis: 'A bis' };

	const id = $derived(`${prefixe}critere-${indicateur.cle}`);
	const etat = $derived(etatDuCritere(criteres, indicateur.cle));
	const sensHaut = $derived(etat.sens === 'lt' ? 'lt' : 'lte');
	const sensBas = $derived(etat.sens === 'gt' ? 'gt' : 'gte');
	const unite = $derived(indicateur.unite);
	const uniteDite = $derived(UNITES_DITES[unite] ? `, ${UNITES_DITES[unite]}` : '');
	const nom = $derived(indicateur.nom[0].toUpperCase() + indicateur.nom.slice(1));
	const decimal = $derived(['€/m²/mois', '%'].includes(unite));
	const format = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 });
	const repere = $derived(indicateur.repere);
</script>

<div class="champ" id={prefixe ? undefined : `critere-${indicateur.cle}`}>
	<div class="tete">
		<span class="nom" id="{id}-nom">{indicateur.libelle_court}</span>
		<details class="info">
			<summary><IconInfo class="info-icone" /><span class="sr-only">Définition : {indicateur.libelle_court}</span></summary>
			<p>
				{nom}{unite ? ` (${unite})` : ''}. Source : {indicateur.source_nom}, {indicateur.source_producteur}.
			</p>
		</details>
	</div>
	{#if indicateur.classes}
		<fieldset class="classes" aria-labelledby="{id}-nom">
			<input type="hidden" name="c.{indicateur.cle}.in" value="" />
			{#each indicateur.classes as classe (classe)}
				<label class="classe" class:dpe={indicateur.cle === 'dpe_median'} data-classe={classe}>
					<input type="checkbox" name="c.{indicateur.cle}.in" value={classe} checked={etat.classes.includes(classe)} />
					<span>{CLASSES_AFFICHEES[classe] ?? classe}</span>
				</label>
			{/each}
		</fieldset>
	{:else}
		<div class="commandes">
			<fieldset class="sens">
				<legend class="sr-only">Sens : {indicateur.libelle_court}</legend>
				<label><input type="radio" name="c.{indicateur.cle}.sens" value={sensHaut} checked={etat.sens === sensHaut} /> au plus</label>
				<label><input type="radio" name="c.{indicateur.cle}.sens" value={sensBas} checked={etat.sens === sensBas} /> au moins</label>
				<label
					><input type="radio" name="c.{indicateur.cle}.sens" value="between" checked={etat.sens === 'between'} /> entre</label
				>
			</fieldset>
			<span class="valeur">
				<input
					id="{id}-v"
					name="c.{indicateur.cle}.v"
					type="text"
					inputmode={decimal ? 'decimal' : 'numeric'}
					autocomplete="off"
					value={etat.valeur}
					aria-label="{indicateur.libelle_court}, valeur{uniteDite}"
				/>{#if unite}<span class="unite" aria-hidden="true">{unite}</span>{/if}
			</span>
			<span class="valeur haute">
				<span class="et" aria-hidden="true">et</span>
				<input
					name="c.{indicateur.cle}.v2"
					type="text"
					inputmode={decimal ? 'decimal' : 'numeric'}
					autocomplete="off"
					value={etat.valeur2}
					aria-label="{indicateur.libelle_court}, borne haute de « entre »{uniteDite}"
				/>{#if unite}<span class="unite" aria-hidden="true">{unite}</span>{/if}
			</span>
		</div>
	{/if}
	{#if repere && repere.mediane !== null}
		<p class="repere">
			Médiane{NBSP}: {format.format(repere.mediane)}{unite ? `${NBSP}${unite}` : ''} · {format.format(repere.communes_servies)}
			communes
		</p>
	{/if}
</div>

<style>
	.champ {
		display: grid;
		gap: var(--s2);
		padding: var(--s3) 0;
		border-top: 1px solid var(--color-line);
	}

	/* A grid, not a row: the definition opens under its button without narrowing the label beside it. */
	.tete {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		align-items: start;
		column-gap: var(--s2);
	}

	.nom {
		align-self: center;
		font-weight: 600;
	}

	.info {
		position: relative;
	}

	.info > summary {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 44px;
		min-height: 44px;
		border-radius: var(--radius-control);
		color: var(--color-muted);
		cursor: pointer;
		list-style: none;
	}

	.info > summary::-webkit-details-marker {
		display: none;
	}

	.info > summary :global(.info-icone) {
		width: 20px;
		height: 20px;
	}

	.info[open] > summary,
	.info > summary:hover {
		background: var(--color-accent-doux);
		color: var(--color-accent-hover);
	}

	.info p {
		margin: 0;
		max-width: 60ch;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.5;
	}

	.commandes {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--s2);
	}

	fieldset {
		min-width: 0;
		margin: 0;
		padding: 0;
		border: 0;
	}

	.sens {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s1);
	}

	.sens label,
	.classe {
		display: inline-flex;
		align-items: center;
		gap: var(--s1);
		min-height: 44px;
		padding: 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-tuile);
		background: var(--color-paper);
		cursor: pointer;
	}

	.sens label:has(input:checked),
	.classe:has(input:checked) {
		border-color: var(--color-accent);
		background: var(--color-accent-doux);
	}

	.sens input,
	.classe input {
		margin: 0;
	}

	.valeur {
		display: inline-flex;
		align-items: center;
		gap: var(--s1);
	}

	.valeur input {
		box-sizing: border-box;
		width: 7rem;
		min-height: 44px;
		padding: 0 var(--s2);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
	}

	.unite,
	.et {
		color: var(--color-muted);
	}

	.haute {
		display: none;
	}

	.champ:has(input[value='between']:checked) .haute {
		display: inline-flex;
	}

	.classes {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s1);
	}

	.classe.dpe span::before {
		display: inline-block;
		width: 12px;
		height: 12px;
		margin-right: var(--s1);
		border-radius: var(--radius-badge);
		content: '';
		vertical-align: -1px;
	}

	.classe.dpe[data-classe='A'] span::before {
		background: var(--color-dpe-a);
	}
	.classe.dpe[data-classe='B'] span::before {
		background: var(--color-dpe-b);
	}
	.classe.dpe[data-classe='C'] span::before {
		background: var(--color-dpe-c);
	}
	.classe.dpe[data-classe='D'] span::before {
		background: var(--color-dpe-d);
	}
	.classe.dpe[data-classe='E'] span::before {
		background: var(--color-dpe-e);
	}
	.classe.dpe[data-classe='F'] span::before {
		background: var(--color-dpe-f);
	}
	.classe.dpe[data-classe='G'] span::before {
		background: var(--color-dpe-g);
	}

	.repere {
		margin: 0;
		color: var(--color-muted);
		font-size: 14px;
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
