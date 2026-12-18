// The <title> of the territory pages, the line a search engine shows for each of them (2026-11-12: every
// commune came out under the same « DataCommune »). One rule per kind of page, used by the page itself and
// by its og:title / twitter:title, so the three never drift apart.
//
import type { CommuneSynthese } from '#lib/api/commune.ts';
import { prixServi } from '#lib/data/commune-faq.ts';
import type { KpiCommune } from '#lib/data/commune-kpi.ts';

const SITE = 'DataCommune';
// Between a name and its code, as on every list of the site: « Loire-Atlantique (44) » never breaks.
const INSECABLE = ' ';

/** `<sujet> — DataCommune`, the form every public page ends with. */
export const titrePage = (sujet: string): string => `${sujet} — ${SITE}`;

const list = new Intl.ListFormat('fr', { type: 'conjunction' });

/** Shared by the title and snippet. A year or a construction date alone is not a rent or a DPE. */
export function housingTopics(commune: CommuneSynthese, kpis: KpiCommune[], includePrices = false): string {
	const topics: string[] = [];
	if (includePrices && (prixServi(commune, kpis, 'maison') || prixServi(commune, kpis, 'appartement'))) {
		topics.push('prix au m²');
	}
	if (commune.loyer_m2_appartement != null || commune.loyer_m2_maison != null) topics.push('loyers estimés');
	const hasClass = kpis.some((kpi) => kpi.id === 'dpe-dominant' && kpi.lignes.some((row) => row.etat.kind === 'valeur'));
	if (hasClass || (!commune.indicateurs_dpe && commune.dpe_passoires_pct != null)) topics.push('DPE');
	return list.format(topics);
}

/** Only a published, dated median supports a price title. An outage keeps the plain place name. */
export function titreCommune(
	nom: string,
	codeDepartement: string | null,
	commune: CommuneSynthese | null,
	kpis: KpiCommune[]
): string {
	if (!commune) return titrePage(nom);
	const territoire = codeDepartement ? `${nom}${INSECABLE}(${codeDepartement})` : nom;
	return titrePage(`${territoire} : ${housingTopics(commune, kpis, true) || 'données locales'}`);
}

/** Departement page: « Loire-Atlantique (44), chiffres clés du département — DataCommune ». */
export const titreDepartement = (nom: string, code: string): string =>
	titrePage(`${nom}${INSECABLE}(${code}), chiffres clés du département`);
