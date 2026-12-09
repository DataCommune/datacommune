<script lang="ts">
	// Accessible equivalent table tab (04.11 UI-SPEC § 2.6): renders the visible places of the map
	// viewport using the exact same values file (never a second API call), sortable columns, 50 rows
	// per page, orphan values section (D-06), tile failure notice, and full-outage state.
	import { tick } from 'svelte';
	import type { GenerationCarteNationale, ValeursCarteNationale } from '#lib/api/carte-nationale.ts';
	import { valeurPourContour } from '#lib/api/carte-nationale.ts';
	import Pagination from '#lib/components/adresse/Pagination.svelte';
	import {
		GABARITS,
		accordLieuxAffiches,
		accordVentes,
		formaterEntier,
		formaterPourcent,
		libelleMotifOrphelin,
		remplirGabarit,
		type CoucheCarte,
		type TypeBienCarte
	} from '#lib/data/carte-nationale.ts';
	import {
		resoudreEtatLieu,
		trierLieuxTableau,
		type ColonneTriTableau,
		type EtatLieuEffectif,
		type LieuTableau,
		type SensTriTableau
	} from '#lib/data/carte-vue.ts';
	import type { SeuilVentes } from '#lib/data/etat-carte.ts';
	import { LIBELLES_ETATS } from '#lib/data/etats-libelles.ts';

	interface Props {
		lignes: readonly LieuTableau[];
		couche: CoucheCarte;
		bien: TypeBienCarte;
		seuil: SeuilVentes;
		titreCarte: string;
		pointeur: GenerationCarteNationale | null;
		valeurs: ValeursCarteNationale | null;
		chargement: boolean;
		panne: boolean;
		tuileEnEchec: boolean;
		onchoisir: (ligne: LieuTableau) => void;
		onrechargerValeurs: () => void;
		onrechargerContours: () => void;
	}

	let {
		lignes,
		couche,
		bien,
		seuil,
		titreCarte,
		pointeur,
		valeurs,
		chargement,
		panne,
		tuileEnEchec,
		onchoisir,
		onrechargerValeurs,
		onrechargerContours
	}: Props = $props();

	const PAR_PAGE = 50;
	const uid = $props.id();
	const captionId = `${uid}-caption`;
	let conteneur = $state<HTMLDivElement>();

	let colonneTri = $state<ColonneTriTableau>('valeur');
	let sensTri = $state<SensTriTableau>('desc');
	let pageCourante = $state(1);

	function libelleEtatTableau(e: EtatLieuEffectif): string {
		switch (e.kind) {
			case 'valeur':
				return GABARITS['T-74'];
			case 'insuffisant':
				return LIBELLES_ETATS.insufficient_sample;
			case 'zero':
				return couche === 'dpe' ? GABARITS['T-74-v2'] : GABARITS['T-74-v1'];
			case 'hors_couverture':
				return LIBELLES_ETATS.out_of_coverage;
			case 'absent':
				return LIBELLES_ETATS.not_reported;
		}
	}

	const lignesTriees = $derived(trierLieuxTableau(lignes, colonneTri, sensTri, libelleEtatTableau));
	const totalPages = $derived(Math.max(1, Math.ceil(lignesTriees.length / PAR_PAGE)));

	$effect(() => {
		if (pageCourante > totalPages) pageCourante = 1;
	});

	const lignesPage = $derived.by(() => {
		const debut = (pageCourante - 1) * PAR_PAGE;
		return lignesTriees.slice(debut, debut + PAR_PAGE);
	});

	const plageTexte = $derived.by(() => {
		if (lignesTriees.length === 0) return null;
		const debut = (pageCourante - 1) * PAR_PAGE + 1;
		const fin = Math.min(pageCourante * PAR_PAGE, lignesTriees.length);
		return `${formaterEntier(debut)} à ${formaterEntier(fin)} sur ${formaterEntier(lignesTriees.length)}`;
	});

	function basculerTri(colonne: ColonneTriTableau) {
		if (colonneTri === colonne) {
			sensTri = sensTri === 'asc' ? 'desc' : 'asc';
		} else {
			colonneTri = colonne;
			sensTri = colonne === 'valeur' || colonne === 'effectif' ? 'desc' : 'asc';
		}
		pageCourante = 1;
	}

	function ariaSort(colonne: ColonneTriTableau): 'ascending' | 'descending' | 'none' {
		if (colonneTri !== colonne) return 'none';
		return sensTri === 'asc' ? 'ascending' : 'descending';
	}

	async function changerPage(nouvelle: number) {
		pageCourante = Math.max(1, Math.min(totalPages, nouvelle));
		await tick();
		conteneur?.querySelector<HTMLButtonElement>('tbody button.tableau-lieu')?.focus();
	}

	function texteValeur(e: EtatLieuEffectif): string {
		if (e.kind !== 'valeur') return '—';
		if (couche === 'ventes') return accordVentes(e.n);
		if (couche === 'dpe') return remplirGabarit('T-59-v3', { part: formaterPourcent(e.valeur) });
		return remplirGabarit('T-59', { valeur: formaterEntier(e.valeur) });
	}

	function texteEffectif(e: EtatLieuEffectif): string {
		if (e.kind === 'valeur' || e.kind === 'insuffisant') return formaterEntier(e.n);
		if (e.kind === 'zero') return '0';
		return '—';
	}

	const enTeteValeur = $derived(
		couche === 'ventes' ? GABARITS['T-72-v1'] : couche === 'dpe' ? GABARITS['T-72-v2'] : GABARITS['T-72']
	);
	const enTeteEffectif = $derived(couche === 'dpe' ? GABARITS['T-73-v1'] : GABARITS['T-73']);

	const orphelins = $derived.by(() => {
		if (!pointeur || pointeur.orphelins.length === 0) return [];
		return pointeur.orphelins.map((o) => {
			const ligneVal = valeurs ? valeurPourContour(valeurs, o.niveau, o.code) : null;
			const etat = ligneVal ? resoudreEtatLieu(ligneVal, couche, bien, seuil) : null;
			return {
				code: o.code,
				nom: o.nom ?? o.code,
				motif: libelleMotifOrphelin(o.motif, pointeur.rattachements.millesime),
				valeur: etat ? texteValeur(etat) : '—'
			};
		});
	});
