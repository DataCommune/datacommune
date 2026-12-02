<script lang="ts">
	// « Chercher des communes par critères » (phase 4.14). A sentence field, what was understood as chips
	// (each opens its field, × removes it), what was not with its reason, then « Affiner » (variant A of
	// plan 04.14-11: four essentials and « Tous les critères », from the catalogue of the API), the
	// communes, and the complete section of the criteria. Server-rendered and usable without JavaScript:
	// every panel is a `GET` form, every chip a link (`+page.server.ts`). Tab order: field, chips,
	// essentials, results.
	import MetaPartage from '#lib/components/ds/MetaPartage.svelte';
	import PageSimple from '#lib/components/ds/PageSimple.svelte';
	import Notice from '#lib/components/fiche/Notice.svelte';
	import { DEPARTEMENTS } from '#lib/data/departements.ts';
	import { avecParametre } from '#lib/data/recherche-criteres.ts';
	import { titrePage } from '#lib/seo/titres.ts';
	import Affiner from './Affiner.svelte';
	import Pastilles from './Pastilles.svelte';
	import ResultatsCommunes from './ResultatsCommunes.svelte';
	import TousLesCriteres from './TousLesCriteres.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const TITRE = 'Chercher des communes par critères';
	const PANNE = 'La recherche est momentanément indisponible. Réessayez dans un instant.';
	// Short enough to stay one chip of one line at 375 px (measured by recherche-criteres.spec).
	const EXEMPLES = ['appartements pas chers en Gironde', 'maisons sous 1 500 €/m² en Creuse', 'loyer sous 10 €/m² en Bretagne'];

	const criteres = $derived(new URLSearchParams(data.criteres));
	const lecture = $derived(data.lecture);
	const resultat = $derived(data.resultat);
	const aDesCriteres = $derived(data.criteres !== '');
	const catalogue = $derived(data.catalogue);
	let ouvrirTout: ((opener: HTMLElement, cle?: string) => void) | undefined = $state();
	const nomDepartement = (code: string) => DEPARTEMENTS.find((d) => d.code === code)?.nom ?? code;
	const LIBELLES_REFUS: Record<string, string> = {
		f: 'un critère',
		dep: 'un département',
		region: 'une région',
		tri: 'l’ordre demandé',
		page: 'le numéro de page',
		par_page: 'le nombre de lignes par page'
	};
</script>

<MetaPartage
	titre={titrePage(TITRE)}
	description="Chercher des communes françaises par une phrase ou par critères : prix au m², population, loyers, fibre, taxe foncière. Les communes sans valeur sont écartées et comptées, jamais lues comme zéro."
	chemin="/recherche"
	robots="noindex, follow"
/>

