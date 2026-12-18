<script lang="ts">
	// Map filters form (04.11 UI-SPEC § 2.2): layer (with deferred layers fold), dwelling type,
	// period, and minimum sample threshold. Every change applies immediately without a submit button.
	// Above 1 080 px: fixed 288 px left panel. Up to 1 080 px: folded behind a disclosure button
	// (closed by default, staying open while options change).
	import type { GenerationCarteNationale } from '#lib/api/carte-nationale.ts';
	import {
		GABARITS,
		formaterEntier,
		formaterPeriodeDpe,
		formaterPeriodeDvf,
		libelleCouche,
		libelleTypeBienFiltre,
		remplirGabarit,
		type CoucheCarte,
		type TypeBienCarte
	} from '#lib/data/carte-nationale.ts';
	import type { EtatCarte, PeriodeDvf, SeuilVentes } from '#lib/data/etat-carte.ts';

	interface Props {
		etat: EtatCarte;
		pointeur: GenerationCarteNationale | null;
		/** Disables controls before client hydration completes on prerendered `/carte`. */
		disabled?: boolean;
		/** Optional acronym-expanded copy provided by the page (`DPE`, `ANIL`). */
		textes?: {
			t04?: string;
			t26?: string;
			t29Raison?: string;
		};
		onchanger: (maj: Partial<EtatCarte>) => void;
	}

	let { etat, pointeur, disabled = false, textes = {}, onchanger }: Props = $props();

	const uid = $props.id();
	const titreId = `${uid}-titre`;
	const contenuId = `${uid}-contenu`;
	const aidePeriodeId = `${uid}-aide-periode`;
	const aideSeuilId = `${uid}-aide-seuil`;

	let ouvertMobile = $state(false);

	const libelle5Ans = $derived(
		pointeur
			? formaterPeriodeDvf('5ans', pointeur.periode_5ans).puce
			: 'Années complètes'
	);
	const periodeDpeTexte = $derived(pointeur ? formaterPeriodeDpe(pointeur.periode_dpe) : '—');
	const seuilDpe = $derived(pointeur?.seuils.dpe ?? 30);

	const resumeBouton = $derived.by(() => {
		const couche = libelleCouche(etat.couche);
		if (etat.couche === 'dpe') {
			return remplirGabarit('T-33-v1', { couche });
		}
		const type = libelleTypeBienFiltre(etat.bien);
		const periode = etat.periode === '5ans' ? libelle5Ans : GABARITS['T-06-v2'];
		return remplirGabarit('T-33', { couche, type, periode });
	});

	const aidePeriode = $derived.by(() => {
		if (!pointeur) return '';
		return remplirGabarit('T-07', {
			periode: formaterPeriodeDvf('5ans', pointeur.periode_5ans).phrase,
			n_12m: formaterEntier(pointeur.sous_le_seuil.periode_12m),
			n_5ans: formaterEntier(pointeur.sous_le_seuil.periode_5ans)
		});
	});

	const explicationDpe = $derived(
		(textes.t26 ?? GABARITS['T-26'])
			.replace('{periode_dpe}', periodeDpeTexte)
			.replace('{seuil_dpe}', String(seuilDpe))
	);

	const COUCHES: ReadonlyArray<{ valeur: CoucheCarte; nom: string; desc: string }> = $derived([
		{ valeur: 'prix', nom: GABARITS['T-02'], desc: GABARITS['T-02-v1'] },
		{ valeur: 'ventes', nom: GABARITS['T-03'], desc: GABARITS['T-03-v1'] },
		{ valeur: 'dpe', nom: textes.t04 ?? GABARITS['T-04'], desc: GABARITS['T-04-v1'] }
	]);

	const BIENS: ReadonlyArray<{ valeur: TypeBienCarte; libelle: string }> = [
		{ valeur: 'tous', libelle: GABARITS['T-22-v1'] },
		{ valeur: 'maison', libelle: GABARITS['T-22-v2'] },
		{ valeur: 'appartement', libelle: GABARITS['T-22-v3'] }
	];

	const SEUILS: ReadonlyArray<{ valeur: SeuilVentes; libelle: string }> = [
		{ valeur: 5, libelle: GABARITS['T-23-v1'] },
		{ valeur: 10, libelle: GABARITS['T-23-v2'] },
		{ valeur: 30, libelle: GABARITS['T-23-v3'] }
	];

	const FUTURES: ReadonlyArray<{ nom: string; raison: string }> = $derived([
		{ nom: GABARITS['T-29'], raison: textes.t29Raison ?? GABARITS['T-29-v1'] },
		{ nom: GABARITS['T-30'], raison: GABARITS['T-30-v1'] },
		{ nom: GABARITS['T-31'], raison: GABARITS['T-31-v1'] },
		{ nom: GABARITS['T-32'], raison: GABARITS['T-32-v1'] }
	]);