</script>

<div class="tableau-enveloppe">
	{#if panne}
		<div class="tableau-panne" role="alert">
			<p>{GABARITS['T-15']}</p>
			<button type="button" class="bouton-secondaire" onclick={onrechargerValeurs}>
				{GABARITS['T-45']}
			</button>
		</div>
	{:else}
		{#if tuileEnEchec}
			<div class="tableau-avertissement" role="status">
				<p>{GABARITS['T-43']}</p>
				<button type="button" class="bouton-secondaire" onclick={onrechargerContours}>
					{GABARITS['T-44']}
				</button>
			</div>
		{/if}

		{#if chargement}
			<p class="tableau-chargement" role="status">{GABARITS['T-40']}</p>
		{/if}

		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<div bind:this={conteneur} class="tableau-conteneur" tabindex="0" role="region" aria-labelledby={captionId}>
			<table class="carte-tableau">
				<caption id={captionId} class="tableau-caption">
					{accordLieuxAffiches(titreCarte, lignesTriees.length)}
				</caption>
				<thead>
					<tr>
						<th scope="col" aria-sort={ariaSort('lieu')}>
							<button type="button" class="tri-bouton" onclick={() => basculerTri('lieu')}>
								{GABARITS['T-71']}
							</button>
						</th>
						<th scope="col" aria-sort={ariaSort('code')}>
							<button type="button" class="tri-bouton" onclick={() => basculerTri('code')}>
								{GABARITS['T-71-v1']}
							</button>
						</th>
						<th scope="col" class="col-nombre" aria-sort={ariaSort('valeur')}>
							<button type="button" class="tri-bouton tri-nombre" onclick={() => basculerTri('valeur')}>
								{enTeteValeur}
							</button>
						</th>
						<th scope="col" class="col-nombre" aria-sort={ariaSort('effectif')}>
							<button type="button" class="tri-bouton tri-nombre" onclick={() => basculerTri('effectif')}>
								{enTeteEffectif}
							</button>
						</th>
						<th scope="col" aria-sort={ariaSort('etat')}>
							<button type="button" class="tri-bouton" onclick={() => basculerTri('etat')}>
								{GABARITS['T-71-v2']}
							</button>
						</th>
					</tr>
				</thead>
				<tbody>
					{#each lignesPage as ligne (`${ligne.niveau}:${ligne.code}`)}
						<tr>
							<td>
								<button type="button" class="bouton-lien tableau-lieu" onclick={() => onchoisir(ligne)}>
									{ligne.nom}
								</button>
							</td>
							<td class="col-code">{ligne.code}</td>
							<td class="col-nombre">{texteValeur(ligne.etatEffectif)}</td>
							<td class="col-nombre">{texteEffectif(ligne.etatEffectif)}</td>
							<td>{libelleEtatTableau(ligne.etatEffectif)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		{#if totalPages > 1 && plageTexte}
			<Pagination
				plage={plageTexte}
				pages={totalPages}
				lienPrecedent={null}
				lienSuivant={null}
				etiquette={GABARITS['T-76']}
				prefixe="carte-tableau"
				onprecedent={pageCourante > 1 ? () => changerPage(pageCourante - 1) : undefined}
				onsuivant={pageCourante < totalPages ? () => changerPage(pageCourante + 1) : undefined}
			/>
		{/if}

		{#if orphelins.length > 0}
			<section class="orphelins" aria-labelledby="{uid}-orphelins">
				<h3 id="{uid}-orphelins" class="orphelins-titre">
					{remplirGabarit('T-75', { n: formaterEntier(orphelins.length) })}
				</h3>
				<p class="orphelins-phrase">{GABARITS['T-75-v1']}</p>
				<ul class="orphelins-liste">
					{#each orphelins as o (o.code)}
						<li>
							<span class="orphelin-nom">{o.nom}</span>
							<span class="orphelin-code">{o.code}</span>
							<span class="orphelin-valeur">{o.valeur}</span>
							<span class="orphelin-motif">{o.motif}</span>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	{/if}
</div>

<style>
	.tableau-enveloppe {
		display: flex;
		flex-direction: column;
		gap: var(--s4);
	}

	.tableau-panne,
	.tableau-avertissement {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--s3);
		padding: var(--s4);
		border: 1px solid var(--color-danger);
		border-radius: var(--radius-tuile);
		background: var(--color-panne-fond);
		color: var(--color-ink);
		font-size: 16px;
		line-height: 1.5;
	}

	.tableau-panne p,
	.tableau-avertissement p,
	.tableau-chargement {
		max-width: var(--mesure);
		margin: 0;
	}

	.tableau-chargement {
		color: var(--color-muted);
		font-size: 14px;
	}

	.tableau-conteneur {
		overflow-x: auto;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-panneau);
	}

	.carte-tableau {
		width: 100%;
		border-collapse: collapse;
		font-size: 16px;
		line-height: 1.4;
		text-align: left;
		font-variant-numeric: tabular-nums;
	}

	.tableau-caption {
		padding: var(--s3) var(--s2);
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
		text-align: left;
	}

	.carte-tableau thead th {
		position: sticky;
		top: 0;
		z-index: 1;
		padding: 0;
		border-bottom: 1px solid var(--color-line);
		background: var(--color-soft);
	}

	.tri-bouton {
		display: flex;
		align-items: center;
		width: 100%;
		min-height: 44px;
		padding: var(--s2);
		border: 0;
		border-radius: 0;
		background: transparent;
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
		font-weight: 600;
		text-align: left;
		cursor: pointer;
	}

	.tri-bouton.tri-nombre {
		justify-content: flex-end;
		text-align: right;
	}

	.carte-tableau tbody tr:hover {
		background: var(--color-soft);
	}

	.carte-tableau td {
		padding: var(--s3) var(--s2);
		border-bottom: 1px solid var(--color-filet-pale);
		color: var(--color-ink);
		vertical-align: middle;
	}

	.col-nombre {
		text-align: right;
		white-space: nowrap;
	}

	.col-code {
		color: var(--color-muted);
		white-space: nowrap;
	}

	.tableau-lieu {
		text-align: left;
	}

	.orphelins {
		padding: var(--s4);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-panneau);
	}

	.orphelins-titre {
		margin: 0;
		color: var(--color-ink);
		font-size: 16px;
		font-weight: 600;
		line-height: 1.3;
	}

	.orphelins-phrase {
		max-width: var(--mesure);
		margin: var(--s2) 0 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.orphelins-liste {
		display: flex;
		flex-direction: column;
		gap: var(--s2);
		margin: var(--s3) 0 0;
		padding: 0;
		list-style: none;
		font-size: 14px;
	}

	.orphelins-liste li {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s1) var(--s3);
		padding-top: var(--s2);
		border-top: 1px solid var(--color-filet-pale);
	}

	.orphelin-nom {
		font-weight: 600;
		color: var(--color-ink);
	}

	.orphelin-code,
	.orphelin-motif {
		color: var(--color-muted);
	}

	.orphelin-valeur {
		color: var(--color-ink);
		font-variant-numeric: tabular-nums;
	}
</style>
