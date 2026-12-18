// Factual FAQ of a commune fiche (04.7-15 T4, Origami R10): computed from the served answer, never
// written by hand. Pure module, zero Svelte imports.
//
// SAME FIGURES AS THE MARKERS: the price answers read the lines of `communeKpis`, the DPE answers
// the same median or the served block that the distribution chart reads. A figure in the FAQ is on the
// card above it. A question whose value or period is not served (absence of any kind, null block,
// no served window) is left out: it is never answered by a zero nor by « non renseigné ». The
// JSON-LD repeats the visible text word for word (`faqJsonLd`).
//
// The name of the commune opens the question (« Le Mans : … ») and is the subject of a sentence,
// never after « à » or « de », which would need an elision (« à Le Mans »).
//
// A rent prediction is only quoted alongside its scale, period, reference dwelling and interval.
// The commune synthesis serves no risk data.
import type { CommuneSynthese, SourceAttribution } from '#lib/api/commune.ts';
import { communeKpis, type KpiCommune } from './commune-kpi';
import { flatDpeEffectif, flatDpePeriod } from './commune-indicators';
import { repartitionDpe, resultatDpeServi } from './commune-repartition-dpe';
import { etatDeColonne } from './etats-colonnes';
import { formatBareNumber } from './formatters';
import { fragileEstimate } from './loyers-prediction';

export interface QuestionFaq {
	id: 'prix-maisons' | 'prix-appartements' | 'loyers' | 'part-fg' | 'classe-frequente' | 'classe-mediane' | 'population';
	question: string;
	reponse: string;
}

const NB = ' ';
const NNB = ' ';

export type TypeBien = 'maison' | 'appartement';

/** The window of a median is served: the dated block's current window, else the flat DVF window. */
function fenetreServie(commune: CommuneSynthese, type: TypeBien): boolean {
	const block = commune.indicateurs_dvf;
	if (block && 'version_contrat' in block) {
		return (type === 'maison' ? block.residentiel_maison : block.residentiel_appartement)?.courante?.fenetre != null;
	}
	return !block && commune.fenetre_mediane_dvf != null;
}

/** A median price as its card says it: the value with its unit, the served size and period. */
export interface PrixServi {
	valeur: string;
	effectif: string;
	fenetre: string;
}

/**
 * The served median price of *type*, with its served size and period; null when any of the three is not
 * served (the FAQ and the meta description then say nothing of it, never a zero).
 */
export function prixServi(commune: CommuneSynthese, kpis: KpiCommune[], type: TypeBien): PrixServi | null {
	if (!fenetreServie(commune, type)) return null;
	const ligne = kpis.find((kpi) => kpi.id === (type === 'maison' ? 'prix-maisons' : 'prix-appartements'))?.lignes[0];
	if (!ligne || ligne.etat.kind !== 'valeur' || !ligne.effectif || !ligne.fenetre) return null;
	return { valeur: [ligne.etat.texte, ligne.etat.unite].filter(Boolean).join(NB), effectif: ligne.effectif, fenetre: ligne.fenetre };
}

const decimal = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 });

