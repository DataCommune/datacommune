import type { HandleClientError } from '@sveltejs/kit/hooks';

// Client-side error reporting. A crash in the visitor's browser is not sent
// anywhere: there is no third-party error tracker in this repository. The
// visitor still gets `+error.svelte`; the console line is what a developer
// reads when reproducing locally.
// The errors the app throws on purpose (`error(…)`, kind 'app') are not crashes (SvelteKit 3
// passes them here too).
export const handleError: HandleClientError = ({ kind, error, event }) => {
	if (kind === 'app') return;
	console.error('Client-side error on', event.url.pathname, error);
};
