import { defineConfig } from 'cypress';

export default defineConfig({
  component: {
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
