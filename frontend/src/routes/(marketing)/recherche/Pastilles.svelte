<script lang="ts">
	// « Compris comme » (phase 4.14, D-04 of the framing: nothing is applied in silence). Each criterion,
	// the scope and the sort are a chip whose removal is a plain link to the URL without it, so the page
	// works without JavaScript. The text of a criterion opens its field (plan 04.14-11): a link to
	// `#critere-<cle>` of « Tous les critères », the drawer opened on that field with JavaScript. A default is said on its chip; a proposal is dashed and only added by
	// its own link. The labels are the API's (`libelle`), never rewritten here.
	import type { CritereServi, Proposition, RayonServi, TriServi } from '#lib/api/recherche.ts';
	import { DEPARTEMENTS } from '#lib/data/departements.ts';
	import { REGIONS, avecParametre, contientParametre, sansParametre } from '#lib/data/recherche-criteres.ts';

	interface Props {
		criteres: URLSearchParams;
		servis: CritereServi[];
		tri: TriServi | null;
		propositions: Proposition[];
		/** `f` values read with a default (D-06). */
		parDefaut: string[];
		/** The radius of the scope, as the API served it; null without one. */
		rayon: RayonServi | null;
		/** The radius was « près de X »: 20 km, said by default. */
		rayonParDefaut: boolean;
		/** Opens the field of a criterion in the drawer (JavaScript only); its link works without it. */
		ouvrirCritere?: (opener: HTMLElement, cle: string) => void;
	}

	let { criteres, servis, tri, propositions, parDefaut, rayon, rayonParDefaut, ouvrirCritere }: Props = $props();

	function modifier(event: MouseEvent, cle: string) {
		if (!ouvrirCritere) return;
		event.preventDefault();
		ouvrirCritere(event.currentTarget as HTMLElement, cle);
	}
	const NBSP = String.fromCharCode(0xa0);

	const nomDepartement = (code: string) => {
		const nom = DEPARTEMENTS.find((d) => d.code === code)?.nom;
		return nom ? `${nom} (${code})` : `Département ${code}`;
	};
	const perimetre = $derived([
		...criteres.getAll('dep').map((code) => ({ nom: 'dep', valeur: code, texte: `Département : ${nomDepartement(code)}` })),
		...criteres.getAll('region').map((code) => ({ nom: 'region', valeur: code, texte: `Région : ${REGIONS[code] ?? code}` }))
	]);
	// A proposal already in the URL is no longer proposed.
	const proposees = $derived(propositions.filter((p) => !contientParametre(criteres, p.parametre, p.valeur)));
</script>

<ul class="pastilles" aria-label="Critères compris">
	{#each servis as critere (critere.parametre)}
		<li class="pastille" data-critere={critere.parametre}>
			<a class="pastille-texte pastille-modifier" href="#critere-{critere.indicateur}" onclick={(e) => modifier(e, critere.indicateur)}
				><span class="sr-only">Modifier : </span>{critere.libelle}{#if parDefaut.includes(critere.parametre)}<span class="defaut"> · par défaut</span
					>{/if}</a
			>
			<a class="pastille-action" href={sansParametre(criteres, 'f', critere.parametre)}
				><span aria-hidden="true">×</span><span class="sr-only">Retirer : {critere.libelle}</span></a
			>
		</li>
	{/each}
	{#each perimetre as zone (`${zone.nom}=${zone.valeur}`)}
		<li class="pastille">
			<span class="pastille-texte">{zone.texte}</span>
			<a class="pastille-action" href={sansParametre(criteres, zone.nom, zone.valeur)}
				><span aria-hidden="true">×</span><span class="sr-only">Retirer : {zone.texte}</span></a
			>
		</li>
	{/each}
	{#if rayon}
		{@const texte = `À moins de ${rayon.km}${NBSP}km de ${rayon.nom} (${rayon.departement})`}
		<li class="pastille" data-rayon={`${rayon.code_insee}.${rayon.km}`}>
			<span class="pastille-texte"
				>{texte}{#if rayonParDefaut}<span class="defaut"> · par défaut</span>{/if}</span
			>
			<a class="pastille-action" href={sansParametre(criteres, 'rayon', `${rayon.code_insee}.${rayon.km}`)}
				><span aria-hidden="true">×</span><span class="sr-only">Retirer : {texte}</span></a
			>
		</li>
	{/if}
	{#if tri}
		<li class="pastille pastille-tri">
			<span class="pastille-texte"
				>{tri.libelle}{#if tri.par_defaut}<span class="defaut"> · par défaut</span>{/if}</span
			>
			{#if !tri.par_defaut}
				<a class="pastille-action" href={sansParametre(criteres, 'tri', `${tri.indicateur}.${tri.sens}`)}
					><span aria-hidden="true">×</span><span class="sr-only">Retirer : {tri.libelle}</span></a
				>
			{/if}
		</li>
	{/if}
	{#each proposees as proposition (`${proposition.parametre}=${proposition.valeur}`)}
		<li class="pastille pastille-proposee">
			<span class="pastille-texte"><span class="sr-only">Proposé, non appliqué : </span>{proposition.libelle}</span>
			<a class="pastille-ajout" href={avecParametre(criteres, proposition.parametre, proposition.valeur)}
				>Ajouter<span class="sr-only"> : {proposition.libelle}</span></a
			>
		</li>
	{/each}
</ul>

<style>
	.pastilles {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
		margin: var(--s3) 0 0;
		padding: 0;
		list-style: none;
	}

	.pastille {
		display: inline-flex;
		align-items: center;
		gap: var(--s1);
		max-width: 100%;
		min-height: 44px;
		padding: 0 0 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-tuile);
		background: var(--color-paper);
		font-size: 16px;
		line-height: 1.3;
	}

	.pastille-tri {
		padding-right: var(--s3);
	}

	.pastille-proposee {
		border-style: dashed;
		background: transparent;
	}

	.pastille-texte {
		min-width: 0;
		padding: var(--s1) 0;
		overflow-wrap: anywhere;
	}

	.pastille-modifier {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		color: var(--color-ink);
		text-decoration: underline;
		text-decoration-color: var(--color-line-strong);
		text-underline-offset: 4px;
	}

	.pastille-modifier:focus-visible {
		outline: 2px solid var(--color-ink);
		outline-offset: 2px;
	}

	.defaut {
		color: var(--color-muted);
	}

	.pastille-action,
	.pastille-ajout {
		display: inline-flex;
		flex: none;
		align-items: center;
		justify-content: center;
		min-width: 44px;
		min-height: 44px;
		border-radius: var(--radius-tuile);
		color: var(--color-ink);
		font-size: 20px;
		text-decoration: none;
	}

	.pastille-ajout {
		padding: 0 var(--s3);
		font-size: 16px;
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 4px;
	}

	.pastille-action:focus-visible,
	.pastille-ajout:focus-visible {
		outline: 2px solid var(--color-ink);
		outline-offset: -2px;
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
