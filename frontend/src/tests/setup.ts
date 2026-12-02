import '@testing-library/jest-dom/vitest';

// SvelteKit 3: the browser build of `$app/env/public` reads its dynamic variables from
// `globalThis.__sveltekit_dev`, which only its dev server sets (not under Vitest). This site has no
// dynamic public variable (PUBLIC_DC_API_KEY is static, inlined by the generated module): an empty set.
(globalThis as { __sveltekit_dev?: { env: Record<string, string> } }).__sveltekit_dev ??= { env: {} };
