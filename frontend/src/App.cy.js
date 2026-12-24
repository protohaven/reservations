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

// The app pins every timestamp to Protohaven's Eastern timezone, so fixtures
// and expectations must use the same zone instead of the browser's locale.
const TIME_ZONE = 'America/New_York';
const LOCALE = 'en-US';

function zonedParts(value) {
  const date = value instanceof Date ? value : new Date(value);
  const parts = new Intl.DateTimeFormat(LOCALE, {
    timeZone: TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23'
  }).formatToParts(date);
  const result = {};
  for (const part of parts) {
    if (part.type !== 'literal') result[part.type] = Number(part.value);
  }
  return result;
}

function easternKey(value) {
  const date = value instanceof Date ? value : new Date(value);
  const { year, month, day } = zonedParts(date);
  return keyFromParts(year, month - 1, day);
}

function keyParts(key) {
  const [y, m, d] = String(key).split('-').map(Number);
  return { year: y, month: (m || 1) - 1, day: d || 1 };
}

function keyFromParts(year, month, day) {
  const date = new Date(Date.UTC(year, month, day));
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(
    date.getUTCDate()
  ).padStart(2, '0')}`;
}

function shiftKey(key, days) {
  const { year, month, day } = keyParts(key);
  return keyFromParts(year, month, day + days);
}

function easternOffsetMs(date) {
  const parts = zonedParts(date);
  const wallAsUtc = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second
  );
  return wallAsUtc - date.getTime();
}

// Build an ISO instant for a wall-clock time in Eastern time.
function easternIso(year, month, day, hour, minute = 0) {
  const wallUtc = Date.UTC(year, month, day, hour, minute, 0);
  let utc = wallUtc;
  for (let i = 0; i < 3; i += 1) {
    const next = wallUtc - easternOffsetMs(new Date(utc));
    if (next === utc) break;
    utc = next;
  }
  return new Date(utc).toISOString();
}

function localIso(day, hour, minute = 0) {
  const now = zonedParts(new Date());
  return easternIso(now.year, now.month - 1, day, hour, minute);
}

// The reservations list hides past dates, so fixtures live on days that are
// both >= today and inside the current month.
function futureDay(offset) {
  const now = zonedParts(new Date());
  const lastDay = new Date(Date.UTC(now.year, now.month, 0)).getUTCDate();
  return Math.min(now.day + offset, lastDay);
}

function relativeIso(dayOffset, hour, minute = 0) {
  const now = zonedParts(new Date());
  const date = new Date(Date.UTC(now.year, now.month - 1, now.day + dayOffset));
  return easternIso(
    date.getUTCFullYear(),
    date.getUTCMonth(),
    date.getUTCDate(),
    hour,
    minute
  );
}

function isoKeyForDay(day) {
  const now = zonedParts(new Date());
  return keyFromParts(now.year, now.month - 1, day);
}

function isoKeyForOffset(dayOffset) {
  return shiftKey(easternKey(new Date()), dayOffset);
}

// Mirrors the Tools tab's "Next reservation" column formatting.
function nextReservationLabel(iso) {
  const date = new Date(iso);
  const day = new Intl.DateTimeFormat(LOCALE, {
    timeZone: TIME_ZONE,
    month: 'short',
    day: 'numeric'
  }).format(date);
  const time = new Intl.DateTimeFormat(LOCALE, {
    timeZone: TIME_ZONE,
    hour: 'numeric',
    minute: '2-digit'
  }).format(date);
  return `${day}, ${time}`;
}

function channelsOf(cssColor) {
  return cssColor.match(/\d+/g).slice(0, 3).map(Number);
}

// A colour's chroma (brightest channel minus darkest): smaller means less
// saturated, which is how other members' bookings are de-emphasised.
function chromaOf(cssColor) {
  const channels = channelsOf(cssColor);
  return Math.max(...channels) - Math.min(...channels);
}

function relativeLuminanceOf(cssColor) {
  const channel = (value) => {
    const c = value / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const [r, g, b] = channelsOf(cssColor);
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

function contrastRatioOf(foreground, background) {
  const a = relativeLuminanceOf(foreground);
  const b = relativeLuminanceOf(background);
  const [high, low] = a >= b ? [a, b] : [b, a];
  return (high + 0.05) / (low + 0.05);
}

// Mirrors the day heading the reservations list shows above a single day.
function dayHeading(key) {
  const { year, month, day } = keyParts(key);
  return new Intl.DateTimeFormat(LOCALE, {
    timeZone: 'UTC',
    weekday: 'long',
    month: 'long',
    day: 'numeric'
  }).format(new Date(Date.UTC(year, month, day)));
}

// The reservations list shows one day at a time, so specs that assert on
// fixtures booked on a later day scrub the day strip there first.
function openListDay(dayKey = isoKeyForOffset(1)) {
  cy.get(`.day-scrubber [data-scrub-day="${dayKey}"]`).click();
  cy.get(`.day-scrubber [data-scrub-day="${dayKey}"]`).should('have.class', 'active');
}

// Phones hide the day strip, so the date field does the stepping there.
function openListDayByDate(dayKey) {
  cy.get('input.list-date-input').invoke('val', dayKey).trigger('change');
  cy.get('input.list-date-input').should('have.value', dayKey);
  cy.get('.day-view-heading h3').should('have.text', dayHeading(dayKey));
}

function resourcesFixture() {
  return [
    {
      resourceId: 1,
      name: 'Table Saw',
      statusId: 1,
      status: 'green',
      statusText: 'Working Normally',
      area: 'Woodshop',
      toolCode: 'TS1',
      color: '#68c8e1',
      customAttributes: [],
      tutorialUrl: 'https://learn.example.org/table-saw',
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
      statusText: 'Needs a new blade',
      area: 'Woodshop',
      toolCode: 'BS1',
      color: '#ffc107',
      customAttributes: [],
      historyUrl: 'https://example.com/history/band-saw',
      tutorialUrl: 'https://learn.example.org/band-saw',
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

function setHash(hash, search = '') {
  cy.window().then((win) => {
    win.history.replaceState(null, '', `${win.location.pathname}${search}${hash ? `#${hash}` : ''}`);
  });
}

// A timeline row must sit beside its own label, and every bar must stay inside
// the row it belongs to (rather than being laid out against the whole chart).
function expectGanttRowsAligned($gantt) {
  const rows = [...$gantt[0].querySelectorAll('.gantt-row')];
  const labels = [...$gantt[0].querySelectorAll('.gantt-row-label')];
  expect(rows.length).to.equal(labels.length);
  rows.forEach((row, index) => {
    const rowRect = row.getBoundingClientRect();
    const labelRect = labels[index].getBoundingClientRect();
    expect(Math.abs(rowRect.top - labelRect.top), `row ${index} beside its label`).to.be.lessThan(
      1
    );
    expect(Math.abs(rowRect.height - labelRect.height)).to.be.lessThan(1);
    [...row.querySelectorAll('.gantt-bar')].forEach((bar) => {
      const barRect = bar.getBoundingClientRect();
      expect(barRect.top, `bar ${index} inside its row`).to.be.at.least(rowRect.top - 0.5);
      expect(barRect.bottom, `bar ${index} inside its row`).to.be.at.most(rowRect.bottom + 0.5);
    });
  });
  const axis = $gantt[0].querySelector('.gantt-axis .gantt-track');
  if (axis) {
    const axisRect = axis.getBoundingClientRect();
    const ticks = [...axis.querySelectorAll('.gantt-tick')];
    ticks.forEach((tick) => {
      const rect = tick.getBoundingClientRect();
      expect(rect.top).to.be.at.least(axisRect.top - 0.5);
      expect(rect.bottom).to.be.at.most(axisRect.bottom + 0.5);
    });
    rows.forEach((row) => {
      const track = row.querySelector('.gantt-track').getBoundingClientRect();
      expect(track.left).to.be.closeTo(axisRect.left, 1);
      expect(track.width).to.be.closeTo(axisRect.width, 1);
    });
  }
}

// The timelines only span opening hours, so the current-time anchor is only
// drawn while the shop is open.
function withinOpeningHours() {
  const { hour } = zonedParts(new Date());
  return hour >= BUSINESS_HOURS.start && hour < BUSINESS_HOURS.end;
}

function openNewReservationModal() {
  cy.contains('button.btn-primary', 'New Reservation').click();
  cy.get('.modal[role="dialog"]').should('be.visible');
}

function mountApp({
  loggedIn = true,
  admin = true,
  roles = null,
  hash = 'calendar',
  search = '',
  reservations = reservationFixtures,
  resources = resourcesFixture,
  areas = areasFixture,
  limits = limitsFixture,
  bookedReservationUrl = 'https://reserve.protohaven.org/Web/reservation/?rn={reference}',
  bookedSync = { enabled: true, pushEnabled: true, intervalSeconds: 1800 }
} = {}) {
  cy.intercept('GET', '**/api/config', {
    body: {
      appName: 'Protohaven Reservations',
      oidcEnabled: false,
      devMode: true,
      loggedIn,
      resourceAdminUrl: 'https://airtable.com/appTest/tblTools',
      bookedReservationUrl,
      bookedSync,
      businessHours: BUSINESS_HOURS
    }
  }).as('config');
  cy.intercept('GET', '**/api/me', {
    body: {
      user: { ...ME, roles: roles || (admin ? ['Admin'] : ['Member']), isAdmin: admin },
      admin
    }
  }).as('me');
  cy.intercept('GET', '**/api/resources', { body: { resources: resources() } }).as('resources');
  cy.intercept('GET', '**/api/areas', { body: { areas: areas() } }).as('areas');
  cy.intercept('GET', '**/api/reservations*', {
    body: { reservations: reservations() }
  }).as('reservations');
  cy.intercept('GET', '**/api/limits', { body: { limits: limits() } }).as('limits');

  setHash(hash, search);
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
    openListDay();

    cy.get('table thead').should('not.exist');
    cy.contains('th', 'Time').should('not.exist');
    cy.contains('th', 'Resource').should('not.exist');
    cy.contains('th', 'User').should('not.exist');

    cy.contains('tbody tr.reservation-row', 'Table Saw')
      .should('contain', 'Planer')
      .and('contain', '2h')
      .and('contain', 'Ada Lovelace')
      .and('not.contain', '2 tools')
      .and('not.contain', 'grace@example.org');

    // The next day's booking is a scrub away, with its own duration.
    openListDay(isoKeyForOffset(2));
    cy.contains('tbody tr.reservation-row', 'Grace Hopper').should('contain', '2h 30m');
  });

  it('gives the one viewed day the whole list with time-only rows', () => {
    mountApp({ hash: 'list' });

    // Today is the default day, badged as such.
    cy.get('.day-view-heading').should('contain', 'Today');
    cy.get('input.list-date-input').should('have.value', isoKeyForOffset(0));

    const dayKey = isoKeyForDay(futureDay(1));
    openListDay(dayKey);
    cy.get('.day-view-heading h3').should('have.text', dayHeading(dayKey));
    cy.contains('tr.reservation-row', 'Table Saw')
      .find('td')
      .first()
      .invoke('text')
      .should('match', /^\s*10:00\s?[AP]M\s–\s12:00\s?[AP]M\s*$/i);

    // The day after's booking is a scrub away rather than stacked below.
    cy.get('tr.reservation-row').should('have.length', 1);
    cy.get('tbody').should('not.contain', 'Band Saw');
  });

  it('shows one day at a time and marks the booked days on a horizontal strip', () => {
    mountApp({
      hash: 'list',
      reservations: () => [
        reservationFixture({
          referenceNumber: 'E1',
          resourceId: 1,
          startDate: relativeIso(0, 10, 0),
          endDate: relativeIso(0, 12, 0)
        }),
        reservationFixture({
          referenceNumber: 'E2',
          resourceId: 2,
          startDate: relativeIso(2, 10, 0),
          endDate: relativeIso(2, 12, 0)
        })
      ]
    });

    // Two weeks of days run left to right, with today's chip active.
    cy.get('.day-scrubber [data-scrub-day]').should('have.length', 14);
    cy.get(`[data-scrub-day="${isoKeyForOffset(0)}"]`)
      .should('have.class', 'active')
      .and('have.class', 'today')
      .and('have.class', 'booked');
    cy.get(`[data-scrub-day="${isoKeyForOffset(1)}"]`).should('not.have.class', 'booked');
    cy.get(`[data-scrub-day="${isoKeyForOffset(2)}"]`).should('have.class', 'booked');

    // Only today's booking is on screen.
    cy.contains('tr.reservation-row', 'Table Saw').should('have.length', 1);
    cy.get('tbody').should('not.contain', 'Planer');

    // Stepping to the empty day in between shows it as empty, timeline and all.
    cy.get(`[data-scrub-day="${isoKeyForOffset(1)}"]`).click();
    cy.get(`[data-scrub-day="${isoKeyForOffset(1)}"]`).should('have.class', 'active');
    cy.get('.empty-day').should('contain', 'No reservations');
    cy.get('tr.reservation-row').should('not.exist');
    cy.get('[data-gantt="day"]').should('not.exist');

    // Dragging across the strip scrubs the days left to right. Pointer events
    // are dispatched at the centre of the day being dragged to: cy.trigger()
    // moves the point to the element's own middle, and the strip slides on a
    // narrow screen, so the chip is scrolled into view first.
    cy.get(`[data-scrub-day="${isoKeyForOffset(2)}"]`).then(($target) => {
      $target[0].scrollIntoView({ block: 'nearest', inline: 'center' });
    });
    cy.window().then((win) => {
      const doc = win.document;
      const chip = (key) => doc.querySelector(`[data-scrub-day="${key}"]`);
      const centre = (key) => {
        const rect = chip(key).getBoundingClientRect();
        return [Math.round(rect.left + rect.width / 2), Math.round(rect.top + rect.height / 2)];
      };
      const fire = (type, target, [x, y]) =>
        target.dispatchEvent(
          new win.PointerEvent(type, {
            bubbles: true,
            cancelable: true,
            clientX: x,
            clientY: y,
            pointerId: 1,
            pointerType: 'mouse',
            button: 0
          })
        );
      fire('pointerdown', chip(isoKeyForOffset(1)), centre(isoKeyForOffset(1)));
      fire('pointermove', doc.body, centre(isoKeyForOffset(2)));
    });
    cy.get(`[data-scrub-day="${isoKeyForOffset(2)}"]`).should('have.class', 'active');
    cy.get('.day-view-heading h3').should('have.text', dayHeading(isoKeyForOffset(2)));

    // Releasing the pointer ends the scrub: moving over other days no longer
    // changes the day on screen.
    cy.window().then((win) => {
      const doc = win.document;
      const chip = doc.querySelector(`[data-scrub-day="${isoKeyForOffset(0)}"]`);
      chip.scrollIntoView({ block: 'nearest', inline: 'center' });
      const rect = chip.getBoundingClientRect();
      doc.body.dispatchEvent(
        new win.PointerEvent('pointerup', { bubbles: true, pointerId: 1, pointerType: 'mouse' })
      );
      doc.body.dispatchEvent(
        new win.PointerEvent('pointermove', {
          bubbles: true,
          clientX: Math.round(rect.left + rect.width / 2),
          clientY: Math.round(rect.top + rect.height / 2),
          pointerId: 1,
          pointerType: 'mouse',
          button: 0
        })
      );
    });
    cy.get(`[data-scrub-day="${isoKeyForOffset(2)}"]`).should('have.class', 'active');
    cy.get('.day-view-heading h3').should('have.text', dayHeading(isoKeyForOffset(2)));

    // The Prev/Next buttons step a day at a time and keep the strip in step.
    cy.contains('button', /Next/).click();
    cy.get(`[data-scrub-day="${isoKeyForOffset(3)}"]`).should('have.class', 'active');
    cy.contains('button', /Prev/).click();
    cy.get(`[data-scrub-day="${isoKeyForOffset(2)}"]`).should('have.class', 'active');
  });

  it('prefills a new reservation from the list to the day being viewed', () => {
    mountApp({ hash: 'list' });

    const viewedDay = isoKeyForOffset(4);
    cy.intercept('GET', '**/api/reservations*', { body: { reservations: [] } }).as('emptyDay');
    cy.get('input.list-date-input').invoke('val', viewedDay).trigger('change');
    cy.wait('@emptyDay');

    // The viewed day is on screen even when nothing is booked on it.
    cy.get('.day-view-heading h3').should('have.text', dayHeading(viewedDay));
    cy.get('.empty-day').should('contain', 'No reservations');
    cy.get(`[data-scrub-day="${viewedDay}"]`).should('have.class', 'active');

    cy.contains('button.btn-primary', 'New Reservation').click();
    cy.get('.modal[role="dialog"]').should('be.visible');
    cy.get('#form-date').should('have.value', viewedDay);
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

    // The list opens on today, so neither the past booking nor tomorrow's shows.
    cy.get('.day-view-heading').should('contain', 'Today');
    cy.get('body').should('not.contain', 'Past Person');

    const yesterdayKey = isoKeyForOffset(-1);
    cy.intercept('GET', '**/api/reservations*', {
      body: { reservations: [pastReservation] }
    }).as('past');
    cy.get('input[type="date"]').invoke('val', yesterdayKey).trigger('change');
    cy.wait('@past').then((interception) => {
      const params = new URL(interception.request.url).searchParams;
      // A week of slack before the anchor keeps stepping back a day or two
      // from refetching, and the list still reaches a month ahead.
      expect(params.get('start')).to.equal(`${shiftKey(yesterdayKey, -7)}T00:00:00`);
      expect(params.get('end')).to.equal(`${shiftKey(yesterdayKey, 30)}T23:59:59`);
    });
    cy.contains('tr.reservation-row', 'Past Person').should('be.visible');
    cy.get('.day-view-heading h3').should('have.text', dayHeading(yesterdayKey));

    // Live in the past, today is only a button away.
    cy.contains('button', 'Today').click();
    cy.get('input[type="date"]').should('have.value', isoKeyForOffset(0));
    cy.get('.day-view-heading').should('contain', 'Today');
  });

  it('reopens the list on the day named in the URL anchor', () => {
    const dayKey = isoKeyForOffset(2);
    mountApp({ hash: `list/${dayKey}` });

    cy.get('input.list-date-input').should('have.value', dayKey);
    cy.get('.day-view-heading h3').should('have.text', dayHeading(dayKey));
    cy.get(`[data-scrub-day="${dayKey}"]`).should('have.class', 'active');
    cy.location('hash').should('eq', `#list/${dayKey}`);
  });

  it('keeps the viewed list day in the URL anchor as the day changes', () => {
    mountApp({ hash: 'list' });

    // The default day is today, named in the anchor rather than left implicit.
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(0)}`);

    cy.contains('button', /Next/).click();
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(1)}`);
    cy.get('input.list-date-input').invoke('val', isoKeyForOffset(3)).trigger('change');
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(3)}`);
    cy.contains('button', 'Today').click();
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(0)}`);

    // Switching tabs keeps the viewed day, so returning to the list reopens it.
    openListDay(isoKeyForOffset(1));
    cy.contains('button.nav-link', 'Tools').click();
    cy.location('hash').should('eq', '#resources');
    cy.contains('button.nav-link', 'Reservations').click();
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(1)}`);
    cy.get('input.list-date-input').should('have.value', isoKeyForOffset(1));
  });

  it('lists every reservation with the current user\'s own rows highlighted', () => {
    mountApp({ hash: 'list' });
    openListDay();

    cy.get('#show-all-list').should('not.exist');
    cy.contains('label', 'Show all reservations').should('not.exist');

    cy.contains('tr.reservation-row', 'Table Saw')
      .should('have.class', 'mine')
      .and('not.have.class', 'other-user')
      .find('td')
      .first()
      .invoke('css', 'background-color')
      .should('not.equal', 'rgba(0, 0, 0, 0)');
    // Another member's booking lands on its own day, flagged as not mine.
    openListDay(isoKeyForOffset(2));
    cy.contains('tr.reservation-row', 'Grace Hopper')
      .should('have.class', 'other-user')
      .and('not.have.class', 'mine');

    // Stepping to a day outside the fetched window reloads with every
    // member's reservations (mine=0), not just the signed-in member's own.
    cy.intercept('GET', '**/api/reservations*', {
      body: { reservations: reservationFixtures() }
    }).as('listReload');
    cy.get('input.list-date-input').invoke('val', isoKeyForOffset(20)).trigger('change');
    cy.wait('@listReload').then((interception) => {
      const params = new URL(interception.request.url).searchParams;
      expect(params.get('mine')).to.equal('0');
    });

    // The New Reservation shortcut lives in the tab bar, outside the tabs.
    cy.contains('button.btn-primary', 'New Reservation')
      .should('be.visible')
      .click();
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(20)}`);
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
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0)
        }),
        reservationFixture({
          referenceNumber: 'B3',
          resourceId: 2,
          userId: 'user-3',
          title: 'Reservation',
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0)
        })
      ]
    });
    openListDay();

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
    cy.location('hash').should('eq', `#list/${isoKeyForDay(futureDay(2))}`);
    cy.get('input[type="date"]').should('have.value', isoKeyForDay(futureDay(2)));
    cy.contains('tr.reservation-row', 'Grace Hopper').should('have.class', 'focused');
    cy.contains('h2', 'Edit reservation').should('not.exist');
  });

  it('opens the reservations list for a calendar day when clicking its empty space', () => {
    mountApp({ hash: 'calendar' });

    cy.get('.calendar-grid:not(.day-head) .day-cell').then(($cells) => {
      const cell = [...$cells].find(
        (el) => el.querySelectorAll('button.cal-event, button.more').length === 0
      );
      const dayKey = cell.getAttribute('data-day');
      cy.wrap(cell).click();
      cy.location('hash').should('eq', `#list/${dayKey}`);
      cy.get('input[type="date"]').should('have.value', dayKey);
      cy.get('.modal[role="dialog"]').should('not.exist');
    });
  });

  it('opens the day list without focusing a reservation when clicking empty space on a booked day', () => {
    mountApp({ hash: 'calendar' });

    const dayKey = isoKeyForDay(futureDay(1));
    cy.get(`.day-cell[data-day="${dayKey}"]`).click('bottomRight');
    cy.location('hash').should('eq', `#list/${dayKey}`);
    cy.get('input[type="date"]').should('have.value', dayKey);
    cy.get('tr.reservation-row.focused').should('not.exist');
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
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
    cy.location('hash').should('eq', `#list/${isoKeyForDay(day)}`);
    cy.get('input[type="date"]').should('have.value', isoKeyForDay(day));
    cy.get('tr.reservation-row.focused')
      .should('have.length', 1)
      .and('contain', '12:00 PM – 1:00 PM');
  });

  it('picks readable text over each area colour', () => {
    mountApp({ hash: 'calendar' });

    // Woodshop's light blue takes dark text, Metal's red takes white; both
    // clear the contrast bar instead of every block being darkened to suit
    // white text.
    cy.get('button.cal-event').should('have.length.at.least', 2);
    cy.get('button.cal-event').then(($events) => {
      [...$events].forEach((event) => {
        const style = window.getComputedStyle(event);
        expect(
          contrastRatioOf(style.color, style.backgroundColor),
          `${event.textContent.trim()} text on its area colour`
        ).to.be.at.least(4.5);
      });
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

  it('desaturates other members\' calendar events instead of toggling a show-all checkbox', () => {
    mountApp({ hash: 'calendar' });

    cy.get('#show-all').should('not.exist');
    cy.contains('label', 'Show all reservations').should('not.exist');
    cy.contains('button.cal-event', 'Ada Lovelace')
      .should('have.class', 'mine')
      .and('not.have.class', 'not-mine');

    // Ada's and Grace's bookings are both in Woodshop, so they carry the same
    // hue; the other member's block arrives slightly desaturated — still
    // colourful, never greyed out.
    cy.contains('button.cal-event', 'Grace Hopper')
      .should('have.class', 'not-mine')
      .and('not.have.class', 'mine')
      .invoke('css', 'background-color')
      .then((theirs) => {
        cy.contains('button.cal-event', 'Ada Lovelace')
          .invoke('css', 'background-color')
          .then((mine) => {
            expect(chromaOf(theirs)).to.be.greaterThan(10);
            expect(chromaOf(theirs)).to.be.lessThan(chromaOf(mine));
          });
      });
    cy.contains('button.cal-event', 'Grace Hopper')
      .invoke('css', 'filter')
      .should('not.contain', 'grayscale');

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

  it('updates the calendar month heading with the previous and next buttons', () => {
    mountApp({ hash: 'calendar' });

    const label = (year, month) =>
      new Intl.DateTimeFormat(LOCALE, {
        timeZone: 'UTC',
        month: 'long',
        year: 'numeric'
      }).format(new Date(Date.UTC(year, month, 1)));
    const now = zonedParts(new Date());
    const current = label(now.year, now.month - 1);
    const next = label(now.year, now.month);
    const previous = label(now.year, now.month - 2);

    cy.get('.calendar-view h2').should('have.text', current);
    cy.contains('button', 'Next ›').click();
    cy.get('.calendar-view h2').should('have.text', next);
    cy.contains('button', '‹ Previous').click();
    cy.get('.calendar-view h2').should('have.text', current);
    cy.contains('button', '‹ Previous').click();
    cy.get('.calendar-view h2').should('have.text', previous);
  });

  it('persists the shown calendar month in the URL across reloads', () => {
    mountApp({ hash: 'calendar' });

    const label = (year, month) =>
      new Intl.DateTimeFormat(LOCALE, {
        timeZone: 'UTC',
        month: 'long',
        year: 'numeric'
      }).format(new Date(Date.UTC(year, month, 1)));
    const now = zonedParts(new Date());
    // `now.month` is 1-based, so passing it as a 0-based month names the next one.
    const nextKey = keyFromParts(now.year, now.month, 1).slice(0, 7);
    const nextLabel = label(now.year, now.month);

    // The current month is the default, so it stays out of the query string.
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).has('month')).to.equal(false);
    });
    cy.contains('button', 'Next ›').click();
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).get('month')).to.equal(nextKey);
    });

    // Mounting again picks the month back up from the URL, like a reload.
    cy.mount(App);
    cy.get('.calendar-view h2').should('have.text', nextLabel);

    // Stepping back to the current month drops it from the URL again.
    cy.contains('button', '‹ Previous').click();
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).has('month')).to.equal(false);
    });
  });

  it('preloads tool images as soon as resources load', () => {
    cy.intercept('GET', '**/tool-images/*.png', { body: tinyPng() }).as('toolImage');
    mountApp({ hash: 'calendar', resources: resourcesWithImages });

    cy.wait('@toolImage');
    cy.wait('@toolImage');
    cy.get('@toolImage.all').should('have.length', 2);
  });

  it('keeps each tool preview attached to its own picker row', () => {
    cy.intercept('GET', '**/tool-images/*.png', { body: tinyPng() });
    mountApp({ hash: 'calendar', resources: resourcesWithImages });
    openNewReservationModal();

    // Selecting a tool ticks its own row instead of building a second list, so
    // the photo never has to move between rows.
    cy.contains('.tool-option', 'Planer')
      .find('img')
      .then(($img) => {
        const planerImage = $img[0];
        cy.get('input[type="checkbox"][value="1"]').check();
        cy.contains('.tool-option', 'Planer')
          .find('img')
          .should(($next) => {
            expect($next[0]).to.equal(planerImage);
          });
        cy.contains('.tool-option', 'Table Saw')
          .find('img')
          .should('have.attr', 'src')
          .and('contain', 'table-saw.png');
      });
    cy.get('.tool-option').should('have.length', 4);
  });

  it('shows every tool as a rich, checkable row with tutorial and history icons', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // One row per tool, each with its checkbox, colour dot, name, area and
    // Status Message wording from Airtable (falling back to the colour name).
    cy.get('.tool-option').should('have.length', 4);
    cy.contains('.tool-option', 'Table Saw')
      .find('.selected-tool-status')
      .should('have.text', 'Working Normally');
    cy.contains('.tool-option', 'Table Saw')
      .find('.selected-tool-name .status-dot')
      .should('have.class', 'dot-green');
    cy.contains('.tool-option', 'Band Saw')
      .find('.selected-tool-name .status-dot')
      .should('have.class', 'dot-yellow');
    cy.contains('.tool-option', 'Band Saw')
      .find('.selected-tool-status')
      .should('have.text', 'Needs a new blade');
    cy.contains('.tool-option', 'Planer')
      .find('.selected-tool-status')
      .should('have.text', 'Green');
    cy.contains('.tool-option', 'Table Saw')
      .find('.selected-tool-label')
      .should('contain', 'Woodshop');

    // Selection happens in place: ticking a row checks it and counts it.
    cy.contains('.tool-option', 'Table Saw').find('input[type="checkbox"]').check();
    cy.contains('.tool-option', 'Band Saw').find('input[type="checkbox"]').check();
    cy.contains('.tool-option', 'Planer').find('input[type="checkbox"]').check();
    cy.get('.tool-option.selected').should('have.length', 3);
    cy.contains('p.selected-count', '3 tool(s) selected').should('exist');

    // Ticked tools gather at the top of the list, keeping their usual order.
    cy.get('.tool-option').then(($rows) => {
      const names = [...$rows].map((row) => row.querySelector('strong').textContent.trim());
      expect(names).to.deep.equal(['Band Saw', 'Planer', 'Table Saw', 'Old Mill']);
    });

    // Unticking sends the tool back down into the unselected group.
    cy.contains('.tool-option', 'Band Saw').find('input[type="checkbox"]').uncheck();
    cy.get('.tool-option').then(($rows) => {
      const names = [...$rows].map((row) => row.querySelector('strong').textContent.trim());
      expect(names).to.deep.equal(['Planer', 'Table Saw', 'Band Saw', 'Old Mill']);
    });
    cy.contains('.tool-option', 'Band Saw').find('input[type="checkbox"]').check();

    // The picker rows carry the tool's tutorial and maintenance history icons,
    // each only where the tool actually has that link.
    cy.contains('.tool-option', 'Table Saw')
      .find('a.tutorial-link')
      .should('have.attr', 'href', 'https://learn.example.org/table-saw')
      .and('have.attr', 'target', '_blank')
      .and('have.attr', 'aria-label', 'Table Saw tutorial');
    cy.contains('.tool-option', 'Table Saw').find('a.history-link').should('not.exist');
    cy.contains('.tool-option', 'Band Saw')
      .find('a.history-link')
      .should('have.attr', 'href', 'https://example.com/history/band-saw')
      .and('have.attr', 'aria-label', 'Band Saw maintenance history');
    cy.contains('.tool-option', 'Band Saw').find('a.tutorial-link').should('exist');
    cy.contains('.tool-option', 'Planer').find('a').should('not.exist');
    cy.contains('.tool-option', 'Old Mill').find('a.tutorial-link').should('not.exist');
    cy.contains('.tool-option', 'Old Mill')
      .find('a.history-link')
      .should('have.attr', 'href', 'https://example.com/history/old-mill');

    cy.contains('.tool-option', 'Table Saw').then(($row) => {
      const row = $row[0].getBoundingClientRect();
      const name = $row.find('.selected-tool-name')[0].getBoundingClientRect();
      const status = $row.find('.selected-tool-status')[0].getBoundingClientRect();
      // Status sits below the tool name in the same column, inside the row.
      expect(status.top).to.be.greaterThan(name.bottom - 1);
      expect(status.left).to.be.closeTo(name.left, 2);
      expect(status.right).to.be.at.most(row.right);
    });

    cy.viewport(1280, 720);
  });

  it('validates the end time as soon as the reservation times change', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();
    cy.get('.modal .range-error').should('not.exist');

    cy.get('#form-start').invoke('val', '13:00').trigger('input');
    cy.get('#form-end').invoke('val', '11:00').trigger('input');
    cy.get('.modal .range-error')
      .should('be.visible')
      .and('have.text', 'End time must be after start time');
    cy.get('#form-end').should('have.class', 'is-invalid');

    // Equal start and end times are rejected too.
    cy.get('#form-end').invoke('val', '13:00').trigger('input');
    cy.get('.modal .range-error').should('contain', 'End time must be after start time');

    // Fixing the time clears the message immediately.
    cy.get('#form-end').invoke('val', '15:00').trigger('input');
    cy.get('.modal .range-error').should('not.exist');
    cy.get('#form-end').should('not.have.class', 'is-invalid');
  });

  it('validates a multi-day end date on change while editing', () => {
    mountApp({ hash: 'list' });
    openListDay();
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');

    cy.get('#form-multiday').should('not.be.checked');
    cy.get('#form-end-date').should('not.exist');
    cy.get('#form-multiday').check();
    cy.get('#form-end-date').should('be.visible');

    const tomorrowKey = shiftKey(easternKey(new Date()), 1);
    cy.get('#form-end-date').invoke('val', shiftKey(tomorrowKey, -1)).trigger('input');
    cy.get('.modal .range-error')
      .should('be.visible')
      .and('have.text', 'End date must be on or after the start date');

    // Moving the start date past the end date pulls the end date along.
    cy.get('#form-date').invoke('val', shiftKey(tomorrowKey, 1)).trigger('change');
    cy.get('.modal .range-error').should('not.exist');
    cy.get('#form-end-date').should('have.value', shiftKey(tomorrowKey, 1));
  });

  it('creates a multi-day reservation from the end date field', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();
    cy.get('#form-multiday').check();

    // Four days out: the fixtures only book tomorrow and the day after, so the
    // multi-day span has nothing to conflict with.
    const startKey = shiftKey(easternKey(new Date()), 4);
    const endKey = shiftKey(startKey, 2);
    cy.get('#form-date').invoke('val', startKey).trigger('change');
    cy.get('#form-end-date').invoke('val', endKey).trigger('input');
    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    cy.contains('.modal button.more-toggle', 'More').scrollIntoView().click();
    cy.get('#form-start').invoke('val', '10:00').trigger('input');
    cy.get('#form-end').invoke('val', '12:00').trigger('input');
    cy.intercept('POST', '**/api/reservations', {
      body: { reservations: [reservationFixture({ referenceNumber: 'MD1' })] }
    }).as('createMulti');

    cy.contains('.modal button', 'Create reservation').click();
    cy.wait('@createMulti').then((interception) => {
      expect(interception.request.body.startDateTime).to.equal(`${startKey}T10:00:00`);
      expect(interception.request.body.endDateTime).to.equal(`${endKey}T12:00:00`);
    });
  });

  it('selects a multi-day interval with two clicks in the date picker', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();
    cy.get('#form-multiday').check();

    const base = keyParts(shiftKey(easternKey(new Date()), 1));
    const startKey = keyFromParts(base.year, base.month, 5);
    const midKey = keyFromParts(base.year, base.month, 6);
    const endKey = keyFromParts(base.year, base.month, 8);

    cy.contains('.picker-hint', 'Pick the first day, then the last day')
      .scrollIntoView()
      .should('be.visible');
    cy.get(`.date-picker .picker-day[aria-label="${startKey}"]`).click();
    cy.get('#form-date').should('have.value', startKey);
    cy.contains('.picker-hint', 'Now pick the last day').scrollIntoView().should('be.visible');

    cy.get(`.date-picker .picker-day[aria-label="${endKey}"]`).click();
    cy.get('#form-date').should('have.value', startKey);
    cy.get('#form-end-date').should('have.value', endKey);
    cy.get(`.date-picker .picker-day[aria-label="${startKey}"]`).should('have.class', 'selected');
    cy.get(`.date-picker .picker-day[aria-label="${endKey}"]`).should('have.class', 'selected');
    cy.get(`.date-picker .picker-day[aria-label="${midKey}"]`).should('have.class', 'in-range');
    cy.contains('.picker-hint', 'Pick the first day, then the last day')
      .scrollIntoView()
      .should('be.visible');

    // A backwards interval (later day clicked first) is normalised.
    cy.get(`.date-picker .picker-day[aria-label="${endKey}"]`).click();
    cy.get(`.date-picker .picker-day[aria-label="${startKey}"]`).click();
    cy.get('#form-date').should('have.value', startKey);
    cy.get('#form-end-date').should('have.value', endKey);

    // Unchecking multi-day drops back to a single day.
    cy.get('#form-multiday').uncheck();
    cy.get('#form-end-date').should('not.exist');
    cy.get('#form-date').should('have.value', startKey);
  });

  it('opens a larger tool photo with tutorial and history links', () => {
    cy.intercept('GET', '**/tool-images/*.png', { body: tinyPng() });
    const resources = () =>
      resourcesWithImages().map((r) =>
        r.resourceId === 3
          ? { ...r, imageUrl: 'https://cdn.example.test/tool-images/band-saw.png' }
          : r
      );
    mountApp({ hash: 'calendar', resources });
    openNewReservationModal();
    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();

    // The photo sits to the left of the row's link buttons, which stay pinned
    // to the right edge of the row, past the tool's name.
    cy.contains('.selected-tool', 'Table Saw').then(($row) => {
      const row = $row[0].getBoundingClientRect();
      const thumb = $row.find('button.selected-tool-thumb')[0].getBoundingClientRect();
      const name = $row.find('.selected-tool-name')[0].getBoundingClientRect();
      const tutorial = $row.find('a.tutorial-link')[0].getBoundingClientRect();
      expect(thumb.left).to.be.at.least(name.right - 1);
      expect(thumb.right).to.be.at.most(tutorial.left + 1);
      expect(tutorial.right).to.be.closeTo(row.right, 12);
    });

    cy.contains('.selected-tool', 'Table Saw')
      .find('button.selected-tool-thumb')
      .should('have.attr', 'aria-label', 'View Table Saw photo')
      .click();
    cy.get('.photo-lightbox').should('be.visible');
    cy.get('.photo-lightbox-image')
      .should('have.attr', 'src')
      .and('contain', 'table-saw.png');
    cy.contains('.photo-lightbox-name', 'Table Saw').should('be.visible');
    cy.get('.photo-lightbox a.tutorial-link')
      .should('have.attr', 'href', 'https://learn.example.org/table-saw')
      .and('have.attr', 'target', '_blank')
      .and('have.css', 'color', 'rgb(255, 255, 255)');
    // Table Saw has no maintenance history link in the fixtures.
    cy.get('.photo-lightbox a.history-link').should('not.exist');

    // Escape closes only the lightbox; the reservation form stays open.
    cy.get('body').type('{esc}');
    cy.get('.photo-lightbox').should('not.exist');
    cy.contains('.modal-title', 'New reservation').should('be.visible');

    // A tool with both links shows each of them.
    cy.get('input[type="checkbox"][value="3"]').scrollIntoView().check();
    cy.contains('.selected-tool', 'Band Saw').find('button.selected-tool-thumb').click();
    cy.get('.photo-lightbox a.tutorial-link').should(
      'have.attr',
      'href',
      'https://learn.example.org/band-saw'
    );
    cy.get('.photo-lightbox a.history-link')
      .should('have.attr', 'href', 'https://example.com/history/band-saw')
      .and('have.css', 'color', 'rgb(255, 255, 255)');

    // Clicking outside the photo closes it too.
    cy.get('.photo-lightbox').click('topLeft');
    cy.get('.photo-lightbox').should('not.exist');
    cy.contains('.modal-title', 'New reservation').should('be.visible');
  });

  it('shows the tool Status Message instead of the colour in the add/edit modal', () => {
    cy.viewport(1280, 900);
    const resources = () =>
      resourcesFixture().map((r) => {
        if (r.resourceId === 1) return { ...r, statusMessage: 'Blade guard is off' };
        if (r.resourceId === 3) return { ...r, statusMessage: '' };
        return r;
      });
    mountApp({ hash: 'calendar', resources });
    openNewReservationModal();

    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    // The Status Message wins over the colour-state wording ("Working Normally").
    cy.contains('.selected-tool', 'Table Saw')
      .find('.selected-tool-status')
      .should('have.text', 'Blade guard is off');

    // A blank Status Message falls back to the wording behind the colour.
    cy.get('input[type="checkbox"][value="3"]').check();
    cy.contains('.selected-tool', 'Band Saw')
      .find('.selected-tool-status')
      .should('have.text', 'Needs a new blade');

    // With neither, the colour name is still shown.
    cy.get('input[type="checkbox"][value="2"]').check();
    cy.contains('.selected-tool', 'Planer')
      .find('.selected-tool-status')
      .should('have.text', 'Green');

    // The edit modal shows the same Status Message.
    cy.get('.modal .btn-close').click();
    cy.contains('button.nav-link', 'Reservations').click();
    openListDay();
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal .selected-tool', 'Table Saw')
      .scrollIntoView()
      .find('.selected-tool-status')
      .should('have.text', 'Blade guard is off');

    cy.viewport(1280, 720);
  });

  it('wraps long Status Messages under the tool name and truncates them', () => {
    cy.viewport(900, 900);
    const longMessage =
      'Blade guard is off, the fence is misaligned, the motor makes a grinding noise, ' +
      'the dust collection hose is cracked, and the table needs a coat of paste wax ' +
      'before anyone uses this saw again.';
    const resources = () =>
      resourcesFixture().map((r) =>
        r.resourceId === 1 ? { ...r, statusMessage: longMessage } : r
      );
    mountApp({ hash: 'calendar', resources });
    openNewReservationModal();

    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    const expected = `${longMessage.slice(0, 159).trimEnd()}\u2026`;
    cy.contains('.selected-tool', 'Table Saw').then(($row) => {
      const status = $row.find('.selected-tool-status');
      expect(status.text()).to.eq(expected);
      const row = $row[0].getBoundingClientRect();
      const name = $row.find('.selected-tool-name')[0].getBoundingClientRect();
      const box = status[0].getBoundingClientRect();
      // The wrapped status stays inside the row, below the name, and never
      // reaches into the tutorial icon column.
      expect(box.top).to.be.greaterThan(name.bottom - 1);
      expect(box.right).to.be.at.most(row.right);
      expect(box.width).to.be.at.most(row.width);
      // It lines up with the tool name rather than with the checkbox.
      const label = $row.find('.selected-tool-label')[0].getBoundingClientRect();
      const indent = parseFloat($row[0].ownerDocument.defaultView.getComputedStyle(status[0]).paddingLeft);
      expect(box.left + indent).to.be.closeTo(label.left, 1);
    });

    cy.viewport(1280, 720);
  });

  it('ticks every tool of the booking being edited in the one picker', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'list' });
    openListDay();
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();

    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    // Table Saw and Planer are one booking: both records come up ticked in the
    // same list every other tool is chosen from.
    cy.get('.modal .tool-option.selected').should('have.length', 2);
    cy.get('.modal .tool-option').should('have.length', 4);
    cy.contains('.modal .tool-option.selected', 'Table Saw')
      .find('.selected-tool-name')
      .should('contain', 'Table Saw')
      .and('contain', 'Woodshop');
    cy.contains('.modal .tool-option.selected', 'Table Saw')
      .find('.selected-tool-status')
      .should('have.text', 'Working Normally');
    cy.contains('.modal .tool-option.selected', 'Planer')
      .find('.selected-tool-status')
      .should('have.text', 'Green');
    cy.contains('.modal p.selected-count', '2 tool(s) selected').should('exist');

    cy.viewport(1280, 720);
  });

  it('embeds an always-visible calendar picker alongside the reservation date', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    const tomorrowKey = shiftKey(easternKey(new Date()), 1);
    const base = keyParts(tomorrowKey);
    const thisMonthDay = keyFromParts(base.year, base.month, 15);
    const nextMonthDay = keyFromParts(base.year, base.month + 1, 15);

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

  it('leads the form with the date and time fields', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // The date/time block sits at the top of the form, above area selection.
    cy.get('.modal-body .vstack').first().children().first().should('have.class', 'when-fields');
    cy.get('.when-fields').then(($block) => {
      const block = $block[0].getBoundingClientRect();
      cy.get('#form-tool').then(($tools) => {
        expect(block.top).to.be.lessThan($tools[0].getBoundingClientRect().top);
      });
    });
    // The standalone Area select box is gone: areas live in the tool picker.
    cy.get('#form-area').should('not.exist');
  });

  it('puts the date picker left of the date/start/end fields on desktop', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    cy.get('.date-picker').then(($picker) => {
      const picker = $picker[0].getBoundingClientRect();
      cy.get('#form-date').then(($date) => {
        expect($date[0].getBoundingClientRect().left).to.be.greaterThan(picker.right - 1);
      });
      cy.get('#form-start').then(($start) => {
        const start = $start[0].getBoundingClientRect();
        expect(start.left).to.be.greaterThan(picker.right - 1);
        cy.get('#form-date').then(($date) => {
          // Start/end sit on their own row beneath the date input.
          expect(start.top).to.be.greaterThan($date[0].getBoundingClientRect().bottom - 1);
        });
        cy.get('#form-end').then(($end) => {
          const end = $end[0].getBoundingClientRect();
          expect(end.left).to.be.greaterThan(picker.right - 1);
          expect(end.top).to.be.closeTo(start.top, 2);
          expect(end.left).to.be.greaterThan(start.right - 1);
        });
      });
    });
  });

  it('stacks the date picker above the date/start/end fields on narrow screens', () => {
    cy.viewport(500, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    cy.get('.date-picker').then(($picker) => {
      const picker = $picker[0].getBoundingClientRect();
      cy.get('#form-date').then(($date) => {
        expect($date[0].getBoundingClientRect().top).to.be.greaterThan(picker.bottom - 1);
      });
    });

    // Restore the default component-test viewport for the tests that follow.
    cy.viewport(1280, 720);
  });

  it('pins the reservation action buttons to the modal footer', () => {
    cy.viewport(1280, 600);
    mountApp({ hash: 'list' });
    openListDay();
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();

    cy.get('.modal .modal-footer').then(($footer) => {
      const footer = $footer[0].getBoundingClientRect();
      const dialog = $footer[0].closest('.modal-content').getBoundingClientRect();
      // The footer hugs the bottom of the dialog instead of scrolling with the form.
      expect(footer.bottom).to.be.closeTo(dialog.bottom, 2);
    });

    // The body scrolls on its own, while every action stays on screen.
    cy.get('.modal .modal-body').then(($body) => {
      expect($body[0].scrollHeight).to.be.greaterThan($body[0].clientHeight);
    });
    cy.contains('.modal-footer button', 'Update reservation').should('be.visible');
    cy.contains('.modal-footer button', 'Cancel').should('be.visible');
    cy.contains('.modal-footer button', 'Delete reservation').should('be.visible');

    cy.viewport(1280, 720);
  });

  it('ignores maintenance history links that are not real URLs', () => {
    const resources = resourcesFixture().map((r) =>
      r.name === 'Band Saw'
        ? {
            ...r,
            historyUrl:
              "{'label': 'Maintenance History', 'url': 'https://airtable.com/app/tbl?filter_Equipment Record=Band Saw'}"
          }
        : r
    );
    mountApp({ hash: 'resources', resources: () => resources });

    // The malformed value never becomes a link, in the Tools tab or anywhere
    // else; the real URL still does.
    cy.contains('tbody tr', 'Band Saw').find('a.status-link').should('not.exist');
    cy.contains('tbody tr', 'Old Mill')
      .find('a.status-link')
      .should('have.attr', 'href', 'https://example.com/history/old-mill');

    // The picker rows apply the same guard: the malformed history URL never
    // becomes a link, while the tool's real tutorial link still shows.
    openNewReservationModal();
    cy.contains('.tool-option', 'Band Saw').find('a.history-link').should('not.exist');
    cy.contains('.tool-option', 'Band Saw')
      .find('a.tutorial-link')
      .should('have.attr', 'href', 'https://learn.example.org/band-saw');
    cy.contains('.tool-option', 'Old Mill')
      .find('a.history-link')
      .should('have.attr', 'href', 'https://example.com/history/old-mill');
    cy.get('.modal a[href^="/"]').should('not.exist');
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

    cy.get('#resource-sort').select('area:asc').should('have.value', 'area:asc');
    // Sorting by area drops the Area column and groups rows under area headers.
    cy.get('table thead th').should('have.length', 3).then(($heads) => {
      expect(toolNames($heads)).to.deep.equal(['Name and Area', 'Next reservation', 'Status']);
    });
    cy.contains('table thead th', 'Name and Area')
      .should('have.attr', 'aria-sort', 'ascending')
      .find('button.sort-header')
      .filter((_, el) => el.textContent.trim() === 'Area')
      .should('have.class', 'active')
      .and('have.class', 'asc');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      // Metal before Woodshop, alphabetically within each area.
      expect(toolNames($cells)).to.deep.equal(['Old Mill', 'Band Saw', 'Planer', 'Table Saw']);
    });
    cy.get('table tbody tr.area-section-row').should(($rows) => {
      expect([...$rows].map((row) => row.querySelector('th').textContent.trim())).to.deep.equal([
        'Metal 1 tool(s)',
        'Woodshop 3 tool(s)'
      ]);
    });
    cy.get('table tbody tr:not(.area-section-row)').should('have.length', 4).then(($rows) => {
      // Rows are three cells wide and no longer repeat the area.
      expect([...$rows].map((row) => row.querySelectorAll('td').length)).to.deep.equal([3, 3, 3, 3]);
      expect(toolNames($rows.map((_, row) => row.cells[1]))).to.deep.equal([
        '',
        nextReservationLabel(localIso(futureDay(2), 13, 0)),
        nextReservationLabel(localIso(futureDay(1), 10, 0)),
        nextReservationLabel(localIso(futureDay(1), 10, 0))
      ]);
    });

    cy.get('#resource-sort').select('state:asc').should('have.value', 'state:asc');
    cy.get('table thead th').should('have.length', 4);
    cy.get('table tbody tr.area-section-row').should('not.exist');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      // Red, then Yellow, then Green, alphabetically within each state.
      expect(toolNames($cells)).to.deep.equal(['Old Mill', 'Band Saw', 'Planer', 'Table Saw']);
    });
  });

  it('links the status in the Tools tab to the tool maintenance history', () => {
    mountApp({ hash: 'resources' });

    cy.contains('tbody tr', 'Band Saw')
      .find('.status-cell')
      .should('have.attr', 'title', 'Yellow: Needs a new blade (click for maintenance history)')
      .find('a.status-link')
      .should('have.attr', 'href', 'https://example.com/history/band-saw')
      .and('have.attr', 'target', '_blank')
      .and('have.attr', 'aria-label', 'Band Saw maintenance history')
      .within(() => {
        cy.get('.status-label').should('contain', 'Yellow');
      });

    // Tools without a maintenance history keep a plain, unlinked status.
    cy.contains('tbody tr', 'Table Saw').find('a.status-link').should('not.exist');
    cy.contains('tbody tr', 'Table Saw')
      .find('.status-cell')
      .should('have.attr', 'title', 'Green: Working Normally')
      .find('.status-label')
      .should('contain', 'Green');

    // Red tools without a status message fall back to their colour name.
    cy.contains('tbody tr', 'Old Mill')
      .find('.status-cell')
      .should('have.attr', 'title', 'Red (click for maintenance history)');
  });

  it("opens a tool's next reservation in the list with a flash", () => {
    mountApp({ hash: 'resources' });

    // Tools with no upcoming booking have nothing to click.
    cy.contains('tbody tr', 'Old Mill').find('button.next-reservation-link').should('not.exist');

    cy.contains('tbody tr', 'Band Saw').find('button.next-reservation-link').click();

    cy.location('hash').should('eq', `#list/${isoKeyForDay(futureDay(2))}`);
    cy.get('.nav-tabs .nav-link.active').should('contain', 'Reservations');
    cy.contains('tr.reservation-row.focused', 'Grace Hopper')
      .should('be.visible')
      .find('td')
      .first()
      .should('have.css', 'animation-name')
      .and('contain', 'reservation-flash');
  });

  it('sorts the tools table by clicking its column headers', () => {
    mountApp({ hash: 'resources' });

    const firstCells = ($cells) => [...$cells].map((cell) => cell.textContent.trim());

    // The sort select offers ascending and descending options, labelled to
    // match the table headers.
    cy.get('#resource-sort option').should(($options) => {
      expect([...$options].map((option) => option.textContent.trim())).to.deep.equal([
        'Name (A–Z)',
        'Name (Z–A)',
        'Area (A–Z)',
        'Area (Z–A)',
        'Next reservation (soonest)',
        'Next reservation (latest)',
        'Status (Red first)',
        'Status (Green first)'
      ]);
    });

    cy.contains('table thead button', 'Next reservation').click();
    cy.get('#resource-sort').should('have.value', 'next:asc');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      // Soonest booking first; tools with nothing booked sort last.
      expect(firstCells($cells)).to.deep.equal(['Planer', 'Table Saw', 'Band Saw', 'Old Mill']);
    });
    cy.contains('table thead th', 'Next reservation')
      .should('have.attr', 'aria-sort', 'ascending')
      .find('button.sort-header')
      .should('have.class', 'asc');

    // Clicking the active header again flips it to descending with a down chevron.
    cy.contains('table thead button', 'Next reservation').click();
    cy.get('#resource-sort').should('have.value', 'next:desc');
    cy.contains('table thead th', 'Next reservation')
      .should('have.attr', 'aria-sort', 'descending')
      .find('button.sort-header')
      .should('have.class', 'desc')
      .and('not.have.class', 'asc');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      // Latest booking first; tools with nothing booked still sort last.
      expect(firstCells($cells)).to.deep.equal(['Band Saw', 'Planer', 'Table Saw', 'Old Mill']);
    });

    cy.contains('table thead button', 'Status').click();
    cy.get('#resource-sort').should('have.value', 'state:asc');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect(firstCells($cells)).to.deep.equal(['Old Mill', 'Band Saw', 'Planer', 'Table Saw']);
    });

    cy.get('#resource-sort').select('state:desc').should('have.value', 'state:desc');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect(firstCells($cells)).to.deep.equal(['Table Saw', 'Planer', 'Band Saw', 'Old Mill']);
    });

    cy.contains('table thead button', 'Name').click();
    cy.get('#resource-sort').should('have.value', 'name:asc');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect(firstCells($cells)).to.deep.equal(['Band Saw', 'Old Mill', 'Planer', 'Table Saw']);
    });

    cy.contains('table thead button', 'Area').click();
    cy.get('#resource-sort').should('have.value', 'area:asc');
    cy.get('table thead th').should('have.length', 3);
    cy.get('table tbody tr.area-section-row th').should('have.length', 2);

    // Grouped by area, the combined header still sorts by name when clicked.
    cy.contains('table thead th', 'Name and Area')
      .should('have.attr', 'aria-sort', 'ascending')
      .within(() => {
        cy.contains('button.sort-header', 'Area')
          .should('have.class', 'active')
          .and('have.class', 'asc');
        cy.contains('button.sort-header', 'Name').should('not.have.class', 'active');
        cy.contains('button.sort-header', 'Name').click();
      });
    cy.get('#resource-sort').should('have.value', 'name:asc');
    cy.get('table thead th').should('have.length', 4);
    cy.get('table tbody tr.area-section-row').should('not.exist');
    cy.get('table thead th').first().should('have.text', 'Name');
  });

  it('links to Airtable instead of toggling tools in the resources tab', () => {
    mountApp({ hash: 'resources' });

    cy.contains('a.edit-tools-link', 'Edit tools in Airtable')
      .should('have.attr', 'href', 'https://airtable.com/appTest/tblTools')
      .and('have.attr', 'target', '_blank');
    cy.get(
      'tbody button:not(.tool-filter-link):not(.next-reservation-link):not(.area-cell-filter)'
    ).should('not.exist');
    cy.contains('mark unavailable').should('not.exist');
    cy.get('table thead th').should('have.length', 4);
  });

  it('filters reservations by tool from the top-level tool filter', () => {
    mountApp({ hash: 'list' });
    openListDay();

    cy.contains('button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="1"]').check();
    cy.get('.tool-chip').should('have.length', 1).and('contain', 'Table Saw');
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.get('tbody').should('not.contain', 'Planer');
    cy.get('tbody').should('not.contain', 'Band Saw');

    // Adding a second tool union-filters both; Band Saw's booking is the day
    // after, a scrub further along the strip.
    cy.get('.tool-filter-menu input[value="3"]').check();
    cy.get('.tool-chip').should('have.length', 2);
    cy.get('h1').click();
    openListDay(isoKeyForOffset(2));
    cy.contains('tr.reservation-row', 'Band Saw').should('be.visible');
    cy.get('tbody').should('not.contain', 'Table Saw');

    // The filter also narrows the calendar.
    cy.contains('button.nav-link', 'Calendar').click();
    cy.contains('button.cal-event', 'Ada Lovelace').should('be.visible');
    cy.contains('button.cal-event', 'Grace Hopper').should('be.visible');
    cy.get('.tool-chip').eq(1).find('button').click();
    cy.contains('button.cal-event', 'Grace Hopper').should('not.exist');

    cy.contains('button', 'Clear').click();
    cy.get('.tool-chip').should('have.length', 0);
    cy.contains('button.cal-event', 'Grace Hopper').should('be.visible');
  });

  it('offers to clear the filters when a filtered day has no reservations', () => {
    mountApp({ hash: 'list' });

    // An empty day without filters just says so.
    cy.get('.empty-day').should('contain', 'No reservations');
    cy.get('.empty-day .clear-filters-link').should('not.exist');

    // Tomorrow is booked, but a filter for a tool with no booking there
    // empties the day; the way out sits right after the message.
    openListDay(isoKeyForOffset(1));
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.contains('button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="3"]').check();
    cy.get('h1').click();

    cy.get('.empty-day').should('contain', 'No reservations');
    cy.get('.empty-day .clear-filters-link').should('be.visible').click();

    cy.get('.tool-chip').should('not.exist');
    cy.get('.area-chip').should('not.exist');
    cy.get('.empty-day').should('not.exist');
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).getAll('tool')).to.deep.equal([]);
    });
  });

  it('offers to clear filters when the calendar month is emptied by them', () => {
    mountApp({ hash: 'calendar', search: '?area=Metal' });

    // No Metal booking falls in the shown month, so the grid is empty and the
    // prompt sits above it; the area legend stays so another area is a click
    // away, and Clear filters is one click away too.
    cy.get('.calendar-filter-empty')
      .should('contain', 'No reservations in')
      .and('contain', 'with the current filters');
    cy.get('button.cal-event').should('not.exist');

    cy.get('.calendar-filter-empty .clear-filters-link').click();
    cy.get('.area-chip').should('not.exist');
    cy.get('.calendar-filter-empty').should('not.exist');
    cy.contains('button.cal-event', 'Ada Lovelace').should('be.visible');
  });

  it('offers to clear filters when the tools list is emptied by them', () => {
    // No tool is both in Metal and the first tool, so the list comes up empty.
    mountApp({ hash: 'resources', search: '?area=Metal&tool=1' });

    cy.get('table tbody').should('contain', 'No tools match the current filters.');
    cy.get('table tbody .clear-filters-link').should('be.visible').click();

    cy.get('.area-chip').should('not.exist');
    cy.get('.tool-chip').should('not.exist');
    cy.get('table tbody tr td:first-child').should('have.length', 4);
    cy.get('table tbody .clear-filters-link').should('not.exist');
  });

  it('filters reservations by clicking a tool in the Tools tab', () => {
    mountApp({ hash: 'resources' });

    cy.get('tbody').find('button.tool-filter-link').should('have.length', 4);
    cy.contains('tbody tr', 'Band Saw').find('button.tool-filter-link').click();

    cy.location('hash').should('eq', `#list/${isoKeyForOffset(0)}`);
    cy.get('.nav-tabs .nav-link.active').should('contain', 'Reservations');
    cy.get('.tool-chip').should('have.length', 1).and('contain', 'Band Saw');
    // Band Saw is booked the day after tomorrow; the strip scrubs there.
    openListDay(isoKeyForOffset(2));
    cy.contains('tr.reservation-row', 'Band Saw').should('be.visible');
    cy.get('tbody').should('not.contain', 'Table Saw');
    cy.contains('.tab-bar button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="3"]').should('be.checked');
  });

  it('filters reservations by clicking an area section header in the Tools tab', () => {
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
      hash: 'resources',
      reservations: () => [...reservationFixtures(), metalBooking]
    });

    cy.get('#resource-sort').select('area:asc');
    cy.get('table tbody tr.area-section-row th').should('have.length', 2);

    // Tool rows sit slightly to the right of the area section headers.
    cy.contains('table tbody tr.area-section-row', 'Metal').then(($header) => {
      const headerPad = parseFloat(getComputedStyle($header.find('th')[0]).paddingLeft);
      cy.contains('table tbody tr.area-grouped-row', 'Old Mill')
        .find('td')
        .first()
        .should(($cell) => {
          expect(parseFloat(getComputedStyle($cell[0]).paddingLeft)).to.be.greaterThan(headerPad);
        });
    });

    cy.contains('table tbody tr.area-section-row', 'Metal')
      .find('button.area-filter-link')
      .click();

    cy.location('hash').should('eq', `#list/${isoKeyForOffset(0)}`);
    cy.get('.nav-tabs .nav-link.active').should('contain', 'Reservations');
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    openListDay();
    cy.contains('tr.reservation-row', 'Metal Worker').should('be.visible');
    cy.get('tbody').should('not.contain', 'Table Saw');
    cy.contains('.tab-bar button', 'Filter by area').click();
    cy.get('.area-filter-menu input[value="Metal"]').should('be.checked');
  });

  it('filters the Tools tab with the top-level area and tool filters', () => {
    mountApp({ hash: 'resources' });

    // No filters: every tool is listed.
    cy.get('table tbody tr td:first-child').should('have.length', 4);

    cy.contains('button', 'Filter by area').click();
    cy.get('.area-filter-menu input[value="Metal"]').check();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect([...$cells].map((cell) => cell.textContent.trim())).to.deep.equal(['Old Mill']);
    });
    cy.get('.tools-count').should('have.text', '1 tool(s) of 4');
    // The tool filter narrows it further; an unmatched tool leaves an empty state.
    cy.get('h1').click();
    cy.contains('button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="1"]').check();
    cy.get('h1').click();
    cy.get('table tbody').should('contain', 'No tools match the current filters.');
    cy.get('.tool-filter-link').should('not.exist');

    // Removing the area filter leaves just the chosen tool.
    cy.get('.area-chip:not(.tool-chip)').find('button').click();
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect([...$cells].map((cell) => cell.textContent.trim())).to.deep.equal(['Table Saw']);
    });

    cy.contains('button', 'Clear').click();
    cy.get('table tbody tr td:first-child').should('have.length', 4);
  });

  it('sets the top-level area filter from the Tools tab Area column', () => {
    mountApp({ hash: 'resources' });

    cy.contains('tbody tr', 'Old Mill').contains('button.area-cell-filter', 'Metal').click();

    // The filter chip appears and the table narrows without leaving the tab.
    cy.location('hash').should('eq', '#resources');
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    cy.get('table tbody tr td:first-child').should(($cells) => {
      expect([...$cells].map((cell) => cell.textContent.trim())).to.deep.equal(['Old Mill']);
    });
    cy.get('.tools-count').should('have.text', '1 tool(s) of 4');
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).getAll('area')).to.deep.equal(['Metal']);
    });

    // Picking another area replaces the filter, including any tool filter.
    cy.contains('button', 'Filter by area').click();
    cy.get('.area-filter-menu input[value="Metal"]').uncheck();
    cy.get('.area-filter-menu input[value="Woodshop"]').check();
    cy.get('h1').click();
    cy.contains('button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="1"]').check();
    cy.get('h1').click();
    cy.get('.tool-chip').should('have.length', 1);
    cy.contains('tbody tr', 'Table Saw').contains('button.area-cell-filter', 'Woodshop').click();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Woodshop');
    cy.get('.tool-chip').should('not.exist');
    cy.contains('button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="1"]').should('not.be.checked');
  });

  it('persists the Tools sort choice in the URL across reloads', () => {
    mountApp({ hash: 'resources' });

    cy.get('#resource-sort').select('area:desc');
    cy.get('table tbody tr.area-section-row th').should('have.length', 2);
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).get('sort')).to.equal('area:desc');
    });

    // Mounting again picks the sort back up from the URL, like a reload.
    cy.mount(App);
    cy.get('#resource-sort').should('have.value', 'area:desc');
    cy.get('table tbody tr.area-section-row th').should('have.length', 2);

    // Back to the default order drops the parameter again.
    cy.get('#resource-sort').select('name:asc');
    cy.location('search').should((search) => {
      expect(new URLSearchParams(search).has('sort')).to.equal(false);
    });
  });

  it('supports back/forward navigation between tabs', () => {
    mountApp({ hash: 'list' });

    cy.contains('button.nav-link', 'Calendar').click();
    cy.location('hash').should('eq', '#calendar');
    cy.get('.calendar-grid').should('be.visible');
    cy.go('back');
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(0)}`);
    cy.contains('h2', 'Reservations').should('be.visible');
    cy.go('forward');
    cy.location('hash').should('eq', '#calendar');
    cy.get('.calendar-grid').should('be.visible');
  });

  it('shows the Tools tab to everyone at #resources', () => {
    mountApp({ hash: 'resources', admin: false });

    cy.location('hash').should('eq', '#resources');
    cy.get('.nav-tabs .nav-link.active').should('contain', 'Tools');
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
    openListDay();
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

  it('applies the area filter from the calendar legend', () => {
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

    // The legend entry is a button; clicking it applies the top-level filter.
    cy.contains('.calendar-legend button.area-legend-button', 'Metal').click();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    cy.contains('.calendar-legend button.area-legend-button', 'Metal').should(
      'have.attr',
      'aria-pressed',
      'true'
    );
    cy.contains('button.cal-event', 'Metal Worker').should('be.visible');
    cy.contains('button.cal-event', 'Ada Lovelace').should('not.exist');
    // Woodshop keeps its legend entry so the filter can switch areas directly.
    cy.contains('.calendar-legend button.area-legend-button', 'Woodshop').should('be.visible');

    // Clicking the active area again clears the filter.
    cy.contains('.calendar-legend button.area-legend-button', 'Metal').click();
    cy.get('.area-chip').should('have.length', 0);
    cy.contains('button.cal-event', 'Ada Lovelace').should('be.visible');
  });

  it('applies the area filter from the day-view legend on the Reservations list', () => {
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
      hash: 'list',
      reservations: () => [...reservationFixtures(), metalBooking]
    });
    openListDay();

    cy.contains('.day-view-legend button.area-legend-button', 'Metal').click();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Metal');
    cy.contains('tr.reservation-row', 'Metal Worker').should('be.visible');
    cy.contains('tr.reservation-row', 'Table Saw').should('not.exist');
    cy.contains('.day-view-legend button.area-legend-button', 'Metal').should(
      'have.attr',
      'aria-pressed',
      'true'
    );

    // Every area in the day stays in the legend, so the filter can be switched
    // straight to another area.
    cy.contains('.day-view-legend button.area-legend-button', 'Woodshop').click();
    cy.get('.area-chip').should('have.length', 1).and('contain', 'Woodshop');
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.contains('tr.reservation-row', 'Metal Worker').should('not.exist');

    // Clicking the active area again clears the filter.
    cy.contains('.day-view-legend button.area-legend-button', 'Woodshop').click();
    cy.get('.area-chip').should('have.length', 0);
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.contains('tr.reservation-row', 'Metal Worker').should('be.visible');
  });

  it('persists top-level filters in the URL across reloads', () => {
    mountApp({ hash: 'list' });

    cy.contains('button', 'Filter by area').click();
    cy.get('.area-filter-menu input[value="Woodshop"]').check();
    cy.get('h1').click();
    cy.contains('button', 'Filter by tool').click();
    cy.get('.tool-filter-menu input[value="1"]').check();
    cy.get('h1').click();

    cy.location('search').should((search) => {
      const params = new URLSearchParams(search);
      expect(params.getAll('area')).to.deep.equal(['Woodshop']);
      expect(params.getAll('tool')).to.deep.equal(['1']);
    });

    // Mounting the app again picks the filters back up from the URL, just
    // like a browser reload.
    cy.mount(App);
    cy.get('.area-chip').should('have.length', 2);
    cy.contains('.area-chip:not(.tool-chip)', 'Woodshop').should('be.visible');
    cy.contains('.tool-chip', 'Table Saw').should('be.visible');
    openListDay();
    cy.contains('tr.reservation-row', 'Table Saw').should('be.visible');
    cy.get('tbody').should('not.contain', 'Planer');
    cy.get('tbody').should('not.contain', 'Band Saw');

    // Clearing the filters removes them from the URL.
    cy.contains('button', 'Clear').click();
    cy.location('search').should((search) => {
      const params = new URLSearchParams(search);
      expect(params.getAll('area')).to.deep.equal([]);
      expect(params.getAll('tool')).to.deep.equal([]);
    });
  });

  it('opens the reservation form as a modal instead of a tab', () => {
    mountApp({ hash: 'calendar' });

    cy.get('.nav-tabs .nav-link').should('have.length', 3).and('not.contain', 'New reservation');
    cy.contains('button.btn-primary', 'New Reservation').click();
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
    cy.contains('button.btn-primary', 'New Reservation').click();
    cy.get('.modal .btn-close').click();
    cy.get('.modal').should('not.exist');
    cy.location('hash').should('eq', '#calendar');
  });

  it('floats the New Reservation button right of the tab menu', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });

    cy.get('.tab-bar').then(($bar) => {
      const bar = $bar[0].getBoundingClientRect();
      cy.get('.tab-bar .nav-tabs').then(($tabs) => {
        const tabs = $tabs[0].getBoundingClientRect();
        cy.get('.tab-bar button.btn-primary').then(($button) => {
          const button = $button[0].getBoundingClientRect();
          // Same row as the tabs, pushed to the right edge of the bar.
          expect(button.top).to.be.lessThan(tabs.bottom);
          expect(button.right).to.be.closeTo(bar.right, 2);
          expect(button.left).to.be.greaterThan(tabs.right - 1);
        });
      });
    });
  });

  it('floats the title left and stacks the signed-in info on the right', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });

    const box = (el) => el.getBoundingClientRect();

    // A way back to the legacy Booked scheduler sits beside Sign out.
    cy.get('header a.old-scheduler-link')
      .should('have.attr', 'href', 'https://reserve.protohaven.org')
      .and('have.attr', 'target', '_blank')
      .and('contain', 'Old scheduler');

    cy.get('header').then(($header) => {
      const header = box($header[0]);
      cy.get('header h1').then(($title) => {
        const title = box($title[0]);
        cy.contains('header .signed-in-email', 'Signed in as ada@example.org').then(($email) => {
          const email = box($email[0]);
          cy.contains('header .signed-in-line .user-group', 'Admin').then(($group) => {
            const group = box($group[0]);
            cy.contains('header .signed-in-toggle', '38.5h remaining').then(($hours) => {
              const hours = box($hours[0]);
              cy.get('header button.sign-out-link')
                .should('contain', 'Sign out')
                .then(($out) => {
                  const out = box($out[0]);

                  // Title hugs the left edge, the user block hugs the right.
                  expect(title.left).to.be.closeTo(header.left, 2);
                  expect(email.right).to.be.closeTo(header.right, 2);
                  expect(out.right).to.be.closeTo(header.right, 2);
                  expect(title.right).to.be.lessThan(email.left);

                  // Group and remaining hours share the middle line.
                  expect(hours.left).to.be.greaterThan(group.right - 1);
                  expect((hours.top + hours.bottom) / 2).to.be.closeTo(
                    (group.top + group.bottom) / 2,
                    4
                  );

                  // Email, then group/hours, then sign out on its own line.
                  expect(group.top).to.be.at.least(email.bottom - 1);
                  expect(out.top).to.be.at.least(group.bottom - 1);
                  expect(out.top).to.be.at.least(hours.bottom - 1);
                });
            });
          });
        });
      });
    });
  });

  it('collapses multiple roles into a count with a tooltip listing them', () => {
    mountApp({ roles: ['Member', 'Shop Steward', 'Admin'] });

    cy.contains('header .signed-in-line .user-group', '3 roles').then(($group) => {
      expect($group.text().trim()).to.equal('3 roles');
      expect($group.attr('title')).to.equal('Member, Shop Steward, Admin');
    });
  });

  it('shows remaining reservation hours in the header and opens the stats card on click', () => {
    mountApp({ hash: 'calendar' });

    cy.contains('header .signed-in-line', '38.5h remaining').should('be.visible');
    cy.get('.header-limits').should('not.exist');

    // The email and group lines do not open the stats card.
    cy.contains('header .signed-in-email', 'Signed in as ada@example.org').click();
    cy.get('.header-limits').should('not.exist');
    cy.contains('header .user-group', 'Admin').click();
    cy.get('.header-limits').should('not.exist');

    cy.contains('header button.signed-in-toggle', '38.5h remaining').click();
    cy.get('.header-limits .reservation-stats')
      .should('be.visible')
      .and('contain', 'Weekly limit')
      .and('contain', '40.0h')
      .and('contain', 'Used this week')
      .and('contain', '1.5h')
      .and('contain', 'Remaining')
      .and('contain', '38.5h');

    // Clicking outside dismisses the stats popover.
    cy.get('h1').click();
    cy.get('.header-limits').should('not.exist');
  });

  it('moves the filter dropdowns beside New Reservation and chips onto their own row', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });

    const box = (el) => el.getBoundingClientRect();
    const centreY = (r) => (r.top + r.bottom) / 2;

    // Filter controls leave the header so they cannot cover the signed-in info.
    cy.get('header').should('not.contain', 'Filter by area');
    cy.get('header').should('not.contain', 'Filter by tool');

    cy.get('.tab-bar').then(($bar) => {
      const bar = box($bar[0]);
      cy.contains('.tab-bar button', 'Filter by area').then(($filter) => {
        const filter = box($filter[0]);
        cy.get('.tab-bar button.new-reservation-button').then(($new) => {
          const button = box($new[0]);
          // The dropdowns sit right beside the New Reservation button.
          expect(filter.right).to.be.lessThan(button.left);
          expect(button.left - filter.right).to.be.lessThan(120);
          expect(centreY(filter)).to.be.closeTo(centreY(button), 4);
          expect(button.right).to.be.closeTo(bar.right, 2);
        });
      });
    });

    cy.contains('.tab-bar button', 'Filter by area').click();
    cy.get('.area-filter-menu input[value="Metal"]').check();
    cy.get('h1').click();

    cy.get('header').then(($header) => {
      const header = box($header[0]);
      cy.get('.filter-chips-row').then(($chips) => {
        const chips = box($chips[0]);
        cy.get('.tab-bar').then(($bar) => {
          const bar = box($bar[0]);
          // Active chips get a dedicated row between the title and the tabs.
          expect(chips.top).to.be.at.least(header.bottom - 1);
          expect(chips.bottom).to.be.at.most(bar.top + 1);
        });
      });
    });
  });

  it('filters tools, disables red-tagged tools, and shows hour budget', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // The date/time block leads the modal, so the tool picker sits below the fold.
    cy.contains('label', 'Tools and Areas (areas shown at bottom)')
      .scrollIntoView()
      .should('contain', '*');
    // The old standalone Area select box is gone.
    cy.get('#form-area').should('not.exist');

    cy.get('.tool-option').last().should('contain', 'Old Mill');
    cy.contains('.tool-option', 'Old Mill')
      .should('have.class', 'red-tagged')
      .find('input[type="checkbox"]')
      .should('be.disabled');
    cy.contains('.tool-option', 'Band Saw')
      .find('.status-dot')
      .should('have.class', 'dot-yellow');

    cy.get('input[placeholder="Filter tools or areas..."]').type('Table');
    cy.get('input[placeholder="Filter tools or areas..."]').should('have.value', 'Table');
    cy.get('.tool-option').should('have.length', 1).and('contain', 'Table Saw');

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

  it('clears every ticked tool with the Clear link under the picker', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // Nothing ticked yet, so there is nothing to clear.
    cy.get('.modal button.clear-tools').should('not.exist');

    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    cy.get('input[type="checkbox"][value="2"]').check();
    cy.contains('p.selected-count', '2 tool(s) selected').should('exist');
    cy.get('[data-gantt="modal"]').should('be.visible');

    cy.get('.modal button.clear-tools').scrollIntoView().should('have.text', 'Clear').click();
    cy.get('.modal input[type="checkbox"]:checked').should('not.exist');
    cy.contains('p.selected-count', '0 tool(s) selected').should('exist');
    // With no tools ticked there is no timeline to plot and no Clear to offer.
    cy.get('[data-gantt="modal"]').should('not.exist');
    cy.get('.modal button.clear-tools').should('not.exist');

    cy.viewport(1280, 720);
  });

  it('counts every ticked tool towards the pending reservation hours', () => {
    // Only 5h of the weekly budget is left, so three 2h tools blow past it.
    mountApp({
      hash: 'calendar',
      limits: () => ({ ...limitsFixture(), usedHoursThisWeek: 35, remainingHoursThisWeek: 5 })
    });
    openNewReservationModal();
    cy.contains('button', 'More').click();

    const pending = () => cy.get('.reservation-stats > div:last-child');

    // The default window is 10:00-12:00; nothing ticked yet shows it alone.
    pending()
      .should('contain', 'This reservation')
      .find('strong')
      .should('have.text', '2.0h')
      .and('not.have.class', 'text-danger');

    // Each tool adds its own hours to the weekly budget.
    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    pending().find('strong').should('have.text', '2.0h').and('not.have.class', 'text-danger');
    cy.get('input[type="checkbox"][value="2"]').check();
    pending().find('strong').should('have.text', '4.0h').and('not.have.class', 'text-danger');

    cy.get('input[type="checkbox"][value="3"]').check();
    pending().find('strong').should('have.text', '6.0h').and('have.class', 'text-danger');

    cy.viewport(1280, 720);
  });

  it('selects a whole area from the bottom of the menu and warns for outside business hours', () => {
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // Areas sit at the bottom of the tool menu, below every tool row. Metal
    // holds only Old Mill, so it is left out of the area shortcuts.
    cy.get('.area-option').should('have.length', 1).and('contain', 'Woodshop');
    cy.get('.area-option').should('not.contain', 'Metal');
    cy.contains('.area-option', 'Woodshop')
      .find('.area-option-tools')
      .should('contain', 'Table Saw')
      .and('contain', 'Planer')
      .and('contain', 'Band Saw');
    cy.get('.tool-option').last().should('contain', 'Old Mill').then(($tool) => {
      cy.get('.area-option').first().then(($area) => {
        expect($tool[0].getBoundingClientRect().top).to.be.lessThan(
          $area[0].getBoundingClientRect().top
        );
      });
    });

    // Typing an area name narrows the areas to it, and clicking the area ticks
    // every reservable tool in it.
    cy.get('input[placeholder="Filter tools or areas..."]').type('Wood');
    cy.get('.area-option').should('have.length', 1).and('contain', 'Woodshop');
    cy.contains('.area-option', 'Woodshop').find('button').click();
    cy.get('.tool-option.selected').should('have.length', 3);
    cy.contains('p.selected-count', '3 tool(s) selected').should('exist');

    // Untick the two extra tools so only Table Saw is booked.
    cy.get('.modal input[type="checkbox"][value="2"]').uncheck();
    cy.get('.modal input[type="checkbox"][value="3"]').uncheck();
    cy.contains('p.selected-count', '1 tool(s) selected').should('exist');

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
    cy.contains('Weekly limit').scrollIntoView().should('be.visible');
    cy.contains('label', 'Title').should('not.exist');
    cy.contains('label', 'Description').should('not.exist');
    // Band Saw is free at the default time; Table Saw and Planer are booked.
    cy.contains('.tool-option', 'Band Saw').find('input[type="checkbox"]').check();
    cy.intercept('POST', '**/api/reservations', {
      body: { reservations: [reservationFixture({ referenceNumber: 'NEW2' })] }
    }).as('create');

    cy.contains('button', 'Create reservation').click();
    cy.wait('@create').then((interception) => {
      expect(interception.request.body.title).to.equal('Ada Lovelace');
      expect(interception.request.body.description).to.equal('');
    });
  });

  it('shows other members bookings to non-admins without naming them', () => {
    // The API blanks the owner's details on other members' bookings for
    // non-admin viewers; the UI still plots them and labels them by tool.
    const othersBooking = reservationFixture({
      referenceNumber: 'R7',
      resourceId: 3,
      userId: 'user-2',
      user: { id: 'user-2', email: '', name: '' },
      userEmail: '',
      userName: '',
      title: 'Reservation',
      description: '',
      startDate: relativeIso(0, 13, 0),
      endDate: relativeIso(0, 15, 0),
      resource: { ...resourceSnapshot(3), resourceId: 3 }
    });
    mountApp({
      hash: 'calendar',
      admin: false,
      // Only Ada's own bookings plus the redacted one from another member.
      reservations: () => [
        othersBooking,
        ...reservationFixtures().filter((r) => r.userId === 'user-1')
      ]
    });

    // No member name reaches the calendar or the list.
    cy.get('.cal-event').should('have.length.at.least', 1);
    cy.get('.cal-event').should('contain', 'Band Saw').and('not.contain', 'Grace Hopper');
    cy.get('body').should('not.contain', 'Grace Hopper');

    cy.contains('button.nav-link', 'Reservations').click();
    // The redacted booking is on today's list; Ada's own are a scrub later.
    cy.contains('tbody tr.reservation-row', 'Band Saw').should('be.visible');
    cy.get('tbody').should('not.contain', 'Grace Hopper');
    openListDay();
    cy.contains('tbody tr.reservation-row', 'Ada Lovelace').should('be.visible');
    cy.get('tbody').should('not.contain', 'Grace Hopper');

    // The list's New Reservation button opens on the viewed day, so back to
    // today: the modal timeline shows the other member's booking there by
    // tool and time only — never by name.
    cy.contains('button', 'Today').click();
    cy.get('.day-view-heading').should('contain', 'Today');
    openNewReservationModal();
    cy.get('input[type="checkbox"][value="3"]').scrollIntoView().check();
    cy.get('[data-gantt="modal"] [data-gantt-row="3"] .gantt-bar').trigger('mouseenter');
    cy.get('[data-gantt="modal"] .gantt-tooltip.show')
      .should('contain', 'Band Saw')
      .and('contain', '1:00 PM')
      .and('not.contain', '·');
  });

  it('keeps another member\'s booking out of the editor for non-admins', () => {
    // The API blanks the owner's details on somebody else's booking; the row
    // still shows the tool and times, but there is nothing for a member to
    // click: no row button, no tool link, no modal.
    const othersBooking = reservationFixture({
      referenceNumber: 'R7',
      resourceId: 3,
      userId: 'user-2',
      user: { id: 'user-2', email: '', name: '' },
      userEmail: '',
      userName: '',
      title: 'Reservation',
      description: '',
      startDate: relativeIso(0, 13, 0),
      endDate: relativeIso(0, 15, 0),
      resource: { ...resourceSnapshot(3), resourceId: 3 }
    });
    mountApp({
      hash: 'list',
      admin: false,
      reservations: () => [othersBooking, ...reservationFixtures().filter((r) => r.userId === 'user-1')]
    });

    const othersRow = () => cy.contains('tbody tr.reservation-row', 'Band Saw');
    othersRow().should(($row) => {
      expect($row).not.to.have.class('editable');
      expect($row[0].hasAttribute('role'), 'row role').to.equal(false);
      expect($row[0].hasAttribute('tabindex'), 'row tabindex').to.equal(false);
      expect($row.find('button.tool-link'), 'tool links').to.have.length(0);
      expect($row.find('.tool-name').text()).to.equal('Band Saw');
    });

    // Clicking it, or pressing Enter on it, opens nothing.
    cy.location('hash').then((hash) => {
      othersRow().click();
      cy.get('.modal').should('not.exist');
      othersRow().trigger('keydown', { key: 'Enter' });
      cy.get('.modal').should('not.exist');
      cy.location('hash').should('eq', hash);
    });
  });

  it('still lets a non-admin open and edit their own booking from the list', () => {
    const othersBooking = reservationFixture({
      referenceNumber: 'R7',
      resourceId: 3,
      userId: 'user-2',
      user: { id: 'user-2', email: '', name: '' },
      userEmail: '',
      userName: '',
      title: 'Reservation',
      description: '',
      startDate: relativeIso(0, 13, 0),
      endDate: relativeIso(0, 15, 0),
      resource: { ...resourceSnapshot(3), resourceId: 3 }
    });
    mountApp({
      hash: 'list',
      admin: false,
      reservations: () => [othersBooking, ...reservationFixtures().filter((r) => r.userId === 'user-1')]
    });

    openListDay();
    cy.contains('tbody tr.reservation-row', 'Table Saw')
      .should('have.class', 'editable')
      .and('have.attr', 'role', 'button')
      .find('button.tool-link')
      .should('exist');
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
  });

  it('lets an admin open another member\'s booking from the list', () => {
    const othersBooking = reservationFixture({
      referenceNumber: 'R7',
      resourceId: 3,
      userId: 'user-2',
      user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
      userEmail: 'grace@example.org',
      userName: 'Grace Hopper',
      title: 'Grace Hopper',
      startDate: relativeIso(0, 13, 0),
      endDate: relativeIso(0, 15, 0),
      resource: { ...resourceSnapshot(3), resourceId: 3 }
    });
    mountApp({ hash: 'list', admin: true, reservations: () => [othersBooking] });

    cy.contains('tbody tr.reservation-row', 'Band Saw')
      .should('have.class', 'editable')
      .find('button.tool-link')
      .as('toolLink');
    cy.get('@toolLink').click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.contains('label', 'Band Saw').find('input[type="checkbox"]').should('be.checked');
  });

  it('edits and cancels an existing reservation from the list', () => {
    mountApp({ hash: 'list' });
    openListDay();

    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(1)}`);
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.contains('.modal button', 'Update reservation').scrollIntoView().should('be.visible');
    cy.contains('.modal button', 'Cancel').scrollIntoView().should('be.visible');
    cy.contains('.modal button', 'Delete reservation').scrollIntoView().should('be.visible');
    // Both records of the aggregated booking come up ticked.
    cy.contains('label', 'Table Saw').find('input[type="checkbox"]').should('be.checked');
    cy.contains('label', 'Planer').find('input[type="checkbox"]').should('be.checked');

    cy.contains('.modal button', 'Cancel').click();
    cy.get('.modal').should('not.exist');
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(1)}`);
    cy.contains('h2', 'Reservations').should('be.visible');

    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.get('#form-start').invoke('val', '11:00').trigger('input');
    cy.get('#form-end').invoke('val', '13:00').trigger('input');
    cy.intercept('PATCH', '**/api/reservations/R1', {
      body: {
        reservation: reservationFixture({ referenceNumber: 'R1' }),
        reservations: [reservationFixture({ referenceNumber: 'R1' })]
      }
    }).as('update');

    cy.contains('.modal button', 'Update reservation').click();
    cy.wait('@update').then((interception) => {
      expect(interception.request.body.resourceId).to.be.undefined;
      expect(interception.request.body.resourceIds).to.deep.equal([1, 2]);
      expect(interception.request.body.startDateTime).to.contain('T11:00:00');
      expect(interception.request.body.endDateTime).to.contain('T13:00:00');
    });
    cy.contains('.toast', 'Reservation updated').should('be.visible');
  });

  it('links reservations synced to Booked out to the scheduler from the editor', () => {
    mountApp({
      hash: 'list',
      reservations: () => [
        reservationFixture({
          referenceNumber: 'R1',
          resourceId: 1,
          bookedReference: 'BOOKED-71',
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0)
        }),
        reservationFixture({
          referenceNumber: 'R2',
          resourceId: 2,
          bookedReference: 'BOOKED-72',
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0)
        }),
        reservationFixture({
          referenceNumber: 'R3',
          resourceId: 3,
          startDate: localIso(futureDay(1), 14, 0),
          endDate: localIso(futureDay(1), 16, 0)
        })
      ]
    });
    openListDay();

    // Each tool of the booking was mirrored separately, so each has its link.
    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.get('.modal .booked-link')
      .should('have.length', 2)
      .then(($links) => {
        const hrefs = [...$links].map((link) => link.getAttribute('href'));
        expect(hrefs).to.deep.equal([
          'https://reserve.protohaven.org/Web/reservation/?rn=BOOKED-71',
          'https://reserve.protohaven.org/Web/reservation/?rn=BOOKED-72'
        ]);
        expect($links[0].getAttribute('target')).to.equal('_blank');
        expect($links[0].textContent).to.contain('Table Saw');
      });

    // A booking that was never mirrored to Booked gets no link; instead it
    // says the sync is still pending and why.
    cy.contains('.modal button', 'Cancel').click();
    cy.contains('tr.reservation-row', 'Band Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.get('.modal .booked-link').should('not.exist');
    cy.get('.modal .modal-pending-sync')
      .should('contain', 'Pending sync')
      .and('contain', 'no Booked reference yet');
  });

  it('names the Booked reference without a link when no link template is configured', () => {
    mountApp({
      hash: 'list',
      bookedReservationUrl: null,
      reservations: () => [
        reservationFixture({
          referenceNumber: 'R1',
          resourceId: 1,
          bookedReference: 'BOOKED-71',
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0)
        })
      ]
    });
    openListDay();

    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.get('.modal .booked-link-text')
      .should('be.visible')
      .and('contain', 'Table Saw (BOOKED-71)');
    cy.get('.modal a.booked-link').should('not.exist');
  });

  it('counts down the wait until the next Booked sync for a queued reservation', () => {
    const nextSyncAt = new Date(Date.now() + 20 * 60 * 1000).toISOString();
    mountApp({
      hash: 'list',
      bookedSync: { enabled: true, pushEnabled: true, intervalSeconds: 1800, nextSyncAt },
      reservations: () => [
        reservationFixture({
          referenceNumber: 'R1',
          resourceId: 1,
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0),
          bookedSync: {
            action: 'upsert',
            attempts: 0,
            lastError: '',
            updatedAt: '2026-01-01T10:00:00+00:00'
          }
        })
      ]
    });
    openListDay();

    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.get('.modal .modal-pending-sync')
      .should('contain', 'Pending sync')
      .and('contain', 'queued for sync in 20 minutes');
    cy.get('.modal .sync-error').should('not.exist');
  });

  it('says a queued reservation waits for the next run when no schedule is known', () => {
    mountApp({
      hash: 'list',
      bookedSync: { enabled: true, pushEnabled: true, intervalSeconds: 1800 },
      reservations: () => [
        reservationFixture({
          referenceNumber: 'R1',
          resourceId: 1,
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0),
          bookedSync: {
            action: 'upsert',
            attempts: 0,
            lastError: '',
            updatedAt: '2026-01-01T10:00:00+00:00'
          }
        })
      ]
    });
    openListDay();

    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.get('.modal .modal-pending-sync')
      .should('contain', 'Pending sync')
      .and('contain', 'queued for the next Booked sync run');
  });

  it('explains a pending Booked sync with the last failure in the editor', () => {
    mountApp({
      hash: 'list',
      reservations: () => [
        reservationFixture({
          referenceNumber: 'R1',
          resourceId: 1,
          startDate: localIso(futureDay(1), 10, 0),
          endDate: localIso(futureDay(1), 12, 0),
          bookedSync: {
            action: 'upsert',
            attempts: 3,
            lastError: 'Booked is down',
            updatedAt: '2026-01-01T10:00:00+00:00'
          }
        })
      ]
    });
    openListDay();

    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.get('.modal .modal-pending-sync')
      .should('contain', 'Pending sync')
      .and('contain', 'the last push failed after 3 attempts')
      .and('contain', 'about every 30 minutes');
    cy.get('.modal .sync-error').should('contain', 'Booked error: Booked is down');
    cy.get('.modal .booked-link').should('not.exist');
  });

  it('names the sync setting keeping a reservation pending', () => {
    mountApp({
      hash: 'list',
      bookedSync: { enabled: true, pushEnabled: false, intervalSeconds: 1800 }
    });
    openListDay();

    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.get('.modal .modal-pending-sync')
      .should('contain', 'Pending sync')
      .and('contain', 'booked/sync/push_enabled');
    cy.get('.modal .sync-error').should('not.exist');
  });

  it('says when Booked sync is off entirely in the editor', () => {
    mountApp({
      hash: 'list',
      bookedSync: { enabled: false, pushEnabled: false, intervalSeconds: 1800 }
    });
    openListDay();

    cy.contains('tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal-title', 'Edit reservation').should('be.visible');
    cy.get('.modal .modal-pending-sync')
      .should('contain', 'Pending sync')
      .and('contain', 'booked/sync/enabled');
  });

  it('uses the new reservation form when editing, and edits the whole booking', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'list' });
    openListDay();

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

    // Same layout as the create form: inline picker, area picker, tool
    // checkboxes, selected-tool rows and the More chevron.
    cy.get('.modal .date-picker').should('be.visible');
    cy.get('.modal #form-tool').should('be.visible');
    cy.get('.modal #form-area').should('not.exist');
    cy.get('.modal #reservation-more').should('not.exist');
    cy.contains('.modal button.more-toggle', 'More').scrollIntoView().should('be.visible');
    cy.get('.modal input[type="radio"]').should('not.exist');

    // Clicking any tool name opens the aggregated booking: both records are
    // ticked, not just the Planer record that was clicked.
    cy.get('.modal input[type="checkbox"][value="1"]').should('be.checked');
    cy.get('.modal input[type="checkbox"][value="2"]').should('be.checked');
    cy.contains('.modal p', '2 tool(s) selected').scrollIntoView().should('be.visible');

    // Swap Table Saw out and Band Saw in, then move the booking.
    cy.get('.modal input[type="checkbox"][value="1"]').uncheck();
    cy.get('.modal input[type="checkbox"][value="3"]').check();
    cy.contains('.modal p.selected-count', '2 tool(s) selected').should('exist');
    cy.get('#form-start').invoke('val', '11:00').trigger('input');
    cy.get('#form-end').invoke('val', '13:00').trigger('input');
    cy.intercept('PATCH', '**/api/reservations/R1', {
      body: {
        reservation: reservationFixture({ referenceNumber: 'R1' }),
        reservations: [reservationFixture({ referenceNumber: 'R1' })]
      }
    }).as('updateBooking');
    cy.contains('.modal button', 'Update reservation').scrollIntoView().click();
    cy.wait('@updateBooking').then((interception) => {
      expect(interception.request.body.resourceIds).to.have.members([2, 3]);
      expect(interception.request.body.startDateTime).to.contain('T11:00:00');
      expect(interception.request.body.endDateTime).to.contain('T13:00:00');
    });
    cy.viewport(1280, 720);
  });

  it('cancels every record of an aggregated booking', () => {
    mountApp({ hash: 'list' });
    openListDay();
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.intercept('DELETE', '**/api/reservations/R1', { body: { ok: true } }).as('deleteSaw');
    cy.intercept('DELETE', '**/api/reservations/R2', { body: { ok: true } }).as('deletePlaner');
    cy.window().then((win) => {
      cy.stub(win, 'confirm').as('confirm').returns(true);
    });

    cy.contains('.modal button', 'Delete reservation').scrollIntoView().click();
    cy.wait('@deleteSaw');
    cy.wait('@deletePlaner');
    cy.get('@confirm').should('have.been.calledWith', 'Cancel this reservation for 2 tools?');
    cy.get('.modal').should('not.exist');
    cy.contains('.toast', 'Reservation cancelled').should('be.visible');
  });

  it('deletes a reservation while editing after confirmation', () => {
    mountApp({ hash: 'list' });

    openListDay(isoKeyForOffset(2));
    cy.contains('tbody tr.reservation-row', 'Grace Hopper').click();
    cy.intercept('DELETE', '**/api/reservations/R3', { body: { ok: true } }).as('delete');
    cy.window().then((win) => cy.stub(win, 'confirm').returns(true));

    cy.contains('.modal button', 'Delete reservation').scrollIntoView().click();
    cy.wait('@delete');
    cy.get('.modal').should('not.exist');
    cy.contains('.toast', 'Reservation cancelled').should('be.visible');
  });

  it('has no per-row Cancel button in the reservations list', () => {
    mountApp({ hash: 'list' });
    openListDay();

    cy.get('tbody tr.reservation-row').should('have.length.at.least', 1);
    // Rows keep time, duration, tools and title; cancelling happens in the edit modal.
    cy.get('tbody tr.reservation-row').first().find('td').should('have.length', 4);
    cy.get('tbody tr.reservation-row button').should('not.have.class', 'btn-outline-danger');
    cy.contains('tbody tr.reservation-row button', 'Cancel').should('not.exist');
    cy.contains('tbody tr.reservation-row', 'Table Saw').find('td').first().click();
    cy.contains('.modal button', 'Delete reservation').scrollIntoView().should('be.visible');
  });

  it('fits every tab on a phone screen without sideways scrolling', () => {
    cy.viewport(375, 667);
    mountApp({ hash: 'calendar' });

    const expectNoPageOverflow = () => {
      cy.document().then((doc) => {
        const root = doc.scrollingElement;
        expect(root.scrollWidth).to.be.at.most(root.clientWidth + 1);
      });
    };

    expectNoPageOverflow();
    cy.contains('button.nav-link', 'Reservations').click();
    expectNoPageOverflow();
    cy.contains('button.nav-link', 'Tools').click();
    expectNoPageOverflow();
    cy.contains('button.nav-link', 'Calendar').click();
    expectNoPageOverflow();

    cy.viewport(1280, 720);
  });

  it('scrolls the calendar sideways on phones so the days stay legible', () => {
    cy.viewport(375, 667);
    mountApp({ hash: 'calendar' });

    cy.get('.calendar-scroll').then(($scroll) => {
      // Narrower than the grid, so the wrapper scrolls instead of squishing cells.
      expect($scroll[0].scrollWidth).to.be.greaterThan($scroll[0].clientWidth);
    });
    cy.get('.calendar-grid:not(.day-head) .day-cell').first().then(($cell) => {
      expect($cell[0].getBoundingClientRect().width).to.be.at.least(70);
    });

    cy.viewport(1280, 720);
  });

  it('hides the day strip on phones and steps days by field and buttons', () => {
    cy.viewport(375, 667);
    mountApp({ hash: 'list' });

    // Fourteen day chips would crowd out the day itself, so they are gone on a
    // phone and the date field, Prev/Next and Today do the stepping.
    cy.get('.day-scrubber').should('not.be.visible');
    cy.get('.day-view-heading').should('contain', 'Today');

    cy.contains('button', /Next/).click();
    cy.get('input.list-date-input').should('have.value', isoKeyForOffset(1));
    cy.get('.day-view-heading h3').should('have.text', dayHeading(isoKeyForOffset(1)));
    cy.contains('tbody tr.reservation-row', 'Table Saw').should('be.visible');

    cy.contains('button', /Prev/).click();
    cy.get('input.list-date-input').should('have.value', isoKeyForOffset(0));
    cy.get('.day-view-heading').should('contain', 'Today');

    openListDayByDate(isoKeyForOffset(2));
    cy.contains('button', 'Today').click();
    cy.get('input.list-date-input').should('have.value', isoKeyForOffset(0));

    // A desktop-sized window still gets the strip, on the day being viewed.
    cy.viewport(1280, 900);
    cy.get('.day-scrubber').should('be.visible');
    cy.get(`.day-scrubber [data-scrub-day="${isoKeyForOffset(0)}"]`).should(
      'have.class',
      'active'
    );

    cy.viewport(1280, 720);
  });

  it('stacks each reservation field on its own row on phones', () => {
    cy.viewport(375, 667);
    // Two bookings on the viewed day, so the rule between rows shows.
    const secondBooking = reservationFixture({
      referenceNumber: 'R8',
      resourceId: 3,
      userId: 'user-2',
      user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
      userEmail: 'grace@example.org',
      userName: 'Grace Hopper',
      title: 'Grace Hopper',
      startDate: localIso(futureDay(1), 13, 0),
      endDate: localIso(futureDay(1), 15, 0),
      resource: { ...resourceSnapshot(3), resourceId: 3 }
    });
    mountApp({
      hash: 'list',
      reservations: () => [...reservationFixtures(), secondBooking]
    });
    openListDayByDate(isoKeyForOffset(1));

    cy.get('tbody tr.reservation-row').should('have.length', 2);
    cy.get('tbody tr.reservation-row')
      .first()
      .then(($row) => {
        const row = $row[0].getBoundingClientRect();
        const cells = [...$row[0].querySelectorAll('td')].map((td) =>
          td.getBoundingClientRect()
        );
        expect(cells).to.have.length(4);
        // Every field is on its own line, full width, never beside its neighbour.
        for (let i = 1; i < cells.length; i += 1) {
          expect(cells[i].top).to.be.at.least(cells[i - 1].bottom - 1);
        }
        for (const cell of cells) {
          expect(cell.width).to.be.closeTo(row.width, 2);
        }
      });

    // Reservations are separated by a horizontal rule.
    cy.get('tbody tr.reservation-row')
      .first()
      .should(($row) => {
        const style = window.getComputedStyle($row[0]);
        expect(style.borderBottomStyle).to.equal('solid');
        expect(parseFloat(style.borderBottomWidth)).to.be.greaterThan(0);
      });

    cy.document().then((doc) => {
      const root = doc.scrollingElement;
      expect(root.scrollWidth).to.be.at.most(root.clientWidth + 1);
    });

    cy.viewport(1280, 720);
  });

  it('keeps the reservation modal usable on a phone screen', () => {
    cy.viewport(375, 667);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // Nothing inside the modal scrolls sideways.
    cy.get('.modal .modal-body').then(($body) => {
      expect($body[0].scrollWidth).to.be.at.most($body[0].clientWidth + 1);
    });

    // The date picker day buttons are big enough to tap.
    cy.get('.date-picker .picker-day').first().then(($day) => {
      expect($day[0].getBoundingClientRect().height).to.be.at.least(28);
    });

    // Ticking a tool keeps its status stacked under the name in the same row,
    // and the action buttons stay on screen.
    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    cy.get('.modal .tool-option.selected').then(($row) => {
      const row = $row[0].getBoundingClientRect();
      const name = $row.find('.selected-tool-name')[0].getBoundingClientRect();
      const status = $row.find('.selected-tool-status')[0].getBoundingClientRect();
      expect(status.top).to.be.at.least(name.bottom - 1);
      expect(status.left).to.be.closeTo(name.left, 2);
      expect(status.right).to.be.at.most(row.right + 1);
    });

    cy.get('.modal-footer button.btn-primary').then(($button) => {
      const rect = $button[0].getBoundingClientRect();
      expect(rect.right).to.be.at.most(375);
      expect(rect.height).to.be.at.least(38);
      expect(rect.bottom).to.be.at.most(667);
    });

    cy.viewport(1280, 720);
  });

  it('draws the viewed day on a large timeline above its bookings', () => {
    cy.viewport(1280, 900);
    const todayKey = easternKey(new Date());
    const tomorrowKey = shiftKey(todayKey, 1);
    mountApp({
      hash: 'list',
      reservations: () => [
        ...reservationFixtures(),
        reservationFixture({
          referenceNumber: 'R9',
          resourceId: 1,
          startDate: relativeIso(0, 9, 0),
          endDate: relativeIso(0, 11, 0)
        })
      ]
    });

    // The day's timeline sits above that day's rows, with a current-time
    // anchor while the shop is open.
    cy.get('[data-gantt="day"]').then(($chart) => {
      cy.contains('tr.reservation-row', 'Table Saw').then(($row) => {
        expect($chart[0].getBoundingClientRect().bottom).to.be.at.most(
          $row[0].getBoundingClientRect().top + 1
        );
      });
    });
    cy.get('[data-gantt="day"] [data-gantt-anchor="now"]').should(
      withinOpeningHours() ? 'be.visible' : 'not.exist'
    );

    // Tomorrow has no current-time anchor, one row per booked tool drawn
    // against opening hours, and roomier bars than the modal's compact chart.
    openListDay(tomorrowKey);
    cy.get('[data-gantt="day"] [data-gantt-anchor]').should('not.exist');
    cy.get('[data-gantt="day"] .gantt-tick').then(($ticks) => {
      const labels = [...$ticks].map((tick) => tick.textContent.trim());
      // Opening and closing time are both labelled, nothing sits outside them.
      expect(labels[0]).to.match(/^10\s?AM$/);
      expect(labels[labels.length - 1]).to.match(/^10\s?PM$/);
      expect(labels).to.deep.equal(['10 AM', '12 PM', '2 PM', '4 PM', '6 PM', '8 PM', '10 PM']);
    });
    cy.get('[data-gantt="day"] .gantt').then(($gantt) => {
      expect($gantt[0].querySelectorAll('[data-gantt-row]').length).to.equal(2);
      // Each bar is drawn on its own tool's row, not stacked over the others.
      expectGanttRowsAligned($gantt);
      const tops = [...$gantt[0].querySelectorAll('.gantt-bar')].map((bar) =>
        Math.round(bar.getBoundingClientRect().top)
      );
      expect(new Set(tops).size).to.equal(2);
      // The whole day view is given over to this chart, so it is drawn tall.
      const row = $gantt[0].querySelector('.gantt-row').getBoundingClientRect();
      const bar = $gantt[0].querySelector('.gantt-bar').getBoundingClientRect();
      expect(row.height).to.be.at.least(30);
      expect(bar.height).to.be.at.least(18);
      expect(parseFloat(getComputedStyle($gantt[0]).fontSize)).to.be.at.least(12);
    });
    cy.get('[data-gantt="day"] [data-gantt-row="1"] .gantt-track').then(($track) => {
      const track = $track[0].getBoundingClientRect();
      cy.get('[data-gantt="day"] [data-gantt-row="1"] .gantt-bar').then(($bar) => {
        const bar = $bar[0].getBoundingClientRect();
        // 10:00-12:00 against the 10:00-22:00 window: starts at the left edge.
        expect(((bar.left - track.left) / track.width) * 100).to.be.closeTo(0, 1);
        expect((bar.width / track.width) * 100).to.be.closeTo((2 / 12) * 100, 1.5);
      });
    });
    // The next day's booking is drawn on that tool's own row, named by tool.
    openListDay(isoKeyForOffset(2));
    cy.get('[data-gantt="day"] [data-gantt-row="3"] .gantt-bar')
      .should('have.length', 1)
      .and('have.attr', 'aria-label')
      .and('contain', 'Band Saw');

    cy.viewport(1280, 720);
  });

  it('paints one area colour on the calendar, the list rows and the timeline', () => {
    cy.viewport(1280, 900);
    const colours = (value) => value.match(/\d+/g).slice(0, 3).map(Number);
    let woodshopColour = null;

    mountApp({ hash: 'calendar' });
    cy.contains('button.cal-event', 'Ada Lovelace')
      .invoke('css', 'background-color')
      .then((color) => {
        woodshopColour = colours(color);
        // The legend names the colour, and Woodshop's own tools share it.
        cy.contains('.calendar-legend .area-legend-item', 'Woodshop')
          .find('.area-legend-swatch')
          .invoke('css', 'background-color')
          .then((swatch) => expect(colours(swatch)).to.deep.equal(woodshopColour));
      });

    cy.contains('button.nav-link', 'Reservations').click();
    openListDay();
    // The timeline bars carry the calendar's colour down to the list.
    cy.get('[data-gantt="day"] .gantt-bar')
      .then(($bars) => {
        [...$bars].forEach((bar) => {
          expect(colours(getComputedStyle(bar).backgroundColor)).to.deep.equal(woodshopColour);
        });
      });
    // And each row wears it as an edge stripe, with the legend alongside.
    cy.contains('tr.reservation-row', 'Table Saw').then(($row) => {
      expect(colours($row[0].style.getPropertyValue('--row-area'))).to.deep.equal(woodshopColour);
    });
    cy.contains('.day-view-legend .area-legend-item', 'Woodshop').should('be.visible');

    cy.viewport(1280, 720);
  });

  it('gives each area its own colour, muted for other members\' bookings', () => {
    const day = futureDay(1);
    const metalBooking = reservationFixture({
      referenceNumber: 'METAL1',
      resourceId: 4,
      userId: 'user-2',
      user: { id: 'user-2', email: 'grace@example.org', name: 'Grace Hopper' },
      userEmail: 'grace@example.org',
      userName: 'Grace Hopper',
      title: 'Metal Worker',
      startDate: localIso(day, 14, 0),
      endDate: localIso(day, 16, 0),
      resource: { ...resourceSnapshot(4), resourceId: 4 }
    });
    mountApp({
      hash: 'calendar',
      reservations: () => [...reservationFixtures(), metalBooking]
    });

    // Two areas, two colours, two legend entries.
    cy.contains('button.cal-event', 'Ada Lovelace')
      .invoke('css', 'background-color')
      .then((woodshop) => {
        cy.contains('button.cal-event', 'Metal Worker')
          .should('have.class', 'not-mine')
          .invoke('css', 'background-color')
          .then((metal) => {
            expect(chromaOf(metal)).to.be.greaterThan(10);
            expect(metal).to.not.equal(woodshop);
          });
      });
    cy.get('.calendar-legend .area-legend-item').should('have.length', 2);
    cy.get('.calendar-legend').should('contain', 'Woodshop').and('contain', 'Metal');

    // The day view explains the same colours for its own bookings.
    cy.contains('button.nav-link', 'Reservations').click();
    openListDay();
    cy.get('.day-view-legend .area-legend-item').should('contain', 'Woodshop');
  });

  it('clips day timeline bars to opening hours and drops bookings outside them', () => {
    cy.viewport(1280, 900);
    mountApp({
      hash: 'list',
      reservations: () => [
        reservationFixture({
          referenceNumber: 'LATE',
          resourceId: 1,
          startDate: relativeIso(0, 21, 0),
          endDate: relativeIso(0, 23, 30)
        }),
        reservationFixture({
          referenceNumber: 'EARLY',
          resourceId: 2,
          startDate: relativeIso(0, 7, 0),
          endDate: relativeIso(0, 9, 0)
        })
      ]
    });

    // Today is the day on screen by default.
    const todayChart = '[data-gantt="day"]';
    // 21:00-23:30 runs past closing: only 21:00-22:00 is drawn, at the edge.
    cy.get(`${todayChart} [data-gantt-row="1"] .gantt-track`).then(($track) => {
      const track = $track[0].getBoundingClientRect();
      cy.get(`${todayChart} [data-gantt-row="1"] .gantt-bar`)
        .should('have.length', 1)
        .then(($bar) => {
          const bar = $bar[0].getBoundingClientRect();
          expect(((bar.left - track.left) / track.width) * 100).to.be.closeTo((11 / 12) * 100, 1.5);
          expect((bar.width / track.width) * 100).to.be.closeTo((1 / 12) * 100, 1.5);
          expect(bar.right).to.be.closeTo(track.right, 1.5);
        });
    });
    // 07:00-09:00 ends before opening, so the tool has no row at all.
    cy.get(`${todayChart} [data-gantt-row="2"]`).should('not.exist');
    cy.get(`${todayChart} [data-gantt-row]`).should('have.length', 1);

    cy.viewport(1280, 720);
  });

  it('highlights the matching reservation row when hovering an item on the timeline', () => {
    cy.viewport(1280, 900);
    mountApp({
      hash: 'list',
      reservations: () => [
        ...reservationFixtures(),
        reservationFixture({
          referenceNumber: 'R9',
          resourceId: 1,
          startDate: relativeIso(0, 9, 0),
          endDate: relativeIso(0, 11, 0)
        })
      ]
    });

    // An anchor spans the day, so the whole day's rows light up with it.
    if (withinOpeningHours()) {
      cy.get('[data-gantt="day"] [data-gantt-anchor="now"]').trigger('mouseenter');
      cy.get('tr.reservation-row.gantt-highlight')
        .should('have.length.at.least', 1)
        .and('contain', 'Table Saw');
      cy.get('[data-gantt="day"] [data-gantt-anchor="now"]').trigger('mouseleave');
      cy.get('tr.reservation-row.gantt-highlight').should('not.exist');
    }

    // Tomorrow: the hovered bar names its tool, and only the Table Saw
    // booking lights up.
    openListDay();
    cy.get('[data-gantt="day"] [data-gantt-row="1"] .gantt-bar').trigger('mouseenter');
    cy.get('[data-gantt="day"] .gantt-tooltip.show')
      .should('be.visible')
      .and('contain', 'Table Saw');
    cy.get('[data-gantt="day"] .gantt-row.highlight').should('have.attr', 'data-gantt-row', '1');
    cy.get('tr.reservation-row.gantt-highlight')
      .should('have.length', 1)
      .and('contain', 'Table Saw');
    cy.get('[data-gantt="day"] [data-gantt-row="1"] .gantt-bar').trigger('mouseleave');
    cy.get('tr.reservation-row.gantt-highlight').should('not.exist');

    cy.viewport(1280, 720);
  });

  it('draws the selected tools\' bookings in the modal with start and end anchors', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // Nothing to plot until a tool is chosen.
    cy.get('[data-gantt="modal"]').should('not.exist');

    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    cy.get('[data-gantt="modal"]').should('be.visible');
    cy.get('[data-gantt="modal"] .gantt').then(($chart) => {
      expect($chart[0].getBoundingClientRect().height).to.be.at.most(120);
    });
    // One row per selected tool, with that tool's existing bookings on it.
    cy.get('[data-gantt="modal"] [data-gantt-row]').should('have.length', 1);
    cy.get('[data-gantt="modal"] .gantt').then(($gantt) => expectGanttRowsAligned($gantt));
    cy.get('[data-gantt="modal"] [data-gantt-row="1"] .gantt-bar').should('have.length', 1);
    cy.get('[data-gantt="modal"] [data-gantt-row="2"]').should('not.exist');
    // The 10:00-12:00 booking's window is the whole opening day, so the chart
    // starts at 10 AM and runs to closing time.
    cy.get('[data-gantt="modal"] .gantt-tick')
      .first()
      .invoke('text')
      .should('match', /^10(:00)?\s?AM$/);
    cy.get('[data-gantt="modal"] .gantt-tick').then(($ticks) => {
      const labels = [...$ticks].map((tick) => tick.textContent.trim());
      expect(labels).to.deep.equal(['10 AM', '12 PM', '2 PM', '4 PM', '6 PM', '8 PM', '10 PM']);
    });

    // Start and end anchors line up with the shaded band of the new booking.
    cy.get('[data-gantt="modal"] [data-gantt-anchor="start"]').should('be.visible');
    cy.get('[data-gantt="modal"] [data-gantt-anchor="end"]').should('be.visible');
    cy.get('[data-gantt="modal"] .gantt-selection').should('exist');

    // Hovering a bar names the tool it belongs to.
    cy.get('[data-gantt="modal"] .gantt-bar').trigger('mouseenter');
    cy.get('[data-gantt="modal"] .gantt-tooltip.show')
      .should('be.visible')
      .and('contain', 'Table Saw');
    cy.get('[data-gantt="modal"] .gantt-bar').trigger('mouseleave');

    // Ticking another tool adds its row and its bookings.
    cy.get('input[type="checkbox"][value="2"]').scrollIntoView().check();
    cy.get('[data-gantt="modal"] [data-gantt-row]').should('have.length', 2);
    cy.get('[data-gantt="modal"] [data-gantt-row="2"] .gantt-bar').should('have.length', 1);
    cy.get('[data-gantt="modal"] .gantt').then(($gantt) => {
      expectGanttRowsAligned($gantt);
      const tops = [...$gantt[0].querySelectorAll('.gantt-bar')].map((bar) =>
        Math.round(bar.getBoundingClientRect().top)
      );
      expect(new Set(tops).size).to.equal(2);
    });

    cy.viewport(1280, 720);
  });

  it('spans the modal timeline from opening on the start day to closing on the end day', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();
    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();

    // An evening booking keeps its true place in the day instead of the chart
    // cropping itself to the booking.
    cy.get('#form-start').invoke('val', '18:00').trigger('input');
    cy.get('#form-end').invoke('val', '20:00').trigger('input');
    cy.get('[data-gantt="modal"] .gantt-axis .gantt-track').then(($track) => {
      const track = $track[0].getBoundingClientRect();
      cy.get('[data-gantt="modal"] .gantt-selection').then(($band) => {
        const band = $band[0].getBoundingClientRect();
        // 18:00-20:00 is the last third of the 10 AM-10 PM window.
        expect(((band.left - track.left) / track.width) * 100).to.be.closeTo((8 / 12) * 100, 1.5);
        expect((band.width / track.width) * 100).to.be.closeTo((2 / 12) * 100, 1.5);
      });
    });

    // A two day booking runs from opening on the first day to closing on the
    // second, with every tick naming its day so the hours do not repeat blindly.
    // A June booking keeps the span clear of any daylight-saving switch.
    cy.get('#form-multiday').check();
    const startKey = '2027-06-15';
    const endKey = '2027-06-16';
    cy.get('#form-date').invoke('val', startKey).trigger('change');
    cy.get('#form-end-date').invoke('val', endKey).trigger('input');
    const tick = (key, hour) => {
      const { year, month, day } = keyParts(key);
      return new Intl.DateTimeFormat(LOCALE, {
        timeZone: TIME_ZONE,
        weekday: 'short',
        hour: 'numeric'
      }).format(new Date(easternIso(year, month, day, hour)));
    };
    cy.get('[data-gantt="modal"] .gantt-tick').then(($ticks) => {
      const labels = [...$ticks].map((t) => t.textContent.trim());
      expect(labels).to.deep.equal([
        tick(startKey, 10),
        tick(startKey, 16),
        tick(startKey, 22),
        tick(endKey, 4),
        tick(endKey, 10),
        tick(endKey, 16),
        tick(endKey, 22)
      ]);
    });

    cy.viewport(1280, 720);
  });

  it('emphasises conflicts on the modal timeline and blocks submission', () => {
    cy.viewport(1280, 900);
    mountApp({ hash: 'calendar' });
    openNewReservationModal();

    // Table Saw is booked 10:00-12:00 tomorrow, which is the default booking.
    cy.get('input[type="checkbox"][value="1"]').scrollIntoView().check();
    cy.get('[data-gantt="modal"] .gantt-bar.conflict').should('have.length', 1);
    cy.get('.modal .conflict-badge').should('contain', '1 conflict');
    cy.get('.modal .conflict-alert')
      .scrollIntoView()
      .should('be.visible')
      .and('contain', 'Overlaps 1 existing reservation');
    cy.contains('.modal button', 'Create reservation').should('be.disabled');

    // Hovering the offending bar calls the conflict out.
    cy.get('[data-gantt="modal"] .gantt-bar.conflict').trigger('mouseenter');
    cy.get('[data-gantt="modal"] .gantt-tooltip.show')
      .should('contain', 'Table Saw')
      .and('contain', 'Conflict');
    cy.get('[data-gantt="modal"] .gantt-bar.conflict').trigger('mouseleave');

    // Moving clear of the booking drops the conflict and re-enables submit.
    cy.get('#form-start').invoke('val', '12:00').trigger('input');
    cy.get('#form-end').invoke('val', '14:00').trigger('input');
    cy.get('[data-gantt="modal"] .gantt-bar.conflict').should('not.exist');
    cy.get('.modal .conflict-badge').should('contain', 'No conflicts');
    cy.get('.modal .conflict-alert').should('not.exist');
    cy.contains('.modal button', 'Create reservation').should('not.be.disabled');

    cy.viewport(1280, 720);
  });

  it('filters the area list while typing and adds every tool in the clicked area', () => {
    cy.viewport(1280, 900);
    const resources = () => [
      ...resourcesFixture(),
      {
        resourceId: 5,
        name: 'Forge',
        statusId: 1,
        status: 'green',
        area: 'Forge',
        toolCode: 'FG1',
        color: '#68c8e1',
        customAttributes: [],
        imageUrl: ''
      },
      {
        resourceId: 6,
        name: 'Anvil',
        statusId: 1,
        status: 'green',
        area: 'Forge',
        toolCode: 'AN1',
        color: '#68c8e1',
        customAttributes: [],
        imageUrl: ''
      }
    ];
    const areas = () => [
      ...areasFixture(),
      { name: 'Forge', resources: resources().filter((r) => r.area === 'Forge') }
    ];
    mountApp({ hash: 'calendar', resources, areas });
    openNewReservationModal();

    // Every area holding more than one tool is offered at the bottom of the
    // menu, with the tools it holds.
    cy.get('.area-option').should('have.length', 2);
    cy.get('.area-option').should('not.contain', 'Metal');
    cy.contains('.area-option', 'Forge')
      .find('.area-option-tools')
      .should('contain', 'Forge')
      .and('contain', 'Anvil');

    // Typing a few letters narrows the menu to that area and its tools.
    cy.get('input[placeholder="Filter tools or areas..."]').type('For');
    cy.get('.area-option').should('have.length', 1).and('contain', 'Forge');
    cy.get('.tool-option').should('have.length', 2);
    cy.contains('.area-option', 'Forge').find('button').click();
    cy.get('.tool-option.selected').should('have.length', 2);
    cy.contains('p.selected-count', '2 tool(s) selected').should('exist');
    cy.get('.tool-option.selected').then(($rows) => {
      expect($rows.text()).to.contain('Forge');
      expect($rows.text()).to.contain('Anvil');
    });

    // A filter that matches no area hides the area list entirely.
    cy.get('input[placeholder="Filter tools or areas..."]').clear().type('zzz');
    cy.get('.area-option').should('not.exist');
    cy.contains('.modal', 'No tools match this filter.').should('be.visible');

    cy.viewport(1280, 720);
  });

  it('persists the selected tab in the URL hash', () => {
    mountApp({ hash: 'calendar' });

    cy.location('hash').should('eq', '#calendar');
    cy.contains('button', 'Reservations').click();
    cy.location('hash').should('eq', `#list/${isoKeyForOffset(0)}`);
    cy.contains('button', 'Tools').click();
    cy.location('hash').should('eq', '#resources');
    cy.contains('button', 'Calendar').click();
    cy.location('hash').should('eq', '#calendar');
  });
});
