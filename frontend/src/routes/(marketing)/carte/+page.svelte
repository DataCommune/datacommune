<script lang="ts">
	// National map page `/carte` (04.11-06..08): prerendered without any DVF or DPE value in the
	// served HTML (`D-12`, `D-20`). All URL reading and API requests run in the browser after
	// hydration; controls remain disabled until then. No `bind:` is used on child components so the
	// SSR `<title>` settles in one pass (`titre-serveur.test.ts`).
	import { onDestroy, onMount, tick } from 'svelte';
	import { pushState, replaceState } from '$app/navigation';
	import {
		lireGenerationNationale,
		lireValeursNationales,
		valeurPourContour,
		type EntiteContour,
		type GenerationCarteNationale,
		type NiveauContour,
		type PeriodeFichier,
		type ValeursCarteNationale
	} from '#lib/api/carte-nationale.ts';
	import type { EtatVentesCarte, ParcelleCarte } from '#lib/api/carte-parcelles.ts';
	import type { CommuneSearchResult } from '#lib/api/communes.ts';
	import CommuneSearch from '#lib/components/CommuneSearch.svelte';
	import MapFilters from '#lib/components/carte/MapFilters.svelte';
	import MapLegend from '#lib/components/carte/MapLegend.svelte';
	import NationalMap from '#lib/components/carte/NationalMap.svelte';
	import PlacePanel, { type LieuSelectionne } from '#lib/components/carte/PlacePanel.svelte';
	import PlaceTable from '#lib/components/carte/PlaceTable.svelte';
	import ShareLink from '#lib/components/carte/ShareLink.svelte';
	import FilAriane from '#lib/components/ds/FilAriane.svelte';
	import MetaPartage from '#lib/components/ds/MetaPartage.svelte';
	import {
		EMPRISE_METROPOLE,
		GABARITS,
		TERRITOIRES_CARTE,
		VOLET_CARTE_NATIONALE,
		formaterPeriodeDpe,
		formaterPeriodeDvf,
		remplirGabarit,
		titreCarte
	} from '#lib/data/carte-nationale.ts';
	import {
		compterLegende,
		resoudreEtatLieu,
		type LieuTableau,
		type NiveauAffichage
	} from '#lib/data/carte-vue.ts';
	import { DEPARTEMENTS, type DepartementOption } from '#lib/data/departements.ts';
	import {
		ETAT_CARTE_DEFAUT,
		cheminEtat,
		ecrireUrlEtat,
		lireEtatCarte,
		type EtatCarte,
		type VueCarte
	} from '#lib/data/etat-carte.ts';
	import { developperParCle } from '#lib/utils/sigles.ts';

	interface ControleCarte {
		centrerSur: (lat: number, lon: number, zoomCible: number) => void;
		cadrerEmprise: (emprise: readonly [[number, number], [number, number]]) => void;
		cadrerLieu: (entite: EntiteContour) => void;
		rechargerContours: () => void;
		invaliderTaille: () => void;
	}

	const PAGE_TITRE = `${GABARITS['T-01']} — DataCommune`;
	const FIL_ARIANE = [{ nom: 'Accueil', href: '/' }, { nom: GABARITS['T-01'] }] as const;

	let hydrate = $state(false);
	let origine = $state('https://datacommune.fr');
	let etat = $state<EtatCarte>(ETAT_CARTE_DEFAUT);
	let onglet = $state<'carte' | 'tableau'>('carte');

	let pointeur = $state.raw<GenerationCarteNationale | null>(null);
	let valeursActives = $state.raw<ValeursCarteNationale | null>(null);
	const cacheValeurs = new Map<string, ValeursCarteNationale>();

	let chargementValeurs = $state(true);
	let panneValeurs = $state(false);
	let limiteValeurs = $state<number | null | undefined>(undefined);
	let tuileContoursEnEchec = $state(false);

	let niveauActif = $state<NiveauAffichage>('departement');
	let enZoomParcelles = $state(false);
	let lignesVue = $state.raw<LieuTableau[]>([]);
	let lieuMemo = $state.raw<{ code: string; niveau: NiveauContour; nom: string } | null>(null);
	let cibleEnAttente = $state.raw<{ code: string; niveau: NiveauContour } | null>(null);
	let parcelleSelectionnee = $state.raw<ParcelleCarte | null>(null);
	let etatVentesParcelle = $state.raw<EtatVentesCarte | null>(null);

	let controleCarte: ControleCarte | null = null;
	let lecteurActif: AbortController | null = null;
	let relanceGenerationFaite = false;

	const periodeFichierActive = $derived<PeriodeFichier>(etat.couche === 'dpe' ? 'dpe' : etat.periode);

	const periodeLabel = $derived.by(() => {
		if (!pointeur) return etat.periode === '12m' ? GABARITS['T-06-v2'] : 'Années complètes';
		return formaterPeriodeDvf(etat.periode, etat.periode === '5ans' ? pointeur.periode_5ans : pointeur.periode_12m)
			.puce;
	});

	const periodePhrase = $derived.by(() => {
		if (!pointeur) return etat.periode === '12m' ? '12 derniers mois' : 'sur les années complètes';
		return formaterPeriodeDvf(etat.periode, etat.periode === '5ans' ? pointeur.periode_5ans : pointeur.periode_12m)
			.phrase;
	});

	const periodeDpeTexte = $derived(pointeur ? formaterPeriodeDpe(pointeur.periode_dpe) : '—');

	const titreCarteActif = $derived(titreCarte(etat.couche, etat.bien, periodeLabel, periodeDpeTexte));

	// Expand acronyms once per page in reading order (`sigles.spec.ts`).
	const siglesDeveloppes = $derived.by(() => {
		const sourceLegende = etat.couche === 'dpe' ? GABARITS['T-54-v1'] : GABARITS['T-54'];
		const entrees: Array<[string, string]> = [
			['chapo', GABARITS['T-20']],
			['t04', GABARITS['T-04']],
			['t26', GABARITS['T-26']],
			['t29r', GABARITS['T-29-v1']],
			['t50v2', GABARITS['T-50-v2']],
			['t54', sourceLegende],
			...VOLET_CARTE_NATIONALE.map((e, i): [string, string] => [`volet-${i}`, e.valeur])
		];
		return developperParCle(entrees);
	});

	const comptesLegende = $derived.by(() => {
		if (!valeursActives || panneValeurs) return null;
		return compterLegende(valeursActives, pointeur, niveauActif, etat.couche, etat.bien, etat.seuil);
	});

	const lieuSelectionne = $derived.by<LieuSelectionne | null>(() => {
		const code = etat.lieu;
		if (!code) return null;
		const dansVue = lignesVue.find((l) => l.code === code);
		if (dansVue) {
			return {
				code: dansVue.code,
				niveau: dansVue.niveau,
				nom: dansVue.nom,
				etatEffectif: dansVue.etatEffectif,
				nRattaches: dansVue.nRattaches
			};
		}
		const niv: NiveauContour =
			lieuMemo?.code === code ? lieuMemo.niveau : code.length <= 3 ? 'departement' : 'commune';
		const ligneVal = valeursActives ? valeurPourContour(valeursActives, niv, code) : null;
		const nomDept = niv === 'departement' ? DEPARTEMENTS.find((d) => d.code === code)?.nom : null;
		const nom = lieuMemo?.code === code ? lieuMemo.nom : (nomDept ?? code);
		return {
			code,
			niveau: niv,
			nom,
			etatEffectif: resoudreEtatLieu(ligneVal, etat.couche, etat.bien, etat.seuil),
			nRattaches: ligneVal?.n_rattaches ?? null
		};
	});

	const urlPartage = $derived.by(() => {
		const base = new URL('/carte', origine);
		return ecrireUrlEtat(base, etat);
	});

	function synchroniserAdresse(mode: 'push' | 'replace', nouvelEtat: EtatCarte) {
		if (!hydrate || typeof window === 'undefined') return;
		const cible = cheminEtat('/carte', nouvelEtat);
		if (mode === 'push') pushState(cible, {});
		else replaceState(cible, {});
	}

	async function chargerDonnees(forcerPointeur = false) {
		lecteurActif?.abort();
		const ctrl = new AbortController();
		lecteurActif = ctrl;
		chargementValeurs = true;
		panneValeurs = false;
		limiteValeurs = undefined;

		if (!pointeur || forcerPointeur) {
			const resGen = await lireGenerationNationale({ signal: ctrl.signal });
			if (ctrl.signal.aborted) return;
			if (resGen.kind === 'limite') {
				chargementValeurs = false;
				limiteValeurs = resGen.retryAfter;
				return;
			}
			if (resGen.kind === 'panne') {
				chargementValeurs = false;
				panneValeurs = true;
				return;
			}
			if (pointeur && pointeur.generation !== resGen.donnees.generation) {
				cacheValeurs.clear();
			}
			pointeur = resGen.donnees;
		}

		const gen = pointeur.generation;
		const periode = periodeFichierActive;
		const cleCache = `${gen}:${periode}`;
		const enCache = cacheValeurs.get(cleCache);
		if (enCache) {
			valeursActives = enCache;
			chargementValeurs = false;
			return;
		}

		valeursActives = null;
		const resVal = await lireValeursNationales(gen, periode, { signal: ctrl.signal });
		if (ctrl.signal.aborted) return;

		if (resVal.kind === 'perimee') {
			if (!relanceGenerationFaite) {
				relanceGenerationFaite = true;
				await chargerDonnees(true);
				return;
			}
			chargementValeurs = false;
			panneValeurs = true;
			return;
		}
		if (resVal.kind === 'limite') {
			chargementValeurs = false;
			limiteValeurs = resVal.retryAfter;
			return;
		}
		if (resVal.kind === 'panne') {
			chargementValeurs = false;
			panneValeurs = true;
			return;
		}

		relanceGenerationFaite = false;
		cacheValeurs.set(cleCache, resVal.donnees);
		valeursActives = resVal.donnees;
		chargementValeurs = false;
	}

	function changerFiltres(maj: Partial<EtatCarte>) {
		const ancienFichier = periodeFichierActive;
		const suivant: EtatCarte = { ...etat, ...maj };
		etat = suivant;
		synchroniserAdresse('push', suivant);
		const nouveauFichier: PeriodeFichier = suivant.couche === 'dpe' ? 'dpe' : suivant.periode;
		if (nouveauFichier !== ancienFichier || !valeursActives) {
			void chargerDonnees(false);
		}
	}

	function choisirSurCarte(lieu: LieuTableau) {
		cibleEnAttente = null;
		lieuMemo = { code: lieu.code, niveau: lieu.niveau, nom: lieu.nom };
		const suivant: EtatCarte = { ...etat, lieu: lieu.code };
		etat = suivant;
		synchroniserAdresse('replace', suivant);
	}

	async function choisirDepuisTableau(ligne: LieuTableau) {
		cibleEnAttente = null;
		lieuMemo = { code: ligne.code, niveau: ligne.niveau, nom: ligne.nom };
		const suivant: EtatCarte = { ...etat, lieu: ligne.code };
		etat = suivant;
		synchroniserAdresse('replace', suivant);
		onglet = 'carte';
		await tick();
		controleCarte?.invaliderTaille();
		controleCarte?.cadrerLieu(ligne.entite);
		document.getElementById('carte-lieu-titre')?.focus();
	}

	async function choisirCommuneRecherche(commune: CommuneSearchResult) {
		cibleEnAttente = null;
		const niv: NiveauContour = commune.type_zone === 'arrondissement' ? 'arrondissement' : 'commune';
		lieuMemo = { code: commune.code_insee, niveau: niv, nom: commune.nom };
		const suivant: EtatCarte = { ...etat, lieu: commune.code_insee };
		etat = suivant;
		synchroniserAdresse('replace', suivant);
		onglet = 'carte';
		await tick();
		controleCarte?.invaliderTaille();
		// If contour already drawn, fit to it; otherwise centre at zoom 11 around its coordinates or wait for tile.
		const dansVue = lignesVue.find((l) => l.code === commune.code_insee);
		if (dansVue) {
			controleCarte?.cadrerLieu(dansVue.entite);
		} else if (typeof commune.lat === 'number' && typeof commune.lon === 'number') {
			controleCarte?.centrerSur(commune.lat, commune.lon, 11);
		}
		document.getElementById('carte-lieu-titre')?.focus();
	}

	async function choisirDepartementRecherche(dept: DepartementOption) {
		cibleEnAttente = null;
		lieuMemo = { code: dept.code, niveau: 'departement', nom: dept.nom };
		const suivant: EtatCarte = { ...etat, lieu: dept.code };
		etat = suivant;
		synchroniserAdresse('replace', suivant);
		onglet = 'carte';
		await tick();
		controleCarte?.invaliderTaille();
		const dansVue = lignesVue.find((l) => l.code === dept.code && l.niveau === 'departement');
		if (dansVue) {
			controleCarte?.cadrerLieu(dansVue.entite);
		} else {
			const terr = TERRITOIRES_CARTE.find((t) =>
				(dept.code === '971' && t.id === 'guadeloupe') ||
				(dept.code === '972' && t.id === 'martinique') ||
				(dept.code === '973' && t.id === 'guyane') ||
				(dept.code === '974' && t.id === 'reunion') ||
				(dept.code === '976' && t.id === 'mayotte')
			);
			if (terr) {
				controleCarte?.cadrerEmprise(terr.emprise);
			} else {
				cibleEnAttente = { code: dept.code, niveau: 'departement' };
				controleCarte?.cadrerEmprise(EMPRISE_METROPOLE);
			}
		}
		document.getElementById('carte-lieu-titre')?.focus();
	}

	function surVueChange(vue: VueCarte, niveau: NiveauAffichage, parcellesZoom: boolean, lignes: LieuTableau[]) {
		niveauActif = niveau;
		enZoomParcelles = parcellesZoom;
		lignesVue = lignes;
		if (cibleEnAttente) {
			const trouve = lignes.find((l) => l.code === cibleEnAttente!.code && l.niveau === cibleEnAttente!.niveau);
			if (trouve) {
				cibleEnAttente = null;
				controleCarte?.cadrerLieu(trouve.entite);
			}
		}
		if (!etat.vue || etat.vue.zoom !== vue.zoom || etat.vue.lat !== vue.lat || etat.vue.lon !== vue.lon) {
			const suivant = { ...etat, vue };
			etat = suivant;
			synchroniserAdresse('replace', suivant);
		}
	}

	function gererTouchesOnglets(event: KeyboardEvent) {
		const liste: Array<'carte' | 'tableau'> = ['carte', 'tableau'];
		const idx = liste.indexOf(onglet);
		let cible: 'carte' | 'tableau' | null = null;
		if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
			cible = liste[(idx + 1) % liste.length];
		} else if (event.key === 'Home') {
			cible = 'carte';
		} else if (event.key === 'End') {
			cible = 'tableau';
		}
		if (!cible) return;
		event.preventDefault();
		void activerOnglet(cible);
		document.getElementById(`onglet-${cible}`)?.focus();
	}

	async function activerOnglet(cible: 'carte' | 'tableau') {
		onglet = cible;
		if (cible === 'carte') {
			await tick();
			controleCarte?.invaliderTaille();
		}
	}

	function gererPopstate() {
		const { etat: lu } = lireEtatCarte(new URL(window.location.href));
		const fichierAvant = periodeFichierActive;
		etat = lu;
		const fichierApres: PeriodeFichier = lu.couche === 'dpe' ? 'dpe' : lu.periode;
		if (fichierApres !== fichierAvant || !valeursActives) {
			void chargerDonnees(false);
		}
		if (lu.vue) {
			controleCarte?.centrerSur(lu.vue.lat, lu.vue.lon, lu.vue.zoom);
		}
	}

	onMount(() => {
		origine = window.location.origin;
		const { etat: lu, modifie } = lireEtatCarte(new URL(window.location.href));
		etat = lu;
		hydrate = true;
		if (modifie) {
			replaceState(cheminEtat('/carte', lu), {});
		}
		window.addEventListener('popstate', gererPopstate);
		void chargerDonnees(false);
	});

	onDestroy(() => {
		lecteurActif?.abort();
		if (typeof window !== 'undefined') {
			window.removeEventListener('popstate', gererPopstate);
		}
	});