<PageSimple titre={TITRE} ariane="Chercher des communes">
	<p class="chapo">
		Décrivez ce que vous cherchez. Nous montrons ce que nous avons compris avant de chercher ; chaque critère se
		retire ou se corrige.
	</p>

	<form class="phrase" role="search" action="/recherche" method="get">
		<label for="q">Votre recherche</label>
		<div class="phrase-ligne">
			<input id="q" name="q" type="text" value={lecture?.phrase ?? ''} maxlength="200" autocomplete="off" required />
			<button class="bouton-primaire" type="submit">Chercher</button>
		</div>
		{#if catalogue?.lecture_par_modele}
			<p class="mention-ia">
				Votre phrase peut être lue par une IA (Anthropic), puis vérifiée par nos règles.
				<a href="/confidentialite#recherche-langage-courant">Ce que nous en faisons</a>
			</p>
		{/if}
		<p class="exemples-titre" id="titre-exemples">Par exemple :</p>
		<ul class="exemples" aria-labelledby="titre-exemples">
			{#each EXEMPLES as exemple (exemple)}
				<li><a href="/recherche?q={encodeURIComponent(exemple)}">{exemple}</a></li>
			{/each}
		</ul>
	</form>

	{#if data.panneAnalyse}
		<div class="bloc">
			<Notice titre={data.panneAnalyse.titre ?? 'Votre phrase n’a pas pu être lue'} variante="warn" role="alert">
				<p>{data.panneAnalyse.message ?? PANNE}</p>
			</Notice>
		</div>
	{/if}

	{#if aDesCriteres || lecture}
		<section class="lecture" aria-labelledby="titre-lecture">
			<h2 id="titre-lecture">Compris comme</h2>
			{#if resultat || (lecture?.propositions.length ?? 0) > 0}
				<Pastilles
					{criteres}
					servis={resultat?.criteres ?? []}
					tri={resultat?.tri ?? null}
					propositions={lecture?.propositions ?? []}
					parDefaut={lecture?.par_defaut ?? []}
					rayon={resultat?.perimetre.rayon ?? null}
					rayonParDefaut={lecture?.rayon_par_defaut ?? false}
					ouvrirCritere={ouvrirTout}
				/>
			{/if}
			{#if !aDesCriteres}
				<p class="rien">Nous n’avons trouvé aucun critère de commune dans votre phrase.</p>
			{/if}
			{#if (lecture?.hypotheses.length ?? 0) > 0}
				<ul class="hypotheses" aria-label="Lu d’office">
					{#each lecture?.hypotheses ?? [] as hypothese (hypothese)}<li>{hypothese}.</li>{/each}
				</ul>
			{/if}
		</section>
	{/if}

	{#if (lecture?.non_compris.length ?? 0) > 0}
		<section class="non-compris" aria-labelledby="titre-non-compris">
			<h2 id="titre-non-compris">Non compris</h2>
			<ul>
				{#each lecture?.non_compris ?? [] as nc, i (i)}
					<li><q>{nc.texte}</q> : {nc.raison}.</li>
				{/each}
			</ul>
		</section>
	{/if}

	{#if lecture?.renvoi_fiche}
		<p class="renvoi">
			<a class="bouton-secondaire" href="/commune/{encodeURIComponent(lecture.renvoi_fiche.code_insee)}"
				>Ouvrir la fiche de {lecture.renvoi_fiche.nom} ({lecture.renvoi_fiche.departement})</a
			>
		</p>
	{/if}
	{#each lecture?.ambiguites ?? [] as ambiguite (ambiguite.texte)}
		<!-- A name read for a radius: each choice applies the radius around that commune. -->
		{@const rayon = lecture?.rayon_a_choisir?.texte === ambiguite.texte ? lecture?.rayon_a_choisir : null}
		<section class="ambiguite" aria-label="Plusieurs communes portent ce nom">
			<p>
				Plusieurs communes s’appellent « {ambiguite.choix[0]?.nom ?? ambiguite.texte} » : {rayon
					? `autour de laquelle chercher, à moins de ${rayon.km} km ?`
					: 'laquelle ?'}
			</p>
			<ul>
				{#each ambiguite.choix as commune (commune.code_insee)}
					<li>
						<a
							href={rayon
								? avecParametre(criteres, 'rayon', `${commune.code_insee}.${rayon.km}`)
								: `/commune/${encodeURIComponent(commune.code_insee)}`}
							>{commune.nom}, {nomDepartement(commune.departement)} ({commune.departement})</a
						>
					</li>
				{/each}
			</ul>
		</section>
	{/each}

	{#if catalogue}
		<Affiner {criteres} {catalogue} rayon={resultat?.perimetre.rayon ?? null} {ouvrirTout} />
	{:else}
		<p class="sans-catalogue">Les critères détaillés sont momentanément indisponibles ; la recherche par phrase reste possible.</p>
	{/if}

	{#if data.refus}
		<div class="bloc">
			<Notice titre="Recherche refusée" variante="warn" role="alert">
				<p>L’adresse de cette page contient {LIBELLES_REFUS[data.refus] ?? 'un paramètre'} que nous ne savons pas lire.</p>
				<p><a class="bouton-secondaire" href="/recherche">Recommencer la recherche</a></p>
			</Notice>
		</div>
	{:else if data.panne}
		<div class="bloc">
			<Notice titre={data.panne.titre ?? PANNE} variante="warn" role="alert">
				{#if data.panne.titre}<p>{data.panne.message ?? PANNE}</p>{/if}
			</Notice>
		</div>
	{:else if resultat}
		<div class="bloc">
			<ResultatsCommunes {resultat} {criteres} />
		</div>
	{/if}

	{#if catalogue}
		<TousLesCriteres {criteres} {catalogue} rayon={resultat?.perimetre.rayon ?? null} enregistrer={(f) => (ouvrirTout = f)} />
	{/if}
</PageSimple>

<style>
	.chapo {
		max-width: 68ch;
		margin: var(--s3) 0 0;
		line-height: 1.5;
	}

	.phrase {
		margin-top: var(--s4);
	}

	.phrase label {
		display: block;
		font-weight: 600;
		margin-bottom: var(--s1);
	}

	.phrase-ligne {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
	}

	.phrase-ligne input {
		box-sizing: border-box;
		flex: 1 1 16rem;
		min-width: 0;
		min-height: 48px;
		padding: 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
	}

	.mention-ia,
	.exemples-titre,
	.sans-catalogue {
		margin: var(--s2) 0 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.5;
	}

	.mention-ia a {
		color: var(--color-ink);
		text-underline-offset: 4px;
	}

	/* Each example is one chip of one line that moves to the next line as a whole, never cut. */
	.exemples {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
		margin: var(--s1) 0 0;
		padding: 0;
		list-style: none;
	}

	.exemples a {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		padding: 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-size: 14px;
		text-decoration: none;
		white-space: nowrap;
	}

	.exemples a:focus-visible {
		outline: 2px solid var(--color-focus);
		outline-offset: 2px;
	}

	.lecture,
	.non-compris,
	.ambiguite,
	.renvoi,
	.bloc {
		margin-top: var(--s5);
	}

	.lecture h2,
	.non-compris h2 {
		margin: 0;
		font-size: 20px;
		line-height: 1.3;
	}

	.rien,
	.hypotheses {
		margin: var(--s2) 0 0;
		color: var(--color-muted);
		line-height: 1.5;
	}

	.hypotheses {
		padding-left: var(--s4);
		font-size: 14px;
	}

	.non-compris ul,
	.ambiguite ul {
		margin: var(--s2) 0 0;
		padding-left: var(--s4);
		line-height: 1.6;
	}

	.ambiguite p {
		margin: 0;
	}

	.ambiguite a {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		color: var(--color-ink);
		text-decoration: underline;
		text-underline-offset: 4px;
	}
</style>
