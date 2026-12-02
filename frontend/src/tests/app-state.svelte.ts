// `$app/state` for component tests (SvelteKit 3 removed `$app/stores`): `page` and `navigating` are
// reactive like SvelteKit's, so a test that changes them re-renders the component it mounted.
// A test mocks the module with this one and changes the values through the two setters:
//   vi.mock('$app/state', async () => {
//   	const etat = await import('<relative path>/tests/app-state.svelte.ts');
//   	etat.definirPage({ url: new URL('https://site.invalid/') });
//   	return etat;
//   });
import type { Navigation } from '$app/navigation';
import type { Page } from '$app/state';

type PageDeTest = Omit<Partial<Page>, 'url'> & { url?: URL; [cle: string]: unknown };
type NavigationDeTest = { [cle: string]: unknown } | null;

const PAGE_VIDE = (): PageDeTest => ({
	url: new URL('http://localhost/'),
	params: {},
	route: { id: null },
	status: 200,
	error: null,
	data: {},
	state: {},
	form: null
});
const NAVIGATION_VIDE = (): Record<string, unknown> => ({
	from: null,
	to: null,
	type: null,
	willUnload: null,
	delta: null,
	complete: null
});

export const page = $state(PAGE_VIDE()) as unknown as Page;
export const navigating = $state(NAVIGATION_VIDE()) as unknown as Navigation | { [K in keyof Navigation]: null };
export const updated = { current: false, check: async () => false };

/** Replaces the page, as `page.set(…)` did on the store: the fields not given take their empty value. */
export function definirPage(valeur: PageDeTest): void {
	Object.assign(page, PAGE_VIDE(), valeur);
}

/** A navigation in progress (`{ to: … }`), or none (`null`), as `navigating.set(…)` did on the store. */
export function definirNavigation(valeur: NavigationDeTest): void {
	Object.assign(navigating, NAVIGATION_VIDE(), valeur ?? {});
}