</script>

<MetaPartage titre={PAGE_TITRE} description={GABARITS['T-20']} chemin="/carte" />

<!-- Shared SVG patterns for map fills and legend swatches (must stay rendered without `display: none`). -->
<svg class="carte-motifs" aria-hidden="true" focusable="false">
	<defs>
		<pattern id="motif-insuffisant" patternUnits="userSpaceOnUse" width="8" height="8" patternTransform="rotate(45)">
			<rect width="8" height="8" fill="var(--color-carte-hachure-fond)" />
			<line x1="0" y1="0" x2="0" y2="8" stroke="var(--color-carte-hachure-trait)" stroke-width="2" />
		</pattern>
		<pattern id="motif-hors" patternUnits="userSpaceOnUse" width="10" height="10">
			<rect width="10" height="10" fill="var(--color-carte-hors-fond)" />
			<path d="M 10 0 L 0 0 0 10" fill="none" stroke="var(--color-carte-hors-trait)" stroke-width="1.5" />
		</pattern>
		<pattern id="motif-absent" patternUnits="userSpaceOnUse" width="6" height="6">
			<rect width="6" height="6" fill="var(--color-neutre-fond)" />
			<circle cx="3" cy="3" r="1.5" fill="var(--color-neutre)" />
		</pattern>
	</defs>
