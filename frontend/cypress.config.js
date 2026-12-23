import { defineConfig } from 'cypress';

export default defineConfig({
  component: {
    // Desktop-sized by default; specs that check the phone layout set their
    // own viewport.
    viewportWidth: 1280,
    viewportHeight: 900,
    devServer: {
      framework: 'svelte',
      bundler: 'vite',
      viteConfig: async () => (await import('./cypress.vite.config.js')).default
    },
    indexHtmlFile: 'cypress/support/component-index.html',
    specPattern: 'src/**/*.cy.js',
    supportFile: 'cypress/support/component.js'
  }
});