/** Match the displayed column before describing a prediction. A mesh can have no local observations. */
function rentEstimate(commune: CommuneSynthese, type: TypeBien) {
	const detail = commune[`loyers_${type}`];
	const value = commune[`loyer_m2_${type}`];
	if (!detail || value == null || value !== detail.loyer_m2 || detail.code_insee !== commune.code_insee
		|| detail.type_habitat !== type || detail.annee !== commune.annee_loyers) return null;
	const { trimestre_reference: quarter, surface_reference_m2: area, meuble, charges_comprises: charges,
		loyer_m2_bas: low, loyer_m2_haut: high, type_prediction: scale } = detail;
	if (!quarter || ![1, 2, 3, 4].includes(quarter) || !area || meuble == null || charges == null ||
		low == null || high == null || low > value || high < value) return null;
	const local = commune.type_zone === 'arrondissement' ? 'l’arrondissement' : 'la commune';
	const scope = scale === 'commune' ? local : scale === 'epci' ? 'l’intercommunalité'
		: scale === 'maille' || scale === 'maile' ? 'la zone d’estimation' : null;
	if (!scope) return null;
	const period = `${quarter === 1 ? '1ᵉʳ' : quarter + 'ᵉ'} trimestre ${detail.annee}`;
	const dwelling = `${type === 'maison' ? 'une maison' : 'un appartement'} ${meuble ? '' : 'non '}meublé${type === 'maison' ? 'e' : ''} de ${decimal.format(area)}${NB}m²`;
	const amount = formatBareNumber(`loyers.loyer_m2_${type}`, value);
	const range = `intervalle de prédiction à 95${NB}% de ${decimal.format(low)} à ${decimal.format(high)}`;
	const count = (n: number) => n === 0 ? 'aucune observation' : `${decimal.format(n)}${NB}observation${n === 1 ? '' : 's'}`;
	const observations = detail.nb_observations_commune;
	const areaCount = detail.nb_observations_maille;
	const sample = scope !== local && areaCount != null && observations != null
		? ` La source compte ${count(areaCount)} dans ${scope} et ${count(observations)} dans ${local}.`
		: '';
	const price = `${amount}${NB}€/m²/mois ${charges ? 'charges comprises' : 'hors charges'}`;
	const estimate = `${price} (${range}${NB}€/m²/mois).`;
	return { period, scope, dwelling, estimate, sample, observations, areaCount, caution: fragileEstimate(detail) };
}

function rentQuestion(commune: CommuneSynthese, name: string): QuestionFaq | null {
	const estimates = [rentEstimate(commune, 'appartement'), rentEstimate(commune, 'maison')].filter((e) => e !== null);
	if (!estimates.length) return null;
	const [first, second] = estimates;
	// With no local sample for either dwelling, explain both zones instead of quoting two
	// area predictions as a local rent. The full estimates remain in the rent section.
	if (second && first.period === second.period && first.scope === 'la zone d’estimation' && second.scope === first.scope
		&& first.observations === 0 && second.observations === 0 && first.areaCount != null && second.areaCount != null) {
		const local = commune.type_zone === 'arrondissement' ? 'l’arrondissement' : 'la commune';
		return {
			id: 'loyers',
			question: `${name}${NB}: pourquoi des loyers estimés sans observation locale${NNB}?`,
			reponse: `Au ${first.period}, la source ne recense aucune observation dans ${local}. Elle en compte ${decimal.format(first.areaCount)} dans la zone des appartements et ${decimal.format(second.areaCount)} dans celle des maisons. Les loyers au m² de la fiche sont des estimations pour ces zones, à lire avec prudence.`
		};
	}
	const lead = (e: typeof first) => `Au ${e.period}, le loyer d’annonce estimé dans ${e.scope} pour ${e.dwelling} est de ${e.estimate}${e.sample}`;
	const text = second && first.period === second.period && first.scope === second.scope
		? `${lead(first)} Pour ${second.dwelling}, l’estimation est de ${second.estimate}${second.sample}`
		: estimates.map(lead).join(' ');
	return {
		id: 'loyers',
		question: `${name}${NB}: quels sont les loyers d’annonce estimés au m²${NNB}?`,
		reponse: estimates.some((e) => e.caution) ? `${text} Ces chiffres sont à lire avec prudence.` : text
	};
}

function medianDpeQuestion(commune: CommuneSynthese, name: string): QuestionFaq | null {
	const stats = commune.contexte_dpe?.classe;
	if (commune.indicateurs_dpe || !stats?.effectif || stats.dates_etablissement_inconnues !== 0) return null;
	const classe = commune.dpe_median;
	const period = flatDpePeriod(commune, 'dpe.dpe_median');
	const count = flatDpeEffectif(commune, 'dpe.dpe_median');
	if (!classe || !/^[A-G]$/.test(classe) || !period || !count) return null;
	const answer = stats.effectif === 1
		? `Le seul diagnostic de classe connue, établi ${period}, indique la classe ${classe}.`
		: `La classe médiane est ${classe} sur les ${count} établis ${period}.`;
	const share = commune.dpe_passoires_pct;
	const fg = share == null || stats.effectif === 1 ? ''
		: ` Les classes F et G représentent ${formatBareNumber('dpe.dpe_passoires_pct', share)}${NB}% de ces diagnostics.`;
	return {
		id: 'classe-mediane',
		question: `Quelle est la classe DPE médiane pour ${name}${NNB}?`,
		reponse: `${answer}${fg} Un même logement peut avoir plusieurs diagnostics.`
	};
}

