import { defineEnvVars } from '@sveltejs/kit/env';

// SvelteKit 3 serves only the variables declared here (`$app/env/public`, `$app/env/private`). Each
// schema returns the raw value, so an unset variable stays `undefined`, as with `$env/*` before: the
// modules that read them already apply their own defaults.
export const variables = defineEnvVars({
	// Public API key inlined in the client bundle at build time (Dockerfile build argument).
	PUBLIC_DC_API_KEY: { public: true, static: true, schema: (value) => value },
	API_INTERNAL_URL: { schema: (value) => value },
	FICHE_QUOTA_WEEKLY: { schema: (value) => value },
	SITEMAP_CACHE_TTL_MS: { schema: (value) => value }
});
