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

// The reservations list hides past dates, so fixtures live on days that are
// both >= today and inside the current month.
function futureDay(offset) {
  const now = new Date();
  const lastDay = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  return Math.min(now.getDate() + offset, lastDay);
}

function relativeIso(dayOffset, hour, minute = 0) {
  const date = new Date();
  date.setDate(date.getDate() + dayOffset);
  date.setHours(hour, minute, 0, 0);
  return date.toISOString();
}

function isoKeyForDay(day) {
  const now = new Date();
  const date = new Date(now.getFullYear(), now.getMonth(), day);
  return localKey(date);
}

function localKey(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(
    date.getDate()
  ).padStart(2, '0')}`;
}

function isoKeyForOffset(dayOffset) {
  const date = new Date();
  date.setDate(date.getDate() + dayOffset);
  return localKey(date);
}

function luminanceOf(cssColor) {
  const [r, g, b] = cssColor.match(/\d+/g).slice(0, 3).map(Number);
  const channel = (value) => {
    const c = value / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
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
    startDate: localIso(futureDay(1), 10, 0),
    endDate: localIso(futureDay(1), 12, 0),
    resource: { ...resourceSnapshot(resourceId), resourceId },
    ...overrides
  };
}

function resourcesWithImages() {
  const images = {
    1: 'https://cdn.example.test/tool-images/table-saw.png',
    2: 'https://cdn.example.test/tool-images/planer.png'
  };
  return resourcesFixture().map((r) =>
    images[r.resourceId] ? { ...r, imageUrl: images[r.resourceId] } : r
  );
}

function tinyPng() {
  const base64 =
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==';
  return Cypress.Buffer.from(base64, 'base64');
}

function reservationFixtures() {
  const start = localIso(futureDay(1), 10, 0);
  const end = localIso(futureDay(1), 12, 0);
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
    startDate: localIso(futureDay(2), 13, 0),
    endDate: localIso(futureDay(2), 15, 30),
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

function openNewReservationModal() {
  cy.contains('button.nav-link', 'New reservation').click();
  cy.get('.modal[role="dialog"]').should('be.visible');
}

function mountApp({
  loggedIn = true,
  admin = true,
  hash = 'calendar',
  reservations = reservationFixtures,
  resources = resourcesFixture
} = {}) {
  cy.intercept('GET', '**/api/config', {
    body: {
      appName: 'Protohaven Reservations',
      oidcEnabled: false,
      devMode: true,
      loggedIn,
      resourceAdminUrl: 'https://airtable.com/appTest/tblTools',
      businessHours: BUSINESS_HOURS
    }
  }).as('config');
  cy.intercept('GET', '**/api/me', {
    body: {
      user: { ...ME, roles: admin ? ['Admin'] : ['Member'], isAdmin: admin },
      admin
    }
  }).as('me');
  cy.intercept('GET', '**/api/resources', { body: { resources: resources() } }).as('resources');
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

  it('shows duration and clustered tool names in a headerless list view', () => {
    mountApp({ hash: 'list' });

    cy.get('table thead').should('not.exist');
    cy.contains('th', 'Time').should('not.exist');
    cy.contains('th', 'Resource').should('not.exist');
    cy.contains('th', 'User').should('not.exist');

    cy.contains('tbody tr', 'Table Saw')
      .should('contain', 'Planer')
      .and('contain', '2h')
      .and('contain', 'Ada Lovelace')
      .and('not.contain', '2 tools')
      .and('not.contain', 'grace@example.org');
    cy.contains('tbody tr', 'Grace Hopper').should('contain', '2h 30m');
  });

  it('groups reservations under date sections with time-only rows', () => {
    mountApp({ hash: 'list' });

    const dayKey = isoKeyForDay(futureDay(1));
    cy.get(`tr.date-row[data-day="${dayKey}"]`).should('be.visible');
    cy.contains('tr.reservation-row', 'Table Saw')
      .find('td')
      .first()
      .invoke('text')
      .should('match', /^\s*10:00\s?[AP]M\s–\s12:00\s?[AP]M\s*$/i);

    cy.get('tr.date-row.today').should('contain', 'Today');
  });

  it('hides past reservations by default and snaps to a chosen date', () => {
    const pastReservation = reservationFixture({
      referenceNumber: 'PAST1',
      resourceId: 2,
      title: 'Past Person',
      startDate: relativeIso(-1, 9, 0),
      endDate: relativeIso(-1, 11, 0)
    });
    mountApp({
      hash: 'list',
      reservations: () => [...reservationFixtures(), pastReservation]
    });

    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.get('tbody').should('not.contain', 'Past Person');

    const yesterdayKey = isoKeyForOffset(-1);
    cy.intercept('GET', '**/api/reservations*', {
      body: { reservations: [pastReservation] }
    }).as('past');
    cy.get('input[type="date"]').invoke('val', yesterdayKey).trigger('change');
    cy.wait('@past').then((interception) => {
      const params = new URL(interception.request.url).searchParams;
      expect(params.get('start')).to.equal(`${yesterdayKey}T00:00:00`);
    });
    cy.contains('tr.date-row.today', 'Today').should('be.visible');
    cy.contains('tr.reservation-row', 'Past Person').should('be.visible');

    cy.contains('button', 'Today').click();
    cy.get('input[type="date"]').should('have.value', isoKeyForOffset(0));
  });

  it('lists every reservation with the current user\'s own rows highlighted', () => {
    mountApp({ hash: 'list' });

    cy.get('#show-all-list').should('not.exist');
    cy.contains('label', 'Show all reservations').should('not.exist');

    cy.contains('tr.reservation-row', 'Table Saw')
      .should('have.class', 'mine')
      .and('not.have.class', 'other-user')
      .find('td')
      .first()
      .invoke('css', 'background-color')
      .should('not.equal', 'rgba(0, 0, 0, 0)');
    cy.contains('tr.reservation-row', 'Grace Hopper')
      .should('have.class', 'other-user')
      .and('not.have.class', 'mine');

    cy.intercept('GET', '**/api/reservations*', {
      body: { reservations: reservationFixtures() }
    }).as('listReload');
    cy.contains('button', 'Today').click();
    cy.wait('@listReload').then((interception) => {
      const params = new URL(interception.request.url).searchParams;
      expect(params.get('mine')).to.equal('0');
    });

    // The old show-all checkbox spot is now a primary New Reservation shortcut.
    cy.contains('button.btn-primary', 'New Reservation')
      .should('be.visible')
      .click();
    cy.location('hash').should('eq', '#list');
    cy.get('.modal[role="dialog"]').should('be.visible');
    cy.contains('.modal-title', 'New reservation').should('be.visible');
  });

  it('names placeholder-titled reservations after the reserved tool or area', () => {
    mountApp({
      hash: 'list',
      reservations: () => [
        reservationFixture({ referenceNumber: 'B1', resourceId: 1, title: 'Reservation' }),
        reservationFixture({
          referenceNumber: 'B2',
          resourceId: 1,
          userId: 'user-3',
          title: 'Reservation',
          startDate: localIso(futureDay(2), 10, 0),
          endDate: localIso(futureDay(2), 12, 0)
        }),
        reservationFixture({
          referenceNumber: 'B3',
          resourceId: 2,
          userId: 'user-3',
          title: 'Reservation',
          startDate: localIso(futureDay(2), 10, 0),
          endDate: localIso(futureDay(2), 12, 0)
        })
      ]
    });

    cy.get('tr.reservation-row').eq(0).find('td').eq(3).should('have.text', 'Table Saw');
    cy.get('tr.reservation-row')
      .eq(1)
      .find('td')
      .eq(3)
      .should('have.text', 'Woodshop (2 tools)');
  });

  it('snaps to a reservation in the list when clicking the calendar', () => {
    mountApp({ hash: 'calendar' });

    cy.contains('button.cal-event', 'Grace Hopper').click();
    cy.location('hash').should('eq', '#list');
    cy.get('input[type="date"]').should('have.value', isoKeyForDay(futureDay(2)));
    cy.contains('tr.reservation-row', 'Grace Hopper').should('have.class', 'focused');
    cy.contains('h2', 'Edit reservation').should('not.exist');
  });

  it('snaps to the hidden reservations when clicking the more link', () => {
    const day = futureDay(1);
    const bookings = [
      [9, 10],
      [10, 11],
      [11, 12],
      [12, 13],
      [13, 14]
    ].map(([start, end], index) =>
      reservationFixture({
        referenceNumber: `M${index}`,
        resourceId: 1,
        startDate: localIso(day, start, 0),
        endDate: localIso(day, end, 0)
      })
    );
    mountApp({ hash: 'calendar', reservations: () => bookings });

    cy.contains('button', '+2 more reservations').click();
    cy.location('hash').should('eq', '#list');
    cy.get('input[type="date"]').should('have.value', isoKeyForDay(day));
    cy.get('tr.reservation-row.focused')
      .should('have.length', 1)
      .and('contain', '12:00 PM – 1:00 PM');
  });

  it('keeps white calendar text readable over light area colours', () => {
    mountApp({ hash: 'calendar' });

    cy.contains('button.cal-event', 'Ada Lovelace')
      .invoke('css', 'background-color')
      .then((background) => {
        expect(luminanceOf(background)).to.be.at.most(0.2);
      });
    cy.contains('button.cal-event', 'Grace Hopper')
      .invoke('css', 'background-color')
      .then((background) => {
        expect(luminanceOf(background)).to.be.at.most(0.2);
      });
  });

  it('groups calendar events that start at the same time in the same area', () => {
    const day = futureDay(1);
    const graceWoodshop = reservationFixture({
      referenceNumber: 'G2',
      resourceId: 3,
      userId: 'user-2',
      user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
      title: 'Grace Hopper',
      startDate: localIso(day, 10, 0),
      endDate: localIso(day, 11, 0),
      resource: { ...resourceSnapshot(3), resourceId: 3 }
    });
    const graceMetal = reservationFixture({
      referenceNumber: 'G3',
      resourceId: 4,
      userId: 'user-2',
      user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
      title: 'Grace Hopper',
      startDate: localIso(day, 10, 0),
      endDate: localIso(day, 12, 0),
      resource: { ...resourceSnapshot(4), resourceId: 4 }
    });
    const adaSaw = reservationFixture({
      referenceNumber: 'A1',
      resourceId: 1,
      startDate: localIso(day, 10, 0),
      endDate: localIso(day, 12, 0)
    });
    const adaPlaner = reservationFixture({
      referenceNumber: 'A2',
      resourceId: 2,
      startDate: localIso(day, 10, 0),
      endDate: localIso(day, 12, 0)
    });
    mountApp({
      hash: 'calendar',
      reservations: () => [adaSaw, adaPlaner, graceWoodshop, graceMetal]
    });

    // Woodshop bookings at 10:00 merge across users and end times; the Metal
    // booking at the same time stays its own event.
    cy.get('button.cal-event').should('have.length', 2);
    cy.contains('button.cal-event', 'Ada Lovelace, Grace Hopper')
      .should('be.visible')
      .and('not.have.class', 'not-mine')
      .within(() => {
        cy.get('.badge').should('contain', '3');
      });
    cy.contains('button.cal-event', 'Grace Hopper')
      .should('have.class', 'not-mine')
      .within(() => {
        cy.get('.badge').should('not.exist');
      });
  });

  it('mutes other members\' calendar events instead of toggling a show-all checkbox', () => {
    mountApp({ hash: 'calendar' });

    cy.get('#show-all').should('not.exist');
    cy.contains('label', 'Show all reservations').should('not.exist');
    cy.contains('button.cal-event', 'Grace Hopper')
      .should('have.class', 'not-mine')
      .invoke('css', 'filter')
      .should('contain', 'grayscale');
    cy.contains('button.cal-event', 'Ada Lovelace').should('not.have.class', 'not-mine');

    // The calendar now always asks for every reservation.
    cy.intercept('GET', '**/api/reservations*', {
      body: { reservations: reservationFixtures() }
    }).as('calendarReservations');
    cy.contains('button', 'Next ›').click();
    cy.wait('@calendarReservations').then((interception) => {
      const params = new URL(interception.request.url).searchParams;
      expect(params.get('mine')).to.equal('0');
    });
  });

  it('preloads tool images as soon as resources load', () => {
    cy.intercept('GET', '**/tool-images/*.png', { body: tinyPng() }).as('toolImage');
    mountApp({ hash: 'calendar', resources: resourcesWithImages });

    cy.wait('@toolImage');
    cy.wait('@toolImage');
    cy.get('@toolImage.all').should('have.length', 2);
  });

  it('keeps each selected tool preview attached to its own tool', () => {
    cy.intercept('GET', '**/tool-images/*.png', { body: tinyPng() });
    mountApp({ hash: 'calendar', resources: resourcesWithImages });
    openNewReservationModal();

    // Pick the later tool first so the next selection inserts ahead of it.
    cy.get('input[type="checkbox"][value="2"]').check();
    cy.contains('figure', 'Planer')
      .find('img')
      .then(($img) => {
        const planerImage = $img[0];
        cy.get('input[type="checkbox"][value="1"]').check();
        cy.contains('figure', 'Planer')
          .find('img')
          .should(($next) => {
            expect($next[0]).to.equal(planerImage);
          });
        cy.contains('figure', 'Table Saw')
          .find('img')
          .should('have.attr', 'src')
          .and('contain', 'table-saw.png');
      });
  });

  it('embeds a calendar picker under the reservation date input', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    const tomorrowKey = localKey(tomorrow);
    const thisMonthDay = localKey(new Date(tomorrow.getFullYear(), tomorrow.getMonth(), 15));
    const nextMonthDay = localKey(new Date(tomorrow.getFullYear(), tomorrow.getMonth() + 1, 15));

    // The picker is already visible; no click needed to open it.
    cy.get('.date-picker').scrollIntoView().should('be.visible');
    cy.get('#form-date').should('have.value', tomorrowKey);
    cy.get('.date-picker .picker-day.selected').should('have.attr', 'aria-label', tomorrowKey);

    cy.get(`.date-picker .picker-day[aria-label="${thisMonthDay}"]`).click();
    cy.get('#form-date').should('have.value', thisMonthDay);
    cy.get('.date-picker .picker-day.selected').should('have.attr', 'aria-label', thisMonthDay);

    // Month navigation does not change the chosen date until a day is picked.
    cy.contains('.date-picker button', '›').click();
    cy.get('#form-date').should('have.value', thisMonthDay);
    cy.get(`.date-picker .picker-day[aria-label="${nextMonthDay}"]`).click();
    cy.get('#form-date').should('have.value', nextMonthDay);
  });

  it('notes below the submit button that asterisks mark required fields', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    cy.contains('button', 'Create reservation')
      .parent()
      .next('.required-note')
      .scrollIntoView()
      .should('be.visible')
      .and('have.class', 'text-danger')
      .and('contain', 'indicates required fields');
  });

  it('shows tool colour status in the resources tab', () => {
    mountApp({ hash: 'resources' });

    cy.contains('tbody tr', 'Table Saw').contains('.status-label', 'Green');
    cy.contains('tbody tr', 'Band Saw').find('.status-dot').should('have.class', 'dot-yellow');
    cy.contains('tbody tr', 'Band Saw').contains('.status-label', 'Yellow');
    cy.contains('tbody tr', 'Old Mill').contains('.status-label', 'Red');
  });

  it('sorts the resources tab alphabetically by default and by tool state on demand', () => {
    mountApp({ hash: 'resources' });

    const toolNames = ($cells) => [...$cells].map((cell) => cell.textContent.trim());
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect(toolNames($cells)).to.deep.equal(['Band Saw', 'Old Mill', 'Planer', 'Table Saw']);
    });

    cy.get('#resource-sort').select('area').should('have.value', 'area');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      // Metal before Woodshop, alphabetically within each area.
      expect(toolNames($cells)).to.deep.equal(['Old Mill', 'Band Saw', 'Planer', 'Table Saw']);
    });

    cy.get('#resource-sort').select('state').should('have.value', 'state');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      // Red, then Yellow, then Green, alphabetically within each state.
      expect(toolNames($cells)).to.deep.equal(['Old Mill', 'Band Saw', 'Planer', 'Table Saw']);
    });
  });

  it('links to Airtable instead of toggling tools in the resources tab', () => {
    mountApp({ hash: 'resources' });

    cy.contains('a.edit-tools-link', 'Edit tools in Airtable')
      .should('have.attr', 'href', 'https://airtable.com/appTest/tblTools')
      .and('have.attr', 'target', '_blank');
    cy.get('tbody button').should('not.exist');
    cy.contains('mark unavailable').should('not.exist');
    cy.get('table thead th').should('have.length', 4);
  });

  it('supports back/forward navigation between tabs', () => {
    mountApp({ hash: 'list' });

    cy.contains('button.nav-link', 'Calendar').click();
    cy.location('hash').should('eq', '#calendar');
    cy.get('.calendar-grid').should('be.visible');
    cy.go('back');
    cy.location('hash').should('eq', '#list');
    cy.contains('h2', 'Reservations').should('be.visible');
    cy.go('forward');
    cy.location('hash').should('eq', '#calendar');
    cy.get('.calendar-grid').should('be.visible');
  });

  it('shows the Resources tab to everyone at #resources', () => {
    mountApp({ hash: 'resources', admin: false });

    cy.location('hash').should('eq', '#resources');
    cy.get('.nav-tabs .nav-link.active').should('contain', 'Resources');
    cy.contains('tbody tr', 'Table Saw').should('be.visible');
  });

  it('filters calendar and list reservations by one or more areas', () => {
    const metalBooking = reservationFixture({
      referenceNumber: 'METAL1',
      resourceId: 4,
      userId: 'user-2',
      user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
      title: 'Metal Worker',
      startDate: localIso(futureDay(1), 14, 0),
      endDate: localIso(futureDay(1), 16, 0),
      resource: { ...resourceSnapshot(4), resourceId: 4 }
    });
    mountApp({
      hash: 'calendar',
      reservations: () => [...reservationFixtures(), metalBooking]
    });

    cy.contains('button', 'Filter by area').click();
    cy.get('.area-filter-menu input[value="Metal"]').check();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    cy.contains('button.cal-event', 'Metal Worker').should('be.visible');
    cy.contains('button.cal-event', 'Ada Lovelace').should('not.exist');
    cy.contains('button.cal-event', 'Grace Hopper').should('not.exist');

    // Adding a second area union-filters both.
    cy.get('.area-filter-menu input[value="Woodshop"]').check();
    cy.get('.area-chip').should('have.length', 2);
    cy.contains('button.cal-event', 'Ada Lovelace').should('be.visible');
    cy.contains('button.cal-event', 'Metal Worker').should('be.visible');

    // Clicking outside closes the dropdown; the filter carries over to the list tab.
    cy.get('h1').click();
    cy.get('.area-filter-menu').should('not.exist');
    cy.contains('button.nav-link', 'Reservations').click();
    cy.get('.area-chip').should('have.length', 2);
    cy.contains('tr.reservation-row', 'Metal Worker').should('be.visible');
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');

    // Removing the Woodshop chip leaves only Metal reservations.
    cy.get('.area-chip').eq(1).find('button').click();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    cy.contains('tr.reservation-row', 'Metal Worker').should('be.visible');
    cy.get('tbody').should('not.contain', 'Table Saw');

    cy.contains('button', 'Clear').click();
    cy.get('.area-chip').should('have.length', 0);
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
  });

  it('opens the reservation form as a modal instead of a tab', () => {
    mountApp({ hash: 'calendar' });

    cy.contains('button.nav-link', 'New reservation').click();
    cy.location('hash').should('eq', '#calendar');
    cy.get('.modal[role="dialog"]').should('be.visible');
    cy.get('.modal-backdrop').should('exist');
    cy.contains('.modal-title', 'New reservation').should('be.visible');
    cy.get('.nav-tabs .nav-link.active').should('contain', 'Calendar');

    // Escape closes the modal and reveals the calendar underneath.
    cy.get('body').type('{esc}');
    cy.get('.modal').should('not.exist');
    cy.get('.calendar-grid').should('be.visible');

    // The close button dismisses it too, without leaving the tab.
    cy.contains('button.nav-link', 'New reservation').click();
    cy.get('.modal .btn-close').click();
    cy.get('.modal').should('not.exist');
    cy.location('hash').should('eq', '#calendar');
  });

  it('filters tools, disables red-tagged tools, and shows hour budget', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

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

    cy.contains('button', 'More').click();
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
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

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

  it('hides title, description and limits behind the More chevron', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    const more = cy.contains('button.more-toggle', 'More');
    more.should('have.attr', 'aria-expanded', 'false');
    cy.get('#reservation-more').should('not.exist');
    cy.contains('label', 'Title').should('not.exist');
    cy.contains('label', 'Description').should('not.exist');
    cy.contains('Weekly limit').should('not.exist');

    more.click();
    more.should('have.attr', 'aria-expanded', 'true');
    cy.get('#reservation-more').scrollIntoView().should('be.visible');
    cy.contains('Weekly limit').should('be.visible');
    cy.contains('label', 'Title').scrollIntoView().should('be.visible');
    cy.contains('label', 'Description').scrollIntoView().should('be.visible');

    more.click();
    cy.get('#reservation-more').should('not.exist');
  });

  it('hides title and description for non-admin users and defaults title to name', () => {
    mountApp({ hash: 'calendar', admin: false });
    openNewReservationModal();

    cy.contains('button', 'More').click();
    cy.contains('Weekly limit').should('be.visible');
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
    cy.location('hash').should('eq', '#list');
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.contains('.modal button', 'Update reservation').scrollIntoView().should('be.visible');
    cy.contains('.modal button', 'Cancel').scrollIntoView().should('be.visible');
    cy.contains('.modal button', 'Delete reservation').scrollIntoView().should('be.visible');
    cy.contains('label', 'Table Saw').find('input[type="radio"]').should('be.checked');

    cy.contains('.modal button', 'Cancel').click();
    cy.get('.modal').should('not.exist');
    cy.location('hash').should('eq', '#list');
    cy.contains('h2', 'Reservations').should('be.visible');

    cy.contains('tbody tr', 'Table Saw').click();
    cy.get('#form-start').invoke('val', '11:00').trigger('input');
    cy.get('#form-end').invoke('val', '13:00').trigger('input');
    cy.intercept('PATCH', '**/api/reservations/R1', {
      body: { reservation: reservationFixture({ referenceNumber: 'R1' }) }
    }).as('update');

    cy.contains('.modal button', 'Update reservation').click();
    cy.wait('@update').then((interception) => {
      expect(interception.request.body.resourceId).to.equal(1);
      expect(interception.request.body.startDateTime).to.contain('T11:00:00');
      expect(interception.request.body.endDateTime).to.contain('T13:00:00');
    });
    cy.contains('.toast', 'Reservation updated').should('be.visible');
  });

  it('edits the reservation for a specific tool by clicking its name in the list', () => {
    mountApp({ hash: 'list' });

    // No Edit button remains; the tool names in the Resource cell are the links.
    cy.get('tbody button').contains('Edit').should('not.exist');
    cy.contains('tr.reservation-row', 'Table Saw')
      .find('button.tool-link')
      .should('have.length', 2)
      .and('contain', 'Table Saw')
      .and('contain', 'Planer');

    cy.contains('tr.reservation-row', 'Table Saw')
      .find('button.tool-link')
      .contains('Planer')
      .click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.contains('label', 'Planer').find('input[type="radio"]').should('be.checked');

    cy.get('#form-start').invoke('val', '11:00').trigger('input');
    cy.get('#form-end').invoke('val', '13:00').trigger('input');
    cy.intercept('PATCH', '**/api/reservations/R2', {
      body: { reservation: reservationFixture({ referenceNumber: 'R2', resourceId: 2 }) }
    }).as('updatePlaner');
    cy.contains('.modal button', 'Update reservation').scrollIntoView().click();
    cy.wait('@updatePlaner').then((interception) => {
      expect(interception.request.body.resourceId).to.equal(2);
      expect(interception.request.body.startDateTime).to.contain('T11:00:00');
    });
  });

  it('deletes a reservation while editing after confirmation', () => {
    mountApp({ hash: 'list' });

    cy.contains('tbody tr', 'Grace Hopper').click();
    cy.intercept('DELETE', '**/api/reservations/R3', { body: { ok: true } }).as('delete');
    cy.window().then((win) => cy.stub(win, 'confirm').returns(true));

    cy.contains('.modal button', 'Delete reservation').scrollIntoView().click();
    cy.wait('@delete');
    cy.get('.modal').should('not.exist');
    cy.contains('.toast', 'Reservation cancelled').should('be.visible');
  });

  it('persists the selected tab in the URL hash', () => {
    mountApp({ hash: 'calendar' });

    cy.location('hash').should('eq', '#calendar');
    cy.contains('button', 'Reservations').click();
    cy.location('hash').should('eq', '#list');
    cy.contains('button', 'Resources').click();
    cy.location('hash').should('eq', '#resources');
    cy.contains('button', 'Calendar').click();
    cy.location('hash').should('eq', '#calendar');
  });
});
