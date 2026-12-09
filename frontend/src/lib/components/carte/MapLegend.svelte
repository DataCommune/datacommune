<script lang="ts">
	// Legend of the national map (04.11 UI-SPEC § 2.4): France-wide counts for the active level,
	// fixed classes (prix/DPE) or proportional reference circles (ventes), present states only with
	// their SVG pattern/swatch, source date, and the single info button (`SourceButton` + `SourcePanel`).
	import type { GenerationCarteNationale } from '#lib/api/carte-nationale.ts';
	import SourceButton from '#lib/components/fiche/SourceButton.svelte';
	import SourcePanel from '#lib/components/fiche/SourcePanel.svelte';
	import {
		CERCLES_LEGENDE,
		GABARITS,
		LIBELLE_DETAIL_CARTE,
		VOLET_CARTE_NATIONALE,
		formaterBorneClasse,
		formaterDateLongue,
		formaterEntier,
		formaterPeriodeDpe,
		rayonCercleVentes,
		remplirGabarit,
		type CoucheCarte
	} from '#lib/data/carte-nationale.ts';
	import type { ComptesLegende, NiveauAffichage } from '#lib/data/carte-vue.ts';
	import type { SeuilVentes } from '#lib/data/etat-carte.ts';

	interface Props {
		couche: CoucheCarte;
		niveau: NiveauAffichage;
		seuil: SeuilVentes;
		periodePhrase: string;
		pointeur: GenerationCarteNationale | null;
		comptes: ComptesLegende | null;
		panne: boolean;
		/** Optional acronym-expanded copy provided by the page (`DPE`, `DVF`, `ADEME`, `IGN`). */
		textes?: {
			t54?: string;
			t50v2?: string;
			volet?: string[];
		};
	}

	let { couche, niveau, seuil, periodePhrase, pointeur, comptes, panne, textes = {} }: Props = $props();

	const uid = $props.id();
	const corpsId = `${uid}-corps`;
	let depliee = $state(true);
	let volet: ReturnType<typeof SourcePanel> | undefined = $state(undefined);

	const titre = $derived.by(() => {
		if (couche === 'ventes') return GABARITS['T-50-v1'];
		if (couche === 'dpe') return textes.t50v2 ?? GABARITS['T-50-v2'];
		return GABARITS['T-50'];
	});

	const lieuxMot = $derived(niveau === 'departement' ? 'départements' : 'communes');
	const seuilDpe = $derived(pointeur?.seuils.dpe ?? 30);
	const periodeDpeTexte = $derived(pointeur ? formaterPeriodeDpe(pointeur.periode_dpe) : '—');
	const datePub = $derived(
		pointeur ? formaterDateLongue(couche === 'dpe' ? pointeur.publie_le_dpe : pointeur.publie_le_dvf) : '—'
	);

	const ligneSource = $derived.by(() => {
		if (couche === 'dpe') {
			return (textes.t54 ?? GABARITS['T-54-v1'])
				.replace('{periode_dpe}', periodeDpeTexte)
				.replace('{date}', datePub);
		}
		return (textes.t54 ?? GABARITS['T-54']).replace('{periode}', periodePhrase).replace('{date}', datePub);
	});

	const etatsPresents = $derived.by(() => {
		if (!comptes || panne) return [];
		const items: Array<{ cle: string; motif: string; libelle: string; compte: number }> = [];
		if (comptes.insuffisant > 0) {
			items.push({
				cle: 'insuffisant',
				motif: 'echantillon-insuffisant',
				libelle:
					couche === 'dpe'
						? remplirGabarit('T-10-v4', { seuil_dpe: seuilDpe })
						: remplirGabarit('T-10', { seuil }),
				compte: comptes.insuffisant
			});
		}
		if (comptes.zero > 0) {
			items.push({
				cle: 'zero',
				motif: 'echantillon-zero',
				libelle: couche === 'dpe' ? GABARITS['T-10-v5'] : GABARITS['T-10-v1'],
				compte: comptes.zero
			});
		}
		if (comptes.horsCouverture > 0) {
			items.push({
				cle: 'hors',
				motif: 'echantillon-hors',
				libelle: couche === 'dpe' ? GABARITS['T-10-v6'] : GABARITS['T-10-v2'],
				compte: comptes.horsCouverture
			});
		}
		if (comptes.absent > 0) {
			items.push({
				cle: 'absent',
				motif: 'echantillon-absent',
				libelle: GABARITS['T-10-v3'],
				compte: comptes.absent
			});
		}
		return items;
	});

	const entreesVolet = $derived.by(() => {
		const base = VOLET_CARTE_NATIONALE.map((entree, i) => ({
			...entree,
			valeur: (textes.volet?.[i] ?? entree.valeur)
				.replace('{periode_dpe}', periodeDpeTexte)
				.replace('{seuil_dpe}', String(seuilDpe))
		}));
		if (pointeur?.rattachements.millesime) {
			base.push({
				terme: 'Codes des communes',
				valeur: remplirGabarit('T-89', { millesime: pointeur.rattachements.millesime })
			});
		}
		return base;
	});

	const cerclesReference = $derived(
		CERCLES_LEGENDE.map((n) => ({
			n,
			rayon: rayonCercleVentes(n, niveau),
			libelle: remplirGabarit('T-53', { n: formaterEntier(n) })
		}))
	);
