<script lang="ts">
	// Selected place panel under the map (04.11 UI-SPEC § 2.5): shows the name, identity line,
	// value or state (`StateValue`), period, sample size, attached former merged communes (`T-88`),
	// and link to the place fiche. At zooms 16–19, delegates to `ParcelPanel` without a sales reader
	// (`V-RELAIS` out of V1).
	import type { GenerationCarteNationale, NiveauContour } from '#lib/api/carte-nationale.ts';
	import type { EtatVentesCarte, ParcelleCarte } from '#lib/api/carte-parcelles.ts';
	import ParcelPanel from '#lib/components/adresse/carte/ParcelPanel.svelte';
	import StateValue from '#lib/components/fiche/StateValue.svelte';
	import {
		GABARITS,
		accordDpe,
		accordVentes,
		formaterEntier,
		formaterPourcent,
		libelleTypeBienPhrase,
		mentionRattachements,
		remplirGabarit,
		type CoucheCarte,
		type TypeBienCarte
	} from '#lib/data/carte-nationale.ts';
	import type { EtatLieuEffectif } from '#lib/data/carte-vue.ts';
	import type { SeuilVentes } from '#lib/data/etat-carte.ts';
	import { LIBELLES_ETATS } from '#lib/data/etats-libelles.ts';

	export interface LieuSelectionne {
		code: string;
		niveau: NiveauContour;
		nom: string;
		etatEffectif: EtatLieuEffectif;
		nRattaches: number | null;
	}

	interface Props {
		lieu: LieuSelectionne | null;
		couche: CoucheCarte;
		bien: TypeBienCarte;
		seuil: SeuilVentes;
		periodePhrase: string;
		pointeur: GenerationCarteNationale | null;
		panne: boolean;
		/** Parcel selected at zooms 16–19, when `niveauZoom === 'parcelles'`. */
		parcelle?: ParcelleCarte | null;
		etatVentesParcelle?: EtatVentesCarte | null;
		enZoomParcelles?: boolean;
		/** Optional focus target element bound by parent or queried by id. */
		titreId?: string;
	}

	let {
		lieu,
		couche,
		bien,
		seuil,
		periodePhrase,
		pointeur,
		panne,
		parcelle = null,
		etatVentesParcelle = null,
		enZoomParcelles = false,
		titreId = 'carte-lieu-titre'
	}: Props = $props();

	const seuilDpe = $derived(pointeur?.seuils.dpe ?? 30);

	const PANNE_ABSENCE = { kind: 'absence', etat: 'temporary_error', motif: '', effectif: null } as const;
	const INSUFFISANT_ABSENCE = { kind: 'absence', etat: 'insufficient_sample', motif: '', effectif: null } as const;
	const NON_RENSEIGNE_ABSENCE = { kind: 'absence', etat: 'not_reported', motif: '', effectif: null } as const;
	const HORS_ABSENCE = { kind: 'absence', etat: 'out_of_coverage', motif: 'source_sans_couverture', effectif: null } as const;

	const identite = $derived.by(() => {
		if (!lieu) return '';
		if (lieu.niveau === 'departement') return remplirGabarit('T-58-v1', { code: lieu.code });
		if (lieu.niveau === 'arrondissement') return remplirGabarit('T-58-v2', { code: lieu.code });
		return remplirGabarit('T-58', { code: lieu.code });
	});

	const lienFiche = $derived.by(() => {
		if (!lieu) return null;
		if (lieu.niveau === 'departement') {
			return { href: `/departement/${encodeURIComponent(lieu.code)}`, libelle: GABARITS['T-67-v1'] };
		}
		if (lieu.niveau === 'arrondissement') {
			return { href: `/commune/${encodeURIComponent(lieu.code)}`, libelle: GABARITS['T-67-v2'] };
		}
		return { href: `/commune/${encodeURIComponent(lieu.code)}`, libelle: GABARITS['T-67'] };
	});

	const anciennesCommunes = $derived.by(() => {
		if (!lieu || !pointeur || lieu.niveau === 'departement') return [];
		return pointeur.rattachements.liste
			.filter((r) => r.code_actuel === lieu.code)
			.map((r) => r.nom_ancien ?? r.code_ancien);
	});

	const texteRattachements = $derived.by(() => {
		if (!lieu || panne) return null;
		return mentionRattachements(lieu.nRattaches, couche, anciennesCommunes);
	});

	const typePhrase = $derived(libelleTypeBienPhrase(bien));

	const resumeVentesParcelle = (p: ParcelleCarte) => {
		if (etatVentesParcelle?.etat === 'out_of_coverage') return LIBELLES_ETATS.out_of_coverage;
		if (etatVentesParcelle?.etat === 'temporary_error' || p.properties.ventes === null) {
			return LIBELLES_ETATS.temporary_error;
		}
		if (p.properties.ventes === 0) return GABARITS['T-61'];
		return accordVentes(p.properties.ventes);
	};
</script>

