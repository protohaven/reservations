<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  let loading = true;
  let config = null;
  let me = null;
  let admin = false;
  let tab = 'calendar';
  let error = '';
  let message = '';
  let submitting = false;

  let resources = [];
  let areas = [];
  let reservations = [];
  let allReservations = false;

  let viewYear = new Date().getFullYear();
  let viewMonth = new Date().getMonth();

  let form = defaultForm();
  let devLogin = { email: '', name: '', roles: 'Admin' };

  function defaultForm() {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    return {
      area: '',
      resourceIds: [],
      date: isoDate(d),
      start: '10:00',
      end: '12:00',
      title: '',
      description: ''
    };
  }

  function isoDate(date) {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function fmtDate(value) {
    if (!value) return '';
    const d = new Date(value);
    if (isNaN(d)) return value;
    return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  }

  function fmtTime(value) {
    if (!value) return '';
    const d = new Date(value);
    if (isNaN(d)) return value;
    return d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  }

  function fmtDateTime(value) {
    return `${fmtDate(value)} ${fmtTime(value)}`;
  }

  function monthLabel() {
    return new Date(viewYear, viewMonth, 1).toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
  }

  function monthStart() {
    return new Date(viewYear, viewMonth, 1);
  }

  function monthEnd() {
    return new Date(viewYear, viewMonth + 1, 0, 23, 59, 59);
  }

  function buildCalendar(year, month, reservations) {
    const first = new Date(year, month, 1);
    const start = new Date(first);
    start.setDate(first.getDate() - first.getDay());
    const byDay = {};
    for (const r of reservations) {
      if (!r.startDate) continue;
      const key = isoDate(new Date(r.startDate));
      (byDay[key] ||= []).push(r);
    }
    const cells = [];
    for (let i = 0; i < 42; i++) {
      const d = new Date(start);
      d.setDate(start.getDate() + i);
      const key = isoDate(d);
      cells.push({
        date: d,
        key,
        inMonth: d.getMonth() === month,
        today: key === isoDate(new Date()),
        reservations: byDay[key] || []
      });
    }
    return cells;
  }

  $: calendarCells = buildCalendar(viewYear, viewMonth, reservations);
  $: selectedArea = areas.find((a) => a.name === form.area) || null;
  $: selectableResources = resources.filter((r) => !form.area || r.area === form.area);
  $: selectedResourceIds = (form.resourceIds || []).map(String);
  $: selectedResources = resources.filter((r) => selectedResourceIds.includes(String(r.resourceId)));

  async function loadMe() {
    try {
      config = await api.get('/api/config');
      if (!config.loggedIn) {
        me = null;
        admin = false;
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
    await Promise.all([loadResources(), loadAreas(), loadReservations()]);
  }

  async function loadResources() {
    const data = await api.get('/api/resources');
    resources = data.resources || [];
  }

  async function loadAreas() {
    const data = await api.get('/api/areas');
    areas = data.areas || [];
  }

  async function loadReservations() {
    const params = new URLSearchParams();
    params.set('mine', allReservations ? '0' : '1');
    params.set('start', `${isoDate(monthStart())}T00:00:00`);
    params.set('end', `${isoDate(monthEnd())}T23:59:59`);
    const data = await api.get(`/api/reservations?${params.toString()}`);
    reservations = data.reservations || [];
  }

  function login() {
    window.location.href = '/auth/login';
  }

  async function devLoginSubmit() {
    error = '';
    message = '';
    try {
      await api.post('/auth/dev-login', devLogin);
      await loadMe();
      message = 'Signed in';
    } catch (e) {
      error = e.message;
    }
  }

  async function logout() {
    await api.post('/auth/logout', {});
    window.location.href = '/';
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

  function selectDate(key) {
    form.date = key;
    tab = 'new';
  }

  async function submitReservation() {
    error = '';
    message = '';
    if (!form.date || !form.start || !form.end) {
      error = 'Date and times are required';
      return;
    }
    const startDateTime = `${form.date}T${form.start}:00`;
    const endDateTime = `${form.date}T${form.end}:00`;
    if (endDateTime <= startDateTime) {
      error = 'End time must be after start time';
      return;
    }
    if (!form.area && (!form.resourceIds || form.resourceIds.length === 0)) {
      error = 'Select an area or at least one tool';
      return;
    }
    submitting = true;
    try {
      const payload = {
        title: form.title || 'Reservation',
        description: form.description,
        startDateTime,
        endDateTime
      };
      if (form.area) {
        payload.area = form.area;
      } else {
        payload.resourceIds = (form.resourceIds || []).map(Number);
      }
      const data = await api.post('/api/reservations', payload);
      message = `Reservation created (${data.reservations.length} resource(s))`;
      form = defaultForm();
      await loadReservations();
    } catch (e) {
      error = e.message;
    } finally {
      submitting = false;
    }
  }

  async function cancelReservation(ref) {
    if (!window.confirm('Cancel this reservation?')) return;
    error = '';
    message = '';
    try {
      await api.delete(`/api/reservations/${ref}`);
      message = 'Reservation cancelled';
      await loadReservations();
    } catch (e) {
      error = e.message;
    }
  }

  async function toggleResource(resource) {
    try {
      const available = Number(resource.statusId) !== 1;
      await api.post(`/api/admin/resources/${resource.resourceId}/status`, { available });
      await loadResources();
      message = `${resource.name} is now ${available ? 'available' : 'unavailable'}`;
    } catch (e) {
      error = e.message;
    }
  }

  onMount(loadMe);
</script>

<svelte:head>
  <title>{config?.appName || 'Protohaven Reservations'}</title>
</svelte:head>

<div class="toast-container position-fixed top-0 end-0 p-3" style="z-index: 1080;">
  {#if message}
    <div class="toast show align-items-center text-bg-success border-0" role="alert" aria-live="assertive" aria-atomic="true">
      <div class="d-flex">
        <div class="toast-body">{message}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" aria-label="Close" on:click={() => message = ''}></button>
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
        <button class="btn btn-primary" on:click={login}>Sign in with OIDC</button>
      {/if}
    </div>
  </div>
{:else}
  <div class="container py-4">
    <header class="d-flex justify-content-between align-items-start mb-4">
      <div>
        <h1 class="h2 text-primary mb-1">{config?.appName || 'Reservations'}</h1>
        <p class="text-muted mb-0">Signed in as {me.email} {admin ? '• Admin' : ''}</p>
      </div>
      <button class="btn btn-outline-secondary" on:click={logout}>Sign out</button>
    </header>

    <ul class="nav nav-tabs mb-4">
      <li class="nav-item"><button class="nav-link" class:active={tab === 'calendar'} on:click={() => tab = 'calendar'}>Calendar</button></li>
      <li class="nav-item"><button class="nav-link" class:active={tab === 'list'} on:click={() => tab = 'list'}>Reservations</button></li>
      <li class="nav-item"><button class="nav-link" class:active={tab === 'new'} on:click={() => tab = 'new'}>New reservation</button></li>
      {#if admin}
        <li class="nav-item"><button class="nav-link" class:active={tab === 'admin'} on:click={() => tab = 'admin'}>Resources</button></li>
      {/if}
    </ul>

    {#if tab === 'calendar'}
      <section class="card shadow-sm p-3">
        <div class="d-flex justify-content-between align-items-center mb-3">
          <button class="btn btn-outline-secondary" on:click={() => changeMonth(-1)}>‹ Previous</button>
          <h2 class="h4 mb-0">{monthLabel()}</h2>
          <button class="btn btn-outline-secondary" on:click={() => changeMonth(1)}>Next ›</button>
        </div>
        <div class="calendar-grid day-head">
          {#each ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'] as d}
            <div class="day-name">{d}</div>
          {/each}
        </div>
        <div class="calendar-grid">
          {#each calendarCells as cell}
            <div class="day-cell" class:outside={!cell.inMonth} class:today={cell.today} role="button" tabindex="0" on:click={() => selectDate(cell.key)} on:keydown={(e) => e.key === 'Enter' && selectDate(cell.key)}>
              <div class="day-number">{cell.date.getDate()}</div>
              <div class="day-reservations">
                {#each cell.reservations.slice(0, 3) as r}
                  <div class="cal-event" style={`background:${r.resource?.color || '#68c8e1'}`} title={r.title}>
                    {fmtTime(r.startDate)} {r.title}
                  </div>
                {/each}
                {#if cell.reservations.length > 3}
                  <div class="more">+{cell.reservations.length - 3} more</div>
                {/if}
              </div>
            </div>
          {/each}
        </div>
        {#if admin}
          <div class="form-check mt-3">
            <input class="form-check-input" type="checkbox" id="show-all" bind:checked={allReservations} on:change={loadReservations} />
            <label class="form-check-label" for="show-all">Show all reservations</label>
          </div>
        {/if}
      </section>
    {:else if tab === 'list'}
      <section class="card shadow-sm p-3">
        <div class="d-flex justify-content-between align-items-center mb-3">
          <h2 class="h4 mb-0">Reservations</h2>
          {#if admin}
            <div class="form-check">
              <input class="form-check-input" type="checkbox" id="show-all-list" bind:checked={allReservations} on:change={loadReservations} />
              <label class="form-check-label" for="show-all-list">Show all reservations</label>
            </div>
          {/if}
        </div>
        {#if reservations.length === 0}
          <p class="text-muted">No reservations in this month.</p>
        {:else}
          <div class="table-responsive">
            <table class="table table-hover align-middle">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Resource</th>
                  <th>Area</th>
                  <th>Title</th>
                  {#if admin}<th>User</th>{/if}
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {#each reservations as r}
                  <tr>
                    <td>{fmtDateTime(r.startDate)}</td>
                    <td>{r.resource?.name || r.resourceId}</td>
                    <td>{r.resource?.area || ''}</td>
                    <td>{r.title}</td>
                    {#if admin}<td>{r.user?.email || r.userId}</td>{/if}
                    <td class="text-end"><button class="btn btn-sm btn-outline-danger" on:click={() => cancelReservation(r.referenceNumber)}>Cancel</button></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </section>
    {:else if tab === 'new'}
      <section class="card shadow-sm p-3 mx-auto" style="max-width: 640px;">
        <h2 class="h4">New reservation</h2>
        <div class="vstack gap-3">
          <div>
            <label class="form-label" for="form-area">Area <span class="text-danger" aria-hidden="true">*</span></label>
            <select id="form-area" class="form-select" bind:value={form.area} on:change={() => form.resourceIds = []}>
              <option value="">Select area...</option>
              {#each areas as a}
                <option value={a.name}>{a.name}</option>
              {/each}
            </select>
            {#if selectedArea}
              <p class="text-muted mt-2 mb-0">This will create reservations for {selectedArea.resources.length} tool(s): {selectedArea.resources.map(r => r.name).join(', ')}</p>
              {#if selectedArea.resources.some((r) => r.imageUrl)}
                <div class="d-flex flex-wrap gap-2 mt-2">
                  {#each selectedArea.resources.filter((r) => r.imageUrl) as r}
                    <figure class="card p-2 mb-0" style="width: 110px;">
                      <img class="card-img-top rounded" style="height: 74px; object-fit: cover;" src={r.imageUrl} alt={r.name} />
                      <figcaption class="small text-muted">{r.name}</figcaption>
                    </figure>
                  {/each}
                </div>
              {/if}
            {/if}
          </div>
          <div>
            <label class="form-label" for="form-tool">Tools <span class="text-danger" aria-hidden="true">*</span></label>
            <select id="form-tool" class="form-select" multiple size="8" bind:value={form.resourceIds} on:change={() => form.area = ''}>
              {#each selectableResources as r}
                <option value={r.resourceId}>{r.name}</option>
              {/each}
            </select>
            <div class="form-text">Ctrl/Cmd+click to select multiple tools.</div>
            {#if selectedResources.length}
              <p class="text-muted mt-2 mb-0">{selectedResources.length} tool(s) selected: {selectedResources.map(r => r.name).join(', ')}</p>
              {#if selectedResources.some((r) => r.imageUrl)}
                <div class="d-flex flex-wrap gap-2 mt-2">
                  {#each selectedResources.filter((r) => r.imageUrl) as r}
                    <figure class="card p-2 mb-0" style="width: 110px;">
                      <img class="card-img-top rounded" style="height: 74px; object-fit: cover;" src={r.imageUrl} alt={r.name} />
                      <figcaption class="small text-muted">{r.name}</figcaption>
                    </figure>
                  {/each}
                </div>
              {/if}
            {/if}
          </div>
          <div>
            <label class="form-label" for="form-date">Date <span class="text-danger" aria-hidden="true">*</span></label>
            <input id="form-date" class="form-control" type="date" bind:value={form.date} />
          </div>
          <div class="row g-3">
            <div class="col">
              <label class="form-label" for="form-start">Start <span class="text-danger" aria-hidden="true">*</span></label>
              <input id="form-start" class="form-control" type="time" bind:value={form.start} />
            </div>
            <div class="col">
              <label class="form-label" for="form-end">End <span class="text-danger" aria-hidden="true">*</span></label>
              <input id="form-end" class="form-control" type="time" bind:value={form.end} />
            </div>
          </div>
          <div>
            <label class="form-label" for="form-title">Title</label>
            <input id="form-title" class="form-control" type="text" bind:value={form.title} placeholder="What are you making?" />
          </div>
          <div>
            <label class="form-label" for="form-description">Description</label>
            <textarea id="form-description" class="form-control" bind:value={form.description} rows="3" placeholder="Optional notes"></textarea>
          </div>
          <button class="btn btn-primary" disabled={submitting} on:click={submitReservation}>
            {submitting ? 'Creating...' : 'Create reservation'}
          </button>
        </div>
      </section>
    {:else if tab === 'admin' && admin}
      <section class="card shadow-sm p-3">
        <div class="d-flex justify-content-between align-items-center mb-3">
          <h2 class="h4 mb-0">Resources</h2>
          <span class="text-muted">{resources.length} resource(s)</span>
        </div>
        <div class="table-responsive">
          <table class="table table-hover align-middle">
            <thead>
              <tr>
                <th>Name</th>
                <th>Area</th>
                <th>Tool code</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {#each resources as r}
                <tr>
                  <td>{r.name}</td>
                  <td>{r.area || ''}</td>
                  <td>{r.toolCode || ''}</td>
                  <td><span class="badge" class:bg-success={Number(r.statusId) === 1} class:bg-secondary={Number(r.statusId) !== 1}>{Number(r.statusId) === 1 ? 'Available' : 'Unavailable'}</span></td>
                  <td class="text-end">
                    <button class="btn btn-sm btn-outline-secondary" on:click={() => toggleResource(r)}>
                      {Number(r.statusId) === 1 ? 'Mark unavailable' : 'Mark available'}
                    </button>
                  </td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      </section>
    {/if}
  </div>
{/if}

<style>
  .calendar-grid {
    display: grid;
    grid-template-columns: repeat(7, 1fr);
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
  .more { font-size: 0.7rem; color: #6c757d; }
</style>
