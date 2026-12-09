<script lang="ts">
	// Interactive national map component (04.11 UI-SPEC §§ 2.3, 2.4, 3; D-22 SVG rendering).
	//
	// Zooms 5–9: departments. Zooms 10–13: communes and arrondissements with department boundaries
	// drawn over them. Zooms 14–15: reuse zoom-13 contour tiles (`maxNativeZoom: 13`). Zooms 16–19:
	// parcels and sold marks from 4.10 (`coucheParcelles`, `grilleDeTuiles`, `lireTuileParcelles`) over
	// desaturated Plan IGN ground, commune outlines without fill, and no sales fetch (`V-RELAIS` out of V1).
	//
	// Outlines and values stay decoupled (`D-08`): changing dwelling type, DVF layer or threshold
	// re-styles existing SVG paths and circles in place with zero tile reload.
	import { onDestroy, onMount, untrack } from 'svelte';
	import type { CircleMarker, LatLngBounds, Map as CarteLeaflet, Path, Polygon } from 'leaflet';
	import {
		NATIONALE_ZOOM_MAX,
		NATIONALE_ZOOM_MIN,
		lireTuileContours,
		valeurPourContour,
		type EntiteContour,
		type NiveauContour,
		type TuileContours,
		type ValeursCarteNationale
	} from '#lib/api/carte-nationale.ts';
	import {
		FOND_ZOOM_MIN,
		GABARIT_FOND,
		ZOOM_MAX as PARCELLES_ZOOM_MAX,
		ZOOM_MIN as PARCELLES_ZOOM_MIN,
		lireTuileParcelles,
		type EtatVentesCarte,
		type ParcelleCarte,
		type TuileParcelles
	} from '#lib/api/carte-parcelles.ts';
	import { chargerLeaflet, type Leaflet } from '#lib/components/adresse/carte/chargeur-carte.ts';
	import CarteCadre from '#lib/components/carte/CarteCadre.svelte';
	import { coucheParcelles } from '#lib/components/carte/couche-parcelles.ts';
	import {
		coucheFond,
		creerVolets,
		optionsCarte,
		sommetsDe,
		suivreZoomVise,
		tracerAvecLisere
	} from '#lib/components/carte/fabrique-carte.ts';
	import { grilleDeTuiles, type Grille } from '#lib/components/carte/grille-tuiles.ts';
	import ZoomControls from '#lib/components/carte/ZoomControls.svelte';
	import {
		EMPRISE_METROPOLE,
		GABARITS,
		rayonCercleVentes,
		remplirGabarit,
		type CoucheCarte,
		type TypeBienCarte
	} from '#lib/data/carte-nationale.ts';
	import {
		classeCssLieu,
		contourDansLaVue,
		resoudreEtatLieu,
		type LieuTableau,
		type NiveauAffichage
	} from '#lib/data/carte-vue.ts';
	import type { SeuilVentes, VueCarte } from '#lib/data/etat-carte.ts';
	import { messageLimite } from '#lib/data/panne.ts';

	interface DessinContour {
		cle: string;
		entite: EntiteContour;
		trace: Polygon;
		tuiles: Set<string>;
		cercle: CircleMarker | null;
	}

	interface Props {
		couche: CoucheCarte;
		bien: TypeBienCarte;
		seuil: SeuilVentes;
		titreCarte: string;
		versionContours: string | null;
		valeurs: ValeursCarteNationale | null;
		chargementValeurs: boolean;
		panneValeurs: boolean;
		limiteValeurs: number | null | undefined;
		vueInitiale: VueCarte | null;
		codeSelectionne: string | null;
		onchoisir: (lieu: LieuTableau) => void;
		onchoisirparcelle: (parcelle: ParcelleCarte, etatVentes: EtatVentesCarte | null) => void;
		onvuechange: (vue: VueCarte, niveau: NiveauAffichage, enZoomParcelles: boolean, lignes: LieuTableau[]) => void;
		onrechargervaleurs: () => void;
		onversionperimee: () => void;
		ontuileechec?: (enEchec: boolean) => void;
		/** Called once the map controls API is ready (avoids `bind:this` on route pages). */
		onprete?: (api: {
			centrerSur: (lat: number, lon: number, zoomCible: number) => void;
			cadrerEmprise: (emprise: readonly [[number, number], [number, number]]) => void;
			cadrerLieu: (entite: EntiteContour) => void;
			rechargerContours: () => void;
			invaliderTaille: () => void;
		}) => void;
		/** Wait before mounting Leaflet until the parent has parsed initial URL/hash state. */
		demarrer?: boolean;
		/** Optional injected Leaflet loader (tests). */
		charger?: () => Promise<Leaflet>;
	}

	let {
		couche,
		bien,
		seuil,
		titreCarte,
		versionContours,
		valeurs,
		chargementValeurs,
		panneValeurs,
		limiteValeurs,
		vueInitiale,
		codeSelectionne,
		onchoisir,
		onchoisirparcelle,
		onvuechange,
		onrechargervaleurs,
		onversionperimee,
		ontuileechec,
		onprete,
		demarrer = true,
		charger = chargerLeaflet
	}: Props = $props();

	let conteneur = $state<HTMLDivElement>();
	let phase = $state<'chargement' | 'prete' | 'module'>('chargement');
	let zoom = $state(untrack(() => vueInitiale?.zoom ?? 6));
	let reduit = $state(false);
	let contoursEnEchec = $state.raw<ReadonlySet<string>>(new Set());
	let parcellesEnEchec = $state.raw<ReadonlySet<string>>(new Set());
	let fondsEnEchec = $state.raw<ReadonlySet<string>>(new Set());
	let limiteLocale = $state<number | null | undefined>(undefined);
	let annonceSelection = $state('');
	let annonceNiveau = $state('');

	let leafletRef: Leaflet | null = null;
	let carte: CarteLeaflet | null = null;
	let grilleContours: Grille | null = null;
	let grilleParcelles: Grille | null = null;
	let versionActive: string | null = null;
	let abandon = new AbortController();
	let niveauPrecedent: 'departements' | 'communes' | 'parcelles' | null = null;
	let parcelleSelectionnee = $state.raw<ParcelleCarte | null>(null);
	let dernierEtatVentesParcelle = $state.raw<EtatVentesCarte | null>(null);

	const dessinees = new Map<string, DessinContour>();
	const parTuile = new Map<string, string[]>();
	let tracesSurcouche: Polygon[] = [];
	let renduAplat: ReturnType<Leaflet['svg']> | null = null;
	let renduLimites: ReturnType<Leaflet['svg']> | null = null;
	let renduCercles: ReturnType<Leaflet['svg']> | null = null;
	let renduSurcouche: ReturnType<Leaflet['svg']> | null = null;
	let groupeSurcouche: ReturnType<Leaflet['layerGroup']> | null = null;
	let coucheParcellesApi: ReturnType<typeof coucheParcelles> | null = null;

	const avecAjout = (reg: ReadonlySet<string>, cle: string) => (reg.has(cle) ? reg : new Set([...reg, cle]));
	const sansCle = (reg: ReadonlySet<string>, cle: string) => {
		if (!reg.has(cle)) return reg;
		const copie = new Set(reg);
		copie.delete(cle);
		return copie;
	};

	const niveauAffichage = $derived<NiveauAffichage>(zoom <= 9 ? 'departement' : 'commune');
	const enZoomParcelles = $derived(zoom >= PARCELLES_ZOOM_MIN);

	const pastilleNiveau = $derived.by(() => {
		if (zoom <= 9) return GABARITS['T-47'];
		if (zoom <= 13) return GABARITS['T-47-v1'];
		if (zoom <= 15) return GABARITS['T-47-v2'];
		return GABARITS['T-47-v3'];
	});

	const nomAccessible = $derived(remplirGabarit('T-38', { titre: titreCarte }));

	const limiteEffective = $derived(limiteValeurs !== undefined ? limiteValeurs : limiteLocale);
	const tuilesEnEchec = $derived(contoursEnEchec.size > 0 || parcellesEnEchec.size > 0);

	$effect(() => {
		ontuileechec?.(tuilesEnEchec);
	});

	const ligneVoulue = $derived.by(() => {
		if (limiteEffective !== undefined) return messageLimite(limiteEffective);
		if (contoursEnEchec.size > 0) return GABARITS['T-43'];
		if (chargementValeurs && !panneValeurs) return GABARITS['T-40'];
		return annonceSelection || annonceNiveau;
	});

	// Throttle live status updates to at most once per second.
	let ligneEtat = $state('');
	let dernierChangement = -Infinity;
	let attenteLigne: ReturnType<typeof setTimeout> | undefined;
	$effect(() => {
		const voulue = ligneVoulue;
		clearTimeout(attenteLigne);
		if (voulue === untrack(() => ligneEtat)) return;
		const dire = () => {
			ligneEtat = voulue;
			dernierChangement = performance.now();
		};
		const reste = dernierChangement + 1000 - performance.now();
		if (reste <= 0) dire();
		else attenteLigne = setTimeout(dire, reste);
	});

	const cleEntite = (niveau: NiveauContour, code: string) => `${niveau}:${code}`;

	const ALL_STATUS_CLASSES = [
		'lieu-classe-1',
		'lieu-classe-2',
		'lieu-classe-3',
		'lieu-classe-4',
		'lieu-classe-5',
		'lieu-classe-6',
		'lieu-classe-7',
		'lieu-ventes',
		'lieu-insuffisant',
		'lieu-zero',
		'lieu-hors',
		'lieu-absent',
		'lieu-attente',
		'lieu-panne',
		'limite-departement',
		'limite-commune-parcelles'
	];

	function classePourEntite(entite: EntiteContour, z: number): string {
		const niv = entite.properties.niveau;
		if (z >= PARCELLES_ZOOM_MIN) {
			return niv === 'departement' ? 'limite-departement' : 'limite-commune-parcelles';
		}
		if (z >= 10 && niv === 'departement') {
			return 'limite-departement';
		}
		if (panneValeurs) return 'lieu-panne';
		if (chargementValeurs || !valeurs) return 'lieu-attente';
		const ligne = valeurPourContour(valeurs, niv, entite.properties.code);
		const etatEff = resoudreEtatLieu(ligne, couche, bien, seuil);
		return classeCssLieu(etatEff, couche);
	}

	function appliquerClasseTrace(trace: Polygon, classe: string) {
		const el = (trace as unknown as Path).getElement?.();
		if (el) {
			for (const c of ALL_STATUS_CLASSES) el.classList.remove(c);
			el.classList.add('lieu', classe);
		}
		trace.options.className = `lieu ${classe}`;
	}

	function nettoyerCercles() {
		for (const d of dessinees.values()) {
			d.cercle?.remove();
			d.cercle = null;
		}
	}

	function repeindreCarte() {
		if (!carte || !leafletRef) return;
		const L = leafletRef;
		const z = zoom;

		for (const d of dessinees.values()) {
			appliquerClasseTrace(d.trace, classePourEntite(d.entite, z));
		}

		nettoyerCercles();
		if (couche === 'ventes' && !panneValeurs && !chargementValeurs && valeurs && z < PARCELLES_ZOOM_MIN && renduCercles) {
			const c = carte;
			const aTracer: Array<{ d: DessinContour; n: number; rayon: number }> = [];
			for (const d of dessinees.values()) {
				const niv = d.entite.properties.niveau;
				if ((z <= 9 && niv !== 'departement') || (z >= 10 && niv === 'departement')) continue;
				const ligne = valeurPourContour(valeurs, niv, d.entite.properties.code);
				const eff = resoudreEtatLieu(ligne, 'ventes', bien, seuil);
				if (eff.kind === 'valeur' && eff.n > 0) {
					aTracer.push({ d, n: eff.n, rayon: rayonCercleVentes(eff.n, niv) });
				}
			}
			// Largest circles drawn first so smaller ones remain visible above them.
			aTracer.sort((a, b) => b.n - a.n);
			for (const item of aTracer) {
				const [lon, lat] = item.d.entite.properties.point;
				item.d.cercle = L.circleMarker([lat, lon], {
					renderer: renduCercles,
					pane: 'cercles',
					interactive: false,
					radius: item.rayon,
					className: 'cercle-ventes'
				}).addTo(c);
			}
		}

		dessinerSurcouche();
		emettreVue();
	}

	function dessinerSurcouche() {
		if (!carte || !leafletRef || !groupeSurcouche || !renduSurcouche) return;
		groupeSurcouche.clearLayers();
		tracesSurcouche = [];

		if (zoom >= PARCELLES_ZOOM_MIN && parcelleSelectionnee) {
			tracesSurcouche = tracerAvecLisere(leafletRef, groupeSurcouche, parcelleSelectionnee.geometry, {
				renderer: renduSurcouche,
				pane: 'surcouche',
				classes: 'parcel-selected',
				lisere: 'parcel-casing-selected'
			});
			return;
		}

		if (!codeSelectionne) return;
		const nivAttendu: NiveauContour | null = zoom <= 9 ? 'departement' : null;
		let cible: DessinContour | undefined;
		if (nivAttendu) {
			cible = dessinees.get(cleEntite(nivAttendu, codeSelectionne));
		} else {
			cible =
				dessinees.get(cleEntite('commune', codeSelectionne)) ??
				dessinees.get(cleEntite('arrondissement', codeSelectionne));
		}
		if (cible) {
			tracesSurcouche = tracerAvecLisere(leafletRef, groupeSurcouche, cible.entite.geometry, {
				renderer: renduSurcouche,
				pane: 'surcouche',
				classes: 'lieu-choisi',
				lisere: 'lieu-choisi-lisere'
			});
		}
	}

	function construireLieuTableau(entite: EntiteContour): LieuTableau {
		const ligneVal = valeurs ? valeurPourContour(valeurs, entite.properties.niveau, entite.properties.code) : null;
		return {
			code: entite.properties.code,
			niveau: entite.properties.niveau,
			nom: entite.properties.nom ?? entite.properties.code,
			etatEffectif: resoudreEtatLieu(ligneVal, couche, bien, seuil),
			nRattaches: ligneVal?.n_rattaches ?? null,
			entite
		};
	}

	function emettreVue() {
		if (!carte) return;
		const b = carte.getBounds();
		const c = carte.getCenter();
		const z = carte.getZoom();
		const emprise = { ouest: b.getWest(), sud: b.getSouth(), est: b.getEast(), nord: b.getNorth() };
		const estDep = z <= 9;
		const lignes: LieuTableau[] = [];
		for (const d of dessinees.values()) {
			const niv = d.entite.properties.niveau;
			if (estDep ? niv !== 'departement' : niv === 'departement') continue;
			if (!contourDansLaVue(d.entite, emprise)) continue;
			lignes.push(construireLieuTableau(d.entite));
		}
		onvuechange(
			{ zoom: z, lat: Math.round(c.lat * 1000) / 1000, lon: Math.round(c.lng * 1000) / 1000 },
			estDep ? 'departement' : 'commune',
			z >= PARCELLES_ZOOM_MIN,
			lignes
		);
	}

	function verserTuileContours(cle: string, donnees: TuileContours) {
		if (!carte || !leafletRef || !renduAplat || !renduLimites) return;
		const L = leafletRef;
		const z = zoom;
		const cles: string[] = [];
		for (const f of donnees.collection.features) {
			const k = cleEntite(f.properties.niveau, f.properties.code);
			cles.push(k);
			const connue = dessinees.get(k);
			if (connue) {
				connue.tuiles.add(cle);
				continue;
			}
			const estLimiteDep = z >= 10 && f.properties.niveau === 'departement';
			const volet = estLimiteDep ? 'limites' : 'aplat';
			const renderer = estLimiteDep ? renduLimites : renduAplat;
			const classe = classePourEntite(f, z);
			const trace = L.polygon(sommetsDe(L, f.geometry), {
				renderer,
				pane: volet,
				interactive: !estLimiteDep && z < PARCELLES_ZOOM_MIN,
				className: `lieu ${classe}`
			});
			trace.on('click', (ev) => {
				if (zoom >= PARCELLES_ZOOM_MIN) return;
				if (zoom >= 10 && f.properties.niveau === 'departement') return;
				L.DomEvent.stopPropagation(ev);
				annonceSelection = remplirGabarit('T-68', { nom: f.properties.nom ?? f.properties.code });
				onchoisir(construireLieuTableau(f));
			});
			trace.addTo(carte);
			(trace as unknown as Path).getElement?.()?.setAttribute('data-code', f.properties.code);
			dessinees.set(k, { cle: k, entite: f, trace, tuiles: new Set([cle]), cercle: null });
		}
		parTuile.set(cle, cles);
		repeindreCarte();
	}

	function retirerTuileContours(cle: string) {
		for (const k of parTuile.get(cle) ?? []) {
			const connue = dessinees.get(k);
			if (!connue) continue;
			connue.tuiles.delete(cle);
			if (connue.tuiles.size > 0) continue;
			connue.trace.remove();
			connue.cercle?.remove();
			dessinees.delete(k);
		}
		parTuile.delete(cle);
		emettreVue();
	}

	function viderContours() {
		for (const d of dessinees.values()) {
			d.trace.remove();
			d.cercle?.remove();
		}
		dessinees.clear();
		parTuile.clear();
	}

	function monterGrilleContours(L: Leaflet, c: CarteLeaflet, version: string) {
		if (grilleContours) {
			c.removeLayer(grilleContours.couche);
			viderContours();
		}
		versionActive = version;
		grilleContours = grilleDeTuiles<TuileContours>(
			L,
			{ minZoom: NATIONALE_ZOOM_MIN, maxZoom: PARCELLES_ZOOM_MAX, maxNativeZoom: NATIONALE_ZOOM_MAX, updateWhenIdle: true, pane: 'tuilesContours' },
			{
				lire: async (coords, signal) => {
					const dec = Math.max(0, coords.z - NATIONALE_ZOOM_MAX);
					const zRequete = Math.min(coords.z, NATIONALE_ZOOM_MAX);
					const res = await lireTuileContours(version, zRequete, coords.x >> dec, coords.y >> dec, { signal });
					if (res.kind === 'perimee') {
						onversionperimee();
						return { kind: 'panne' };
					}
					if (res.kind === 'ok') return { kind: 'ok', donnees: res.donnees };
					if (res.kind === 'limite') return { kind: 'limite', retryAfter: res.retryAfter };
					return { kind: 'panne' };
				},
				signal: abandon.signal,
				verser: (cle, donnees) => {
					limiteLocale = undefined;
					verserTuileContours(cle, donnees);
				},
				retirer: retirerTuileContours,
				suivreEchec: (cle, enEchec) => {
					contoursEnEchec = enEchec ? avecAjout(contoursEnEchec, cle) : sansCle(contoursEnEchec, cle);
				},
				surLimite: (delai) => (limiteLocale = delai)
			}
		);
		grilleContours.couche.addTo(c);
	}

	async function monterCarte() {
		if (!conteneur) return;
		phase = 'chargement';
		let L: Leaflet;
		try {
			L = await charger();
		} catch {
			phase = 'module';
			return;
		}
		if (abandon.signal.aborted || !conteneur) return;
		leafletRef = L;

		const c = L.map(
			conteneur,
			optionsCarte(reduit, {
				center: vueInitiale ? [vueInitiale.lat, vueInitiale.lon] : [46.6, 2.4],
				zoom: vueInitiale?.zoom ?? 6,
				minZoom: NATIONALE_ZOOM_MIN,
				maxZoom: PARCELLES_ZOOM_MAX
			})
		);

		if (!vueInitiale) {
			c.fitBounds(EMPRISE_METROPOLE as unknown as LatLngBounds, { animate: false });
		}
		zoom = c.getZoom();

		creerVolets(c, [
			['aplat', '405'],
			['tuilesContours', '406'],
			['limites', '408'],
			['cercles', '410'],
			['parcelles', '412'],
			['pastilles', '415'],
			['surcouche', '420']
		]);

		renduAplat = L.svg({ pane: 'aplat' });
		renduLimites = L.svg({ pane: 'limites' });
		renduCercles = L.svg({ pane: 'cercles' });
		renduSurcouche = L.svg({ pane: 'surcouche' });
		groupeSurcouche = L.layerGroup().addTo(c);

		const fond = coucheFond(L, GABARIT_FOND, { minZoom: FOND_ZOOM_MIN, maxZoom: PARCELLES_ZOOM_MAX }, (cle, enEchec) => {
			fondsEnEchec = enEchec ? avecAjout(fondsEnEchec, cle) : sansCle(fondsEnEchec, cle);
		});
		fond.addTo(c);

		// Parcels layer for zooms 16–19 (4.10 reuse, no sales request).
		coucheParcellesApi = coucheParcelles(L, c, {
			volet: 'parcelles',
			voletMarques: 'pastilles',
			choisir: (p) => {
				parcelleSelectionnee = p;
				dessinerSurcouche();
				onchoisirparcelle(p, dernierEtatVentesParcelle);
			}
		});

		grilleParcelles = grilleDeTuiles<TuileParcelles>(
			L,
			{ minZoom: PARCELLES_ZOOM_MIN, maxZoom: PARCELLES_ZOOM_MAX, updateWhenIdle: true, className: 'couche-parcelles' },
			{
				lire: (coords, signal) => lireTuileParcelles(coords.z, coords.x, coords.y, { signal }),
				signal: abandon.signal,
				verser: (cle, donnees) => {
					limiteLocale = undefined;
					dernierEtatVentesParcelle = donnees.ventes;
					coucheParcellesApi?.verser(cle, donnees.collection.features, donnees.ventes.etat === 'value');
				},
				retirer: (cle) => {
					parcellesEnEchec = sansCle(parcellesEnEchec, cle);
					coucheParcellesApi?.retirer(cle);
				},
				suivreEchec: (cle, enEchec) => {
					parcellesEnEchec = enEchec ? avecAjout(parcellesEnEchec, cle) : sansCle(parcellesEnEchec, cle);
				},
				surLimite: (delai) => (limiteLocale = delai)
			}
		);
		grilleParcelles.couche.addTo(c);

		const majNiveauAnnonce = (z: number) => {
			const niv: 'departements' | 'communes' | 'parcelles' =
				z <= 9 ? 'departements' : z >= PARCELLES_ZOOM_MIN ? 'parcelles' : 'communes';
			if (niveauPrecedent !== null && niveauPrecedent !== niv) {
				annonceNiveau =
					niv === 'departements'
						? GABARITS['T-48']
						: niv === 'communes'
							? GABARITS['T-48-v1']
							: GABARITS['T-48-v2'];
			}
			niveauPrecedent = niv;
		};
		majNiveauAnnonce(c.getZoom());

		zoomerCmd = suivreZoomVise(c, conteneur, {
			surCible: (z) => (zoom = z),
			surZoom: (atteint) => {
				zoom = atteint;
				coucheParcellesApi?.suivreZoom(atteint);
				majNiveauAnnonce(atteint);
				repeindreCarte();
			}
		});

		c.on('movestart', () => {
			annonceSelection = '';
		});
		c.on('moveend', () => {
			zoom = c.getZoom();
			majNiveauAnnonce(zoom);
			repeindreCarte();
		});

		if (versionContours) {
			monterGrilleContours(L, c, versionContours);
		}

		carte = c;
		phase = 'prete';
		onprete?.({ centrerSur, cadrerEmprise, cadrerLieu, rechargerContours, invaliderTaille });
		emettreVue();
	}

	let zoomerCmd: ((pas: 1 | -1) => void) | null = null;

	export function centrerSur(lat: number, lon: number, zoomCible: number) {
		if (!carte) return;
		carte.setView([lat, lon], zoomCible, { animate: !reduit });
	}

	export function cadrerEmprise(emprise: readonly [[number, number], [number, number]]) {
		if (!carte) return;
		carte.fitBounds(emprise as unknown as LatLngBounds, { animate: !reduit });
	}

	export function cadrerLieu(entite: EntiteContour) {
		if (!carte || !leafletRef) return;
		const maxZ = entite.properties.niveau === 'departement' ? 9 : 11;
		const coucheGeo = leafletRef.polygon(sommetsDe(leafletRef, entite.geometry));
		const bornes = coucheGeo.getBounds();
		if (bornes.isValid()) {
			carte.fitBounds(bornes, { maxZoom: maxZ, animate: !reduit });
		} else {
			const [lon, lat] = entite.properties.point;
			carte.setView([lat, lon], maxZ, { animate: !reduit });
		}
	}

	export function rechargerContours() {
		for (const cle of contoursEnEchec) grilleContours?.relire(cle);
		for (const cle of parcellesEnEchec) grilleParcelles?.relire(cle);
	}

	export function invaliderTaille() {
		carte?.invalidateSize();
	}

	$effect(() => {
		// Re-run whenever values, filters, outage state or selection change without reloading tiles.
		void valeurs;
		void couche;
		void bien;
		void seuil;
		void chargementValeurs;
		void panneValeurs;
		void codeSelectionne;
		if (phase === 'prete') {
			repeindreCarte();
		}
	});

	$effect(() => {
		const ver = versionContours;
		if (phase === 'prete' && carte && leafletRef && ver && ver !== versionActive) {
			monterGrilleContours(leafletRef, carte, ver);
		}
	});

	let monte = $state(false);
	let carteDemarree = false;

	$effect(() => {
		if (monte && demarrer && !carteDemarree) {
			carteDemarree = true;
			zoom = vueInitiale?.zoom ?? 6;
			void monterCarte();
		}
	});

	onMount(() => {
		reduit = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true;
		monte = true;
	});

	onDestroy(() => {
		clearTimeout(attenteLigne);
		abandon.abort();
		carte?.remove();
		carte = null;
	});