</svg>

<div class="carte-page gabarit" data-couche={etat.couche}>
	<FilAriane etapes={FIL_ARIANE} />

	<header class="carte-entete">
		<h1 class="carte-h1">{GABARITS['T-01']}</h1>
		<p class="fiche-sous">{siglesDeveloppes.get('chapo') ?? GABARITS['T-20']}</p>
	</header>

	<noscript>
		<div class="carte-sans-js">
			<p>{GABARITS['T-82']}</p>
			<p class="carte-sans-js-liens">
				<a class="bouton-secondaire" href="/departements">Départements</a>
				<a class="bouton-secondaire" href="/communes">Communes</a>
			</p>
		</div>
	</noscript>

	<div class="carte-grille">
		<div class="carte-colonne-filtres">
			<MapFilters
				{etat}
				{pointeur}
				disabled={!hydrate}
				textes={{
					t04: siglesDeveloppes.get('t04'),
					t26: siglesDeveloppes.get('t26'),
					t29Raison: siglesDeveloppes.get('t29r')
				}}
				onchanger={changerFiltres}
			/>
		</div>

		<div class="carte-colonne-contenu">
			<div class="carte-barre">
				<div class="carte-recherche">
					<CommuneSearch
						types={['commune']}
						sansDepartement
						inclureDepartements
						etiquette={GABARITS['T-34']}
						placeholder={GABARITS['T-34-v1']}
						disabled={!hydrate}
						onselect={(c) => void choisirCommuneRecherche(c)}
						onselectdepartement={(d) => void choisirDepartementRecherche(d)}
					/>
				</div>

				<div class="carte-onglets" role="tablist" aria-label={GABARITS['T-35-v3']}>
					<button
						id="onglet-carte"
						type="button"
						role="tab"
						class="onglet"
						aria-selected={onglet === 'carte'}
						aria-controls="panneau-onglet-carte"
						tabindex={onglet === 'carte' ? 0 : -1}
						disabled={!hydrate}
						onclick={() => void activerOnglet('carte')}
						onkeydown={gererTouchesOnglets}
					>
						{GABARITS['T-35']}
					</button>
					<button
						id="onglet-tableau"
						type="button"
						role="tab"
						class="onglet"
						aria-selected={onglet === 'tableau'}
						aria-controls="panneau-onglet-tableau"
						tabindex={onglet === 'tableau' ? 0 : -1}
						disabled={!hydrate}
						onclick={() => void activerOnglet('tableau')}
						onkeydown={gererTouchesOnglets}
					>
						{GABARITS['T-35-v1']}
					</button>
				</div>
			</div>

			<div
				id="panneau-onglet-carte"
				role="tabpanel"
				aria-labelledby="onglet-carte"
				hidden={onglet !== 'carte'}
			>
				<h2 class="carte-titre-vue">{titreCarteActif}</h2>

				<div class="carte-scene">
					<NationalMap
						couche={etat.couche}
						bien={etat.bien}
						seuil={etat.seuil}
						titreCarte={titreCarteActif}
						versionContours={pointeur?.version_contours ?? null}
						valeurs={valeursActives}
						{chargementValeurs}
						{panneValeurs}
						{limiteValeurs}
						vueInitiale={etat.vue}
						codeSelectionne={etat.lieu}
						onchoisir={choisirSurCarte}
						onchoisirparcelle={(p, ev) => {
							parcelleSelectionnee = p;
							etatVentesParcelle = ev;
						}}
						onvuechange={surVueChange}
						onrechargervaleurs={() => void chargerDonnees(true)}
						onversionperimee={() => void chargerDonnees(true)}
						ontuileechec={(echec) => (tuileContoursEnEchec = echec)}
						onprete={(api) => (controleCarte = api)}
						demarrer={hydrate}
					/>

					{#if hydrate && (comptesLegende !== null || panneValeurs)}
						<div class="carte-legende-boite legende-superposee">
							<MapLegend
								couche={etat.couche}
								niveau={niveauActif}
								seuil={etat.seuil}
								{periodePhrase}
								{pointeur}
								comptes={comptesLegende}
								panne={panneValeurs}
								textes={{
									t54: siglesDeveloppes.get('t54'),
									t50v2: siglesDeveloppes.get('t50v2'),
									volet: VOLET_CARTE_NATIONALE.map((e, i) => siglesDeveloppes.get(`volet-${i}`) ?? e.valeur)
								}}
							/>
						</div>
					{/if}
				</div>

				<nav class="carte-outre-mer" aria-label={GABARITS['T-49']}>
					<span class="outre-mer-label">{GABARITS['T-49']}</span>
					{#each TERRITOIRES_CARTE as t (t.id)}
						<button
							type="button"
							class="bouton-lien"
							disabled={!hydrate}
							onclick={() => {
								cibleEnAttente = null;
								controleCarte?.cadrerEmprise(t.emprise);
							}}
						>
							{GABARITS[t.cle]}
						</button>
					{/each}
				</nav>
			</div>

			<div
				id="panneau-onglet-tableau"
				role="tabpanel"
				aria-labelledby="onglet-tableau"
				hidden={onglet !== 'tableau'}
			>
				<PlaceTable
					lignes={lignesVue}
					couche={etat.couche}
					bien={etat.bien}
					seuil={etat.seuil}
					titreCarte={titreCarteActif}
					{pointeur}
					valeurs={valeursActives}
					chargement={chargementValeurs}
					panne={panneValeurs}
					tuileEnEchec={tuileContoursEnEchec}
					onchoisir={(l) => void choisirDepuisTableau(l)}
					onrechargerValeurs={() => void chargerDonnees(true)}
					onrechargerContours={() => controleCarte?.rechargerContours()}
				/>
			</div>

			<PlacePanel
				lieu={lieuSelectionne}
				couche={etat.couche}
				bien={etat.bien}
				seuil={etat.seuil}
				{periodePhrase}
				{pointeur}
				panne={panneValeurs}
				parcelle={parcelleSelectionnee}
				{etatVentesParcelle}
				{enZoomParcelles}
			/>

			<ShareLink url={urlPartage} />
		</div>
	</div>
</div>

<style>
	.carte-motifs {
		position: absolute;
		width: 0;
		height: 0;
		overflow: hidden;
		pointer-events: none;
	}

	.carte-page {
		padding-block: var(--s6) var(--s8);
		color: var(--color-ink);
	}

	.carte-entete {
		margin-bottom: var(--s5);
	}

	.carte-h1 {
		margin: 0;
		font-size: 44px;
		line-height: 1.12;
	}

	.fiche-sous {
		max-width: var(--mesure);
		margin: var(--s3) 0 0;
		color: var(--color-muted);
		font-size: 16px;
		line-height: 1.5;
	}

	.carte-sans-js {
		padding: var(--s4);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-panneau);
		background: var(--color-panneau);
	}

	.carte-sans-js p {
		max-width: var(--mesure);
		margin: 0;
		font-size: 16px;
		line-height: 1.5;
	}

	.carte-sans-js-liens {
		display: flex;
		flex-wrap: wrap;
		gap: var(--s2);
		margin-top: var(--s3) !important;
	}

	.carte-grille {
		display: grid;
		grid-template-columns: 288px minmax(0, 1fr);
		gap: var(--s5);
		align-items: start;
	}

	.carte-colonne-filtres,
	.carte-colonne-contenu {
		min-width: 0;
	}

	.carte-colonne-contenu {
		display: flex;
		flex-direction: column;
		gap: var(--s5);
	}

	.carte-barre {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--s2) var(--s4);
	}

	.carte-recherche {
		flex: 1 1 240px;
		min-width: 0;
	}

	.carte-onglets {
		display: inline-flex;
		gap: var(--s1);
		padding: var(--s1);
		border-radius: var(--radius-control);
		background: var(--color-soft);
	}

	.onglet {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		box-sizing: border-box;
		min-height: 44px;
		padding: 0 var(--s4);
		border: 1px solid transparent;
		border-radius: var(--radius-control);
		background: transparent;
		color: var(--color-ink);
		font-family: inherit;
		font-size: 16px;
		font-weight: 400;
		cursor: pointer;
	}

	.onglet[aria-selected='true'] {
		border-color: var(--color-line);
		background: var(--color-panneau);
		font-weight: 600;
	}

	.carte-titre-vue {
		margin: 0 0 var(--s3);
		color: var(--color-ink);
		font-size: 22px;
		line-height: 1.2;
	}

	.carte-scene {
		position: relative;
	}

	.carte-legende-boite {
		margin-top: var(--s3);
		padding: var(--s3);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-tuile);
		background: var(--color-panneau);
	}

	@media (min-width: 1181px) {
		.carte-legende-boite.legende-superposee {
			position: absolute;
			left: var(--s2);
			bottom: calc(var(--s2) + 28px);
			z-index: 4;
			max-width: 320px;
			max-height: calc(100% - 116px);
			margin-top: 0;
			overflow-y: auto;
		}
	}

	.carte-outre-mer {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--s1) var(--s4);
		margin-top: var(--s3);
		font-size: 14px;
	}

	.outre-mer-label {
		color: var(--color-muted);
		font-weight: 600;
	}

	@media (scripting: none) {
		.carte-grille {
			display: none;
		}
	}

	@media (max-width: 1080px) {
		.carte-grille {
			grid-template-columns: minmax(0, 1fr);
		}
	}

	@media (max-width: 720px) {
		.carte-page {
			padding-block: var(--s5) var(--s7);
		}

		.carte-h1 {
			font-size: 32px;
		}

		.carte-colonne-contenu {
			gap: var(--s4);
		}
	}

	@media print {
		.carte-page {
			padding: 0;
		}

		.carte-colonne-filtres,
		.carte-barre,
		.carte-outre-mer {
			display: none;
		}

		.carte-grille {
			grid-template-columns: minmax(0, 1fr);
		}

		.carte-legende-boite.legende-superposee {
			position: static;
			max-width: none;
			max-height: none;
			margin-top: var(--s3);
		}
	}
</style>
