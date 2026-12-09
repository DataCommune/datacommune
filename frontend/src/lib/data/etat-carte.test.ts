import { describe, expect, it } from 'vitest';
import { cheminEtat, ecrireUrlEtat, ETAT_CARTE_DEFAUT, lireEtatCarte, normaliserSeuil } from './etat-carte';

describe('normaliserSeuil', () => {
	it('corrige toute valeur vers le palier au-dessus et jamais sous 5', () => {
		expect(normaliserSeuil(null)).toEqual({ valeur: 5, corrige: false });
		expect(normaliserSeuil('3')).toEqual({ valeur: 5, corrige: true });
		expect(normaliserSeuil('5')).toEqual({ valeur: 5, corrige: false });
		expect(normaliserSeuil('7')).toEqual({ valeur: 10, corrige: true });
		expect(normaliserSeuil('10')).toEqual({ valeur: 10, corrige: false });
		expect(normaliserSeuil('15')).toEqual({ valeur: 30, corrige: true });
		expect(normaliserSeuil('99')).toEqual({ valeur: 30, corrige: true });
		expect(normaliserSeuil('abc')).toEqual({ valeur: 5, corrige: true });
	});
});

describe('lireEtatCarte et ecrireUrlEtat', () => {
	it('lit les défauts sur une URL nue', () => {
		const res = lireEtatCarte(new URL('https://datacommune.fr/carte'));
		expect(res).toEqual({ etat: ETAT_CARTE_DEFAUT, modifie: false });
	});

	it('aller-retour complet avec paramètres, lieu et hash #z/lat/lon', () => {
		const url = new URL('https://datacommune.fr/carte?couche=dpe&bien=maison&periode=12m&seuil=10&lieu=44109#9/47.218/-1.553');
		const { etat, modifie } = lireEtatCarte(url);
		expect(modifie).toBe(false);
		expect(etat).toEqual({
			couche: 'dpe',
			bien: 'maison',
			periode: '12m',
			seuil: 10,
			avec: null,
			lieu: '44109',
			vue: { zoom: 9, lat: 47.218, lon: -1.553 }
		});
		expect(ecrireUrlEtat(new URL('https://datacommune.fr/carte'), etat)).toBe(url.href);
		expect(cheminEtat('/carte', etat)).toBe('/carte?couche=dpe&bien=maison&periode=12m&seuil=10&lieu=44109#9/47.218/-1.553');
	});

	it('corrige les valeurs inconnues et marque modifie = true', () => {
		const url = new URL('https://datacommune.fr/carte?couche=loyers&periode=2021-2025&seuil=3&lieu=invalide!#99/200/0');
		const { etat, modifie } = lireEtatCarte(url);
		expect(modifie).toBe(true);
		expect(etat).toEqual(ETAT_CARTE_DEFAUT);
	});
});