</script>

<aside class="legende" aria-label={titre}>
	<div class="legende-entete">
		<h3 class="legende-titre">{titre}</h3>
		<button
			type="button"
			class="bouton-lien legende-pli"
			aria-expanded={depliee}
			aria-controls={corpsId}
			onclick={() => (depliee = !depliee)}
		>
			{depliee ? GABARITS['T-55'] : GABARITS['T-55-v1']}
		</button>
	</div>

	<div id={corpsId} class="legende-corps" class:legende-repliee={!depliee}>
		{#if panne}
			<p class="legende-note">{GABARITS['T-15']}</p>
		{:else if couche === 'ventes'}
			<ul class="legende-cercles">
				{#each cerclesReference as c (c.n)}
					{@const cote = Math.ceil(c.rayon * 2 + 4)}
					<li>
						<svg width={cote} height={cote} viewBox="0 0 {cote} {cote}" aria-hidden="true">
							<circle class="legende-cercle-exemple" cx={cote / 2} cy={cote / 2} r={c.rayon} />
						</svg>
						<span>{c.libelle}</span>
					</li>
				{/each}
			</ul>
		{:else}
			<ul class="legende-classes">
				{#each [0, 1, 2, 3, 4, 5, 6] as idx (idx)}
					{@const classe = idx + 1}
					{@const compte = comptes ? comptes.classes[idx] : 0}
					<li>
						<span class="echantillon-boite {couche === 'dpe' ? `dpe-c-${classe}` : `prix-c-${classe}`}" aria-hidden="true"></span>
						<span class="legende-classe-nom">{formaterBorneClasse(idx, couche)}</span>
						<span class="legende-compte">{formaterEntier(compte)}</span>
					</li>
				{/each}
			</ul>
			<p class="legende-note">{remplirGabarit('T-52', { lieux: lieuxMot })}</p>
			<p class="legende-note">{GABARITS['T-08']}</p>
		{/if}

		{#if !panne && etatsPresents.length > 0}
			<ul class="legende-etats">
				{#each etatsPresents as item (item.cle)}
					<li>
						<svg class="echantillon-svg" width="24" height="16" viewBox="0 0 24 16" aria-hidden="true">
							<rect class={item.motif} x="0.5" y="0.5" width="23" height="15" rx="2" />
						</svg>
						<span class="legende-classe-nom">{item.libelle}</span>
						<span class="legende-compte">{formaterEntier(item.compte)}</span>
					</li>
				{/each}
			</ul>
		{/if}

		<div class="legende-source">
			<span class="legende-source-texte">{ligneSource}</span>
			<SourceButton forme="detail" libelle={LIBELLE_DETAIL_CARTE} onouvrir={(b) => volet?.ouvrir(b)} />
		</div>
	</div>

	<SourcePanel bind:this={volet} titre={GABARITS['T-57']} entrees={entreesVolet} brut={[]} />
</aside>

<style>
	.legende {
		font-size: 14px;
		line-height: 1.4;
		color: var(--color-ink);
		forced-color-adjust: none;
	}

	.legende-entete {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--s2);
		margin-bottom: var(--s2);
	}

	.legende-titre {
		margin: 0;
		color: var(--color-ink);
		font-size: 16px;
		font-weight: 600;
		line-height: 1.3;
	}

	.legende-pli {
		display: none;
		font-size: 14px;
	}

	.legende-classes,
	.legende-etats {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
		gap: var(--s-fin) var(--s4);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.legende-classes li,
	.legende-etats li {
		display: flex;
		align-items: center;
		gap: var(--s-demi);
		min-width: 0;
	}

	.legende-etats {
		margin-top: var(--s2);
		padding-top: var(--s2);
		border-top: 1px solid var(--color-line);
	}

	.legende-cercles {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--s2) var(--s4);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.legende-cercles li {
		display: inline-flex;
		align-items: center;
		gap: var(--s-demi);
	}

	.legende-cercle-exemple {
		fill: var(--color-prix-encre);
		fill-opacity: 0.72;
		stroke: var(--color-paper);
		stroke-width: 1px;
	}

	.echantillon-boite {
		flex: none;
		width: 24px;
		height: 16px;
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-badge);
	}

	.prix-c-1 { background: var(--color-carte-prix-1); }
	.prix-c-2 { background: var(--color-carte-prix-2); }
	.prix-c-3 { background: var(--color-carte-prix-3); }
	.prix-c-4 { background: var(--color-carte-prix-4); }
	.prix-c-5 { background: var(--color-carte-prix-5); }
	.prix-c-6 { background: var(--color-carte-prix-6); }
	.prix-c-7 { background: var(--color-carte-prix-7); }

	.dpe-c-1 { background: var(--color-carte-dpe-1); }
	.dpe-c-2 { background: var(--color-carte-dpe-2); }
	.dpe-c-3 { background: var(--color-carte-dpe-3); }
	.dpe-c-4 { background: var(--color-carte-dpe-4); }
	.dpe-c-5 { background: var(--color-carte-dpe-5); }
	.dpe-c-6 { background: var(--color-carte-dpe-6); }
	.dpe-c-7 { background: var(--color-carte-dpe-7); }

	.echantillon-svg {
		flex: none;
	}

	.echantillon-svg rect {
		stroke: var(--color-line-strong);
		stroke-width: 1px;
	}

	.echantillon-insuffisant { fill: url(#motif-insuffisant); }
	.echantillon-zero { fill: var(--color-paper); }
	.echantillon-hors { fill: url(#motif-hors); }
	.echantillon-absent { fill: url(#motif-absent); }

	.legende-classe-nom {
		flex: 1 1 auto;
		min-width: 0;
		color: var(--color-ink);
	}

	.legende-compte {
		flex: none;
		color: var(--color-muted);
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}

	.legende-note {
		margin: var(--s2) 0 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.legende-source {
		display: flex;
		align-items: center;
		gap: var(--s2);
		margin-top: var(--s2);
		padding-top: var(--s2);
		border-top: 1px solid var(--color-line);
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.legende-source-texte {
		flex: 1 1 auto;
		min-width: 0;
	}

	@media (max-width: 720px) {
		.legende-pli {
			display: inline-flex;
		}

		.legende-corps.legende-repliee {
			display: none;
		}
	}

	@media (min-width: 1181px) {
		:global(.legende-superposee) .legende-classes,
		:global(.legende-superposee) .legende-etats {
			display: flex;
			flex-direction: column;
			gap: var(--s-fin);
		}
	}

	@media print {
		.legende-pli {
			display: none;
		}

		.legende-corps.legende-repliee {
			display: block;
		}
	}
</style>
