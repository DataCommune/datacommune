<script lang="ts">
	// The communes of a search by criteria (phase 4.14), in the pattern of the directory of `/communes`:
	// a table with caption and row headers beyond 720 px, one card per commune below. Every count, state,
	// range and value is the API's (D-51); an excluded commune is counted in its fold, never listed with 0.
	// An empty answer says why: the extreme value of the scope (`plage`), the communes out of coverage,
	// the excluded ones; never a bare « aucune commune ».
	import Panneau from '#lib/components/ds/Panneau.svelte';
	import Notice from '#lib/components/fiche/Notice.svelte';
	import AjoutComparaison from '../communes/AjoutComparaison.svelte';
	import type { CommuneTrouvee, EtatAbsence, ResultatRecherche, ValeurServie } from '#lib/api/recherche.ts';
	import { periodeDesPrix } from '#lib/data/annuaire-communes.ts';
	import { DEPARTEMENTS } from '#lib/data/departements.ts';
	import { LIBELLES_ETATS, LIBELLES_MOTIFS } from '#lib/data/etats-libelles.ts';
	import { sansParametre, versPage } from '#lib/data/recherche-criteres.ts';
	import { nombreFr } from '#lib/utils/nombre-fr.ts';

	interface Props {
		resultat: ResultatRecherche;
		criteres: URLSearchParams;
	}

	let { resultat, criteres }: Props = $props();

	const NBSP = String.fromCharCode(0xa0);
	const CLASSES: Record<string, string> = { Abis: 'A bis' };

	const nomDepartement = (code: string) => DEPARTEMENTS.find((d) => d.code === code)?.nom ?? code;
	const communes = (n: number) => `${nombreFr(n)}${NBSP}${n === 1 ? 'commune' : 'communes'}`;
	const majuscule = (texte: string) => texte.charAt(0).toUpperCase() + texte.slice(1);

	// Columns: the indicators read (criteria, then the sort), population last unless it is one of them.
	const cles = $derived(Object.keys(resultat.indicateurs));
	const avecPopulation = $derived(!cles.includes('population'));
	const pageCount = $derived(Math.max(1, Math.ceil(resultat.total / resultat.par_page)));
	const periode = $derived(periodeDesPrix(resultat.fenetre_mediane_dvf));

	function texteValeur(cle: string, v: ValeurServie): string {
		if (typeof v.valeur === 'string') return CLASSES[v.valeur] ?? v.valeur;
		const unite = resultat.indicateurs[cle]?.unite ?? '';
		const nombre = cle === 'annee_construction' ? String(v.valeur) : nombreFr(v.valeur);
		return unite ? `${nombre}${NBSP}${unite}` : nombre;
	}

	function detailValeur(v: ValeurServie): string | null {
		if (v.effectif != null) return `${nombreFr(v.effectif)}${NBSP}${v.effectif === 1 ? 'vente' : 'ventes'}`;
		if (v.millesime != null) return String(v.millesime);
		return null;
	}

	function population(commune: CommuneTrouvee): string {
		if (commune.population == null) return LIBELLES_ETATS.not_reported;
		return nombreFr(commune.population);
	}

	const exclusions = $derived(
		Object.entries(resultat.exclues.par_critere)
			.map(([cle, etats]) => ({
				cle,
				nom: resultat.indicateurs[cle]?.nom ?? cle,
				etats: (Object.entries(etats) as [EtatAbsence, number][]).filter(([etat, n]) => n > 0 && etat !== 'out_of_coverage')
			}))
			.filter((e) => e.etats.length > 0)
	);

	function phraseHorsCouverture(indicateur: string, motif: string): string {
		if (resultat.indicateurs[indicateur]?.source === 'dvf' && motif === 'source_sans_couverture') {
			return 'La DGFiP ne publie pas les ventes immobilières (DVF) en Alsace-Moselle (livre foncier) ni à Mayotte : ce n’est pas une absence de ventes.';
		}
		return LIBELLES_MOTIFS[motif as keyof typeof LIBELLES_MOTIFS]?.phrase ?? LIBELLES_ETATS.out_of_coverage;
	}

	/** Where the scope stands for a criterion that no commune meets: its served extreme. */
	function repere(critere: ResultatRecherche['criteres'][number]): string | null {
		if (!critere.plage) return null;
		const nom = resultat.indicateurs[critere.indicateur]?.nom ?? critere.indicateur;
		const valeur = (n: number) => (critere.unite ? `${nombreFr(n)}${NBSP}${critere.unite}` : nombreFr(n));
		if (critere.op === 'lt' || critere.op === 'lte') return `${majuscule(nom)} : le plus bas du périmètre est ${valeur(critere.plage.min)}.`;
		if (critere.op === 'gt' || critere.op === 'gte') return `${majuscule(nom)} : le plus haut du périmètre est ${valeur(critere.plage.max)}.`;
		return `${majuscule(nom)} : de ${valeur(critere.plage.min)} à ${valeur(critere.plage.max)} dans le périmètre.`;
	}