<section class="lieu-panneau" aria-labelledby={enZoomParcelles ? undefined : titreId}>
	{#if enZoomParcelles}
		<ParcelPanel {parcelle} estAdresse={false}>
			{#snippet resumeVentes(p)}
				<p class="parcelle-ventes-resume">{resumeVentesParcelle(p)}</p>
			{/snippet}
		</ParcelPanel>
	{:else if !lieu}
		<p class="lieu-vide">{GABARITS['T-16']} {GABARITS['T-16-v1']}</p>
	{:else}
		<h2 id={titreId} class="lieu-nom" tabindex="-1">{lieu.nom || lieu.code}</h2>
		<p class="lieu-identite">{identite}</p>

		{#if panne}
			<div class="lieu-etat-bloc">
				<StateValue etat={PANNE_ABSENCE} aide={false} />
				<p class="lieu-phrase">{GABARITS['T-65']}</p>
			</div>
		{:else if lieu.etatEffectif.kind === 'valeur'}
			{#if couche === 'prix'}
				<p class="lieu-valeur">{remplirGabarit('T-59', { valeur: formaterEntier(lieu.etatEffectif.valeur) })}</p>
				<p class="lieu-phrase">
					{remplirGabarit('T-11', {
						n: formaterEntier(lieu.etatEffectif.n),
						type: typePhrase,
						periode: periodePhrase
					})}
				</p>
			{:else if couche === 'ventes'}
				<p class="lieu-valeur">{accordVentes(lieu.etatEffectif.n)}</p>
				<p class="lieu-phrase">{remplirGabarit('T-60', { type: typePhrase, periode: periodePhrase })}</p>
			{:else}
				<p class="lieu-valeur">{remplirGabarit('T-59-v3', { part: formaterPourcent(lieu.etatEffectif.valeur) })}</p>
				<p class="lieu-phrase">{remplirGabarit('T-14', { n: formaterEntier(lieu.etatEffectif.n) })}</p>
			{/if}
		{:else if lieu.etatEffectif.kind === 'insuffisant'}
			<div class="lieu-etat-bloc">
				{#if couche === 'dpe'}
					<p class="lieu-valeur">{accordDpe(lieu.etatEffectif.n)}</p>
				{/if}
				<StateValue etat={INSUFFISANT_ABSENCE} aide={false} />
				<p class="lieu-phrase">
					{#if couche === 'dpe'}
						{remplirGabarit('T-62', { seuil_dpe: seuilDpe })}
					{:else}
						{remplirGabarit('T-12', { seuil, type: typePhrase, periode: periodePhrase })}
					{/if}
				</p>
			</div>
		{:else if lieu.etatEffectif.kind === 'zero'}
			<p class="lieu-valeur">{couche === 'dpe' ? GABARITS['T-63'] : GABARITS['T-61']}</p>
			<p class="lieu-phrase">
				{couche === 'dpe'
					? GABARITS['T-63-v1']
					: remplirGabarit('T-61-v1', { type: typePhrase, periode: periodePhrase })}
			</p>
		{:else if lieu.etatEffectif.kind === 'hors_couverture'}
			<div class="lieu-etat-bloc">
				<StateValue etat={HORS_ABSENCE} libelle={LIBELLES_ETATS.out_of_coverage} aide={false} />
				<p class="lieu-phrase">
					{lieu.etatEffectif.motif === 'mayotte' ? GABARITS['T-13-v1'] : GABARITS['T-13']}
				</p>
			</div>
		{:else}
			<div class="lieu-etat-bloc">
				<StateValue etat={NON_RENSEIGNE_ABSENCE} aide={false} />
				<p class="lieu-phrase">{GABARITS['T-64']}</p>
			</div>
		{/if}

		{#if texteRattachements}
			<p class="lieu-rattachements">{texteRattachements}</p>
		{/if}

		{#if lienFiche}
			<p class="lieu-action">
				<a class="bouton-lien" href={lienFiche.href}>{lienFiche.libelle}</a>
			</p>
		{/if}
	{/if}
</section>

<style>
	.lieu-panneau {
		padding: var(--s4);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-panneau);
	}

	@media (min-width: 721px) {
		.lieu-panneau {
			padding: var(--s5);
		}
	}

	.lieu-vide {
		max-width: var(--mesure);
		margin: 0;
		color: var(--color-muted);
		font-size: 16px;
		line-height: 1.5;
	}

	.lieu-nom {
		margin: 0;
		color: var(--color-ink);
		font-size: 22px;
		line-height: 1.2;
		overflow-wrap: anywhere;
	}

	.lieu-nom:focus {
		outline: none;
	}

	.lieu-identite {
		margin: var(--s1) 0 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.lieu-valeur {
		margin: var(--s3) 0 0;
		color: var(--color-ink);
		font-family: var(--font-display);
		font-size: 22px;
		font-weight: 500;
		line-height: 1.2;
		font-variant-numeric: tabular-nums;
	}

	.lieu-etat-bloc {
		margin-top: var(--s3);
	}

	.lieu-etat-bloc .lieu-valeur {
		margin-top: 0;
		margin-bottom: var(--s2);
	}

	.lieu-phrase {
		max-width: var(--mesure);
		margin: var(--s2) 0 0;
		color: var(--color-ink);
		font-size: 16px;
		line-height: 1.5;
	}

	.lieu-rattachements {
		max-width: var(--mesure);
		margin: var(--s2) 0 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.lieu-action {
		margin: var(--s3) 0 0;
	}

	.parcelle-ventes-resume {
		margin: var(--s2) 0 0;
		color: var(--color-ink);
		font-size: 16px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
</style>
