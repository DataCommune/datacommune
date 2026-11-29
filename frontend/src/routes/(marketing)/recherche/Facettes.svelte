<script lang="ts">
	// « Ajouter un critère » (phase 4.14, variant A+C): a closed list of the whitelist in a plain `GET`
	// form, so it works without JavaScript. Its fields are named `c.<indicateur>.<op>`; the page turns
	// them into criteria (`criteresDepuisFacettes`) and redirects to the URL of the criteria. The
	// criteria the form does not show travel as hidden fields and are kept.
	import { DEPARTEMENTS } from '$lib/data/departements';

	interface Props {
		criteres: URLSearchParams;
	}

	let { criteres }: Props = $props();

	interface Champ {
		cle: string;
		/** Operator of a new criterion; an existing one on the same side keeps its own. */
		op: 'gt' | 'gte' | 'lt' | 'lte';
		libelle: string;
		aide?: string;
		decimal?: boolean;
	}

	const CHAMPS: Champ[] = [
		{ cle: 'population', op: 'gt', libelle: 'Habitants, plus de' },
		{ cle: 'prix_maison', op: 'lte', libelle: 'Maisons : prix médian au m², au plus', aide: 'En €/m², ventes des 12 derniers mois connus' },
		{ cle: 'prix_appartement', op: 'lte', libelle: 'Appartements : prix médian au m², au plus', aide: 'En €/m², ventes des 12 derniers mois connus' },
		{ cle: 'loyer_appartement', op: 'lte', libelle: 'Loyer d’annonce des appartements au m², au plus', aide: 'Prédiction de la Carte des loyers, €/m²/mois', decimal: true },
		{ cle: 'fibre', op: 'gte', libelle: 'Fibre, au moins (% des immeubles)' },
		{ cle: 'taxe_fonciere', op: 'lte', libelle: 'Taxe foncière, taux au plus (%)', decimal: true }
	];

	const TRIS = [
		{ valeur: '', libelle: 'Ordre par défaut' },
		{ valeur: 'prix_maison.asc', libelle: 'Prix des maisons, croissant' },
		{ valeur: 'prix_appartement.asc', libelle: 'Prix des appartements, croissant' },
		{ valeur: 'loyer_appartement.asc', libelle: 'Loyer des appartements, croissant' },
		{ valeur: 'population.desc', libelle: 'Population, décroissante' },
		{ valeur: 'fibre.desc', libelle: 'Fibre, décroissante' }
	];

	const cote = (op: string) => (op === 'lt' || op === 'lte' ? 'haut' : op === 'gt' || op === 'gte' ? 'bas' : null);

	/** The field of one facet: its name (with the operator of the criterion it shows) and its value. */
	function champ(c: Champ): { nom: string; valeur: string } {
		for (const parametre of criteres.getAll('f')) {
			const [cle, op, ...reste] = parametre.split('.');
			if (cle === c.cle && cote(op) === cote(c.op)) {
				return { nom: `c.${cle}.${op}`, valeur: reste.join('.') };
			}
		}
		return { nom: `c.${c.cle}.${c.op}`, valeur: '' };
	}

	const montres = new Set(CHAMPS.map((c) => c.cle));
	// Criteria outside the facets (zone, DPE class, a floor of prices…) are carried unchanged.
	const caches = $derived(
		criteres.getAll('f').filter((parametre) => {
			const [cle, op] = parametre.split('.');
			const facette = CHAMPS.find((c) => c.cle === cle);
			return !montres.has(cle) || !facette || cote(op) !== cote(facette.op);
		})
	);
	const departement = $derived(criteres.getAll('dep').length === 1 && !criteres.has('region') ? criteres.get('dep')! : '');
	const perimetreActuel = $derived(!departement && (criteres.has('dep') || criteres.has('region')));
	const triActuel = $derived(criteres.get('tri') ?? '');
</script>

<form class="facettes" action="/recherche" method="get" aria-labelledby="titre-facettes">
	<h3 id="titre-facettes" class="sr-only">Critères</h3>
	{#each caches as parametre (parametre)}
		<input type="hidden" name="f" value={parametre} />
	{/each}
	{#if perimetreActuel}
		{#each criteres.getAll('dep') as code (code)}<input type="hidden" name="dep" value={code} />{/each}
		{#each criteres.getAll('region') as code (code)}<input type="hidden" name="region" value={code} />{/each}
	{/if}
	<div class="facettes-grille">
		<div class="facette">
			<label for="c-dep">Département</label>
			<select id="c-dep" name="c.dep" value={departement || (perimetreActuel ? '' : 'tout')}>
				{#if perimetreActuel}<option value="">Périmètre actuel</option>{/if}
				<option value="tout">Toute la France</option>
				{#each DEPARTEMENTS as d (d.code)}
					<option value={d.code}>{d.nom} ({d.code})</option>
				{/each}
			</select>
		</div>
		{#each CHAMPS as c (c.cle)}
			{@const f = champ(c)}
			<div class="facette">
				<label for="c-{c.cle}">{c.libelle}</label>
				<input
					id="c-{c.cle}"
					name={f.nom}
					value={f.valeur}
					inputmode={c.decimal ? 'decimal' : 'numeric'}
					autocomplete="off"
					aria-describedby={c.aide ? `c-${c.cle}-aide` : undefined}
				/>
				{#if c.aide}<p class="aide" id="c-{c.cle}-aide">{c.aide}</p>{/if}
			</div>
		{/each}
		<div class="facette">
			<label for="c-tri">Trier par</label>
			<select id="c-tri" name="c.tri" value={triActuel}>
				{#if triActuel && !TRIS.some((t) => t.valeur === triActuel)}<option value={triActuel}>Ordre actuel</option>{/if}
				{#each TRIS as t (t.valeur)}
					<option value={t.valeur}>{t.libelle}</option>
				{/each}
			</select>
		</div>
	</div>
	<div class="facettes-actions">
		<button class="bouton-primaire" type="submit">Afficher</button>
		<a class="bouton-secondaire" href="/recherche">Tout effacer</a>
	</div>
</form>

<style>
	.facettes {
		margin-top: var(--s3);
	}

	.facettes-grille {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
		gap: var(--s4);
	}

	.facette {
		display: flex;
		flex-direction: column;
		gap: var(--s1);
		min-width: 0;
	}

	.facette label {
		font-size: 14px;
		font-weight: 600;
		line-height: 1.4;
	}

	.facette input,
	.facette select {
		box-sizing: border-box;
		width: 100%;
		min-height: 44px;
		padding: 0 var(--s3);
		border: 1px solid var(--color-line-strong);
		border-radius: var(--radius-control);
		background: var(--color-paper);
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
	}

	.aide {
		margin: 0;
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	.facettes-actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
		margin-top: var(--s4);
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
