import '../../src/app.scss';
import './commands';
import { mount } from 'cypress/svelte';

Cypress.Commands.add('mount', mount);
