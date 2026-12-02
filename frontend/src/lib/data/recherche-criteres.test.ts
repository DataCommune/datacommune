import { describe, it, expect } from 'vitest';
import { CATALOGUE } from '../../../tests/e2e/fixtures/catalogue-recherche.ts';
import type { CatalogueIndicateurs } from '#lib/api/recherche.ts';
import {
	ESSENTIELS,
	criteresActifs,
	criteresDepuisFacettes,
	etatDuCritere,
	indicateursDeLEssentiel,
	parametresAGarder,
	themesDuCatalogue
} from './recherche-criteres.ts';

// Plan 04.14-11, task 1: the panel of variant A writes any of the nineteen criteria into the URL.
// A number is a field `c.<cle>.v` with its direction as a radio `c.<cle>.sens` (and `c.<cle>.v2`
// for « entre »); a class list repeats `c.<cle>.in`, an empty one always sent so that unticking
// every class removes the criterion. Values are moved, never checked here: the API refuses an
// implausible one with its own 422.

const lire = (qs: string) => criteresDepuisFacettes(new URLSearchParams(qs))?.toString() ?? null;

describe('panel of the criteria', () => {
	it('writes a number with its direction, the unit typed or not, a decimal comma read', () => {
		expect(lire('c.prix_maison.sens=lte&c.prix_maison.v=2%20500%20%E2%82%AC')).toBe('f=prix_maison.lte.2500');
		expect(lire('c.loyer_appartement.sens=lte&c.loyer_appartement.v=12%2C5')).toBe('f=loyer_appartement.lte.12.5');
		expect(lire('c.fibre.sens=gte&c.fibre.v=80')).toBe('f=fibre.gte.80');
	});

	it('writes « entre » with both bounds, and nothing with one missing', () => {
		expect(lire('c.population.sens=between&c.population.v=2000&c.population.v2=20000')).toBe(
			'f=population.between.2000..20000'
		);
		expect(lire('c.population.sens=between&c.population.v=2000&c.population.v2=')).toBe('');
	});

	it('replaces every criterion of the indicator, keeps the others', () => {
		const avant = 'f=prix_maison.lt.3000&f=prix_maison.gt.1000&f=fibre.gte.90&dep=85';
		expect(lire(`${avant}&c.prix_maison.sens=gte&c.prix_maison.v=1500`)).toBe(
			'f=fibre.gte.90&f=prix_maison.gte.1500&dep=85'
		);
	});

	it('keeps an existing criterion when another one is added', () => {
		expect(lire('f=fibre.gte.90&c.vacance.sens=lte&c.vacance.v=8')).toBe('f=fibre.gte.90&f=vacance.lte.8');
	});

	it('removes a criterion whose field was emptied, ignores an empty field of another', () => {
		expect(lire('f=fibre.gte.90&c.fibre.sens=gte&c.fibre.v=&c.teom.sens=lte&c.teom.v=')).toBe('');
	});

	it('writes the ticked classes, and removes the criterion when none is ticked', () => {
		expect(lire('c.zone_abc.in=&c.zone_abc.in=B1&c.zone_abc.in=B2')).toBe('f=zone_abc.in.B1%2CB2');
		expect(lire('f=zone_abc.in.A&f=fibre.gte.90&c.zone_abc.in=')).toBe('f=fibre.gte.90');
		expect(lire('c.dpe_median.in=&c.dpe_median.in=A&c.dpe_median.in=B&c.dpe_median.in=C&c.dpe_median.in=D')).toBe(
			'f=dpe_median.in.A%2CB%2CC%2CD'
		);
	});

	it('never forwards a field name or a class that is not a plain word', () => {
		expect(lire('c.Prix%3BDROP.sens=lte&c.Prix%3BDROP.v=1')).toBe('');
		expect(lire('c.zone_abc.in=&c.zone_abc.in=%3Cscript%3E')).toBe('');
		expect(lire('c.fibre.sens=eq&c.fibre.v=90')).toBe('');
	});

	it('keeps the legacy facets of the page (`c.<cle>.<op>`) as they were', () => {
		expect(lire('f=zone_abc.in.A&c.prix_maison.lte=2500&c.population.gt=')).toBe(
			'f=zone_abc.in.A&f=prix_maison.lte.2500'
		);
	});
});

describe('state of a criterion in the URL', () => {
	const sp = (qs: string) => new URLSearchParams(qs);

	it('reads a ceiling, a floor, both as « entre », a list of classes', () => {
		expect(etatDuCritere(sp('f=prix_maison.lt.2500'), 'prix_maison')).toMatchObject({ sens: 'lt', valeur: '2500', actif: true });
		expect(etatDuCritere(sp('f=prix_maison.gte.1000&f=prix_maison.lte.3000'), 'prix_maison')).toMatchObject({
			sens: 'between',
			valeur: '1000',
			valeur2: '3000'
		});
		expect(etatDuCritere(sp('f=population.between.2000..20000'), 'population')).toMatchObject({ valeur: '2000', valeur2: '20000' });
		expect(etatDuCritere(sp('f=zone_abc.in.B1,B2'), 'zone_abc')).toMatchObject({ sens: 'in', classes: ['B1', 'B2'] });
	});

	it('starts a new field in its natural direction, said inactive', () => {
		expect(etatDuCritere(sp(''), 'fibre')).toMatchObject({ sens: 'gte', actif: false });
		expect(etatDuCritere(sp(''), 'prix_maison')).toMatchObject({ sens: 'lte', actif: false });
	});

	it('counts the active criteria of a panel and keeps the other parameters', () => {
		const criteres = sp('f=prix_maison.lt.2500&f=fibre.gte.80&dep=44&page=2');
		expect(criteresActifs(criteres, ['prix_maison', 'prix_m2'])).toBe(1);
		expect(parametresAGarder(criteres, ['prix_maison'])).toEqual([
			['f', 'fibre.gte.80'],
			['dep', '44']
		]);
	});
});

describe('themes of the catalogue', () => {
	const catalogue = CATALOGUE as CatalogueIndicateurs;

	it('groups the nineteen indicators by theme, in the order served', () => {
		expect(themesDuCatalogue(catalogue).map((t) => [t.theme, t.indicateurs.length])).toEqual([
			["Prix d'achat", 4],
			['Loyers', 3],
			['Énergie et logement', 5],
			['Habitants', 4],
			['Impôts locaux', 3]
		]);
	});

	it('opens price, rent and the DPE from the essentials', () => {
		expect(ESSENTIELS.map((e) => indicateursDeLEssentiel(catalogue, e).map((i) => i.cle))).toEqual([
			['prix_maison', 'prix_appartement', 'prix_m2', 'ventes'],
			['loyer_appartement', 'loyer_maison', 'zone_abc'],
			['dpe_median', 'passoires']
		]);
	});
});
