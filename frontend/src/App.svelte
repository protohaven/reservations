<script>
  import { onMount, tick } from 'svelte';
  import { api } from '$lib/api.js';
  import AreaLegend from './components/AreaLegend.svelte';
  import ReservationStats from './components/ReservationStats.svelte';
  import ReservationGantt from './components/ReservationGantt.svelte';

  // Protohaven is in Eastern time; every rendered timestamp is pinned to that
  // zone instead of the browser's timezone/locale settings.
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

  function isoDate(date) {
    if (isNaN(date)) return '';
    const { year, month, day } = zonedParts(date);
    return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  }

  function isoDateParts(key) {
    const [y, m, d] = String(key || '').split('-').map(Number);
    return { year: y || 1970, month: (m || 1) - 1, day: d || 1 };
  }

  function isoKeyFromParts(year, month, day) {
    const date = new Date(Date.UTC(year, month, day));
    return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(
      date.getUTCDate()
    ).padStart(2, '0')}`;
  }

  function shiftIsoDate(key, days) {
    const { year, month, day } = isoDateParts(key || isoDate(new Date()));
    return isoKeyFromParts(year, month, day + days);
  }

  function formatZonedTime(date, options) {
    return new Intl.DateTimeFormat(LOCALE, { timeZone: TIME_ZONE, ...options }).format(date);
  }

  // Convert a Protohaven wall-clock date + HH:MM into an epoch timestamp. The
  // browser's own timezone never enters into it, so the timeline lines up with
  // the times the form shows.
  function easternWallToMs(key, time) {
    const { year, month, day } = isoDateParts(key);
    const [hour, minute] = String(time || '00:00').split(':').map(Number);
    const wall = Date.UTC(year, month, day, hour || 0, minute || 0, 0);
    let utc = wall;
    for (let i = 0; i < 3; i += 1) {
      const parts = zonedParts(new Date(utc));
      const offset =
        Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second) -
        utc;
      const next = wall - offset;
      if (next === utc) break;
      utc = next;
    }
    return utc;
  }

  function hourKey(hour) {
    return `${String(hour).padStart(2, '0')}:00`;
  }

  // The timelines only show opening hours, so a day's window runs from opening
  // to closing time instead of midnight to midnight.
  function timelineHours(cfg) {
    const businessHours = cfg?.businessHours || { start: 10, end: 22 };
    const start = Number(businessHours.start);
    const end = Number(businessHours.end);
    return {
      start: Number.isFinite(start) ? start : 10,
      end: Number.isFinite(end) ? end : 22
    };
  }

  function dayWindowMs(key, hours) {
    return {
      start: easternWallToMs(key, hourKey(hours.start)),
      end: easternWallToMs(key, hourKey(hours.end))
    };
  }

  let loading = true;
  let config = null;
  let me = null;
  let admin = false;
  let tab = 'calendar';
  let error = '';
  let message = '';
  let warning = '';
  let submitting = false;
  // A booking can be several records (one per tool) from the same user at the
  // same start/end time; editing any of them edits the whole group.
  let editingRefs = [];
  // Booked references of the edited records, in group order, so the editor can
  // link out to the remote reservations that were synced.
  let editingBookedLinks = [];
  // Summary of the edited records that have no Booked reference yet: whether
  // they are queued, how many pushes failed and the last error Booked gave.
  let editingPendingSync = null;
  let toolFilter = '';

  let resources = [];
  // Reservations are fetched per month/list window, so flag the fetch and the
  // recompute it triggers instead of leaving the calendar silently stale.
  let reservationsLoading = false;
  let reservationsRequestId = 0;
  let areas = [];
  let reservations = [];
  // Tools tab sort columns, accepted in the `sort` query parameter.
  const RESOURCE_SORT_COLUMNS = ['name', 'area', 'next', 'state'];
  const DEFAULT_RESOURCE_SORT = 'name:asc';

  function parseSortChoice(value) {
    const [column, dir] = String(value || '').split(':');
    if (!RESOURCE_SORT_COLUMNS.includes(column)) return { column: 'name', dir: 'asc' };
    return { column, dir: dir === 'desc' ? 'desc' : 'asc' };
  }

  // `month=YYYY-MM` names the calendar month; the current month is implied.
  function parseMonthParam(value) {
    const match = /^(\d{4})-(\d{2})$/.exec(String(value || '').trim());
    if (!match) return null;
    const year = Number(match[1]);
    const month = Number(match[2]);
    if (month < 1 || month > 12) return null;
    return { year, month: month - 1 };
  }

  function monthParam(year, month) {
    return `${year}-${String(month + 1).padStart(2, '0')}`;
  }

  // Top-level filters, the Tools tab sort and the calendar month live in the
  // URL query string so a reload, or a shared link, restores them.
  function filtersFromUrl() {
    if (typeof window === 'undefined') return { areas: [], tools: [], sort: '', month: '' };
    const params = new URLSearchParams(window.location.search);
    return {
      areas: params.getAll('area'),
      tools: params.getAll('tool'),
      sort: params.get('sort') || '',
      month: params.get('month') || ''
    };
  }

  function persistFiltersToUrl(filterAreas, filterTools, sort, month) {
    if (typeof window === 'undefined') return;
    const params = new URLSearchParams(window.location.search);
    params.delete('area');
    params.delete('tool');
    params.delete('sort');
    params.delete('month');
    for (const area of filterAreas) params.append('area', area);
    for (const id of filterTools) params.append('tool', id);
    // The default order is implied, so it stays out of a shared link.
    if (sort && sort !== DEFAULT_RESOURCE_SORT) params.set('sort', sort);
    if (month) params.set('month', month);
    const query = params.toString();
    const next = `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`;
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (next !== current) window.history.replaceState(null, '', next);
  }

  const initialFilters = filtersFromUrl();
  const initialSort = parseSortChoice(initialFilters.sort);
  // Global area filter: empty means every area is shown.
  let areaFilter = initialFilters.areas;
  let areaMenuOpen = false;
  // Global tool filter: empty means reservations for every tool are shown.
  let toolFilterIds = initialFilters.tools;
  let toolMenuOpen = false;
  let resourceSort = initialSort.column;
  let resourceSortDir = initialSort.dir;
  let limitSummary = null;
  let limitsOpen = false;
  // Group/role label shown under the signed-in email, derived from the OIDC
  // roles on the session user. More than one role collapses to a count, with
  // the full list exposed as a hover tooltip.
  $: userRoles = me?.roles?.length ? me.roles : admin ? ['Admin'] : [];
  $: userGroup = userRoles.length > 1 ? `${userRoles.length} roles` : userRoles.join(', ');
  $: userGroupTitle = userRoles.length > 1 ? userRoles.join(', ') : null;
  // Title, description and the limits/usage summary stay tucked away behind
  // the "More" chevron so the booking form stays compact.
  let showMore = false;
  // The reservation form lives in a modal rather than its own tab.
  let showFormModal = false;
  // Enlarged tool photo shown over the form when a thumbnail is clicked.
  let lightbox = null;
  // Wall clock used for "today" and the current-time anchor on the timeline.
  let nowMs = Date.now();

  // The reservations list shows a single day at a time, `listAnchor` (today by
  // default). The day scrubber slides across the neighbouring days, so past
  // reservations stay out of sight until the user steps back to them.
  let listAnchor = isoDate(new Date());
  let listFocusRef = '';
  // Days fetched after the anchor, and the slack fetched before it so stepping
  // back a day or two does not need another round trip.
  const LIST_WINDOW_DAYS = 30;
  const LIST_LOOKBACK_DAYS = 7;
  // Days shown in the scrubber strip, and how many of them lead the anchor.
  const SCRUB_DAYS = 14;
  const SCRUB_LEAD_DAYS = 3;
  let scrubStart = shiftIsoDate(isoDate(new Date()), -SCRUB_LEAD_DAYS);
  // Wall-clock window whose reservations are currently loaded for the list.
  let listRange = { start: '', end: '' };
  // True while the pointer is dragging across the day scrubber.
  let scrubbing = false;

  // The Tools tab looks further ahead than the calendar month so the next
  // booking for each tool is visible.
  const NEXT_RESERVATION_WINDOW_DAYS = 90;
  let nextReservations = [];
  let nextReservationsRequestId = 0;

  const initialEasternParts = zonedParts(new Date());
  const initialMonth = parseMonthParam(initialFilters.month);
  let viewYear = initialMonth ? initialMonth.year : initialEasternParts.year;
  let viewMonth = initialMonth ? initialMonth.month : initialEasternParts.month - 1;
  // Keep the URL in sync whenever the top-level filters, Tools sort or shown
  // calendar month change. The current month stays out of the query string.
  $: persistFiltersToUrl(
    areaFilter,
    toolFilterIds,
    `${resourceSort}:${resourceSortDir}`,
    viewYear === initialEasternParts.year && viewMonth === initialEasternParts.month - 1
      ? ''
      : monthParam(viewYear, viewMonth)
  );
  // True while the top-level filters narrow what the views show.
  $: filtersActive = areaFilter.length > 0 || toolFilterIds.length > 0;

  // Inline date picker shown under the date input on the reservation form.
  let pickerYear = initialEasternParts.year;
  let pickerMonth = initialEasternParts.month - 1;
  let pickerSyncedDate = '';
  // First day clicked in the multi-day picker, waiting for the second click.
  let pickerRangeAnchor = '';

  let form = defaultForm();
  let devLogin = { email: '', name: '', roles: 'Admin' };

  function defaultForm() {
    const tomorrow = shiftIsoDate(isoDate(new Date()), 1);
    return {
      resourceIds: [],
      date: tomorrow,
      endDate: tomorrow,
      multiDay: false,
      start: '10:00',
      end: '12:00',
      title: '',
      description: ''
    };
  }

  function timeValue(value) {
    if (!value) return '';
    const d = new Date(value);
    if (isNaN(d)) return '';
    const { hour, minute } = zonedParts(d);
    return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
  }

  function fmtTime(value) {
    if (!value) return '';
    const d = new Date(value);
    if (isNaN(d)) return value;
    return formatZonedTime(d, { hour: 'numeric', minute: '2-digit' });
  }

  function fmtDayHeading(key) {
    const { year, month, day } = isoDateParts(key);
    // Calendar dates are already local to Protohaven, so format them as UTC
    // fields to keep them from shifting a day.
    return new Intl.DateTimeFormat(LOCALE, {
      timeZone: 'UTC',
      weekday: 'long',
      month: 'long',
      day: 'numeric'
    }).format(new Date(Date.UTC(year, month, day)));
  }

  function fmtDuration(startValue, endValue) {
    if (!startValue || !endValue) return '';
    const start = new Date(startValue);
    const end = new Date(endValue);
    if (isNaN(start) || isNaN(end)) return '';
    const minutes = Math.round((end - start) / 60000);
    if (minutes < 60) return `${minutes}m`;
    const hours = Math.floor(minutes / 60);
    const remainder = minutes % 60;
    return remainder ? `${hours}h ${remainder}m` : `${hours}h`;
  }

  // Multi-day reservations need the end date beside the end time; single-day
  // ones stay as a plain time range.
  function fmtEndStamp(startValue, endValue) {
    if (!endValue) return '';
    const time = fmtTime(endValue);
    if (!startValue) return time;
    const end = new Date(endValue);
    if (isNaN(end)) return time;
    if (isoDate(new Date(startValue)) === isoDate(end)) return time;
    return `${formatZonedTime(end, { month: 'short', day: 'numeric' })} ${time}`;
  }

  function displayResourceName(resource) {
    const name = String(resource?.name || resource?.resourceId || '');
    const area = String(resource?.area || '');
    if (area && name.startsWith(`${area} - `)) {
      return name.slice(area.length + 3);
    }
    return name;
  }

  function timeToHours(value) {
    if (!value) return 0;
    const [h, m] = value.split(':').map(Number);
    return h + (m || 0) / 60;
  }

  function businessHourLabel(hour) {
    const h = Math.floor(hour);
    const m = Math.round((hour - h) * 60);
    return `${String(h).padStart(2, '0')}:${String(m || 0).padStart(2, '0')}`;
  }

  function fmtHours(value) {
    if (value === null || value === undefined || isNaN(Number(value))) return '—';
    const hours = Number(value);
    if (hours === 0) return '0h';
    return `${hours.toFixed(1)}h`;
  }

  // Business hours covered by a reservation, counting every day it spans.
  function businessHoursBetween(date, start, end, endDate) {
    if (!date || !start || !end) return 0;
    const lastDate = endDate || date;
    if (lastDate < date) return 0;
    const businessHours = config?.businessHours || { start: 10, end: 22 };
    const openMinutes = Number(businessHours.start) * 60;
    const closeMinutes = Number(businessHours.end) * 60;
    let total = 0;
    for (let key = date; key <= lastDate; key = shiftIsoDate(key, 1)) {
      const dayStart = key === date ? timeToHours(start) * 60 : 0;
      const dayEnd = key === lastDate ? timeToHours(end) * 60 : 24 * 60;
      const overlapStart = Math.max(dayStart, openMinutes);
      const overlapEnd = Math.min(dayEnd, closeMinutes);
      if (overlapEnd > overlapStart) total += (overlapEnd - overlapStart) / 60;
    }
    return total;
  }

  // Live validation for the date/time fields. Empty string means valid.
  function reservationRangeError(f) {
    if (!f.date || !f.start || !f.end) return '';
    const endDate = f.multiDay ? f.endDate || f.date : f.date;
    if (f.multiDay && f.endDate && f.endDate < f.date) {
      return 'End date must be on or after the start date';
    }
    if (endDate === f.date && f.end <= f.start) {
      return 'End time must be after start time';
    }
    return '';
  }

  // --- Reservation timelines (Gantt) -------------------------------------
  // Start/end of a reservation as epoch milliseconds, or null when unusable.
  function reservationMs(reservation) {
    const start = new Date(reservation?.startDate).getTime();
    const end = new Date(reservation?.endDate || reservation?.startDate).getTime();
    if (isNaN(start) || isNaN(end)) return null;
    return { start, end: end > start ? end : start };
  }

  function overlapsRange(reservation, range) {
    if (!range) return false;
    const span = reservationMs(reservation);
    if (!span) return false;
    return span.start < range.end && span.end > range.start;
  }

  // One bar of the timeline. `conflict` marks a bar that overlaps the
  // reservation being created or edited. Bars carry the same area colour (and
  // the same muting for other members' bookings) as the calendar blocks.
  function ganttBar(reservation, rowId, { conflict = false, colorMap = null } = {}) {
    const span = reservationMs(reservation);
    if (!span) return null;
    const toolName =
      displayResourceName(reservation.resource) || toolNameById(rowId) || 'Reservation';
    const owner = String(reservation.user?.name || reservation.userName || '').trim();
    const when = `${fmtTime(reservation.startDate)} – ${fmtEndStamp(
      reservation.startDate,
      reservation.endDate
    )}`;
    const mine = reservationBelongsToMe(reservation);
    const fill = areaFill(reservationArea(reservation), colorMap || areaColorMap, {
      mine,
      fallback: reservation.resource?.color
    });
    return {
      id: `${reservation.referenceNumber ?? rowId}@${span.start}`,
      rowId,
      start: span.start,
      end: span.end,
      title: toolName,
      detail: owner ? `${when} · ${owner}` : when,
      conflict,
      mine,
      color: fill.background
    };
  }

  // Window of the new/edit reservation, or null while the times are invalid.
  function formRangeMs(f) {
    if (!f || !f.date || !f.start || !f.end) return null;
    const endDate = f.multiDay ? f.endDate || f.date : f.date;
    if (!endDate) return null;
    const start = easternWallToMs(f.date, f.start);
    const end = easternWallToMs(endDate, f.end);
    if (!start || !end || end <= start) return null;
    return { start, end };
  }

  // Reservations that belong on the modal's timeline: the selected tools,
  // minus the records of the booking being edited (they are the selection).
  function modalGanttBarsFor(list, toolIds, excludedRefs, range, colorMap) {
    const tools = new Set(toolIds || []);
    const excluded = new Set(excludedRefs || []);
    const bars = [];
    for (const reservation of list || []) {
      if (excluded.has(reservation.referenceNumber)) continue;
      const rowId = reservationToolId(reservation);
      if (!tools.has(rowId)) continue;
      const bar = ganttBar(reservation, rowId, {
        conflict: overlapsRange(reservation, range),
        colorMap
      });
      if (bar) bars.push(bar);
    }
    return bars;
  }

  // The modal's timeline spans the whole of the reservation's first and last
  // days during opening hours: from opening time on the start day to closing
  // time on the end day. That leaves the empty space around the booking in
  // view instead of cropping the chart tightly to it. A booking that reaches
  // outside opening hours widens the window rather than being cut off.
  function ganttWindowFor(range, startKey, endKey, hours) {
    if (!range) return null;
    let start = range.start;
    let end = range.end;
    const openStart = easternWallToMs(
      startKey || isoDate(new Date(range.start)),
      hourKey(hours.start)
    );
    const closeEnd = easternWallToMs(
      endKey || isoDate(new Date(range.end)),
      hourKey(hours.end)
    );
    if (closeEnd > openStart) {
      start = Math.min(start, openStart);
      end = Math.max(end, closeEnd);
    }
    return { start, end };
  }

  // Timeline for the Reservations list's day: one row per tool booked during
  // opening hours that day, every bar clamped to the window.
  function dayGanttChart(dayKey, list, today, now, hours, colorMap) {
    const bounds = dayWindowMs(dayKey, hours);
    const rows = new Map();
    const bars = [];
    for (const reservation of list || []) {
      const rowId = reservationToolId(reservation);
      if (!rowId || !overlapsRange(reservation, bounds)) continue;
      if (!rows.has(rowId)) {
        rows.set(rowId, {
          id: rowId,
          label: displayResourceName(reservation.resource) || toolNameById(rowId)
        });
      }
      const bar = ganttBar(reservation, rowId, { colorMap });
      if (bar) bars.push(bar);
    }
    bars.sort((a, b) => a.start - b.start);
    return {
      rows: [...rows.values()].sort((a, b) => a.label.localeCompare(b.label)),
      bars,
      windowStart: bounds.start,
      windowEnd: bounds.end,
      anchors:
        dayKey === today ? [{ id: 'now', kind: 'now', at: now, label: `Now ${fmtTime(now)}` }] : []
    };
  }

  function statusName(resource) {
    const status = String(resource?.status || '').trim().toLowerCase();
    if (['green', 'yellow', 'red'].includes(status)) {
      return status.charAt(0).toUpperCase() + status.slice(1);
    }
    return Number(resource?.statusId) === 1 ? 'Green' : 'Red';
  }

  function statusDotClass(resource) {
    const status = String(resource?.status || '').trim().toLowerCase();
    if (status === 'green') return 'dot-green';
    if (status === 'yellow') return 'dot-yellow';
    if (status === 'red') return 'dot-red';
    return Number(resource?.statusId) === 1 ? 'dot-green' : 'dot-red';
  }

  // Colour indications are per area (not per tool), so one area reads the same
  // on the calendar, in the list and on the timelines. Areas normally bring a
  // colour from Airtable; the palette covers areas that have none yet.
  const AREA_PALETTE = [
    '#3b7dd8',
    '#7a5ae0',
    '#a94fd0',
    '#d1478c',
    '#d64a3b',
    '#d97b1f',
    '#b5891a',
    '#7d9c2a',
    '#3f9e57',
    '#1f9d8f',
    '#2b8fbf',
    '#6f7fd6'
  ];
  const DEFAULT_AREA_COLOR = '#2b8fbf';
  const WHITE_TEXT = '#ffffff';
  const DARK_TEXT = '#1b1b1b';
  // Text pairs with a fill only once the two clear this contrast ratio.
  const MIN_TEXT_CONTRAST = 4.5;

  function parseHexColor(value) {
    const match = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(value || '').trim());
    if (!match) return null;
    let hex = match[1];
    if (hex.length === 3) {
      hex = hex
        .split('')
        .map((c) => c + c)
        .join('');
    }
    return [
      parseInt(hex.slice(0, 2), 16),
      parseInt(hex.slice(2, 4), 16),
      parseInt(hex.slice(4, 6), 16)
    ];
  }

  function resolveColorChannels(value) {
    const text = String(value || '').trim();
    if (!text) return null;
    const hex = parseHexColor(text);
    if (hex) return hex;
    if (typeof document === 'undefined' || !document.body) return null;
    // Resolve CSS colour names (e.g. "yellow") through the browser.
    const probe = document.createElement('span');
    probe.style.display = 'none';
    probe.style.color = text;
    if (!probe.style.color) return null;
    document.body.appendChild(probe);
    const computed = window.getComputedStyle(probe).color || '';
    probe.remove();
    const match = /^rgba?\(([^)]+)\)$/.exec(computed);
    if (!match) return null;
    const parts = match[1].split(',').map((part) => Number.parseFloat(part));
    if (parts.length < 3 || parts.slice(0, 3).some((n) => Number.isNaN(n))) return null;
    return parts.slice(0, 3).map((n) => Math.max(0, Math.min(255, Math.round(n))));
  }

  function relativeLuminance([r, g, b]) {
    const channel = (value) => {
      const c = value / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  }

  const DARK_TEXT_LUMINANCE = relativeLuminance(parseHexColor(DARK_TEXT));

  // Text colour for a fill, and whether it reads well enough.
  function textForFill(channels) {
    const luminance = relativeLuminance(channels);
    const whiteContrast = 1.05 / (luminance + 0.05);
    const darkContrast = (luminance + 0.05) / (DARK_TEXT_LUMINANCE + 0.05);
    return {
      contrast: Math.max(whiteContrast, darkContrast),
      white: whiteContrast >= darkContrast,
      color: whiteContrast >= darkContrast ? WHITE_TEXT : DARK_TEXT
    };
  }

  function mixChannels(from, to, amount) {
    return from.map((channel, index) => Math.round(channel + (to[index] - channel) * amount));
  }

  function scaleChannels(channels, factor) {
    return channels.map((channel) => Math.round(channel * factor));
  }

  // Stable colour for an area that brings none of its own: the name (not the
  // order areas happen to be listed in) picks the palette entry, so an area
  // keeps its colour as other areas come and go.
  function paletteColorFor(area) {
    const key = String(area || '').trim();
    if (!key) return DEFAULT_AREA_COLOR;
    let hash = 0;
    for (let i = 0; i < key.length; i += 1) {
      hash = (hash * 31 + key.charCodeAt(i)) >>> 0;
    }
    return AREA_PALETTE[hash % AREA_PALETTE.length];
  }

  // Area name -> colour, from the areas/resources the API returned.
  function buildAreaColorMap(areaList, resourceList) {
    const map = new Map();
    for (const area of areaList || []) {
      const name = String(area?.name || '').trim();
      if (!name) continue;
      const fromResources = (area.resources || [])
        .map((resource) => String(resource?.color || '').trim())
        .find(Boolean);
      const color = String(area.color || '').trim() || fromResources || '';
      if (color) map.set(name, color);
    }
    for (const resource of resourceList || []) {
      const name = String(resource?.area || '').trim();
      const color = String(resource?.color || '').trim();
      if (name && color && !map.has(name)) map.set(name, color);
    }
    return map;
  }

  function areaColorFor(area, colorMap, fallback = '') {
    const key = String(area || '').trim();
    const known = key ? colorMap?.get(key) : '';
    return known || String(fallback || '').trim() || paletteColorFor(key);
  }

  // Fill and text colour for one area's blocks. Other members' bookings keep
  // their area's hue but are slightly desaturated and lifted off the page, so
  // the signed-in member's own bookings stand out without hiding theirs. The
  // fill is nudged along its own hue until the text pairing is legible.
  function areaFill(area, colorMap, { mine = true, fallback = '' } = {}) {
    const channels =
      resolveColorChannels(areaColorFor(area, colorMap, fallback)) ||
      parseHexColor(DEFAULT_AREA_COLOR);
    let fill = channels;
    if (!mine) {
      const grey = 0.299 * channels[0] + 0.587 * channels[1] + 0.114 * channels[2];
      fill = mixChannels(channels, [grey, grey, grey], 0.55);
      fill = mixChannels(fill, [255, 255, 255], 0.1);
    }
    for (let i = 0; i < 24; i += 1) {
      const text = textForFill(fill);
      if (text.contrast >= MIN_TEXT_CONTRAST) break;
      fill = text.white
        ? scaleChannels(fill, 0.94)
        : mixChannels(fill, [255, 255, 255], 0.08);
    }
    return {
      background: `rgb(${fill[0]}, ${fill[1]}, ${fill[2]})`,
      color: textForFill(fill).color
    };
  }

  function matchesToolFilter(resource, query) {
    const q = String(query || '').trim().toLowerCase();
    if (!q) return true;
    return [resource.name, resource.area, resource.toolCode].some((value) =>
      String(value || '').toLowerCase().includes(q)
    );
  }

  // Areas listed at the bottom of the tool picker's menu: every area, or the
  // ones whose name matches the filter, each with the reservable tools that
  // clicking it would tick. Areas holding a single tool are left out, since
  // ticking that tool from the list above is just as quick.
  function areaOptionsFor(list, query, selectedIds) {
    const q = String(query || '').trim().toLowerCase();
    const selected = new Set(selectedIds || []);
    return (list || [])
      .map((area) => {
        const resources = (area.resources || []).filter((r) => Number(r.statusId) === 1);
        return {
          name: String(area.name || ''),
          toolCount: (area.resources || []).length,
          resources,
          selected:
            resources.length > 0 && resources.every((r) => selected.has(String(r.resourceId)))
        };
      })
      .filter(
        (area) =>
          area.name &&
          area.toolCount > 1 &&
          (!q || area.name.toLowerCase().includes(q))
      )
      .sort((a, b) => a.name.localeCompare(b.name));
  }

  function sortToolsByStatus(items) {
    return [...items].sort((a, b) => {
      const aUnavailable = Number(a.statusId) !== 1 ? 1 : 0;
      const bUnavailable = Number(b.statusId) !== 1 ? 1 : 0;
      if (aUnavailable !== bUnavailable) return aUnavailable - bUnavailable;
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
  }

  function sortToolsByName(items) {
    return [...items].sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')));
  }

  // Sort order for the Tools tab's "Next reservation" column. Tools with
  // nothing booked always sort after the ones with an upcoming booking.
  function sortResourcesByNextReservation(items, direction, nextByResource) {
    const stamp = (resource) => {
      const next = nextByResource.get(String(resource.resourceId ?? ''));
      return next ? next.start : null;
    };
    return [...items].sort((a, b) => {
      const aStart = stamp(a);
      const bStart = stamp(b);
      if (aStart === null && bStart === null) {
        return String(a.name || '').localeCompare(String(b.name || ''));
      }
      if (aStart === null) return 1;
      if (bStart === null) return -1;
      if (aStart !== bStart) return direction === 'desc' ? bStart - aStart : aStart - bStart;
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
  }

  // Resources tab state order: broken tools first, then degraded, then usable.
  const RESOURCE_STATE_ORDER = ['red', 'yellow', 'green'];

  function resourceStateRank(resource) {
    const rank = RESOURCE_STATE_ORDER.indexOf(statusName(resource).toLowerCase());
    return rank === -1 ? RESOURCE_STATE_ORDER.length : rank;
  }

  // Clicking the active column flips its direction; a new column starts
  // ascending.
  function setResourceSort(column) {
    if (resourceSort === column) {
      resourceSortDir = resourceSortDir === 'asc' ? 'desc' : 'asc';
    } else {
      resourceSort = column;
      resourceSortDir = 'asc';
    }
  }

  function applySortChoice(event) {
    const { column, dir } = parseSortChoice(event.currentTarget.value);
    resourceSort = column;
    resourceSortDir = dir;
  }

  function groupResourcesByArea(items) {
    const groups = new Map();
    for (const resource of items) {
      const area = String(resource.area || '').trim() || 'No area';
      if (!groups.has(area)) groups.set(area, { area, items: [] });
      groups.get(area).items.push(resource);
    }
    return [...groups.values()];
  }

  function sortResourcesByArea(items) {
    const areaKey = (resource) => String(resource.area || '').trim() || '\uffff';
    return [...items].sort((a, b) => {
      const diff = areaKey(a).localeCompare(areaKey(b));
      if (diff !== 0) return diff;
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
  }

  function sortResourcesByState(items) {
    return [...items].sort((a, b) => {
      const diff = resourceStateRank(a) - resourceStateRank(b);
      if (diff !== 0) return diff;
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
  }

  function monthLabel(year, month) {
    return new Intl.DateTimeFormat(LOCALE, {
      timeZone: 'UTC',
      month: 'long',
      year: 'numeric'
    }).format(new Date(Date.UTC(year, month, 1)));
  }

  function pickerLabel(year, month) {
    return monthLabel(year, month);
  }

  function shiftPickerMonth(delta) {
    const next = new Date(Date.UTC(pickerYear, pickerMonth + delta, 1));
    pickerYear = next.getUTCFullYear();
    pickerMonth = next.getUTCMonth();
  }

  // Ordered [start, end] of the interval shown in the date picker. Takes its
  // inputs as arguments so Svelte tracks them in the reactive assignment.
  function pickerRange(date, endDate, multiDay) {
    const start = date || '';
    if (!multiDay) return { start, end: start };
    const end = endDate || start;
    if (start && end < start) return { start: end, end: start };
    if (!start) return { start: '', end };
    return { start, end };
  }

  // Single-day: one click picks the date. Multi-day: the first click starts a
  // new interval and the second click sets its last day.
  function pickDate(key) {
    if (!key) return;
    if (!form.multiDay) {
      pickerSyncedDate = key;
      form.date = key;
      form.endDate = key;
      pickerRangeAnchor = '';
      return;
    }
    if (!pickerRangeAnchor) {
      pickerRangeAnchor = key;
      pickerSyncedDate = key;
      form.date = key;
      form.endDate = key;
      return;
    }
    const [start, end] =
      key < pickerRangeAnchor ? [key, pickerRangeAnchor] : [pickerRangeAnchor, key];
    pickerRangeAnchor = '';
    pickerSyncedDate = start;
    form.date = start;
    form.endDate = end;
  }

  function toggleMultiDay(checked) {
    form.multiDay = checked;
    pickerRangeAnchor = '';
    form.endDate = checked && form.endDate >= form.date ? form.endDate : form.date;
  }

  // Keep the end date from lagging behind the start date when it is edited.
  function syncStartDate(value) {
    if (value) form.date = value;
    pickerRangeAnchor = '';
    if (!form.multiDay || !form.endDate || form.endDate < form.date) {
      form.endDate = form.date;
    }
  }

  function monthStartKey() {
    return isoKeyFromParts(viewYear, viewMonth, 1);
  }

  function monthEndKey() {
    return isoKeyFromParts(viewYear, viewMonth + 1, 0);
  }

  function isGenericTitle(title) {
    return String(title || '').trim().toLowerCase() === 'reservation';
  }

  function effectiveTitle(reservation) {
    const title = String(reservation?.title || '').trim();
    if (title && !isGenericTitle(title)) return title;
    // Booked syncs store the placeholder title "Reservation"; show what was
    // actually reserved instead.
    return displayResourceName(reservation?.resource) || 'Reservation';
  }

  function clusterTitle(reservations) {
    const generic = reservations.every(
      (r) => !String(r.title || '').trim() || isGenericTitle(r.title)
    );
    if (generic && reservations.length > 1) {
      const areas = [
        ...new Set(
          reservations
            .map((r) => String(r.resource?.area || r.resourceArea || '').trim())
            .filter(Boolean)
        )
      ];
      const label = areas.join(', ') || 'Reservation';
      return `${label} (${reservations.length} tools)`;
    }
    const titles = [...new Set(reservations.map(effectiveTitle))];
    return titles.join(', ');
  }

  // Records with the same owner and start/end are one booking.
  function reservationGroupKey(r) {
    return `${r.userId}|${r.startDate}|${r.endDate}`;
  }

  function clusterReservations(items) {
    const groups = new Map();
    for (const r of items) {
      const key = reservationGroupKey(r);
      if (!groups.has(key)) {
        groups.set(key, {
          key,
          userId: r.userId,
          startDate: r.startDate,
          endDate: r.endDate,
          user: r.user,
          reservations: []
        });
      }
      groups.get(key).reservations.push(r);
    }
    return [...groups.values()]
      .map((group) => {
        const resourceNames = [
          ...new Set(group.reservations.map((r) => displayResourceName(r.resource)))
        ];
        return {
          ...group,
          title: clusterTitle(group.reservations),
          resourceNames
        };
      })
      .sort((a, b) => String(a.startDate).localeCompare(String(b.startDate)));
  }

  // On the calendar, bookings that start at the same time in the same area
  // collapse into one event, whoever booked them and whenever they end.
  function calendarClusterReservations(items) {
    const groups = new Map();
    for (const r of items) {
      const area = reservationArea(r);
      const key = `${r.startDate}|${area}`;
      if (!groups.has(key)) {
        groups.set(key, {
          key,
          area,
          startDate: r.startDate,
          endDate: r.endDate,
          userId: r.userId,
          user: r.user,
          reservations: []
        });
      }
      const group = groups.get(key);
      if (String(r.endDate) > String(group.endDate)) group.endDate = r.endDate;
      group.reservations.push(r);
    }
    return [...groups.values()]
      .map((group) => ({
        ...group,
        title: clusterTitle(group.reservations),
        resourceNames: [
          ...new Set(group.reservations.map((r) => displayResourceName(r.resource)))
        ]
      }))
      .sort(
        (a, b) =>
          String(a.startDate).localeCompare(String(b.startDate)) ||
          String(a.area).localeCompare(String(b.area))
      );
  }

  // Days a booking touches: a multi-day booking belongs to each of its days,
  // not just the day it starts.
  function clusterDayKeys(cluster) {
    let from = '';
    let to = '';
    for (const reservation of cluster?.reservations || []) {
      const span = reservationMs(reservation);
      if (!span) continue;
      const startKey = isoDate(new Date(span.start));
      // Step back a millisecond so a booking ending at midnight does not spill
      // onto the following day.
      const endKey = isoDate(new Date(Math.max(span.start, span.end - 1)));
      if (!from || startKey < from) from = startKey;
      if (!to || endKey > to) to = endKey;
    }
    if (!from) return [];
    const keys = [];
    for (let key = from; key <= to && keys.length < 90; key = shiftIsoDate(key, 1)) {
      keys.push(key);
    }
    return keys;
  }

  // Bookings indexed by every day they touch, so the single-day view is one
  // lookup and the scrubber can mark which days have reservations.
  function groupClustersByDay(clusters) {
    const byDay = new Map();
    for (const cluster of clusters || []) {
      for (const key of clusterDayKeys(cluster)) {
        if (!byDay.has(key)) byDay.set(key, []);
        byDay.get(key).push(cluster);
      }
    }
    for (const dayClusters of byDay.values()) {
      dayClusters.sort((a, b) => String(a.startDate).localeCompare(String(b.startDate)));
    }
    return byDay;
  }

  function buildCalendar(year, month, reservations) {
    // Build the grid out of UTC calendar dates so the browser's timezone can
    // never push a cell onto the neighbouring day.
    const first = new Date(Date.UTC(year, month, 1));
    const start = new Date(first);
    start.setUTCDate(first.getUTCDate() - first.getUTCDay());
    const byDay = {};
    for (const r of reservations) {
      if (!r.startDate) continue;
      const key = isoDate(new Date(r.startDate));
      (byDay[key] ||= []).push(r);
    }
    const today = isoDate(new Date());
    const cells = [];
    for (let i = 0; i < 42; i++) {
      const d = new Date(start);
      d.setUTCDate(start.getUTCDate() + i);
      const key = isoKeyFromParts(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
      cells.push({
        date: d,
        day: d.getUTCDate(),
        key,
        inMonth: d.getUTCMonth() === month,
        today: key === today,
        reservations: byDay[key] || [],
        clusters: calendarClusterReservations(byDay[key] || [])
      });
    }
    return cells;
  }

  // Earliest booking that has not finished yet for each tool, used by the
  // Tools tab's "Next reservation" column.
  $: nextReservationByResource = (() => {
    const map = new Map();
    const now = Date.now();
    for (const reservation of nextReservations) {
      const id = String(reservation.resourceId ?? reservation.resource?.resourceId ?? '');
      if (!id) continue;
      const start = new Date(reservation.startDate).getTime();
      const end = new Date(reservation.endDate || reservation.startDate).getTime();
      if (isNaN(start)) continue;
      if (!isNaN(end) && end <= now) continue;
      const existing = map.get(id);
      if (!existing || start < existing.start) {
        map.set(id, { start, reservation });
      }
    }
    return map;
  })();

  function formatReservationStart(iso) {
    const date = new Date(iso);
    if (isNaN(date)) return '';
    const day = formatZonedTime(date, { month: 'short', day: 'numeric' });
    const time = formatZonedTime(date, { hour: 'numeric', minute: '2-digit' });
    return `${day}, ${time}`;
  }

  function nextReservationLabel(next) {
    if (!next) return '';
    if (next.start <= Date.now()) return 'Now';
    return formatReservationStart(next.reservation.startDate);
  }

  async function loadNextReservations() {
    const today = isoDate(new Date());
    const end = shiftIsoDate(today, NEXT_RESERVATION_WINDOW_DAYS);
    const params = new URLSearchParams({
      mine: '0',
      start: `${today}T00:00:00`,
      end: `${end}T23:59:59`
    });
    const requestId = ++nextReservationsRequestId;
    try {
      const data = await api.get(`/api/reservations?${params.toString()}`);
      if (requestId !== nextReservationsRequestId) return;
      nextReservations = data.reservations || [];
    } catch (e) {
      error = e.message;
    }
  }

  // Refresh the next reservations whenever the Tools tab is shown.
  $: if (me && tab === 'resources') {
    loadNextReservations();
  }

  // Top-level area/tool filters also narrow the Tools tab, not just the
  // calendar and reservation list.
  function resourceMatchesTopLevelFilters(resource, areas, toolIds) {
    if (areas.length) {
      const area = String(resource?.area || '').trim();
      if (!areas.includes(area)) return false;
    }
    if (toolIds.length) {
      const id = String(resource?.resourceId ?? '');
      if (!toolIds.includes(id)) return false;
    }
    return true;
  }

  $: filteredResources = resources.filter((r) =>
    resourceMatchesTopLevelFilters(r, areaFilter, toolFilterIds)
  );
  $: sortedResources = (() => {
    if (resourceSort === 'next') {
      return sortResourcesByNextReservation(
        filteredResources,
        resourceSortDir,
        nextReservationByResource
      );
    }
    const ascending =
      resourceSort === 'state'
        ? sortResourcesByState(filteredResources)
        : resourceSort === 'area'
          ? sortResourcesByArea(filteredResources)
          : sortToolsByName(filteredResources);
    return resourceSortDir === 'desc' ? [...ascending].reverse() : ascending;
  })();
  $: toolsCountLabel =
    filteredResources.length === resources.length
      ? `${resources.length} tool(s)`
      : `${filteredResources.length} tool(s) of ${resources.length}`;
  $: toolFilterOptions = sortToolsByName(resources);
  // "Sort by area" groups the tools table under area section headers instead
  // of repeating the area in its own column.
  $: groupedByArea = resourceSort === 'area';
  $: resourceAreaGroups = groupedByArea
    ? groupResourcesByArea(sortedResources)
    : [{ area: '', items: sortedResources }];
  // Reactive so the header follows the next/previous month buttons.
  $: monthHeading = monthLabel(viewYear, viewMonth);
  // Follow the form's date (default, edited reservation, typed input) so the
  // embedded picker always opens on the selected month.
  $: if (form.date && form.date !== pickerSyncedDate) {
    pickerSyncedDate = form.date;
    if (/^\d{4}-\d{2}-\d{2}$/.test(form.date)) {
      const { year, month } = isoDateParts(form.date);
      pickerYear = year;
      pickerMonth = month;
    }
  }
  $: pickerDays = buildCalendar(pickerYear, pickerMonth, []);
  // Kept reactive so the highlighted interval follows the form's dates.
  $: pickerInterval = pickerRange(form.date, form.endDate, form.multiDay);
  $: todayKey = isoDate(new Date(nowMs));
  $: visibleReservations = reservations.filter((r) => {
    if (areaFilter.length && !areaFilter.includes(reservationArea(r))) return false;
    if (toolFilterIds.length && !toolFilterIds.includes(reservationToolId(r))) return false;
    return true;
  });
  // The legends list every area with a booking in view even while an area
  // filter is on, so the other entries stay clickable (and the active one can
  // be clicked again to clear the filter).
  $: legendSourceReservations = reservations.filter(
    (r) => !toolFilterIds.length || toolFilterIds.includes(reservationToolId(r))
  );
  // Clustering every reservation into the month grid is the expensive part of
  // painting the calendar, so keep the computed cells per month until the list
  // they were built from changes.
  const calendarCellsCache = new WeakMap();

  function cachedCalendarCells(year, month, list) {
    let months = calendarCellsCache.get(list);
    if (!months) {
      months = new Map();
      calendarCellsCache.set(list, months);
    }
    const key = `${year}-${month}`;
    let cells = months.get(key);
    if (!cells) {
      cells = buildCalendar(year, month, list);
      months.set(key, cells);
    }
    return cells;
  }

  $: calendarCells = cachedCalendarCells(viewYear, viewMonth, visibleReservations);
  $: clusteredReservations = clusterReservations(visibleReservations);
  $: clustersByDay = groupClustersByDay(clusteredReservations);
  $: dayClusters = clustersByDay.get(listAnchor) || [];
  // Rows the signed-in member may open in the editor. Every record in a cluster
  // shares one owner, so the first record speaks for the whole booking.
  $: editableClusterKeys = new Set(
    dayClusters
      .filter((cluster) => canEditReservation((cluster.reservations || [])[0], admin, me))
      .map((cluster) => cluster.key)
  );

  // --- Colour indications ------------------------------------------------
  // Area name -> colour, then the fills painted onto the calendar blocks, the
  // list rows and the timeline bars. Everything keys off the same area map, so
  // a booking looks the same wherever it appears.
  $: areaColorMap = buildAreaColorMap(areas, resources);

  function clusterAreaName(cluster) {
    const names = (cluster?.reservations || []).map(reservationArea).filter(Boolean);
    return names[0] || '';
  }

  function clusterFill(cluster, colorMap) {
    const first = (cluster?.reservations || [])[0];
    return areaFill(clusterAreaName(cluster), colorMap, {
      mine: clusterBelongsToMe(cluster),
      fallback: first?.resource?.color
    });
  }

  function legendForClusters(clusters, colorMap) {
    const byArea = new Map();
    for (const cluster of clusters || []) {
      const area = clusterAreaName(cluster);
      if (!area || byArea.has(area)) continue;
      const first = (cluster.reservations || [])[0];
      byArea.set(
        area,
        areaFill(area, colorMap, { fallback: first?.resource?.color }).background
      );
    }
    return [...byArea.entries()]
      .map(([area, color]) => ({ area, color }))
      .sort((a, b) => a.area.localeCompare(b.area));
  }

  $: paintedCalendarCells = calendarCells.map((cell) => ({
    ...cell,
    clusters: cell.clusters.map((cluster) => {
      const fill = clusterFill(cluster, areaColorMap);
      return { ...cluster, color: fill.background, textColor: fill.color };
    })
  }));
  // An empty month is worth calling out only when the filters emptied it:
  // without them the month would have bookings.
  $: monthHasReservations = calendarCells.some(
    (cell) => cell.inMonth && cell.clusters.length > 0
  );
  $: monthHasUnfilteredReservations = (() => {
    const start = monthStartKey();
    const end = monthEndKey();
    return reservations.some((reservation) => {
      const day = isoDate(new Date(reservation.startDate));
      return day >= start && day <= end;
    });
  })();
  $: calendarFilteredEmpty =
    filtersActive && !monthHasReservations && monthHasUnfilteredReservations;
  $: legendCalendarCells = cachedCalendarCells(viewYear, viewMonth, legendSourceReservations);
  $: calendarLegend = legendForClusters(
    legendCalendarCells.filter((cell) => cell.inMonth).flatMap((cell) => cell.clusters),
    areaColorMap
  );
  $: dayClusterFills = new Map(
    dayClusters.map((cluster) => [cluster.key, clusterFill(cluster, areaColorMap)])
  );
  $: legendDayClusters =
    groupClustersByDay(clusterReservations(legendSourceReservations)).get(listAnchor) || [];
  $: dayLegend = legendForClusters(legendDayClusters, areaColorMap);

  // --- Reservation timelines --------------------------------------------
  $: timelineWindow = timelineHours(config);

  // --- Reservations list timelines ---------------------------------------
  // Which tool row of a day's timeline is highlighted in the list, if any.
  let ganttHover = { dayKey: '', rowId: null };

  function setGanttHover(dayKey, rowId) {
    ganttHover = rowId ? { dayKey, rowId } : { dayKey: '', rowId: null };
  }

  function clusterHasGanttRow(dayKey, cluster, hover, hours) {
    if (!hover?.rowId || hover.dayKey !== dayKey) return false;
    if (hover.rowId === '*') return true;
    const bounds = dayWindowMs(dayKey, hours);
    return (cluster?.reservations || []).some(
      (reservation) =>
        reservationToolId(reservation) === hover.rowId && overlapsRange(reservation, bounds)
    );
  }

  // Keys of the day's list rows under the hovered timeline item. Derived up
  // front so the row's class directive tracks a single value instead of running
  // the lookup inside the cluster loop.
  $: ganttHighlightedRows = (() => {
    const keys = new Set();
    if (!ganttHover.rowId) return keys;
    for (const cluster of dayClusters) {
      if (clusterHasGanttRow(listAnchor, cluster, ganttHover, timelineWindow)) {
        keys.add(cluster.key);
      }
    }
    return keys;
  })();

  // The day's timeline, drawn large: the list only ever shows one day, so the
  // chart gets the room the whole agenda used to take.
  $: dayChart = (() => {
    if (tab !== 'list') return null;
    const chart = dayGanttChart(
      listAnchor,
      visibleReservations,
      todayKey,
      nowMs,
      timelineWindow,
      areaColorMap
    );
    return chart.rows.length ? chart : null;
  })();

  // --- Day scrubber ------------------------------------------------------
  function weekdayLabel(key) {
    const { year, month, day } = isoDateParts(key);
    return new Intl.DateTimeFormat(LOCALE, { timeZone: 'UTC', weekday: 'short' }).format(
      new Date(Date.UTC(year, month, day))
    );
  }

  $: scrubDays = (() => {
    const days = [];
    for (let offset = 0; offset < SCRUB_DAYS; offset += 1) {
      const key = shiftIsoDate(scrubStart, offset);
      days.push({
        key,
        day: isoDateParts(key).day,
        weekday: weekdayLabel(key),
        today: key === todayKey,
        active: key === listAnchor,
        hasReservations: clustersByDay.has(key)
      });
    }
    return days;
  })();

  // Keep the anchor inside the strip, recentring only when it steps out so a
  // drag across the days does not shift them out from under the pointer.
  function ensureScrubWindow() {
    const last = shiftIsoDate(scrubStart, SCRUB_DAYS - 1);
    if (listAnchor >= scrubStart && listAnchor <= last) return;
    scrubStart = shiftIsoDate(listAnchor, -SCRUB_LEAD_DAYS);
  }

  function listAnchorLoaded(key) {
    if (!listRange.start || !listRange.end) return false;
    // A day of slack at each edge keeps scrubbing near the edge of the fetched
    // range instant instead of firing a request per day.
    return (
      key >= shiftIsoDate(listRange.start, 1) && key <= shiftIsoDate(listRange.end, -1)
    );
  }

  function scrollScrubStrip() {
    if (typeof document === 'undefined') return;
    const strip = document.querySelector('.day-scrubber');
    if (!strip) return;
    const chip = strip.querySelector(`[data-scrub-day="${listAnchor}"]`);
    if (!chip) return;
    const stripRect = strip.getBoundingClientRect();
    const chipRect = chip.getBoundingClientRect();
    if (chipRect.left < stripRect.left || chipRect.right > stripRect.right) {
      strip.scrollLeft += chipRect.left - stripRect.left - (stripRect.width - chipRect.width) / 2;
    }
  }

  // Move to a day: update the view, pull reservations if the day is outside
  // what has been fetched, and keep the active chip in view. Jumping by date,
  // by Prev/Next or by Today always refetches so the day shown is current;
  // scrubbing only fetches when it runs off the end of the loaded range.
  function applyListAnchor(key, { keepScrubWindow = false, reload = false } = {}) {
    if (!key || !/^\d{4}-\d{2}-\d{2}$/.test(String(key))) return null;
    listAnchor = key;
    listFocusRef = '';
    if (!keepScrubWindow) ensureScrubWindow();
    const pending = reload || !listAnchorLoaded(key) ? loadReservations() : null;
    tick().then(scrollScrubStrip);
    return pending;
  }

  function scrubKeyAt(x, y) {
    if (typeof document === 'undefined') return '';
    const element = document.elementFromPoint(x, y);
    const chip = element?.closest?.('[data-scrub-day]');
    return chip?.getAttribute('data-scrub-day') || '';
  }

  function startScrub(event, key) {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    scrubbing = true;
    // Capture the pointer so a drag keeps reporting while it crosses chips.
    try {
      event.currentTarget.setPointerCapture?.(event.pointerId);
    } catch {
      // Capture is a nicety; scrubbing still works without it.
    }
    if (key && key !== listAnchor) applyListAnchor(key, { keepScrubWindow: true });
  }

  function scrubOver(event) {
    if (!scrubbing) return;
    const key = scrubKeyAt(event.clientX, event.clientY);
    if (key && key !== listAnchor) applyListAnchor(key, { keepScrubWindow: true });
  }

  function stopScrub() {
    scrubbing = false;
  }

  function handleScrubKeydown(event) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    shiftListAnchor(event.key === 'ArrowLeft' ? -1 : 1);
    tick().then(() => {
      const chip = document.querySelector(`[data-scrub-day="${listAnchor}"]`);
      if (chip && typeof chip.focus === 'function') chip.focus();
    });
  }

  $: selectedResourceIds = (form.resourceIds || []).map(String);
  $: selectedResources = resources.filter((r) => selectedResourceIds.includes(String(r.resourceId)));
  $: editing = editingRefs.length > 0;
  $: filteredSelectableResources = sortToolsByStatus(
    resources.filter((r) => matchesToolFilter(r, toolFilter))
  );
  // Tools already ticked in the modal's picker gather at the top of the list,
  // in their usual order, so a multi-tool selection stays in view while the
  // rest of the list scrolls below it.
  $: pickerResources = (() => {
    const chosen = new Set(selectedResourceIds);
    return [
      ...filteredSelectableResources.filter((r) => chosen.has(String(r.resourceId))),
      ...filteredSelectableResources.filter((r) => !chosen.has(String(r.resourceId)))
    ];
  })();
  $: areaOptions = areaOptionsFor(areas, toolFilter, selectedResourceIds);

  // --- Reservation modal timeline ----------------------------------------
  let ganttReservations = [];
  // Range key whose reservations are loaded (or loading) for the modal.
  let ganttKey = '';
  let ganttInFlight = null;
  let ganttRequestId = 0;

  function ganttRangeKey(startKey, endKey) {
    return `${startKey}|${endKey || startKey}`;
  }

  // Fetch the reservations behind the modal's timeline. A day either side of
  // the reservation is included so bars running into it are drawn in full.
  async function loadGanttReservations(startKey, endKey) {
    if (!startKey) return null;
    const key = ganttRangeKey(startKey, endKey);
    if (key === ganttKey) return ganttInFlight;
    ganttKey = key;
    ganttReservations = [];
    const requestId = ++ganttRequestId;
    const params = new URLSearchParams({
      mine: '0',
      start: `${shiftIsoDate(startKey, -1)}T00:00:00`,
      end: `${shiftIsoDate(endKey || startKey, 1)}T23:59:59`
    });
    ganttInFlight = (async () => {
      try {
        const data = await api.get(`/api/reservations?${params.toString()}`);
        if (requestId !== ganttRequestId) return;
        ganttReservations = data.reservations || [];
      } catch (e) {
        // The timeline is a convenience: a failed fetch must not block booking.
        if (requestId === ganttRequestId) {
          ganttReservations = [];
          ganttKey = '';
        }
      } finally {
        if (requestId === ganttRequestId) ganttInFlight = null;
      }
    })();
    return ganttInFlight;
  }

  function resetGanttCache() {
    ganttKey = '';
    ganttInFlight = null;
    ganttReservations = [];
  }

  $: if (showFormModal && form.date) {
    loadGanttReservations(form.date, form.multiDay ? form.endDate || form.date : form.date);
  }

  $: modalGanttRows = sortToolsByStatus(selectedResources).map((r) => ({
    id: String(r.resourceId),
    label: displayResourceName(r)
  }));
  $: modalGanttToolIds = selectedResources.map((r) => String(r.resourceId));
  $: formRange = formRangeMs(form);
  $: modalGanttBars = modalGanttBarsFor(
    ganttReservations,
    modalGanttToolIds,
    editingRefs,
    formRange,
    areaColorMap
  );
  $: modalGanttWindow = ganttWindowFor(
    formRange,
    form.date,
    form.multiDay ? form.endDate || form.date : form.date,
    timelineWindow
  );
  $: modalGanttAnchors = formRange
    ? [
        {
          id: 'start',
          kind: 'start',
          at: formRange.start,
          label: `Start ${fmtTime(formRange.start)}`
        },
        { id: 'end', kind: 'end', at: formRange.end, label: `End ${fmtTime(formRange.end)}` }
      ]
    : [];
  $: modalConflicts = modalGanttBars.filter((bar) => bar.conflict);
  $: hasConflict = modalConflicts.length > 0;
  $: showModalGantt = Boolean(modalGanttRows.length && modalGanttWindow);
  // Every tool on the booking counts towards the weekly limits on its own — the
  // backend stores one record per tool and sums their business hours — so the
  // pending total is the window's business hours times the tools ticked.
  // Nothing ticked yet still shows the window on its own.
  $: pendingBusinessHours =
    businessHoursBetween(
      form.date,
      form.start,
      form.end,
      form.multiDay ? form.endDate : form.date
    ) * Math.max(selectedResourceIds.length, 1);
  $: rangeError = reservationRangeError(form);

  const TABS = ['calendar', 'list', 'resources'];

  // The Reservations list carries the day it is showing in its anchor
  // (`#list/2026-02-14`), so a refresh or a shared link lands on that day.
  function hashTab() {
    if (typeof window === 'undefined') return '';
    return window.location.hash.replace('#', '').split('/')[0];
  }

  function hashListDay() {
    if (typeof window === 'undefined') return '';
    const [, day] = window.location.hash.replace('#', '').split('/');
    return /^\d{4}-\d{2}-\d{2}$/.test(day || '') ? day : '';
  }

  function tabHash(nextTab) {
    return nextTab === 'list' ? `list/${listAnchor}` : nextTab;
  }

  function setHashTab(nextTab) {
    if (typeof window === 'undefined') return;
    const next = tabHash(nextTab);
    if (window.location.hash.replace('#', '') === next) return;
    // Pushing a hash entry keeps back/forward navigation between tabs working.
    window.location.hash = next;
  }

  function setTab(nextTab) {
    if (!TABS.includes(nextTab)) return undefined;
    const previous = tab;
    tab = nextTab;
    setHashTab(nextTab);
    if (me && (previous === 'list') !== (nextTab === 'list')) {
      return loadReservations();
    }
    return undefined;
  }

  function syncTabFromHash() {
    const requested = hashTab();
    const next = TABS.includes(requested) ? requested : 'calendar';
    const requestedDay = next === 'list' ? hashListDay() : '';
    const dayChanged = Boolean(requestedDay) && requestedDay !== listAnchor;
    if (dayChanged) {
      listAnchor = requestedDay;
      ensureScrubWindow();
      listFocusRef = '';
    }
    if (next === tab && requested === next && !dayChanged) return;
    const previous = tab;
    tab = next;
    if (hashTab() !== next) {
      // Normalize an unknown/empty hash without adding a history entry.
      window.history.replaceState(
        null,
        '',
        `${window.location.pathname}${window.location.search}#${next}`
      );
    }
    if (dayChanged && next === 'list') {
      // A hand-edited or pasted anchor moved the day; make sure its
      // reservations are in hand.
      if (me) loadReservations();
      return;
    }
    if (me && (previous === 'list') !== (next === 'list')) {
      loadReservations();
    }
  }

  // Keep the viewed day in the anchor whenever the list is on screen. The day
  // changes far more often than the tab (scrubbing, Prev/Next), so replace the
  // entry instead of pushing one per day onto the back button.
  function persistListDayToUrl(activeTab, day) {
    if (typeof window === 'undefined' || activeTab !== 'list' || !day) return;
    const hash = `#${tabHash('list')}`;
    if (window.location.hash === hash) return;
    window.history.replaceState(
      null,
      '',
      `${window.location.pathname}${window.location.search}${hash}`
    );
  }

  $: persistListDayToUrl(tab, listAnchor);

  async function loadMe() {
    try {
      config = await api.get('/api/config');
      if (!config.loggedIn) {
        me = null;
        admin = false;
        // Production has no sign-in landing page: hand the visitor straight
        // to the OIDC provider.
        if (config.oidcEnabled && !config.devMode) {
          window.location.href = '/auth/login';
        }
        return;
      }
      const data = await api.get('/api/me');
      me = data.user;
      admin = data.admin;
      if (me) await loadData();
    } catch (e) {
      error = e.message;
    } finally {
      loading = false;
    }
  }

  async function loadData() {
    await Promise.all([loadResources(), loadAreas(), loadReservations(), loadLimits()]);
  }

  async function loadLimits() {
    const data = await api.get('/api/limits');
    limitSummary = data.limits || null;
  }

  const preloadedToolImages = new Set();

  // Warm the browser cache for tool photos so selecting a tool never has to
  // wait on the network (and never flashes a previously selected tool).
  function preloadToolImages(items) {
    if (typeof Image === 'undefined') return;
    for (const resource of items) {
      const url = String(resource?.imageUrl || '').trim();
      if (!url || preloadedToolImages.has(url)) continue;
      preloadedToolImages.add(url);
      const img = new Image();
      img.src = url;
    }
  }

  async function loadResources() {
    const data = await api.get('/api/resources');
    resources = data.resources || [];
    preloadToolImages(resources);
  }

  async function loadAreas() {
    const data = await api.get('/api/areas');
    areas = data.areas || [];
  }

  function reservationWindow() {
    if (tab === 'list') {
      const start = listAnchor || isoDate(new Date());
      return {
        start: `${shiftIsoDate(start, -LIST_LOOKBACK_DAYS)}T00:00:00`,
        end: `${shiftIsoDate(start, LIST_WINDOW_DAYS)}T23:59:59`
      };
    }
    return {
      start: `${monthStartKey()}T00:00:00`,
      end: `${monthEndKey()}T23:59:59`
    };
  }

  async function loadReservations() {
    const params = new URLSearchParams();
    const range = reservationWindow();
    // Both the calendar and the list show every reservation; other members'
    // bookings are styled differently rather than filtered out.
    params.set('mine', '0');
    params.set('start', range.start);
    params.set('end', range.end);
    const requestId = ++reservationsRequestId;
    reservationsLoading = true;
    try {
      const data = await api.get(`/api/reservations?${params.toString()}`);
      // Ignore a response that a newer request has already superseded.
      if (requestId !== reservationsRequestId) return;
      reservations = data.reservations || [];
      // Remember which days the list has in hand so stepping between them does
      // not refetch what is already loaded; the calendar month is a different
      // window, so leaving the list forgets it.
      listRange =
        tab === 'list'
          ? { start: String(range.start).slice(0, 10), end: String(range.end).slice(0, 10) }
          : { start: '', end: '' };
    } finally {
      if (requestId === reservationsRequestId) reservationsLoading = false;
    }
  }

  async function devLoginSubmit() {
    error = '';
    message = '';
    warning = '';
    try {
      await api.post('/auth/dev-login', devLogin);
      await loadMe();
      message = 'Signed in';
    } catch (e) {
      error = e.message;
    }
  }

  async function logout() {
    let redirectTo = '/';
    try {
      const data = await api.post('/auth/logout', {});
      if (data?.redirect) redirectTo = data.redirect;
    } catch (e) {
      error = e.message;
    }
    window.location.href = redirectTo;
  }

  function changeMonth(delta) {
    viewMonth += delta;
    if (viewMonth < 0) {
      viewMonth = 11;
      viewYear -= 1;
    } else if (viewMonth > 11) {
      viewMonth = 0;
      viewYear += 1;
    }
    loadReservations();
  }

  function openNewReservation(dateKey) {
    editingRefs = [];
    editingBookedLinks = [];
    editingPendingSync = null;
    lightbox = null;
    form = defaultForm();
    if (dateKey) {
      form.date = dateKey;
      form.endDate = dateKey;
    }
    pickerRangeAnchor = '';
    toolFilter = '';
    showMore = false;
    error = '';
    message = '';
    warning = '';
    resetGanttCache();
    showFormModal = true;
  }

  function closeFormModal() {
    showFormModal = false;
    lightbox = null;
    editingRefs = [];
    editingBookedLinks = [];
    editingPendingSync = null;
    form = defaultForm();
    pickerRangeAnchor = '';
    toolFilter = '';
    showMore = false;
    error = '';
    message = '';
    warning = '';
    resetGanttCache();
  }

  function setListAnchor(key) {
    applyListAnchor(key, { reload: true });
  }

  function shiftListAnchor(days) {
    applyListAnchor(shiftIsoDate(listAnchor, days), { reload: true });
  }

  function jumpToToday() {
    applyListAnchor(isoDate(new Date()), { reload: true });
  }

  // Deep link to the same reservation in the legacy Booked scheduler. The
  // server passes the template it derived from its Booked config, and leaves
  // it empty when Booked is unconfigured: no link then, just the reference.
  function bookedReservationUrl(reference) {
    const ref = String(reference || '').trim();
    const template = String(config?.bookedReservationUrl || '').trim();
    if (!ref || !template) return '';
    return template.replace('{reference}', encodeURIComponent(ref));
  }

  // Why an edited booking has not reached Booked yet: the sync settings and
  // the outbox's failure count, phrased the way an admin chasing it needs.
  $: bookedSyncHint = (() => {
    if (!editingPendingSync) return '';
    const sync = config?.bookedSync || {};
    if (sync.enabled === false) {
      return 'Booked sync is off (booked/sync/enabled).';
    }
    if (sync.pushEnabled === false) {
      return 'pushing to Booked is off (booked/sync/push_enabled).';
    }
    if (editingPendingSync.attempts > 0) {
      const tries =
        editingPendingSync.attempts === 1
          ? '1 attempt'
          : `${editingPendingSync.attempts} attempts`;
      const every = Number(sync.intervalSeconds) > 0
        ? `about every ${Math.max(1, Math.round(Number(sync.intervalSeconds) / 60))} minutes`
        : 'on each sync run';
      return `the last push failed after ${tries}; it retries ${every}.`;
    }
    if (editingPendingSync.queued) {
      const nextAt = Date.parse(String(sync.nextSyncAt || ''));
      const wait = Number.isFinite(nextAt) ? formatSyncWait(nextAt - nowMs) : '';
      return wait
        ? `queued for sync ${wait}.`
        : 'queued for the next Booked sync run.';
    }
    return 'no Booked reference yet; saving the reservation queues it for push.';
  })();

  // "in 12 minutes" for the wait until the scheduler's next Booked poll.
  function formatSyncWait(ms) {
    if (!Number.isFinite(ms)) return '';
    if (ms <= 60000) return 'in under a minute';
    const minutes = Math.round(ms / 60000);
    if (minutes < 60) return `in ${minutes} minute${minutes === 1 ? '' : 's'}`;
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    const hourPart = `${hours} hour${hours === 1 ? '' : 's'}`;
    return rest
      ? `in ${hourPart} ${rest} minute${rest === 1 ? '' : 's'}`
      : `in ${hourPart}`;
  }

  // Tool maintenance history links come from Airtable; only follow absolute
  // URLs so a malformed value can never turn into a relative link.
  function historyLink(resource) {
    const url = String(resource?.historyUrl || '').trim();
    return /^https?:\/\//i.test(url) ? url : '';
  }

  // Hovering a tool's status reveals its Airtable status message; when the
  // status is also a maintenance history link, say so.
  function statusTooltip(resource) {
    const name = statusName(resource);
    const detail = statusText(resource);
    const label = detail && detail !== name ? `${name}: ${detail}` : name;
    return historyLink(resource) ? `${label} (click for maintenance history)` : label;
  }

  // The booking form shows the tool's "Status Message" from Airtable (e.g.
  // "Needs a new blade") rather than echoing the red/green/yellow colour.
  // The wording behind the colour state and the colour name are fallbacks.
  function statusText(resource) {
    const message = String(resource?.statusMessage || '').trim();
    const text = message || String(resource?.statusText || '').trim() || statusName(resource);
    return text.length > 160 ? `${text.slice(0, 159).trimEnd()}\u2026` : text;
  }

  function tutorialLink(resource) {
    const url = String(resource?.tutorialUrl || '').trim();
    return /^https?:\/\//i.test(url) ? url : '';
  }

  function reservationArea(reservation) {
    return String(reservation?.resource?.area || reservation?.resourceArea || '').trim();
  }

  function reservationToolId(reservation) {
    return String(reservation?.resourceId ?? reservation?.resource?.resourceId ?? '');
  }

  function toolNameById(id) {
    const match = resources.find((r) => String(r.resourceId) === String(id));
    return match ? String(match.name || id) : String(id);
  }

  function toggleAreaFilter(name, checked) {
    if (!name) return;
    if (checked) {
      if (!areaFilter.includes(name)) areaFilter = [...areaFilter, name];
    } else {
      areaFilter = areaFilter.filter((area) => area !== name);
    }
  }

  function toggleToolFilter(id, checked) {
    if (!id) return;
    if (checked) {
      if (!toolFilterIds.includes(id)) toolFilterIds = [...toolFilterIds, id];
    } else {
      toolFilterIds = toolFilterIds.filter((toolId) => toolId !== id);
    }
  }

  function clearFilters() {
    areaFilter = [];
    toolFilterIds = [];
  }

  // Ticking a tool in the modal's picker adds it to the selection.
  function toggleToolSelection(resource, checked) {
    const id = String(resource?.resourceId ?? '');
    if (!id) return;
    const current = (form.resourceIds || []).map(String);
    if (checked) {
      if (!current.includes(id)) form.resourceIds = [...current, id];
    } else {
      form.resourceIds = current.filter((value) => value !== id);
    }
  }

  // The Clear link under the picker unticks every tool at once.
  function clearToolSelection() {
    form.resourceIds = [];
  }

  // Clicking an area at the bottom of the picker ticks every reservable tool
  // in it, on top of whatever is already selected.
  function selectAreaTools(area) {
    const ids = (area?.resources || [])
      .filter((r) => Number(r.statusId) === 1)
      .map((r) => String(r.resourceId));
    if (!ids.length) return;
    form.resourceIds = [...new Set([...(form.resourceIds || []).map(String), ...ids])];
  }

  // Clicking a tool in the Tools tab narrows the reservations to that tool and
  // opens the Reservations list.
  async function showToolReservations(resource) {
    const id = String(resource?.resourceId ?? '');
    if (id) toolFilterIds = [id];
    areaFilter = [];
    listFocusRef = '';
    if (tab === 'list') {
      await loadReservations();
    } else {
      await setTab('list');
    }
  }

  // Clicking an area in a colour legend applies it as the top-level area
  // filter, and clicking the active area again clears the filter.
  function selectAreaFromLegend(area) {
    const name = String(area || '').trim();
    if (!name) return;
    if (areaFilter.length === 1 && areaFilter[0] === name) {
      areaFilter = [];
    } else {
      areaFilter = [name];
      toolFilterIds = [];
    }
  }

  // Clicking the Area cell in the Tools tab applies that area as the top-level
  // filter (replacing any tool filter), without leaving the tab.
  function filterByArea(area) {
    const name = String(area || '').trim();
    if (!name) return;
    areaFilter = [name];
    toolFilterIds = [];
  }

  // Clicking an area section header in the Tools tab applies that area as the
  // top-level filter and opens the Reservations list. The "No area" bucket
  // filters on the empty area so tools without one still match.
  async function showAreaReservations(area) {
    const label = String(area || '').trim();
    areaFilter = [label === 'No area' ? '' : label];
    toolFilterIds = [];
    listFocusRef = '';
    if (tab === 'list') {
      await loadReservations();
    } else {
      await setTab('list');
    }
  }

  function reservationBelongsToMe(reservation, viewer = me) {
    const myId = String(viewer?.id || viewer?.sub || '');
    const reservationId = String(reservation?.userId || reservation?.user?.id || '');
    if (myId && reservationId) return myId === reservationId;
    const myEmail = String(viewer?.email || '').toLowerCase();
    const reservationEmail = String(
      reservation?.user?.email || reservation?.userEmail || ''
    ).toLowerCase();
    return Boolean(myEmail) && myEmail === reservationEmail;
  }

  // Opening a booking in the editor is limited to admins and to the member who
  // made it; the API applies the same rule, so anything else would only end in
  // a rejected save. Callers use this to drop the affordance altogether.
  function canEditReservation(reservation, isAdmin = admin, viewer = me) {
    if (!reservation) return false;
    return Boolean(isAdmin) || reservationBelongsToMe(reservation, viewer);
  }

  function clusterBelongsToMe(cluster) {
    return (cluster?.reservations || []).some((r) => reservationBelongsToMe(r));
  }

  function clusterHasFocus(cluster) {
    if (!listFocusRef) return false;
    return cluster.reservations.some((r) => r.referenceNumber === listFocusRef);
  }

  function clusterFocusRef(cluster) {
    const match = cluster.reservations.find((r) => r.referenceNumber === listFocusRef);
    return (match || cluster.reservations[0]).referenceNumber;
  }

  function scrollToFocusedReservation() {
    if (!listFocusRef || typeof document === 'undefined') return;
    const rows = [...document.querySelectorAll('[data-reservation-ref]')];
    const row = rows.find(
      (el) => el.getAttribute('data-reservation-ref') === listFocusRef
    );
    if (row && row.scrollIntoView) {
      row.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  }

  async function openInList(reservation) {
    const key = isoDate(new Date(reservation.startDate));
    const focus = reservation.referenceNumber || '';
    if (tab === 'list') {
      const pending = applyListAnchor(key);
      listFocusRef = focus;
      if (pending) await pending;
    } else {
      listAnchor = key;
      ensureScrubWindow();
      listFocusRef = focus;
      await setTab('list');
    }
    await tick();
    scrollToFocusedReservation();
  }

  function openDayInList(dayKey, reservation) {
    if (reservation) {
      openInList(reservation);
      return;
    }
    if (tab === 'list') {
      applyListAnchor(dayKey);
    } else {
      listAnchor = dayKey;
      ensureScrubWindow();
      listFocusRef = '';
      setTab('list');
    }
  }

  async function submitReservation() {
    error = '';
    message = '';
    warning = '';
    if (!form.date || !form.start || !form.end || (form.multiDay && !form.endDate)) {
      error = 'Date and times are required';
      return;
    }
    const rangeProblem = reservationRangeError(form);
    if (rangeProblem) {
      error = rangeProblem;
      return;
    }
    const startDateTime = `${form.date}T${form.start}:00`;
    const endDate = form.multiDay ? form.endDate : form.date;
    const endDateTime = `${endDate}T${form.end}:00`;
    const isEditing = editing;
    if (!form.resourceIds || form.resourceIds.length === 0) {
      error = 'Select at least one tool';
      return;
    }
    // Make sure the timeline has loaded before trusting it to clear a booking.
    const range = formRangeMs(form);
    await loadGanttReservations(form.date, endDate);
    const conflicts = modalGanttBarsFor(
      ganttReservations,
      selectedResources.map((r) => String(r.resourceId)),
      editingRefs,
      range,
      areaColorMap
    ).filter((bar) => bar.conflict);
    if (conflicts.length) {
      error = `Conflicts with ${conflicts.length} existing reservation(s) for the selected tool(s)`;
      return;
    }
    const businessHours = config?.businessHours || { start: 10, end: 22 };
    if (
      timeToHours(form.start) < Number(businessHours.start) ||
      timeToHours(form.end) > Number(businessHours.end)
    ) {
      warning = `This reservation is outside business hours (${businessHourLabel(businessHours.start)}-${businessHourLabel(businessHours.end)}).`;
    }
    submitting = true;
    try {
      const payload = {
        title: admin ? form.title || 'Reservation' : me?.name || 'Reservation',
        description: admin ? form.description : '',
        startDateTime,
        endDateTime
      };
      // The same tools payload works for both creating and editing; the
      // backend re-tools every record aggregated with the edited one.
      payload.resourceIds = (form.resourceIds || []).map(Number);
      const data = isEditing
        ? await api.patch(`/api/reservations/${editingRefs[0]}`, payload)
        : await api.post('/api/reservations', payload);
      message = isEditing
        ? 'Reservation updated'
        : `Reservation created (${data.reservations.length} resource(s))`;
      editingRefs = [];
      editingBookedLinks = [];
      editingPendingSync = null;
      lightbox = null;
      form = defaultForm();
      pickerRangeAnchor = '';
      toolFilter = '';
      showMore = false;
      showFormModal = false;
      resetGanttCache();
      await loadReservations();
    } catch (e) {
      error = e.message;
    } finally {
      submitting = false;
    }
  }

  async function cancelReservation() {
    const refs = [...editingRefs];
    if (!refs.length) return;
    const prompt =
      refs.length > 1
        ? `Cancel this reservation for ${refs.length} tools?`
        : 'Cancel this reservation?';
    if (!window.confirm(prompt)) return;
    error = '';
    message = '';
    warning = '';
    try {
      for (const ref of refs) {
        await api.delete(`/api/reservations/${ref}`);
      }
      message = 'Reservation cancelled';
    } catch (e) {
      error = e.message;
    }
    editingRefs = [];
    editingBookedLinks = [];
    editingPendingSync = null;
    lightbox = null;
    form = defaultForm();
    toolFilter = '';
    showMore = false;
    showFormModal = false;
    resetGanttCache();
    await loadReservations();
  }

  function cancelEdit() {
    closeFormModal();
  }

  // Every record from the same user with the same start/end time is part of the
  // same booking, so the editor opens all of them together.
  function reservationsForEdit(reservation) {
    const key = reservationGroupKey(reservation);
    const group = reservations.filter((r) => reservationGroupKey(r) === key);
    return group.length ? group : [reservation];
  }

  function editReservation(reservation) {
    if (!canEditReservation(reservation)) return;
    lightbox = null;
    const group = reservationsForEdit(reservation);
    const primary = group[0] || reservation;
    editingRefs = group.map((r) => r.referenceNumber).filter(Boolean);
    editingBookedLinks = group
      .map((r) => ({
        reference: String(r.bookedReference || '').trim(),
        label: displayResourceName(r.resource) || 'Reservation'
      }))
      .filter((link) => link.reference);
    // Records with no Booked reference yet are still on their way out (or
    // stuck); keep what the outbox knows so the editor can explain why.
    const unsynced = group.filter((r) => !String(r.bookedReference || '').trim());
    editingPendingSync = unsynced.length
      ? {
          count: unsynced.length,
          total: group.length,
          queued: unsynced.some((r) => Boolean(r.bookedSync)),
          attempts: unsynced.reduce(
            (max, r) => Math.max(max, Number(r.bookedSync?.attempts) || 0),
            0
          ),
          lastError:
            unsynced
              .map((r) => String(r.bookedSync?.lastError || '').trim())
              .find(Boolean) || ''
        }
      : null;
    const startDate = isoDate(new Date(primary.startDate));
    const endDate = isoDate(new Date(primary.endDate));
    pickerRangeAnchor = '';
    form = {
      resourceIds: group.map((r) => String(r.resourceId || '')),
      date: startDate,
      endDate,
      multiDay: endDate !== startDate,
      start: timeValue(primary.startDate),
      end: timeValue(primary.endDate),
      title: primary.title || '',
      description: primary.description || ''
    };
    error = '';
    message = '';
    warning = '';
    toolFilter = '';
    showMore = false;
    resetGanttCache();
    showFormModal = true;
  }

  function openLightbox(resource) {
    const url = String(resource?.imageUrl || '').trim();
    if (!url) return;
    lightbox = {
      name: resource?.name || 'Tool',
      url,
      tutorialUrl: tutorialLink(resource),
      historyUrl: historyLink(resource)
    };
  }

  function closeLightbox() {
    lightbox = null;
  }

  function handleKeydown(event) {
    if (event.key === 'Escape') {
      if (lightbox) {
        lightbox = null;
      } else if (areaMenuOpen) {
        areaMenuOpen = false;
      } else if (limitsOpen) {
        limitsOpen = false;
      } else if (showFormModal) {
        closeFormModal();
      }
    }
  }

  function handleWindowClick(event) {
    const target = event.target;
    const closest = (selector) =>
      target && typeof target.closest === 'function' && target.closest(selector);
    if (areaMenuOpen || toolMenuOpen) {
      if (!closest('.area-filter')) {
        areaMenuOpen = false;
        toolMenuOpen = false;
      }
    }
    // Only the reservation-hours toggle (not the email/group lines) owns the
    // stats popover; clicking anywhere else dismisses it.
    if (limitsOpen && !closest('.signed-in-toggle') && !closest('.header-limits')) {
      limitsOpen = false;
    }
  }

  onMount(() => {
    syncTabFromHash();
    window.addEventListener('hashchange', syncTabFromHash);
    // Keep "today" and the current-time anchor on the timeline fresh without
    // forcing a reload.
    const clock = setInterval(() => (nowMs = Date.now()), 30000);
    loadMe();
    return () => {
      window.removeEventListener('hashchange', syncTabFromHash);
      clearInterval(clock);
    };
  });
</script>

<svelte:head>
  <title>{config?.appName || 'Protohaven Reservations'}</title>
</svelte:head>
<svelte:window
  on:keydown={handleKeydown}
  on:click={handleWindowClick}
  on:pointermove={scrubOver}
  on:pointerup={stopScrub}
  on:pointercancel={stopScrub}
/>

<div class="toast-container position-fixed top-0 end-0 p-3" style="z-index: 1080;">
  {#if message}
    <div class="toast show align-items-center text-bg-success border-0" role="alert" aria-live="assertive" aria-atomic="true">
      <div class="d-flex">
        <div class="toast-body">{message}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" aria-label="Close" on:click={() => message = ''}></button>
      </div>
    </div>
  {/if}
  {#if warning}
    <div class="toast show align-items-center text-bg-warning border-0" role="alert" aria-live="assertive" aria-atomic="true">
      <div class="d-flex">
        <div class="toast-body">{warning}</div>
        <button type="button" class="btn-close me-2 m-auto" aria-label="Close" on:click={() => warning = ''}></button>
      </div>
    </div>
  {/if}
  {#if error}
    <div class="toast show align-items-center text-bg-danger border-0" role="alert" aria-live="assertive" aria-atomic="true">
      <div class="d-flex">
        <div class="toast-body">{error}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" aria-label="Close" on:click={() => error = ''}></button>
      </div>
    </div>
  {/if}
</div>

{#if loading}
  <div class="container py-4">
    <p class="text-muted">Loading reservations...</p>
  </div>
{:else if !me}
  <div class="min-vh-100 d-flex align-items-center justify-content-center bg-primary p-3">
    <div class="card shadow-lg p-4" style="width: min(440px, 100%);">
      <h1 class="h2">{config?.appName || 'Protohaven Reservations'}</h1>
      <p class="text-muted">Sign in to reserve tools and areas.</p>
      {#if config?.devMode}
        <div class="vstack gap-3 my-3">
          <div>
            <label class="form-label" for="dev-email">Email</label>
            <input id="dev-email" class="form-control" type="email" bind:value={devLogin.email} placeholder="member@example.org" />
          </div>
          <div>
            <label class="form-label" for="dev-name">Name</label>
            <input id="dev-name" class="form-control" type="text" bind:value={devLogin.name} placeholder="Ada Lovelace" />
          </div>
          <div>
            <label class="form-label" for="dev-roles">Roles (comma separated)</label>
            <input id="dev-roles" class="form-control" type="text" bind:value={devLogin.roles} placeholder="Admin" />
          </div>
          <button class="btn btn-primary" on:click={devLoginSubmit}>Dev sign in</button>
        </div>
      {:else}
        <p class="text-muted mb-0">Redirecting to sign in…</p>
        <a class="btn btn-primary mt-3" href="/auth/login">Continue to sign in</a>
      {/if}
    </div>
  </div>
{:else}
  <div class="container py-4">
    <header class="header-bar d-flex justify-content-between align-items-start gap-2 mb-3">
      <h1 class="h2 mb-0 header-title">
        <img
          class="header-logo"
          src="https://protohaven.org/wp-content/uploads/2026/05/Protohaven-Logo-Horizontal-Color-Slogan-300x109-1.webp"
          alt={config?.appName || 'Protohaven Reservations'}
          width="300"
          height="109"
        />
      </h1>
      <div class="header-user text-end position-relative ms-auto">
        <p class="text-muted mb-0 signed-in-email">
          <span>Signed in as {me.email}</span>
        </p>
        {#if userGroup || limitSummary}
          <p class="text-muted mb-0 signed-in-line">
            {#if userGroup}<span class="user-group" title={userGroupTitle}>{userGroup}</span>{/if}
            {#if userGroup && limitSummary}<span class="meta-sep">•</span>{/if}
            {#if limitSummary}
              <button
                type="button"
                class="signed-in-toggle"
                aria-expanded={limitsOpen}
                aria-controls="header-limits"
                title="Show reservation hours"
                on:click={() => (limitsOpen = !limitsOpen)}
              >
                <span class="remaining-hours">{fmtHours(limitSummary.remainingHoursThisWeek)} remaining</span>
              </button>
            {/if}
          </p>
        {/if}
        <p class="mb-0 header-links">
          <a
            class="btn btn-link btn-sm p-0 align-baseline old-scheduler-link"
            href="https://reserve.protohaven.org"
            target="_blank"
            rel="noopener noreferrer"
          >Old scheduler ↗</a>
          <span class="meta-sep">•</span>
          <button type="button" class="btn btn-link btn-sm p-0 align-baseline sign-out-link" on:click={logout}>Sign out</button>
        </p>
        {#if limitsOpen && limitSummary}
          <div id="header-limits" class="header-limits" role="region" aria-label="Reservation hours">
            <ReservationStats limits={limitSummary} />
          </div>
        {/if}
      </div>
    </header>

    {#if areaFilter.length || toolFilterIds.length}
      <div class="filter-chips-row d-flex flex-wrap align-items-center gap-2 mb-3" role="group" aria-label="Active filters">
        {#each areaFilter as name (name)}
          <span class="badge rounded-pill area-chip d-inline-flex align-items-center gap-1">
            {name || 'No area'}
            <button
              type="button"
              class="chip-remove"
              aria-label={`Remove ${name || 'No area'} filter`}
              on:click={() => toggleAreaFilter(name, false)}
            >×</button>
          </span>
        {/each}
        {#each toolFilterIds as id (id)}
          <span class="badge rounded-pill area-chip tool-chip d-inline-flex align-items-center gap-1">
            {toolNameById(id)}
            <button
              type="button"
              class="chip-remove"
              aria-label={`Remove ${toolNameById(id)} filter`}
              on:click={() => toggleToolFilter(id, false)}
            >×</button>
          </span>
        {/each}
        <button type="button" class="btn btn-link btn-sm p-0" on:click={clearFilters}>Clear</button>
      </div>
    {/if}

    <div class="tab-bar d-flex flex-wrap align-items-end gap-2 mb-4">
      <ul class="nav nav-tabs flex-grow-1">
        <li class="nav-item"><button class="nav-link" class:active={tab === 'calendar'} on:click={() => setTab('calendar')}>Calendar</button></li>
        <li class="nav-item"><button class="nav-link" class:active={tab === 'list'} on:click={() => setTab('list')}>Reservations</button></li>
        <li class="nav-item"><button class="nav-link" class:active={tab === 'resources'} on:click={() => setTab('resources')}>Tools</button></li>
      </ul>
      <div class="tab-actions d-flex flex-wrap align-items-center justify-content-end gap-2">
        <div class="area-filter d-flex flex-wrap align-items-center gap-2">
          <div class="dropdown">
            <button
              type="button"
              class="btn btn-sm btn-outline-secondary dropdown-toggle"
              aria-expanded={toolMenuOpen}
              aria-haspopup="true"
              on:click={() => {
                toolMenuOpen = !toolMenuOpen;
                areaMenuOpen = false;
              }}
            >
              Filter by tool
            </button>
            {#if toolMenuOpen}
              <ul class="dropdown-menu show area-filter-menu tool-filter-menu">
                {#each toolFilterOptions as r (r.resourceId)}
                  <li>
                    <label class="dropdown-item d-flex align-items-center gap-2 mb-0">
                      <input
                        class="form-check-input"
                        type="checkbox"
                        value={String(r.resourceId)}
                        checked={toolFilterIds.includes(String(r.resourceId))}
                        on:change={(e) => toggleToolFilter(String(r.resourceId), e.currentTarget.checked)}
                      />
                      <span>{r.name}</span>
                    </label>
                  </li>
                {/each}
              </ul>
            {/if}
          </div>
          <div class="dropdown">
            <button
              type="button"
              class="btn btn-sm btn-outline-secondary dropdown-toggle"
              aria-expanded={areaMenuOpen}
              aria-haspopup="true"
              on:click={() => {
                areaMenuOpen = !areaMenuOpen;
                toolMenuOpen = false;
              }}
            >
              Filter by area
            </button>
            {#if areaMenuOpen}
              <ul class="dropdown-menu show area-filter-menu">
                {#each areas as a (a.name)}
                  <li>
                    <label class="dropdown-item d-flex align-items-center gap-2 mb-0">
                      <input
                        class="form-check-input"
                        type="checkbox"
                        value={a.name}
                        checked={areaFilter.includes(a.name)}
                        on:change={(e) => toggleAreaFilter(a.name, e.currentTarget.checked)}
                      />
                      <span>{a.name}</span>
                    </label>
                  </li>
                {/each}
              </ul>
            {/if}
          </div>
        </div>
        <button class="btn btn-primary new-reservation-button" on:click={() => openNewReservation(tab === 'list' ? listAnchor : undefined)}>New Reservation</button>
      </div>
    </div>

    {#if tab === 'calendar'}
      <section class="card shadow-sm p-3 calendar-view" aria-busy={reservationsLoading}>
        {#if reservationsLoading}
          <div class="calendar-loading" role="status">
            <div class="spinner-border text-primary" aria-hidden="true"></div>
            <span>Loading reservations…</span>
          </div>
        {/if}
        <div class="d-flex justify-content-between align-items-center mb-3">
          <button class="btn btn-outline-secondary" on:click={() => changeMonth(-1)}>‹ Previous</button>
          <h2 class="h4 mb-0">{monthHeading}</h2>
          <button class="btn btn-outline-secondary" on:click={() => changeMonth(1)}>Next ›</button>
        </div>
        {#if calendarFilteredEmpty}
          <p class="text-muted mb-2 calendar-filter-empty">
            No reservations in {monthHeading} with the current filters.
            {' '}<button
              type="button"
              class="btn btn-link btn-sm p-0 align-baseline clear-filters-link"
              on:click={clearFilters}
            >Clear filters</button>
          </p>
        {/if}
        <div class="calendar-scroll">
        <div class="calendar-grid day-head">
          {#each ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'] as d}
            <div class="day-name">{d}</div>
          {/each}
        </div>
        <div class="calendar-grid">
          {#each paintedCalendarCells as cell (cell.key)}
            <div class="day-cell" class:outside={!cell.inMonth} class:today={cell.today} role="button" tabindex="0" data-day={cell.key} on:click={() => openDayInList(cell.key)} on:keydown={(e) => e.key === 'Enter' && openDayInList(cell.key)}>
              <div class="day-number">{cell.day}</div>
              <div class="day-reservations">
                {#each cell.clusters.slice(0, 3) as cluster (cluster.key)}
                  <button class="cal-event" class:mine={clusterBelongsToMe(cluster)} class:not-mine={!clusterBelongsToMe(cluster)} style={`background:${cluster.color}; color:${cluster.textColor}`} title={`${cluster.area || cluster.title} — ${cluster.title} — click to view in reservations list`} on:click|stopPropagation={() => openInList(cluster.reservations[0])}>
                    {fmtTime(cluster.startDate)} {cluster.title}
                    {#if cluster.reservations.length > 1}<span class="badge rounded-pill text-bg-light ms-1">{cluster.reservations.length}</span>{/if}
                  </button>
                {/each}
                {#if cell.clusters.length > 3}
                  <button class="more" on:click|stopPropagation={() => openDayInList(cell.key, cell.clusters[3].reservations[0])}>
                    +{cell.clusters.length - 3} more reservations
                  </button>
                {/if}
              </div>
            </div>
          {/each}
        </div>
        </div>
        {#if calendarLegend.length}
          <div class="calendar-legend mt-2">
            <AreaLegend
              items={calendarLegend}
              label="Area colours this month"
              selected={areaFilter}
              onSelect={selectAreaFromLegend}
            />
          </div>
        {/if}
      </section>
    {:else if tab === 'list'}
      <section class="card shadow-sm p-3 day-view" aria-busy={reservationsLoading}>
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
          <h2 class="h4 mb-0">Reservations</h2>
          <div class="d-flex flex-wrap align-items-center gap-2" role="group" aria-label="Jump to a date">
            <button class="btn btn-sm btn-outline-secondary" aria-label="Previous day" on:click={() => shiftListAnchor(-1)}>‹ Prev</button>
            <input class="form-control form-control-sm list-date-input" type="date" aria-label="Jump to date" value={listAnchor} on:change={(e) => setListAnchor(e.currentTarget.value)} />
            <button class="btn btn-sm btn-outline-secondary" aria-label="Next day" on:click={() => shiftListAnchor(1)}>Next ›</button>
            <button class="btn btn-sm btn-outline-primary" on:click={jumpToToday}>Today</button>
          </div>
        </div>
        <div
          class="day-scrubber"
          role="group"
          aria-label="Scrub through days"
          on:keydown={handleScrubKeydown}
        >
          {#each scrubDays as day (day.key)}
            <button
              type="button"
              class="scrub-day"
              class:active={day.active}
              class:today={day.today}
              class:booked={day.hasReservations}
              data-scrub-day={day.key}
              aria-pressed={day.active}
              aria-label={`${fmtDayHeading(day.key)}${day.hasReservations ? ' — has reservations' : ' — no reservations'}`}
              on:pointerdown={(event) => startScrub(event, day.key)}
              on:click={() => applyListAnchor(day.key)}
            >
              <span class="scrub-weekday">{day.weekday}</span>
              <span class="scrub-day-number">{day.day}</span>
              {#if day.hasReservations}<span class="scrub-booked-mark" aria-hidden="true"></span>{/if}
            </button>
          {/each}
        </div>
        <div class="day-view-heading d-flex flex-wrap align-items-center gap-2 mt-3 mb-2">
          <h3 class="h5 mb-0">{fmtDayHeading(listAnchor)}</h3>
          {#if listAnchor === todayKey}<span class="badge text-bg-primary">Today</span>{/if}
        </div>
        {#if dayLegend.length}
          <div class="day-view-legend mb-2">
            <AreaLegend
              items={dayLegend}
              label="Area colours for this day"
              selected={areaFilter}
              onSelect={selectAreaFromLegend}
            />
          </div>
        {/if}
        {#if dayChart}
          <div class="day-timeline mb-3" data-gantt="day">
            <ReservationGantt
              size="large"
              rows={dayChart.rows}
              bars={dayChart.bars}
              windowStart={dayChart.windowStart}
              windowEnd={dayChart.windowEnd}
              anchors={dayChart.anchors}
              highlightRow={ganttHover.dayKey === listAnchor ? ganttHover.rowId : null}
              ariaLabel={`${fmtDayHeading(listAnchor)} reservations timeline`}
              onHover={(rowId) => setGanttHover(listAnchor, rowId)}
              emptyMessage="Nothing booked during opening hours"
            />
          </div>
        {/if}
        {#if dayClusters.length === 0}
          <p class="text-muted mb-0 empty-day">
            No reservations{#if filtersActive}
              {' '}<button
                type="button"
                class="btn btn-link btn-sm p-0 align-baseline clear-filters-link"
                on:click={clearFilters}
              >Clear filters</button>
            {/if}
          </p>
        {:else}
          <div class="table-responsive">
            <table class="table table-hover align-middle reservations-table" aria-label={`Reservations for ${fmtDayHeading(listAnchor)}`}>
              <tbody>
                {#each dayClusters as cluster (cluster.key)}
                  {@const editable = editableClusterKeys.has(cluster.key)}
                  <tr
                    class="reservation-row"
                    class:editable
                    class:mine={clusterBelongsToMe(cluster)}
                    class:other-user={!clusterBelongsToMe(cluster)}
                    class:focused={clusterHasFocus(cluster)}
                    class:gantt-highlight={ganttHighlightedRows.has(cluster.key)}
                    style={`--row-area:${(dayClusterFills.get(cluster.key) || {}).background || 'transparent'}`}
                    data-reservation-ref={clusterFocusRef(cluster)}
                    role={editable ? 'button' : undefined}
                    tabindex={editable ? '0' : undefined}
                    aria-label={editable
                      ? `Edit reservation for ${cluster.reservations
                          .map((r) => displayResourceName(r.resource))
                          .join(', ')}`
                      : undefined}
                    on:click={() => editable && editReservation(cluster.reservations[0])}
                    on:keydown={(e) =>
                      editable && e.key === 'Enter' && editReservation(cluster.reservations[0])}
                  >
                    <td>{fmtTime(cluster.startDate)} – {fmtEndStamp(cluster.startDate, cluster.endDate)}</td>
                    <td>{fmtDuration(cluster.startDate, cluster.endDate)}</td>
                    <td>
                      {#each cluster.reservations as reservation, index (reservation.referenceNumber || index)}
                        {#if index > 0}<span class="tool-sep">, </span>{/if}
                        {#if editable}
                          <button
                            type="button"
                            class="tool-link"
                            title={`Edit reservation for ${displayResourceName(reservation.resource)}`}
                            on:click|stopPropagation={() => editReservation(reservation)}
                          >{displayResourceName(reservation.resource)}</button>
                        {:else}
                          <span class="tool-name">{displayResourceName(reservation.resource)}</span>
                        {/if}
                      {/each}
                    </td>
                    <td>{cluster.title}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </section>
    {/if}
    {#if showFormModal}
      <div class="modal-backdrop fade show" aria-hidden="true" on:click={closeFormModal}></div>
      <div class="modal d-block" tabindex="-1" role="dialog" aria-modal="true" aria-labelledby="reservation-modal-title">
        <div class="modal-dialog modal-dialog-scrollable modal-lg">
          <div class="modal-content">
            <div class="modal-header">
              <div>
                <h2 class="modal-title h4" id="reservation-modal-title">{editing ? 'Edit reservation' : 'New reservation'}</h2>
                {#if editing && editingBookedLinks.length}
                  <p class="modal-booked-links small text-muted mb-0">
                    Synced to Booked:
                    {#each editingBookedLinks as link, index (link.reference)}
                      {@const bookedHref = bookedReservationUrl(link.reference)}
                      {#if index}<span class="meta-sep">•</span>{/if}
                      {#if bookedHref}
                        <a
                          class="booked-link"
                          href={bookedHref}
                          target="_blank"
                          rel="noopener noreferrer"
                          title={`Open the ${link.label} reservation in the Booked scheduler`}
                        >{link.label} ↗</a>
                      {:else}
                        <span class="booked-link booked-link-text" title={`Booked reference ${link.reference}`}>{link.label} ({link.reference})</span>
                      {/if}
                    {/each}
                  </p>
                {/if}
                {#if editing && editingPendingSync}
                  <p class="modal-booked-links modal-pending-sync small text-muted mb-0">
                    <strong class="pending-sync-label">Pending sync</strong>
                    {#if editingPendingSync.total > editingPendingSync.count}
                      <span class="pending-sync-count">
                        ({editingPendingSync.count} of {editingPendingSync.total} tools)
                      </span>
                    {/if}
                    {#if bookedSyncHint}<span class="sync-hint">— {bookedSyncHint}</span>{/if}
                  </p>
                  {#if editingPendingSync.lastError}
                    <p class="modal-booked-links sync-error small text-danger mb-0">
                      Booked error: {editingPendingSync.lastError}
                    </p>
                  {/if}
                {/if}
              </div>
              <button type="button" class="btn-close" aria-label="Close" on:click={closeFormModal}></button>
            </div>
            <div class="modal-body">
              <div class="vstack gap-3">
          <div class="row g-3 align-items-start when-fields">
            <div class="col-12 col-lg-5">
              <div class="date-picker" role="group" aria-label="Choose a reservation date">
                <div class="d-flex justify-content-between align-items-center mb-2">
                  <button type="button" class="btn btn-sm btn-outline-secondary" aria-label="Previous month" on:click={() => shiftPickerMonth(-1)}>‹</button>
                  <strong class="small">{pickerLabel(pickerYear, pickerMonth)}</strong>
                  <button type="button" class="btn btn-sm btn-outline-secondary" aria-label="Next month" on:click={() => shiftPickerMonth(1)}>›</button>
                </div>
                {#if form.multiDay}
                  <p class="form-text mb-2 picker-hint">
                    {pickerRangeAnchor ? 'Now pick the last day' : 'Pick the first day, then the last day'}
                  </p>
                {/if}
                <div class="picker-grid">
                  {#each ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'] as d}
                    <div class="day-name">{d}</div>
                  {/each}
                </div>
                <div class="picker-grid">
                  {#each pickerDays as cell (cell.key)}
                    <button
                      type="button"
                      class="picker-day"
                      class:outside={!cell.inMonth}
                      class:today={cell.today}
                      class:selected={cell.key === pickerInterval.start || cell.key === pickerInterval.end}
                      class:in-range={Boolean(pickerInterval.start) && cell.key > pickerInterval.start && cell.key < pickerInterval.end}
                      aria-label={cell.key}
                      aria-pressed={cell.key === pickerInterval.start || cell.key === pickerInterval.end}
                      on:click={() => pickDate(cell.key)}
                    >{cell.day}</button>
                  {/each}
                </div>
              </div>
            </div>
            <div class="col-12 col-lg-7">
              <div class="vstack gap-3">
                <div>
                  <label class="form-label" for="form-date">{form.multiDay ? 'Start date' : 'Date'} <span class="text-danger" aria-hidden="true">*</span></label>
                  <input id="form-date" class="form-control" type="date" bind:value={form.date} on:change={(e) => syncStartDate(e.currentTarget.value)} />
                </div>
                <div class="form-check">
                  <input
                    id="form-multiday"
                    class="form-check-input"
                    type="checkbox"
                    checked={form.multiDay}
                    on:change={(e) => toggleMultiDay(e.currentTarget.checked)}
                  />
                  <label class="form-check-label" for="form-multiday">Multi-day reservation</label>
                </div>
                {#if form.multiDay}
                  <div>
                    <label class="form-label" for="form-end-date">End date <span class="text-danger" aria-hidden="true">*</span></label>
                    <input
                      id="form-end-date"
                      class="form-control"
                      class:is-invalid={rangeError}
                      type="date"
                      bind:value={form.endDate}
                      on:change={() => (pickerRangeAnchor = '')}
                    />
                  </div>
                {/if}
                <div class="row g-3">
                  <div class="col">
                    <label class="form-label" for="form-start">Start <span class="text-danger" aria-hidden="true">*</span></label>
                    <input id="form-start" class="form-control" class:is-invalid={rangeError} type="time" bind:value={form.start} />
                  </div>
                  <div class="col">
                    <label class="form-label" for="form-end">End <span class="text-danger" aria-hidden="true">*</span></label>
                    <input id="form-end" class="form-control" class:is-invalid={rangeError} type="time" bind:value={form.end} />
                  </div>
                </div>
                {#if rangeError}
                  <div class="text-danger small range-error" role="alert">{rangeError}</div>
                {/if}
              </div>
            </div>
          </div>
          {#if showModalGantt}
            <div class="reservation-gantt" data-gantt="modal">
              <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-1">
                <strong class="small">Existing reservations</strong>
                {#if hasConflict}
                  <span class="badge text-bg-danger conflict-badge">{modalConflicts.length} conflict(s)</span>
                {:else}
                  <span class="badge bg-success-subtle text-success border conflict-badge">No conflicts</span>
                {/if}
              </div>
              <ReservationGantt
                rows={modalGanttRows}
                bars={modalGanttBars}
                windowStart={modalGanttWindow.start}
                windowEnd={modalGanttWindow.end}
                anchors={modalGanttAnchors}
                selection={formRange}
                ariaLabel="Existing reservations for the selected tools"
              />
              {#if hasConflict}
                <div class="text-danger small conflict-alert mt-1" role="alert">
                  Overlaps {modalConflicts.length} existing reservation(s) — pick another time or tool.
                </div>
              {/if}
            </div>
          {/if}
          <div>
            <label class="form-label" for="form-tool">Tools and Areas (areas shown at bottom) <span class="text-danger" aria-hidden="true">*</span></label>
            <div class="tool-picker border rounded p-2">
              <input
                id="form-tool"
                class="form-control form-control-sm mb-2"
                type="text"
                placeholder="Filter tools or areas..."
                autocomplete="off"
                bind:value={toolFilter}
                on:keyup={(e) => toolFilter = e.currentTarget.value}
              />
              <div class="tool-picker-scroll">
                <ul class="selected-tools tool-picker-list list-unstyled mb-0">
                  {#each pickerResources as r (r.resourceId)}
                    {@const statusId = Number(r.statusId)}
                    {@const checked = selectedResourceIds.includes(String(r.resourceId))}
                    {@const tutorialUrl = tutorialLink(r)}
                    {@const historyUrl = historyLink(r)}
                    <li
                      class="selected-tool tool-option"
                      class:selected={checked}
                      class:text-muted={statusId !== 1}
                      class:red-tagged={statusId !== 1}
                    >
                      <label class="selected-tool-main">
                        <span class="selected-tool-name">
                          <input
                            class="form-check-input"
                            type="checkbox"
                            value={String(r.resourceId)}
                            checked={checked}
                            disabled={statusId !== 1 && !checked}
                            on:change={(e) => toggleToolSelection(r, e.currentTarget.checked)}
                          />
                          <span class="status-dot {statusDotClass(r)}" aria-hidden="true"></span>
                          <span class="selected-tool-label">
                            <strong>{r.name}</strong>
                            {#if r.area}<div class="text-muted small">{r.area}</div>{/if}
                          </span>
                        </span>
                        <span class="selected-tool-status">{statusText(r)}</span>
                      </label>
                      <span class="selected-tool-actions">
                        {#if r.imageUrl}
                          <button
                            type="button"
                            class="selected-tool-thumb"
                            title={`View ${r.name} photo`}
                            aria-label={`View ${r.name} photo`}
                            on:click={() => openLightbox(r)}
                          >
                            <img class="selected-tool-image" src={r.imageUrl} alt={r.name} />
                          </button>
                        {/if}
                        {#if tutorialUrl}
                          <a
                            class="tutorial-link"
                            href={tutorialUrl}
                            target="_blank"
                            rel="noreferrer"
                            title={`${r.name} tutorial`}
                            aria-label={`${r.name} tutorial`}
                          >
                            <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" fill="currentColor" viewBox="0 0 16 16" aria-hidden="true"><path d="M1 2.828c.885-.37 2.154-.769 3.388-.893 1.33-.134 2.458.063 3.112.752v9.746c-.935-.53-2.12-.603-3.213-.493-1.18.12-2.37.461-3.287.811zm7.5-.141c.654-.689 1.782-.886 3.112-.752 1.234.124 2.503.523 3.388.893v9.923c-.918-.35-2.107-.692-3.287-.81-1.094-.111-2.278-.039-3.213.492zM8 1.783C7.015.936 5.587.81 4.287.94c-1.514.153-3.042.672-3.994 1.105A.5.5 0 0 0 0 2.5v11a.5.5 0 0 0 .707.455c.882-.4 2.303-.881 3.68-1.02 1.409-.142 2.59.087 3.223.877a.5.5 0 0 0 .78 0c.633-.79 1.814-1.019 3.222-.877 1.378.139 2.8.62 3.681 1.02A.5.5 0 0 0 16 13.5v-11a.5.5 0 0 0-.293-.455c-.952-.433-2.48-.952-3.994-1.105C10.413.809 8.985.936 8 1.783"/></svg>
                          </a>
                        {/if}
                        {#if historyUrl}
                          <a
                            class="history-link"
                            href={historyUrl}
                            target="_blank"
                            rel="noreferrer"
                            title={`${r.name} maintenance history`}
                            aria-label={`${r.name} maintenance history`}
                          >
                            <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" viewBox="0 0 24 24" aria-hidden="true"><path d="M3.05 11a9 9 0 1 1 .5 4m-.5 5v-5h5"/><path d="M12 7v5l3 2"/></svg>
                          </a>
                        {/if}
                      </span>
                    </li>
                  {/each}
                </ul>
                {#if !pickerResources.length}
                  <p class="text-muted small mb-0">No tools match this filter.</p>
                {/if}
                {#if areaOptions.length}
                  <div class="area-options">
                    <p class="area-options-heading text-muted mb-1">Areas</p>
                    <ul class="tool-picker-list list-unstyled mb-0">
                      {#each areaOptions as area (area.name)}
                        <li class="area-option" class:selected={area.selected}>
                          <button
                            type="button"
                            class="area-option-button"
                            title={`Select every tool in ${area.name}`}
                            on:click={() => selectAreaTools(area)}
                          >
                            <span class="area-option-name">{area.name}</span>
                            <span class="text-muted small area-option-count">{area.resources.length} tool(s)</span>
                            <span class="area-option-tools text-muted small">
                              {area.resources.map((r) => displayResourceName(r)).join(', ') || 'No reservable tools'}
                            </span>
                          </button>
                        </li>
                      {/each}
                    </ul>
                  </div>
                {/if}
              </div>
            </div>
            <div class="form-text">Select one or more green/yellow tools. Red-tagged tools are not reservable.</div>
            <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mt-2">
              <p class="text-muted mb-0 selected-count">{selectedResources.length} tool(s) selected</p>
              {#if selectedResources.length}
                <button
                  type="button"
                  class="btn btn-link btn-sm p-0 clear-tools"
                  on:click={clearToolSelection}
                >Clear</button>
              {/if}
            </div>
          </div>
          <div class="d-flex align-items-center">
            <button
              type="button"
              class="btn btn-link btn-sm p-0 more-toggle"
              aria-expanded={showMore}
              aria-controls="reservation-more"
              on:click={() => (showMore = !showMore)}
            >
              <span>More</span>
              <span class="chevron" aria-hidden="true">▾</span>
            </button>
          </div>
          {#if showMore}
            <div id="reservation-more" class="vstack gap-3">
              {#if limitSummary}
                <ReservationStats limits={limitSummary} pendingHours={pendingBusinessHours} />
              {/if}
              {#if admin}
                <div>
                  <label class="form-label" for="form-title">Title</label>
                  <input id="form-title" class="form-control" type="text" bind:value={form.title} placeholder="What are you making?" />
                </div>
                <div>
                  <label class="form-label" for="form-description">Description</label>
                  <textarea id="form-description" class="form-control" bind:value={form.description} rows="3" placeholder="Optional notes"></textarea>
                </div>
              {/if}
            </div>
          {/if}
              </div>
            </div>
            <div class="modal-footer d-flex flex-wrap align-items-center justify-content-start gap-2">
              <div class="d-flex flex-wrap gap-2">
                <button class="btn btn-primary" disabled={submitting || hasConflict} on:click={submitReservation}>
                  {submitting ? 'Saving...' : editing ? 'Update reservation' : 'Create reservation'}
                </button>
                {#if editing}
                  <button class="btn btn-outline-secondary" disabled={submitting} on:click={cancelEdit}>
                    Cancel
                  </button>
                  <button class="btn btn-outline-danger" disabled={submitting} on:click={cancelReservation}>
                    Delete reservation
                  </button>
                {/if}
              </div>
              <p class="form-text text-danger mb-0 required-note"><span aria-hidden="true">*</span> indicates required fields</p>
            </div>
          </div>
        </div>
      </div>
    {/if}
    {#if lightbox}
      <div
        class="photo-lightbox"
        role="dialog"
        aria-modal="true"
        aria-label={`${lightbox.name} photo`}
        on:click={closeLightbox}
      >
        <div class="photo-lightbox-panel" on:click|stopPropagation>
          <img class="photo-lightbox-image" src={lightbox.url} alt={lightbox.name} />
          <div class="d-flex flex-wrap align-items-center justify-content-between gap-3 mt-2">
            <strong class="photo-lightbox-name">{lightbox.name}</strong>
            <div class="d-flex flex-wrap align-items-center gap-3">
              {#if lightbox.tutorialUrl}
                <a
                  class="photo-lightbox-link tutorial-link"
                  href={lightbox.tutorialUrl}
                  target="_blank"
                  rel="noreferrer"
                >Tutorial ↗</a>
              {/if}
              {#if lightbox.historyUrl}
                <a
                  class="photo-lightbox-link history-link"
                  href={lightbox.historyUrl}
                  target="_blank"
                  rel="noreferrer"
                >Maintenance history ↗</a>
              {/if}
              <button type="button" class="btn btn-sm btn-light" on:click={closeLightbox}>Close</button>
            </div>
          </div>
        </div>
      </div>
    {/if}
    {#if tab === 'resources'}
      <section class="card shadow-sm p-3">
        <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-1">
          <h2 class="h4 mb-0">Tools</h2>
          <div class="d-flex flex-wrap align-items-center gap-2 gap-sm-3">
            <label class="form-label mb-0 small" for="resource-sort">Sort by</label>
            <select
              id="resource-sort"
              class="form-select form-select-sm resource-sort"
              value={`${resourceSort}:${resourceSortDir}`}
              on:change={applySortChoice}
            >
              <option value="name:asc">Name (A–Z)</option>
              <option value="name:desc">Name (Z–A)</option>
              <option value="area:asc">Area (A–Z)</option>
              <option value="area:desc">Area (Z–A)</option>
              <option value="next:asc">Next reservation (soonest)</option>
              <option value="next:desc">Next reservation (latest)</option>
              <option value="state:asc">Status (Red first)</option>
              <option value="state:desc">Status (Green first)</option>
            </select>
            <span class="text-muted tools-count">{toolsCountLabel}</span>
          </div>
        </div>
        <p class="text-muted small mb-3">
          Tool availability is managed in Airtable.
          <a href={config?.resourceAdminUrl || 'https://airtable.com/'} target="_blank" rel="noreferrer" class="edit-tools-link">Edit tools in Airtable ↗</a>
        </p>
        <div class="table-responsive">
          <table class="table table-hover align-middle">
            <thead>
              <tr>
                <th aria-sort={groupedByArea ? (resourceSort === 'area' ? (resourceSortDir === 'desc' ? 'descending' : 'ascending') : 'none') : (resourceSort === 'name' ? (resourceSortDir === 'desc' ? 'descending' : 'ascending') : 'none')}>
                  {#if groupedByArea}<button type="button" class="sort-header" class:active={resourceSort === 'name'} class:asc={resourceSort === 'name' && resourceSortDir === 'asc'} class:desc={resourceSort === 'name' && resourceSortDir === 'desc'} title="Sort by name" on:click={() => setResourceSort('name')}>Name</button>{' and '}<button type="button" class="sort-header" class:active={resourceSort === 'area'} class:asc={resourceSort === 'area' && resourceSortDir === 'asc'} class:desc={resourceSort === 'area' && resourceSortDir === 'desc'} title="Sort by area" on:click={() => setResourceSort('area')}>Area</button>{:else}<button type="button" class="sort-header" class:active={resourceSort === 'name'} class:asc={resourceSort === 'name' && resourceSortDir === 'asc'} class:desc={resourceSort === 'name' && resourceSortDir === 'desc'} title="Sort by name" on:click={() => setResourceSort('name')}>Name</button>{/if}
                </th>
                {#if !groupedByArea}
                  <th aria-sort={resourceSort === 'area' ? (resourceSortDir === 'desc' ? 'descending' : 'ascending') : 'none'}>
                    <button type="button" class="sort-header" class:active={resourceSort === 'area'} class:asc={resourceSort === 'area' && resourceSortDir === 'asc'} class:desc={resourceSort === 'area' && resourceSortDir === 'desc'} title="Sort by area" on:click={() => setResourceSort('area')}>Area</button>
                  </th>
                {/if}
                <th aria-sort={resourceSort === 'next' ? (resourceSortDir === 'desc' ? 'descending' : 'ascending') : 'none'}>
                  <button type="button" class="sort-header" class:active={resourceSort === 'next'} class:asc={resourceSort === 'next' && resourceSortDir === 'asc'} class:desc={resourceSort === 'next' && resourceSortDir === 'desc'} title="Sort by next reservation" on:click={() => setResourceSort('next')}>Next reservation</button>
                </th>
                <th aria-sort={resourceSort === 'state' ? (resourceSortDir === 'desc' ? 'descending' : 'ascending') : 'none'}>
                  <button type="button" class="sort-header" class:active={resourceSort === 'state'} class:asc={resourceSort === 'state' && resourceSortDir === 'asc'} class:desc={resourceSort === 'state' && resourceSortDir === 'desc'} title="Sort by status" on:click={() => setResourceSort('state')}>Status</button>
                </th>
              </tr>
            </thead>
            <tbody>
              {#if !filteredResources.length}
                <tr>
                  <td colspan="4" class="text-muted">
                    No tools match the current filters.{#if filtersActive}
                      {' '}<button
                        type="button"
                        class="btn btn-link btn-sm p-0 align-baseline clear-filters-link"
                        on:click={clearFilters}
                      >Clear filters</button>
                    {/if}
                  </td>
                </tr>
              {/if}
              {#each resourceAreaGroups as group (group.area || 'all')}
                {#if groupedByArea}
                  <tr class="area-section-row">
                    <th colspan="3">
                      <button
                        type="button"
                        class="area-filter-link"
                        title={`Show reservations in ${group.area}`}
                        on:click={() => showAreaReservations(group.area)}
                      >{group.area}</button>
                      <span class="text-muted fw-normal small ms-2">{group.items.length} tool(s)</span>
                    </th>
                  </tr>
                {/if}
                {#each group.items as r (r.resourceId ?? r.name)}
                  {@const historyUrl = historyLink(r)}
                  {@const next = nextReservationByResource.get(String(r.resourceId ?? ''))}
                  <tr class:area-grouped-row={groupedByArea}>
                    <td>
                      <button
                        type="button"
                        class="tool-filter-link"
                        title={`Show reservations for ${r.name}`}
                        on:click={() => showToolReservations(r)}
                      >{r.name}</button>
                    </td>
                    {#if !groupedByArea}
                      <td>
                        {#if r.area}
                          <button
                            type="button"
                            class="area-filter-link area-cell-filter"
                            title={`Filter by ${r.area}`}
                            on:click={() => filterByArea(r.area)}
                          >{r.area}</button>
                        {/if}
                      </td>
                    {/if}
                    <td>
                      {#if next}
                        <button
                          type="button"
                          class="next-reservation-link"
                          title={`Open the ${r.name} reservation in the list`}
                          on:click={() => openInList(next.reservation)}
                        >{nextReservationLabel(next)}</button>
                      {/if}
                    </td>
                    <td>
                      <span class="status-cell" title={statusTooltip(r)}>
                        {#if historyUrl}
                          <a
                            class="status-link"
                            href={historyUrl}
                            target="_blank"
                            rel="noreferrer"
                            aria-label={`${r.name} maintenance history`}
                          >
                            <span class="status-dot {statusDotClass(r)}" aria-hidden="true"></span>
                            <span class="status-label">{statusName(r)}</span>
                          </a>
                        {:else}
                          <span class="d-inline-flex align-items-center gap-2">
                            <span class="status-dot {statusDotClass(r)}" aria-hidden="true"></span>
                            <span class="status-label">{statusName(r)}</span>
                          </span>
                        {/if}
                      </span>
                    </td>
                  </tr>
                {/each}
              {/each}
            </tbody>
          </table>
        </div>
      </section>
    {/if}
    <footer class="app-footer text-muted small">
      <a href="https://github.com/protohaven/reservations" target="_blank" rel="noreferrer">
        protohaven/reservations on GitHub
      </a>
    </footer>
  </div>
{/if}

<style>
  .resource-sort { width: 12.5rem; }
  .modal-booked-links { margin-top: 0.15rem; }
  .modal-booked-links .booked-link { white-space: nowrap; }
  .modal-pending-sync .pending-sync-label { color: #8a5a00; }
  .modal-booked-links .sync-error { word-break: break-word; }
  .header-user { line-height: 1.4; }
  .user-group { font-weight: 600; }
  .meta-sep { margin: 0 0.25rem; }
  .signed-in-toggle {
    border: 0;
    background: none;
    padding: 0;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }
  .signed-in-toggle:hover .remaining-hours,
  .signed-in-toggle:focus-visible .remaining-hours { text-decoration: underline; }
  .remaining-hours { color: #0b5c72; font-weight: 600; }
  .header-limits {
    position: absolute;
    top: 100%;
    right: 0;
    z-index: 1040;
    min-width: 16rem;
    margin-top: 0.35rem;
    text-align: left;
    box-shadow: 0 0.5rem 1rem rgba(0, 0, 0, 0.15);
  }
  @media (min-width: 992px) {
    .signed-in-email,
    .signed-in-line { white-space: nowrap; }
  }
  .sort-header {
    border: 0;
    background: none;
    padding: 0;
    color: inherit;
    font: inherit;
    font-weight: 600;
    cursor: pointer;
    white-space: nowrap;
  }
  .sort-header:hover,
  .sort-header:focus-visible { color: #0b5c72; }
  .sort-header.asc::after { content: ' \25B2'; font-size: 0.7em; }
  .sort-header.desc::after { content: ' \25BC'; font-size: 0.7em; }
  .area-section-row th {
    background: #f1f6f8;
    color: #0b5c72;
    font-weight: 600;
  }
  /* Nested rows sit slightly indented under their area section header. */
  .area-grouped-row td:first-child { padding-left: 1.75rem; }
  .area-filter-link {
    border: 0;
    background: none;
    padding: 0;
    color: inherit;
    font: inherit;
    font-weight: 600;
    text-align: left;
    text-decoration: underline;
    cursor: pointer;
  }
  .area-filter-link:hover,
  .area-filter-link:focus-visible { color: #063a4a; }
  .tool-filter-link {
    border: 0;
    background: none;
    padding: 0;
    color: #0b5c72;
    text-decoration: underline;
    text-align: left;
    cursor: pointer;
  }
  .tool-filter-link:hover,
  .tool-filter-link:focus-visible { color: #063a4a; }
  .status-cell { display: inline-flex; align-items: center; }
  .next-reservation-link {
    border: 0;
    background: none;
    padding: 0;
    color: #0b5c72;
    text-decoration: underline;
    text-align: left;
    cursor: pointer;
    white-space: nowrap;
  }
  .next-reservation-link:hover,
  .next-reservation-link:focus-visible { color: #063a4a; }
  .status-link {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    color: inherit;
    text-decoration: none;
  }
  .status-link:hover .status-label,
  .status-link:focus-visible .status-label { text-decoration: underline; }
  .tool-filter-menu { min-width: 14rem; }
  .tool-link {
    border: 0;
    background: none;
    padding: 0;
    color: #0b5c72;
    text-decoration: underline;
    cursor: pointer;
  }
  .tool-link:hover,
  .tool-link:focus-visible { color: #063a4a; }
  .tool-sep { color: #6c757d; }
  .area-filter-menu {
    position: absolute;
    z-index: 1040;
    min-width: 12rem;
    max-height: 18rem;
    overflow-y: auto;
  }
  .area-chip {
    background: #0b5c72;
    color: #fff;
    font-weight: 600;
    padding: 0.3rem 0.6rem;
  }
  .chip-remove {
    border: 0;
    background: transparent;
    color: #fff;
    font-size: 1rem;
    line-height: 1;
    padding: 0 0.1rem;
  }
  .chip-remove:hover { color: #cfe9f2; }
  .required-note { font-size: 0.85rem; }
  .more-toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    text-decoration: none;
    font-weight: 600;
  }
  .more-toggle .chevron {
    display: inline-block;
    line-height: 1;
    transition: transform 0.15s ease;
  }
  .more-toggle[aria-expanded='true'] .chevron { transform: rotate(180deg); }
  .selected-tools { display: flex; flex-direction: column; gap: 0.5rem; }
  .selected-tool {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: 0.75rem;
    border: 1px solid #dee2e6;
    border-radius: 0.375rem;
    padding: 0.5rem;
  }
  .selected-tool-main {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    min-width: 0;
    /* Checkbox, both gaps and the status dot: the width of the icons ahead of
       the text, so the status below can indent to line up with the tool name
       instead of with the checkbox. */
    --text-indent: calc(1rem + 0.6rem + 0.7rem + 0.6rem);
  }
  .selected-tool-name { display: flex; align-items: center; gap: 0.6rem; min-width: 0; }
  .selected-tool-label { min-width: 0; overflow-wrap: anywhere; }
  .selected-tool-thumb {
    border: 0;
    padding: 0;
    background: none;
    line-height: 0;
    border-radius: 0.25rem;
    cursor: zoom-in;
    flex: none;
  }
  .selected-tool-thumb:focus-visible {
    outline: 2px solid #0b5c72;
    outline-offset: 2px;
  }
  .selected-tool-image {
    width: 48px;
    height: 48px;
    object-fit: cover;
    border-radius: 0.25rem;
    flex: none;
  }
  .photo-lightbox {
    position: fixed;
    inset: 0;
    z-index: 1090;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 1rem;
    background: rgba(0, 0, 0, 0.75);
  }
  .photo-lightbox-panel { max-width: min(720px, 100%); }
  .photo-lightbox-image {
    display: block;
    max-width: 100%;
    max-height: 75vh;
    margin: 0 auto;
    object-fit: contain;
    background: #fff;
    border-radius: 0.375rem;
  }
  .photo-lightbox-name { color: #fff; }
  .photo-lightbox .photo-lightbox-link {
    color: #fff;
    background: rgba(255, 255, 255, 0.14);
    border: 1px solid rgba(255, 255, 255, 0.6);
    border-radius: 999px;
    padding: 0.2rem 0.65rem;
    font-weight: 600;
    text-decoration: underline;
  }
  .photo-lightbox .photo-lightbox-link:hover,
  .photo-lightbox .photo-lightbox-link:focus-visible {
    color: #0b5c72;
    background: #fff;
    border-color: #fff;
  }
  .selected-tool-status {
    padding-left: var(--text-indent);
    color: #6c757d;
    font-size: 0.85rem;
    line-height: 1.3;
    overflow-wrap: anywhere;
  }
  /* Photo, tutorial and maintenance history for a picker row, clustered at the
     right edge of the row, clear of the checkbox and its label. The photo sits
     to the left of the two links so the links stay pinned to the edge. */
  .selected-tool-actions {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    justify-self: end;
  }
  .clear-tools {
    font-weight: 600;
    text-decoration: none;
  }
  .clear-tools:hover,
  .clear-tools:focus-visible { text-decoration: underline; }
  .tool-picker-scroll { max-height: 22rem; overflow-y: auto; }
  .tool-picker-list { display: flex; flex-direction: column; gap: 0.35rem; }
  .tool-option { padding: 0.4rem 0.5rem; }
  .tool-option .selected-tool-main { cursor: pointer; }
  .tool-option .form-check-input { flex: none; margin: 0; }
  .tool-option.selected { border-color: var(--bs-primary, #68c8e1); background: #eef8fc; }
  .area-options {
    margin-top: 0.5rem;
    padding-top: 0.5rem;
    border-top: 1px solid #dee2e6;
  }
  .area-options-heading {
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }
  .area-option-button {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 0.05rem 0.5rem;
    width: 100%;
    padding: 0.4rem 0.5rem;
    text-align: left;
    border: 1px solid #dee2e6;
    border-radius: 0.375rem;
    background: #fff;
  }
  .area-option-button:hover,
  .area-option-button:focus-visible {
    background: #f1f9fc;
    border-color: var(--bs-primary, #68c8e1);
  }
  .area-option.selected .area-option-button {
    border-color: var(--bs-primary, #68c8e1);
    background: #eef8fc;
  }
  .area-option-name { font-weight: 600; }
  .area-option-tools { grid-column: 1 / -1; }
  .app-footer {
    display: flex;
    justify-content: center;
    padding: 1rem 0 0.25rem;
  }
  .app-footer a { color: #6c757d; text-decoration: underline; }
  .app-footer a:hover,
  .app-footer a:focus-visible { color: #0b5c72; }
  .reservation-gantt {
    border: 1px solid #dee2e6;
    border-radius: 0.375rem;
    padding: 0.5rem 0.6rem;
    background: #fff;
  }
  .conflict-alert { font-weight: 600; }
  .reservation-row.gantt-highlight > td { background-color: #e7f5fa; }
  .tutorial-link,
  .history-link { display: inline-flex; color: #0b5c72; }
  .tutorial-link:hover,
  .tutorial-link:focus-visible,
  .history-link:hover,
  .history-link:focus-visible { color: #063a4a; }
  .calendar-view { position: relative; }
  .calendar-loading {
    position: absolute;
    inset: 0;
    z-index: 2;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    border-radius: inherit;
    background: rgba(255, 255, 255, 0.7);
    color: #0b5c72;
    font-size: 0.9rem;
  }
  .date-picker {
    border: 1px solid #dee2e6;
    border-radius: 0.375rem;
    padding: 0.5rem;
    width: 100%;
    background: #fff;
  }
  .picker-grid {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    gap: 2px;
  }
  .picker-grid .day-name {
    text-align: center;
    font-size: 0.7rem;
    font-weight: 600;
    color: #6c757d;
    padding: 0.1rem 0;
  }
  .picker-day {
    border: 0;
    background: transparent;
    border-radius: 4px;
    padding: 0.25rem 0;
    font-size: 0.8rem;
    color: #212529;
    line-height: 1.2;
  }
  .picker-day:hover { background: #e9ecef; }
  .picker-day.outside { color: #adb5bd; }
  .picker-day.today { box-shadow: inset 0 0 0 1px var(--bs-primary, #68c8e1); }
  .picker-day.selected {
    background: #0b5c72;
    color: #fff;
  }
  .picker-day.selected.outside { color: #fff; }
  .picker-day.in-range {
    background: #cfe9f2;
    color: #063a4a;
  }
  .picker-day.in-range.outside { color: #063a4a; }
  .picker-hint { font-size: 0.75rem; }
  .reservation-row.editable { cursor: pointer; }
  .tool-name { color: inherit; }
  .reservation-row.mine > td { background-color: #eef8fc; }
  /* A stripe in the booking's area colour ties each row to its bar on the
     timeline; other members' rows carry the muted version of that colour. */
  .reservation-row > td:first-child {
    box-shadow: inset 4px 0 0 var(--row-area, transparent);
  }
  .reservation-row.other-user > td { color: #6c757d; }
  .reservation-row.focused > td {
    background-color: #fff3cd;
    animation: reservation-flash 1.2s ease-out;
  }
  @keyframes reservation-flash {
    0% { background-color: #ffe066; }
    100% { background-color: #fff3cd; }
  }
  .list-date-input { width: 11rem; }
  /* The day scrubber: one chip per day, dragged left/right to step through
     the calendar without hunting for the next/previous buttons. */
  .day-scrubber {
    display: flex;
    gap: 0.25rem;
    overflow-x: auto;
    padding-bottom: 0.25rem;
    border-bottom: 1px solid #dee2e6;
    touch-action: pan-y;
    user-select: none;
    -webkit-user-select: none;
    cursor: grab;
  }
  .day-scrubber:active { cursor: grabbing; }
  .scrub-day {
    position: relative;
    flex: 1 0 3.1rem;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 0.05rem;
    padding: 0.35rem 0.35rem 0.45rem;
    border: 1px solid transparent;
    border-radius: 0.375rem;
    background: #f8f9fa;
    color: #495057;
    font: inherit;
    line-height: 1.15;
    cursor: inherit;
  }
  .scrub-day:hover { background: #e9ecef; }
  .scrub-day:focus-visible { outline: 2px solid #0b5c72; outline-offset: 1px; }
  .scrub-weekday {
    font-size: 0.62rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: #6c757d;
  }
  .scrub-day-number { font-size: 0.95rem; font-weight: 600; }
  .scrub-day.today { border-color: var(--bs-primary, #68c8e1); }
  .scrub-day.active { background: #0b5c72; color: #fff; }
  .scrub-day.active .scrub-weekday { color: #cfe9f2; }
  .scrub-booked-mark {
    position: absolute;
    bottom: 0.2rem;
    width: 0.3rem;
    height: 0.3rem;
    border-radius: 50%;
    background: var(--bs-primary, #68c8e1);
  }
  .scrub-day.active .scrub-booked-mark { background: #fff; }
  .day-view-heading { color: #0b5c72; }
  .day-timeline {
    border: 1px solid #dee2e6;
    border-radius: 0.375rem;
    padding: 0.65rem 0.9rem 0.75rem;
    background: #fff;
  }
  .header-logo {
    display: block;
    height: 3.75rem;
    width: auto;
    max-width: 100%;
  }
  @media (max-width: 576px) {
    .header-logo { height: 2rem; }
  }
  .calendar-legend,
  .day-view-legend { color: #495057; }
  .empty-day { padding: 0.5rem 0; }
  .status-label { font-weight: 600; }
  .red-tagged { opacity: 0.65; }
  .red-tagged .flex-grow-1 { filter: grayscale(1); }
  .cal-event {
    border: 0;
    width: 100%;
    text-align: left;
    padding: 0.2rem 0.35rem;
    border-radius: 0.25rem;
    color: #212529;
    font-size: 0.8rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .status-dot {
    display: inline-block;
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 50%;
    flex: 0 0 auto;
    border: 1px solid rgba(0, 0, 0, 0.15);
  }
  .dot-green { background-color: #198754; }
  .dot-yellow { background-color: #ffc107; }
  .dot-red { background-color: #dc3545; }
  .dot-secondary { background-color: #adb5bd; }

  .calendar-scroll {
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }
  .calendar-grid {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    border-left: 1px solid #dee2e6;
    border-top: 1px solid #dee2e6;
  }
  .day-head .day-name {
    padding: 0.5rem;
    text-align: center;
    font-weight: 600;
    color: #6c757d;
    background: #f8f9fa;
    border-right: 1px solid #dee2e6;
  }
  .day-cell {
    min-width: 0;
    min-height: 96px;
    border-right: 1px solid #dee2e6;
    border-bottom: 1px solid #dee2e6;
    padding: 0.3rem;
    cursor: pointer;
    overflow: hidden;
  }
  .day-cell:hover { background: #f8f9fa; }
  .day-cell.outside { background: #f8f9fa; color: #adb5bd; }
  .day-cell.today { box-shadow: inset 0 0 0 2px var(--bs-primary, #68c8e1); }
  .day-number { font-size: 0.8rem; margin-bottom: 0.25rem; }
  .day-reservations { display: flex; flex-direction: column; gap: 0.2rem; }
  .cal-event {
    color: #fff;
    font-size: 0.7rem;
    line-height: 1.25;
    padding: 0.12rem 0.3rem;
    border-radius: 4px;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
  }
  /* Other members' blocks arrive already desaturated and slightly lifted, so
     they stay readable while the signed-in member's own bookings lead.
     Their labels stay upright rather than dimmed further. */
  .cal-event.mine { font-weight: 600; }
  .cal-event.not-mine { opacity: 0.95; }
  .more {
    border: 0;
    background: none;
    padding: 0;
    text-align: left;
    font-size: 0.7rem;
    color: #0b5c72;
    text-decoration: underline;
    cursor: pointer;
  }

  /* Phones: keep the calendar cells legible (scroll sideways instead of
     squishing seven columns), enlarge tap targets and stop iOS zooming in on
     focused inputs. */
  @media (max-width: 575.98px) {
    /* The strip of fourteen day chips takes the room the day itself needs, so
       on a phone the date field, Prev/Next and Today do the stepping. */
    .day-scrubber { display: none; }
    .calendar-scroll .calendar-grid { min-width: 34rem; }
    .calendar-scroll .day-cell { min-height: 76px; }
    .day-head .day-name { padding: 0.4rem 0.2rem; font-size: 0.75rem; }
    .cal-event { padding: 0.25rem 0.4rem; }
    .more { font-size: 0.75rem; padding: 0.2rem 0; }
    .form-control,
    .form-select,
    .form-control-sm,
    .form-select-sm,
    input[type='date'],
    input[type='time'] { font-size: 1rem; }
    .btn-sm { min-height: 2.5rem; }
    .picker-day { padding: 0.5rem 0; font-size: 0.95rem; }
    .chip-remove { padding: 0 0.4rem; font-size: 1.2rem; }
    .selected-tool {
      grid-template-columns: minmax(0, 1fr) auto;
      row-gap: 0.35rem;
    }
    /* Reservations list: stack every field of a booking on its own row
       instead of squishing four columns across the screen, and rule one
       booking off from the next. */
    .table.reservations-table,
    .reservations-table tbody,
    .reservations-table tr,
    .reservations-table th,
    .reservations-table td {
      display: block;
      width: 100%;
    }
    .reservations-table td {
      border: 0;
      padding: 0.15rem 0.5rem;
      white-space: normal;
    }
    .reservations-table tr.reservation-row {
      padding: 0.45rem 0;
      border-bottom: 1px solid #ced4da;
    }
    .reservations-table tr.reservation-row > td:first-child {
      box-shadow: none;
      font-weight: 600;
    }
    .reservations-table tr.reservation-row {
      box-shadow: inset 4px 0 0 var(--row-area, transparent);
    }
    .reservations-table tr.reservation-row:last-child {
      border-bottom: 0;
    }
    .scrub-day { flex: 0 0 3.4rem; }
    .day-timeline { padding: 0.5rem; }
    .selected-tool-status { grid-column: 1 / -1; grid-row: 2; text-align: left; }
    .resource-sort { width: 100%; }
  }
</style>
