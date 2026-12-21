import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
const config = {
  preprocess: vitePreprocess(),
  kit: {
    // Emit root-absolute asset URLs (/_app/...) instead of relative ones.
    // Relative URLs made SvelteKit derive its base from whatever path the
    // browser happened to land on, so visiting e.g. /oidc/callback requested
    // /oidc/_app/... and got the SPA fallback HTML back as a module.
    paths: {
      relative: false
    },
    adapter: adapter({
      pages: 'build',
      assets: 'build',
      fallback: undefined,
      precompress: false,
      strict: true
    })
  }
};

export default config;