</script>

<div class="carte-zone" data-niveau={niveauAffichage}>
	<CarteCadre nom={nomAccessible} description={GABARITS['T-38-v1']} bind:vue={conteneur}>
		{#if phase === 'chargement'}
			<p class="carte-etat-centre" role="status">{GABARITS['T-39']}</p>
		{:else if phase === 'module'}
			<div class="carte-etat-centre">
				<p>{GABARITS['T-41']}</p>
				<button type="button" class="bouton-secondaire" onclick={() => void monterCarte()}>
					{GABARITS['T-42']}
				</button>
			</div>
		{:else if panneValeurs}
			<div class="carte-panne-boite" role="alert">
				<p>{GABARITS['T-15']}</p>
				<button type="button" class="bouton-secondaire" onclick={onrechargervaleurs}>
					{GABARITS['T-45']}
				</button>
			</div>
		{/if}

		{#if phase === 'prete'}
			<ZoomControls
				zoom={zoom}
				min={NATIONALE_ZOOM_MIN}
				max={PARCELLES_ZOOM_MAX}
				nomPlus={GABARITS['T-46']}
				nomMoins={GABARITS['T-46-v1']}
				onzoom={(pas) => zoomerCmd?.(pas)}
			/>
			<span class="carte-pastille" aria-hidden="true">{pastilleNiveau}</span>
		{/if}
	</CarteCadre>

	<div class="carte-statut-ligne" aria-live="polite" role="status">
		{#if ligneEtat}
			<span>{ligneEtat}</span>
		{/if}
		{#if tuilesEnEchec}
			<button type="button" class="bouton-lien" onclick={rechargerContours}>
				{GABARITS['T-44']}
			</button>
		{/if}
		{#if fondsEnEchec.size > 0 && enZoomParcelles}
			<span class="carte-fond-avert">{GABARITS['T-43']}</span>
		{/if}
	</div>
</div>

<style>
	.carte-zone {
		position: relative;
		min-width: 0;
	}

	.carte-zone :global(.carte-cadre) {
		height: clamp(380px, 68dvh, 620px);
		overflow: hidden;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-tuile);
		forced-color-adjust: none;
	}

	@media (max-width: 1080px) {
		.carte-zone :global(.carte-cadre) {
			height: clamp(320px, 60dvh, 560px);
		}
	}

	@media (max-width: 720px) {
		.carte-zone :global(.carte-cadre) {
			height: clamp(240px, 55dvh, 440px);
		}
	}

	.carte-etat-centre {
		position: absolute;
		inset: 0;
		z-index: 2;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: var(--s3);
		margin: 0;
		padding: var(--s4);
		text-align: center;
		color: var(--color-ink);
		font-size: 16px;
		line-height: 1.5;
	}

	.carte-etat-centre p {
		max-width: var(--mesure);
		margin: 0;
	}

	.carte-panne-boite {
		position: absolute;
		top: 50%;
		left: 50%;
		z-index: 3;
		transform: translate(-50%, -50%);
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--s3);
		max-width: var(--mesure);
		padding: var(--s4);
		border: 1px solid var(--color-danger);
		border-radius: var(--radius-tuile);
		background: var(--color-panne-fond);
		color: var(--color-ink);
		font-size: 16px;
		line-height: 1.5;
		text-align: center;
	}

	.carte-panne-boite p {
		margin: 0;
	}

	.carte-pastille {
		position: absolute;
		right: var(--s2);
		bottom: var(--s2);
		z-index: 2;
		padding: var(--s1) var(--s2);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-badge);
		background: var(--color-paper);
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.2;
		pointer-events: none;
	}

	.carte-statut-ligne {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--s2);
		min-height: 1.4em;
		margin-top: var(--s2);
		color: var(--color-muted);
		font-size: 14px;
		line-height: 1.4;
	}

	/* SVG paths styled exclusively from contract tokens (D-13). */
	.carte-zone :global(.lieu) {
		stroke: var(--color-paper);
		stroke-opacity: 1;
		stroke-width: 1px;
		fill-opacity: 1;
		cursor: pointer;
	}

	.carte-zone[data-niveau='commune'] :global(.lieu) {
		stroke-width: 0.5px;
	}

	.carte-zone :global(.lieu-classe-1) { fill: var(--color-carte-prix-1); }
	.carte-zone :global(.lieu-classe-2) { fill: var(--color-carte-prix-2); }
	.carte-zone :global(.lieu-classe-3) { fill: var(--color-carte-prix-3); }
	.carte-zone :global(.lieu-classe-4) { fill: var(--color-carte-prix-4); }
	.carte-zone :global(.lieu-classe-5) { fill: var(--color-carte-prix-5); }
	.carte-zone :global(.lieu-classe-6) { fill: var(--color-carte-prix-6); }
	.carte-zone :global(.lieu-classe-7) { fill: var(--color-carte-prix-7); }

	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-1) { fill: var(--color-carte-dpe-1); }
	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-2) { fill: var(--color-carte-dpe-2); }
	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-3) { fill: var(--color-carte-dpe-3); }
	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-4) { fill: var(--color-carte-dpe-4); }
	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-5) { fill: var(--color-carte-dpe-5); }
	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-6) { fill: var(--color-carte-dpe-6); }
	:global([data-couche='dpe']) .carte-zone :global(.lieu-classe-7) { fill: var(--color-carte-dpe-7); }

	.carte-zone :global(.lieu-ventes),
	.carte-zone :global(.lieu-zero) {
		fill: var(--color-paper);
	}

	.carte-zone :global(.lieu-insuffisant) { fill: url(#motif-insuffisant); }
	.carte-zone :global(.lieu-hors) { fill: url(#motif-hors); }
	.carte-zone :global(.lieu-absent) { fill: url(#motif-absent); }

	/* Loading and outage NEVER paint white (white means zero). */
	.carte-zone :global(.lieu-attente),
	.carte-zone :global(.lieu-panne) {
		fill: none;
		stroke: var(--color-line-strong);
		stroke-width: 1px;
	}

	.carte-zone :global(.limite-departement) {
		fill: none;
		stroke: var(--color-paper);
		stroke-width: 1.5px;
		pointer-events: none;
		cursor: default;
	}

	.carte-zone :global(.limite-commune-parcelles) {
		fill: none;
		stroke: var(--color-neutre);
		stroke-width: 1.5px;
		pointer-events: none;
		cursor: default;
	}

	.carte-zone :global(.cercle-ventes) {
		fill: var(--color-prix-encre);
		fill-opacity: 0.72;
		stroke: var(--color-paper);
		stroke-width: 1px;
		pointer-events: none;
	}

	@media (hover: hover) and (pointer: fine) {
		.carte-zone :global(.lieu:not(.limite-departement):not(.limite-commune-parcelles):hover) {
			stroke: var(--color-ink);
			stroke-width: 2px;
		}
	}

	.carte-zone :global(.lieu-choisi-lisere) {
		fill: none;
		stroke: var(--color-paper);
		stroke-width: 6px;
		pointer-events: none;
	}

	.carte-zone :global(.lieu-choisi) {
		fill: none;
		stroke: var(--color-ink);
		stroke-width: 3px;
		pointer-events: none;
	}

	@media print {
		.carte-zone :global(.carte-zoom) {
			display: none;
		}
	}
</style>
