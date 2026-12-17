import App from './App.svelte';

const BUSINESS_HOURS = { start: 10, end: 22 };
const ME = {
  id: 'user-1',
  sub: 'user-1',
  email: 'ada@example.org',
  name: 'Ada Lovelace',
  roles: ['Admin'],
  isAdmin: true
};

function localIso(day, hour, minute = 0) {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), day, hour, minute).toISOString();
}

function resourcesFixture() {
  return [
    {
      resourceId: 1,
      name: 'Table Saw',
      statusId: 1,
      status: 'green',
      area: 'Woodshop',
      toolCode: 'TS1',
      color: '#68c8e1',
      customAttributes: [],
      imageUrl: ''
    },
    {
      resourceId: 2,
      name: 'Planer',
      statusId: 1,
      status: 'green',
      area: 'Woodshop',
      toolCode: 'PL1',
      color: '#68c8e1',
      customAttributes: [],
      imageUrl: ''
    },
    {
      resourceId: 3,
      name: 'Band Saw',
      statusId: 1,
      status: 'yellow',
      area: 'Woodshop',
      toolCode: 'BS1',
      color: '#ffc107',
      customAttributes: [],
      historyUrl: 'https://example.com/history/band-saw',
      imageUrl: ''
    },
    {
      resourceId: 4,
      name: 'Old Mill',
      statusId: 2,
      status: 'red',
      area: 'Metal',
      toolCode: 'OM1',
      color: '#dc3545',
      customAttributes: [],
      historyUrl: 'https://example.com/history/old-mill',
      imageUrl: ''
    }
  ];
}

function resourceSnapshot(id) {
  return resourcesFixture().find((r) => r.resourceId === id);
}

function reservationFixture(overrides) {
  const resourceId = overrides.resourceId || 1;
  return {
    referenceNumber: 'R00000001',
    resourceId,
    userId: 'user-1',
    user: {
      id: 'user-1',
      email: 'ada@example.org',
      name: 'Ada Lovelace'
    },
    userEmail: 'ada@example.org',
    userName: 'Ada Lovelace',
    title: 'Ada Lovelace',
    description: '',
    startDate: localIso(15, 10, 0),
    endDate: localIso(15, 12, 0),
    resource: { ...resourceSnapshot(resourceId), resourceId },
    ...overrides
  };
}

function reservationFixtures() {
  const start = localIso(15, 10, 0);
  const end = localIso(15, 12, 0);
  const saw = reservationFixture({ referenceNumber: 'R1', resourceId: 1, startDate: start, endDate: end });
  const planer = reservationFixture({ referenceNumber: 'R2', resourceId: 2, startDate: start, endDate: end });
  const bandSaw = reservationFixture({
    referenceNumber: 'R3',
    resourceId: 3,
    userId: 'user-2',
    user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
    userEmail: 'grace@example.org',
    userName: 'Grace Hopper',
    title: 'Grace Hopper',
    startDate: localIso(16, 13, 0),
    endDate: localIso(16, 15, 30),
    resource: { ...resourceSnapshot(3), resourceId: 3 }
  });
  return [saw, planer, bandSaw];
}

function areasFixture() {
  return [
    { name: 'Woodshop', resources: resourcesFixture().filter((r) => r.area === 'Woodshop') },
    { name: 'Metal', resources: resourcesFixture().filter((r) => r.area === 'Metal') }
  ];
}

function limitsFixture() {
  return {
    maxDurationHours: 4,
    maxActive: 4,
    maxPerWeek: 10,
    maxHoursPerWeek: 40,
    usedHoursThisWeek: 1.5,
    remainingHoursThisWeek: 38.5
  };
}