</script>

<Panneau titre="Communes">
	<p class="compte" role="status">
		{#if resultat.total > 0}
			<strong>{communes(resultat.total)}</strong> {resultat.total === 1 ? 'répond' : 'répondent'} à vos critères, sur {communes(
				resultat.perimetre.communes
			)} dans le périmètre.
		{:else}
			<strong>Aucune commune</strong> ne répond à vos critères, sur {communes(resultat.perimetre.communes)} dans le périmètre.
		{/if}
		{#if resultat.exclues.total > 0}
			{communes(resultat.exclues.total)} {resultat.exclues.total === 1 ? 'exclue' : 'exclues'} faute de valeur.
		{/if}
	</p>
	{#if periode}<p class="periode">{periode}.</p>{/if}

	{#if resultat.perimetre.departements_hors_couverture.length > 0}
		<p class="hors">
			Ce site ne couvre pas : {resultat.perimetre.departements_hors_couverture.map(nomDepartement).join(', ')}.
		</p>
	{/if}

	{#if resultat.exclues.total > 0}
		<details class="exclues">
			<summary>{communes(resultat.exclues.total)} sans valeur pour un critère, jamais comptées comme zéro</summary>
			<ul>
				{#each resultat.exclues.hors_couverture as hors (`${hors.indicateur}:${hors.motif}`)}
					<li>
						<strong>{majuscule(resultat.indicateurs[hors.indicateur]?.nom ?? hors.indicateur)}</strong> : {communes(hors.communes)} hors couverture{#if hors.departements.length > 0}{' '}({hors.departements.map(nomDepartement).join(', ')}){/if}.
						{phraseHorsCouverture(hors.indicateur, hors.motif)}
					</li>
				{/each}
				{#each exclusions as exclusion (exclusion.cle)}
					<li>
						<strong>{majuscule(exclusion.nom)}</strong> :
						{#each exclusion.etats as [etat, n], i (etat)}{i > 0 ? ' ; ' : ''}{communes(n)} « {LIBELLES_ETATS[etat] ?? etat} »{/each}.
					</li>
				{/each}
			</ul>
		</details>
	{/if}

	{#if resultat.total === 0}
		<div class="vide">
			{#each resultat.criteres as critere (critere.parametre)}
				{@const texte = repere(critere)}
				{#if texte}<p>{texte}</p>{/if}
			{/each}
			{#if resultat.criteres.length > 0}
				<ul class="actions">
					{#each resultat.criteres as critere (critere.parametre)}
						<li><a class="bouton-secondaire" href={sansParametre(criteres, 'f', critere.parametre)}>Retirer : {critere.libelle}</a></li>
					{/each}
				</ul>
			{/if}
		</div>
	{:else if resultat.resultats.length === 0}
		<Notice titre="Cette page est au-delà des résultats">
			<p><a class="bouton-secondaire" href={versPage(criteres, 1)}>Revenir à la première page</a></p>
		</Notice>
	{:else}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex (keyboard access is required for the scroll region) -->
		<div class="tableau" role="region" tabindex="0" aria-label="Tableau des communes trouvées">
			<table>
				<caption>
					Communes trouvées{#if pageCount > 1}, page {resultat.page} sur {pageCount}{/if}. {resultat.tri.libelle}.
				</caption>
				<thead>
					<tr>
						<th scope="col">Commune</th>
						{#each cles as cle (cle)}
							<th scope="col" class="num">{majuscule(resultat.indicateurs[cle].nom)}</th>
						{/each}
						{#if avecPopulation}<th scope="col" class="num">Population</th>{/if}
						<th scope="col">Département</th>
						<th scope="col"><span class="sr-only">Comparaison</span></th>
					</tr>
				</thead>
				<tbody>
					{#each resultat.resultats as commune (commune.code_insee)}
						<tr data-code-insee={commune.code_insee}>
							<th scope="row"><a href="/commune/{encodeURIComponent(commune.code_insee)}">{commune.nom}</a></th>
							{#each cles as cle (cle)}
								{@const v = commune.valeurs[cle]}
								<td class="num">
									<span class="valeur">{texteValeur(cle, v)}</span>
									{#if detailValeur(v)}<span class="detail">{detailValeur(v)}</span>{/if}
								</td>
							{/each}
							{#if avecPopulation}<td class="num">{population(commune)}</td>{/if}
							<td>{nomDepartement(commune.departement)}</td>
							<td><AjoutComparaison code={commune.code_insee} nom={commune.nom} /></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<ul class="cartes">
			{#each resultat.resultats as commune (commune.code_insee)}
				<li class="carte" data-code-insee={commune.code_insee}>
					<p class="carte-nom"><a href="/commune/{encodeURIComponent(commune.code_insee)}">{commune.nom}</a></p>
					<dl>
						{#each cles as cle (cle)}
							{@const v = commune.valeurs[cle]}
							<div>
								<dt>{majuscule(resultat.indicateurs[cle].nom)}</dt>
								<dd>{texteValeur(cle, v)}{#if detailValeur(v)}<span class="detail"> · {detailValeur(v)}</span>{/if}</dd>
							</div>
						{/each}
						{#if avecPopulation}
							<div><dt>Population</dt><dd>{population(commune)}</dd></div>
						{/if}
					</dl>
					<p class="carte-meta">{nomDepartement(commune.departement)}</p>
					<AjoutComparaison code={commune.code_insee} nom={commune.nom} />
				</li>
			{/each}
		</ul>
	{/if}
</Panneau>

{#if pageCount > 1 && resultat.total > 0}
	<nav class="pages" aria-label="Pages des résultats" data-sveltekit-preload-data="tap">
		<span>Page {resultat.page} sur {pageCount}</span>
		<ul>
			{#if resultat.page > 1}
				<li><a class="bouton-secondaire" href={versPage(criteres, resultat.page - 1)}>Page précédente</a></li>
			{/if}
			{#if resultat.has_next}
				<li><a class="bouton-secondaire" href={versPage(criteres, resultat.page + 1)}>Page suivante</a></li>
			{/if}
		</ul>
	</nav>
{/if}

<style>
	.compte,
	.periode,
	.hors {
		margin: 0 0 var(--s2);
		line-height: 1.5;
	}

	.periode,
	.hors {
		color: var(--color-muted);
		font-size: 14px;
	}

	.exclues {
		margin: var(--s3) 0;
	}

	.exclues summary {
		display: flex;
		align-items: center;
		min-height: 44px;
		cursor: pointer;
		font-weight: 600;
	}

	.exclues ul {
		margin: var(--s2) 0 0;
		padding-left: var(--s4);
		line-height: 1.5;
	}

	.vide p {
		margin: var(--s2) 0 0;
	}

	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
		margin: var(--s4) 0 0;
		padding: 0;
		list-style: none;
	}

	.actions a {
		white-space: normal;
		text-align: left;
	}

	.tableau {
		overflow-x: auto;
		margin-top: var(--s4);
	}

	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 16px;
		line-height: 1.5;
	}

	caption {
		padding: var(--s3) var(--s4);
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
		text-align: left;
	}

	th,
	td {
		padding: var(--s3) var(--s4);
		border-top: 1px solid var(--color-line);
		text-align: left;
		vertical-align: top;
		overflow-wrap: break-word;
	}

	thead th {
		color: var(--color-muted);
		font-size: 14px;
		font-weight: 600;
		line-height: 1.4;
	}

	.num {
		text-align: right;
		font-variant-numeric: tabular-nums;
	}

	tbody th a,
	.carte-nom a {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		color: var(--color-ink);
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 4px;
	}

	.valeur {
		font-weight: 600;
		white-space: nowrap;
	}

	.detail {
		display: block;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.cartes {
		display: none;
		margin: var(--s4) 0 0;
		padding: 0;
		list-style: none;
	}

	.carte {
		padding: var(--s4);
		border: 1px solid var(--color-line);
		background: var(--color-paper);
	}

	.carte + .carte {
		margin-top: var(--s2);
	}

	.carte-nom {
		margin: 0;
		overflow-wrap: anywhere;
	}

	.carte dl {
		margin: var(--s3) 0;
	}

	.carte dl div {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: var(--s1) var(--s4);
		padding: var(--s2) 0;
		border-top: 1px solid var(--color-line);
	}

	.carte dt {
		min-width: 0;
		font-weight: 600;
		overflow-wrap: anywhere;
	}

	.carte dd {
		margin: 0;
		text-align: right;
		font-variant-numeric: tabular-nums;
	}

	.carte dd .detail {
		display: inline;
	}

	.carte-meta {
		margin: 0 0 var(--s2);
		color: var(--color-muted);
		font-size: 14px;
	}

	.pages {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--s3) var(--s4);
		margin-top: var(--s5);
	}

	.pages ul {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.sr-only {
		position: absolute;
		width: 1px;
		height: 1px;
		overflow: hidden;
		clip: rect(0 0 0 0);
		white-space: nowrap;
	}

	@media (max-width: 1040px) {
		th,
		td {
			padding-inline: var(--s2);
		}
	}

	@media (max-width: 720px) {
		.tableau {
			display: none;
		}

		.cartes {
			display: block;
		}
	}
</style>