export function faqCommune(
	commune: CommuneSynthese,
	sources: SourceAttribution[] | null | undefined,
	nom: string,
	kpis: KpiCommune[] = communeKpis(commune, sources)
): QuestionFaq[] {
	const questions: QuestionFaq[] = [];
	// An arrondissement is not a commune: the wording follows the served `type_zone`.
	const arrondissement = commune.type_zone === 'arrondissement';
	const zone = arrondissement ? 'dans l’arrondissement' : 'dans la commune';
	const prix = (id: 'prix-maisons' | 'prix-appartements', type: TypeBien, objet: string) => {
		const servi = prixServi(commune, kpis, type);
		if (!servi) return;
		const nomSource = kpis.find((kpi) => kpi.id === id)?.source?.nom;
		const source = nomSource ? ` Source${NB}: ${nomSource}.` : '';
		const reponse = `Le prix médian au mètre carré des ${objet} ${zone} est de ${servi.valeur} (${servi.effectif}, ${servi.fenetre}).${source}`;
		questions.push({ id, question: `${nom}${NB}: quel est le prix médian des ${type}s${NNB}?`, reponse });
	};
	prix('prix-maisons', 'maison', 'maisons vendues');
	prix('prix-appartements', 'appartement', 'appartements vendus');

	const rents = rentQuestion(commune, nom);
	if (rents) questions.push(rents);

	const resultat = resultatDpeServi(commune);
	const median = medianDpeQuestion(commune, nom);
	if (median) questions.push(median);
	if (repartitionDpe(commune) && resultat) {
		const connues = `${formatBareNumber('dpe.indicateurs.population.total', resultat.population.classes_connues)}${NB}diagnostics`;
		if (resultat.part_fg_pct.etat === 'value') {
			questions.push({
				id: 'part-fg',
				question: `${nom}${NB}: quelle part des DPE est classée F ou G${NNB}?`,
				reponse: `${formatBareNumber('dpe.indicateurs.part_fg_pct', resultat.part_fg_pct.valeur)}${NB}% des ${connues} de performance énergétique de classe connue sont classés F ou G. Un DPE est un document, pas un logement${NB}: ce n’est pas une part du parc de logements.`
			});
		}
		const modes = resultat.modes;
		questions.push({
			id: 'classe-frequente',
			question: `${nom}${NB}: quelle est la classe DPE la plus fréquente${NNB}?`,
			reponse: modes.length === 1
				? `La classe ${modes[0]} est la plus fréquente parmi les ${connues} de classe connue.`
				: `Les classes ${modes.slice(0, -1).join(', ')} et ${modes.at(-1)} sont les plus fréquentes, à égalité, parmi les ${connues} de classe connue.`
		});
	}

	const population = etatDeColonne(commune, 'population');
	if (population.kind === 'valeur') {
		const annee = commune.annee_demographie != null ? ` (${commune.annee_demographie}, INSEE)` : '';
		// A served zero (a village « mort pour la France », 55039) is worded as such, never « 0 habitants »:
		// the same words as the meta description (`habitantsServis`).
		const n = Number(population.valeur);
		questions.push({
			id: 'population',
			question: `${nom}${NB}: combien d’habitants compte ${arrondissement ? 'l’arrondissement' : 'la commune'}${NNB}?`,
			reponse: n === 0
				? `${nom} ne compte aucun habitant recensé${annee}.`
				: `${nom} compte ${formatBareNumber('demographie.population', n)}${NB}${n === 1 ? 'habitant' : 'habitants'}${annee}.`
		});
	}
	return questions;
}

/** schema.org `FAQPage` of the visible questions, word for word; null when there is none. */
export function faqJsonLd(questions: QuestionFaq[]): Record<string, unknown> | null {
	if (!questions.length) return null;
	return {
		'@context': 'https://schema.org',
		'@type': 'FAQPage',
		mainEntity: questions.map((item) => ({
			'@type': 'Question',
			name: item.question,
			acceptedAnswer: { '@type': 'Answer', text: item.reponse }
		}))
	};
}