function setHash(hash) {
  cy.window().then((win) => {
    const base = `${win.location.pathname}${win.location.search}`;
    win.history.replaceState(null, '', `${base}${hash ? `#${hash}` : ''}`);
  });
}

function mountApp({ loggedIn = true, admin = true, hash = 'calendar', reservations = reservationFixtures } = {}) {
  cy.intercept('GET', '**/api/config', {
    body: {
      appName: 'Protohaven Reservations',
      oidcEnabled: false,
      devMode: true,
      loggedIn,
      businessHours: BUSINESS_HOURS
    }
  }).as('config');
  cy.intercept('GET', '**/api/me', {
    body: {
      user: { ...ME, roles: admin ? ['Admin'] : ['Member'], isAdmin: admin },
      admin
    }
  }).as('me');
  cy.intercept('GET', '**/api/resources', { body: { resources: resourcesFixture() } }).as(
    'resources'
  );
  cy.intercept('GET', '**/api/areas', { body: { areas: areasFixture() } }).as('areas');
  cy.intercept('GET', '**/api/reservations*', {
    body: { reservations: reservations() }
  }).as('reservations');
  cy.intercept('GET', '**/api/limits', { body: { limits: limitsFixture() } }).as('limits');

  setHash(hash);
  cy.mount(App);
  cy.wait('@config');
  if (loggedIn) {
    cy.wait('@me');
    cy.wait('@resources');
    cy.wait('@areas');
    cy.wait('@reservations');
    cy.wait('@limits');
  }
}

describe('reservations app', () => {
  it('shows dev sign-in form when logged out', () => {
    mountApp({ loggedIn: false, hash: '' });

    cy.contains('Sign in to reserve tools and areas.').should('be.visible');
    cy.get('#dev-email').should('be.visible');
    cy.get('#dev-name').should('be.visible');
    cy.get('#dev-roles').should('be.visible');
    cy.contains('button', 'Dev sign in').should('be.visible');
  });

  it('clusters multi-tool reservations in the calendar', () => {
    mountApp({ hash: 'calendar' });

    cy.contains('button.cal-event', 'Ada Lovelace')
      .should('be.visible')
      .within(() => {
        cy.get('.badge').should('contain', '2');
      });
    cy.contains('button.cal-event', 'Grace Hopper').within(() => {
      cy.get('.badge').should('not.exist');
    });
  });

  it('shows duration, clustered tool names, and no area column in list view', () => {
    mountApp({ hash: 'list' });

    cy.get('table thead')
      .should('contain', 'When')
      .and('contain', 'Duration')
      .and('contain', 'Resource')
      .and('contain', 'Title')
      .and('contain', 'User')
      .and('not.contain', 'Area');

    cy.contains('tbody tr', 'Table Saw')
      .should('contain', 'Planer')
      .and('contain', '2h')
      .and('contain', 'Ada Lovelace')
      .and('not.contain', '2 tools');
    cy.contains('tbody tr', 'Grace Hopper').should('contain', '2h 30m');
  });

  it('filters tools, disables red-tagged tools, and shows hour budget', () => {
    mountApp({ hash: 'new' });

    cy.contains('.badge', 'or').should('be.visible');
    cy.contains('label', 'Area').should('contain', '*');
    cy.contains('label', 'Tools').should('contain', '*');

    cy.get('.form-check').last().should('contain', 'Old Mill');
    cy.contains('label', 'Old Mill')
      .should('have.class', 'red-tagged')
      .find('input[type="checkbox"]')
      .should('be.disabled');
    cy.contains('label', 'Band Saw')
      .find('.status-dot')
      .should('have.class', 'dot-yellow');
    cy.contains('label', 'Band Saw')
      .find('a')
      .should('have.text', 'maint. history')
      .and('have.attr', 'href', 'https://example.com/history/band-saw');

    cy.get('input[placeholder="Filter tools..."]').type('Table');
    cy.get('input[placeholder="Filter tools..."]').should('have.value', 'Table');
    cy.get('label.form-check').should('have.length', 1).and('contain', 'Table Saw');

    cy.get('.card.bg-light.border')
      .should('contain', 'Weekly limit')
      .and('contain', '40.0h')
      .and('contain', 'Used this week')
      .and('contain', '1.5h')
      .and('contain', 'Remaining')
      .and('contain', '38.5h')
      .and('contain', 'This reservation')
      .and('contain', '2.0h');
  });

  it('clears area when selecting tools and warns for outside business hours', () => {
    mountApp({ hash: 'new' });

    cy.get('#form-area').select('Woodshop');
    cy.contains('p', 'This will create reservations for 3 reservable tool(s)').should('be.visible');
    cy.contains('label', 'Table Saw').find('input[type="checkbox"]').check();
    cy.get('#form-area').should('have.value', '');

    cy.get('#form-start').invoke('val', '08:00').trigger('input');
    cy.get('#form-end').invoke('val', '10:00').trigger('input');
    cy.intercept('POST', '**/api/reservations', {
      body: { reservations: [reservationFixture({ referenceNumber: 'NEW1' })] }
    }).as('create');

    cy.contains('button', 'Create reservation').click();
    cy.wait('@create').then((interception) => {
      expect(interception.request.body.resourceIds).to.deep.equal([1]);
      expect(interception.request.body.startDateTime).to.contain('T08:00:00');
    });
    cy.contains('.toast', 'outside business hours').should('be.visible');
    cy.contains('.toast', 'Reservation created (1 resource(s))').should('be.visible');
  });

  it('hides title and description for non-admin users and defaults title to name', () => {
    mountApp({ hash: 'new', admin: false });

    cy.contains('label', 'Title').should('not.exist');
    cy.contains('label', 'Description').should('not.exist');
    cy.contains('label', 'Table Saw').find('input[type="checkbox"]').check();
    cy.intercept('POST', '**/api/reservations', {
      body: { reservations: [reservationFixture({ referenceNumber: 'NEW2' })] }
    }).as('create');

    cy.contains('button', 'Create reservation').click();
    cy.wait('@create').then((interception) => {
      expect(interception.request.body.title).to.equal('Ada Lovelace');
      expect(interception.request.body.description).to.equal('');
    });
  });

  it('edits and cancels an existing reservation from the list', () => {
    mountApp({ hash: 'list' });

    cy.contains('tbody tr', 'Table Saw').click();
    cy.location('hash').should('eq', '#new');
    cy.contains('h2', 'Edit reservation').should('be.visible');
    cy.contains('button', 'Update reservation').should('be.visible');
    cy.contains('button', 'Cancel').should('be.visible');
    cy.contains('button', 'Delete reservation').should('be.visible');
    cy.contains('label', 'Table Saw').find('input[type="radio"]').should('be.checked');

    cy.contains('button', 'Cancel').click();
    cy.location('hash').should('eq', '#list');
    cy.contains('h2', 'Reservations').should('be.visible');

    cy.contains('tbody tr', 'Table Saw').click();
    cy.get('#form-start').invoke('val', '11:00').trigger('input');
    cy.get('#form-end').invoke('val', '13:00').trigger('input');
    cy.intercept('PATCH', '**/api/reservations/R1', {
      body: { reservation: reservationFixture({ referenceNumber: 'R1' }) }
    }).as('update');

    cy.contains('button', 'Update reservation').click();
    cy.wait('@update').then((interception) => {
      expect(interception.request.body.resourceId).to.equal(1);
      expect(interception.request.body.startDateTime).to.contain('T11:00:00');
      expect(interception.request.body.endDateTime).to.contain('T13:00:00');
    });
    cy.contains('.toast', 'Reservation updated').should('be.visible');
  });

  it('deletes a reservation while editing after confirmation', () => {
    mountApp({ hash: 'list' });

    cy.contains('tbody tr', 'Grace Hopper').click();
    cy.intercept('DELETE', '**/api/reservations/R3', { body: { ok: true } }).as('delete');
    cy.window().then((win) => cy.stub(win, 'confirm').returns(true));

    cy.contains('button', 'Delete reservation').click();
    cy.wait('@delete');
    cy.contains('.toast', 'Reservation cancelled').should('be.visible');
  });

  it('persists the selected tab in the URL hash', () => {
    mountApp({ hash: 'calendar' });

    cy.location('hash').should('eq', '#calendar');
    cy.contains('button', 'Reservations').click();
    cy.location('hash').should('eq', '#list');
    cy.contains('button', 'New reservation').click();
    cy.location('hash').should('eq', '#new');
    cy.contains('button', 'Calendar').click();
    cy.location('hash').should('eq', '#calendar');
  });
});