</script>

<div class="filtres-enveloppe">
	<button
		type="button"
		class="bouton-secondaire filtres-bascule"
		aria-expanded={ouvertMobile}
		aria-controls={contenuId}
		{disabled}
		onclick={() => (ouvertMobile = !ouvertMobile)}
	>
		{resumeBouton}
	</button>

	<form
		id={contenuId}
		class="filtres-panneau"
		class:filtres-ouvert={ouvertMobile}
		aria-labelledby={titreId}
		onsubmit={(e) => e.preventDefault()}
	>
		<h2 id={titreId} class="filtres-titre">{GABARITS['T-21']}</h2>

		<fieldset class="filtres-groupe" {disabled}>
			<legend class="sr-only">Couche</legend>
			<div class="couches-liste">
				{#each COUCHES as c (c.valeur)}
					<label class="couche-item">
						<input
							type="radio"
							name="couche"
							value={c.valeur}
							checked={etat.couche === c.valeur}
							onchange={() => onchanger({ couche: c.valeur })}
						/>
						<span class="couche-texte">
							<span class="couche-nom">{c.nom}</span>
							<span class="couche-desc">{c.desc}</span>
						</span>
					</label>
				{/each}
			</div>

			<details class="depliant depliant-accent couches-futures">
				<summary>{GABARITS['T-05']}</summary>
				<div class="futures-corps">
					<p class="futures-intro">{GABARITS['T-28']}</p>
					<ul class="futures-liste">
						{#each FUTURES as f (f.nom)}
							<li>
								<span class="future-nom">{f.nom}</span>
								<span class="future-raison">{f.raison}</span>
							</li>
						{/each}
					</ul>
				</div>
			</details>
		</fieldset>

		<fieldset class="filtres-groupe" disabled={disabled || etat.couche === 'dpe'}>
			<legend class="filtres-legende">{GABARITS['T-22']}</legend>
			{#if etat.couche === 'dpe'}
				<p class="filtres-aide">{explicationDpe}</p>
			{/if}
			<div class="puces">
				{#each BIENS as b (b.valeur)}
					<label class="puce">
						<input
							type="radio"
							name="bien"
							value={b.valeur}
							checked={etat.bien === b.valeur}
							onchange={() => onchanger({ bien: b.valeur })}
						/>
						<span>{b.libelle}</span>
					</label>
				{/each}
			</div>
		</fieldset>

		<fieldset
			class="filtres-groupe"
			disabled={disabled || etat.couche === 'dpe'}
			aria-describedby={aidePeriode ? aidePeriodeId : undefined}
		>
			<legend class="filtres-legende">{GABARITS['T-06']}</legend>
			<div class="puces">
				{#each [
					{ valeur: '5ans' as PeriodeDvf, libelle: libelle5Ans },
					{ valeur: '12m' as PeriodeDvf, libelle: GABARITS['T-06-v2'] }
				] as p (p.valeur)}
					<label class="puce">
						<input
							type="radio"
							name="periode"
							value={p.valeur}
							checked={etat.periode === p.valeur}
							onchange={() => onchanger({ periode: p.valeur })}
						/>
						<span>{p.libelle}</span>
					</label>
				{/each}
			</div>
			{#if aidePeriode}
				<p id={aidePeriodeId} class="filtres-aide">{aidePeriode}</p>
			{/if}
		</fieldset>

		<fieldset
			class="filtres-groupe"
			disabled={disabled || etat.couche !== 'prix'}
			aria-describedby={aideSeuilId}
		>
			<legend class="filtres-legende">{GABARITS['T-23']}</legend>
			{#if etat.couche === 'ventes'}
				<p class="filtres-aide">{GABARITS['T-27']}</p>
			{/if}
			<div class="puces">
				{#each SEUILS as s (s.valeur)}
					<label class="puce">
						<input
							type="radio"
							name="seuil"
							value={String(s.valeur)}
							checked={etat.seuil === s.valeur}
							onchange={() => onchanger({ seuil: s.valeur })}
						/>
						<span>{s.libelle}</span>
					</label>
				{/each}
			</div>
			<p id={aideSeuilId} class="filtres-aide">
				{GABARITS['T-09']}{#if etat.seuil > 5}{' '}{GABARITS['T-09-v1']}{/if}
			</p>
		</fieldset>
	</form>
</div>

<style>
	.filtres-enveloppe {
		min-width: 0;
	}

	.filtres-bascule {
		display: none;
		width: 100%;
		justify-content: flex-start;
		text-align: left;
	}

	.filtres-panneau {
		display: flex;
		flex-direction: column;
		gap: var(--s4);
		padding: var(--s4);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-panneau);
	}

	.filtres-titre {
		margin: 0;
		font-size: 22px;
		line-height: 1.2;
	}

	.filtres-groupe {
		position: relative;
		min-width: 0;
		margin: 0;
		padding: 0;
		border: 0;
	}

	.filtres-legende {
		margin-bottom: var(--s2);
		padding: 0;
		color: var(--color-ink);
		font-size: 16px;
		font-weight: 600;
		line-height: 1.4;
	}

	.filtres-groupe:disabled .filtres-legende {
		color: var(--color-muted);
	}

	.couches-liste {
		display: flex;
		flex-direction: column;
		gap: var(--s1);
	}

	.couche-item {
		display: flex;
		align-items: flex-start;
		gap: var(--s2);
		box-sizing: border-box;
		min-height: 44px;
		padding: var(--s2);
		border-radius: var(--radius-ligne);
		cursor: pointer;
	}

	.couche-item:hover {
		background: var(--color-soft);
	}

	.couche-item input {
		flex: none;
		margin-top: var(--s1);
	}

	.couche-texte {
		display: flex;
		flex-direction: column;
		gap: var(--s-fin);
		min-width: 0;
	}

	.couche-nom {
		color: var(--color-ink);
		font-size: 16px;
		font-weight: 600;
		line-height: 1.3;
	}

	.couche-desc {
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.couches-futures {
		margin-top: var(--s2);
	}

	.futures-corps {
		padding-top: var(--s2);
	}

	.futures-intro {
		margin: 0 0 var(--s2);
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.futures-liste {
		display: flex;
		flex-direction: column;
		gap: var(--s2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.futures-liste li {
		display: flex;
		flex-direction: column;
		gap: var(--s-fin);
	}

	.future-nom {
		color: var(--color-ink);
		font-size: 16px;
		line-height: 1.3;
	}

	.future-raison {
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.puces {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
	}

	.puce {
		display: inline-flex;
		align-items: center;
		gap: var(--s1);
		box-sizing: border-box;
		min-height: 44px;
		padding: 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-size: 16px;
		line-height: 1.2;
		cursor: pointer;
	}

	.puce:has(:checked) {
		border-color: var(--color-accent);
		background: var(--color-accent-doux);
		font-weight: 600;
	}

	.filtres-groupe:disabled .puce {
		border-color: var(--color-line);
		background: var(--color-soft);
		color: var(--color-muted);
		cursor: not-allowed;
	}

	.filtres-aide {
		margin: var(--s2) 0 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.puces + .filtres-aide {
		margin-top: var(--s2);
	}

	.filtres-aide + .puces {
		margin-top: var(--s2);
	}

	@media (max-width: 1080px) {
		.filtres-bascule {
			display: inline-flex;
		}

		.filtres-panneau {
			display: none;
			margin-top: var(--s2);
		}

		.filtres-panneau.filtres-ouvert {
			display: flex;
		}
	}

	@media print {
		.filtres-enveloppe {
			display: none;
		}
	}
</style>
