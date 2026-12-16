<script>
  import { onMount } from 'svelte';
  import { api } from './lib/api.js';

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
      mode: 'tool',
      area: '',
      resourceId: '',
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
  $: selectedResource = resources.find((r) => String(r.resourceId) === String(form.resourceId)) || null;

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
    if (form.mode === 'tool' && !form.resourceId) {
      error = 'Select a tool';
      return;
    }
    if (form.mode === 'area' && !form.area) {
      error = 'Select an area';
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
      if (form.mode === 'area') {
        payload.area = form.area;
      } else {
        payload.resourceId = Number(form.resourceId);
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

{#if loading}
  <div class="shell">
    <p class="muted">Loading reservations...</p>
  </div>
{:else if !me}
  <div class="login-wrap">
    <div class="login-card">
      <h1>{config?.appName || 'Protohaven Reservations'}</h1>
      <p class="muted">Sign in to reserve tools and areas.</p>
      {#if config?.devMode}
        <div class="dev-login">
          <label>Email
            <input type="email" bind:value={devLogin.email} placeholder="member@example.org" />
          </label>
          <label>Name
            <input type="text" bind:value={devLogin.name} placeholder="Ada Lovelace" />
          </label>
          <label>Roles (comma separated)
            <input type="text" bind:value={devLogin.roles} placeholder="Admin" />
          </label>
          <button class="primary" on:click={devLoginSubmit}>Dev sign in</button>
        </div>
      {:else}
        <button class="primary" on:click={login}>Sign in with OIDC</button>
      {/if}
      {#if error}<p class="error">{error}</p>{/if}
    </div>
  </div>
{:else}
  <div class="shell">
    <header>
      <div>
        <h1>{config?.appName || 'Reservations'}</h1>
        <p class="muted">Signed in as {me.email} {admin ? '• Admin' : ''}</p>
      </div>
      <div class="header-actions">
        <button class="ghost" on:click={logout}>Sign out</button>
      </div>
    </header>

    {#if error}<div class="banner error">{error}</div>{/if}
    {#if message}<div class="banner success">{message}</div>{/if}

    <nav class="tabs">
      <button class:active={tab === 'calendar'} on:click={() => tab = 'calendar'}>Calendar</button>
      <button class:active={tab === 'list'} on:click={() => tab = 'list'}>Reservations</button>
      <button class:active={tab === 'new'} on:click={() => tab = 'new'}>New reservation</button>
      {#if admin}
        <button class:active={tab === 'admin'} on:click={() => tab = 'admin'}>Resources</button>
      {/if}
    </nav>

    {#if tab === 'calendar'}
      <section class="card">
        <div class="calendar-toolbar">
          <button class="ghost" on:click={() => changeMonth(-1)}>‹ Previous</button>
          <h2>{monthLabel()}</h2>
          <button class="ghost" on:click={() => changeMonth(1)}>Next ›</button>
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
                  <div class="cal-event" style={`background:${r.resource?.color || '#3b82f6'}`} title={r.title}>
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
          <label class="inline-check">
            <input type="checkbox" bind:checked={allReservations} on:change={loadReservations} />
            Show all reservations
          </label>
        {/if}
      </section>
    {:else if tab === 'list'}
      <section class="card">
        <div class="section-head">
          <h2>Reservations</h2>
          {#if admin}
            <label class="inline-check">
              <input type="checkbox" bind:checked={allReservations} on:change={loadReservations} />
              Show all reservations
            </label>
          {/if}
        </div>
        {#if reservations.length === 0}
          <p class="muted">No reservations in this month.</p>
        {:else}
          <div class="table-wrap">
            <table>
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
                    <td><button class="danger small" on:click={() => cancelReservation(r.referenceNumber)}>Cancel</button></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </section>
    {:else if tab === 'new'}
      <section class="card narrow">
        <h2>New reservation</h2>
        <div class="form-grid">
          <label>Reserve by
            <select bind:value={form.mode}>
              <option value="tool">Tool</option>
              <option value="area">Area (all tools)</option>
            </select>
          </label>
          {#if form.mode === 'area'}
            <label>Area
              <select bind:value={form.area}>
                <option value="">Select area...</option>
                {#each areas as a}
                  <option value={a.name}>{a.name}</option>
                {/each}
              </select>
            </label>
            {#if selectedArea}
              <p class="muted">This will create reservations for {selectedArea.resources.length} tool(s): {selectedArea.resources.map(r => r.name).join(', ')}</p>
              {#if selectedArea.resources.some((r) => r.imageUrl)}
                <div class="thumb-strip">
                  {#each selectedArea.resources.filter((r) => r.imageUrl) as r}
                    <figure class="tool-thumb small">
                      <img src={r.imageUrl} alt={r.name} />
                      <figcaption>{r.name}</figcaption>
                    </figure>
                  {/each}
                </div>
              {/if}
            {/if}
          {:else}
            <label>Tool
              <select bind:value={form.resourceId}>
                <option value="">Select tool...</option>
                {#each resources as r}
                  <option value={r.resourceId}>{r.name}</option>
                {/each}
              </select>
            </label>
            {#if selectedResource?.imageUrl}
              <div class="tool-thumb">
                <img src={selectedResource.imageUrl} alt={selectedResource.name} />
                <div>
                  <strong>{selectedResource.name}</strong>
                  <p class="muted">{selectedResource.area || ''}</p>
                </div>
              </div>
            {/if}
          {/if}
          <label>Date
            <input type="date" bind:value={form.date} />
          </label>
          <div class="two-col">
            <label>Start
              <input type="time" bind:value={form.start} />
            </label>
            <label>End
              <input type="time" bind:value={form.end} />
            </label>
          </div>
          <label>Title
            <input type="text" bind:value={form.title} placeholder="What are you making?" />
          </label>
          <label>Description
            <textarea bind:value={form.description} rows="3" placeholder="Optional notes"></textarea>
          </label>
          <button class="primary" disabled={submitting} on:click={submitReservation}>
            {submitting ? 'Creating...' : 'Create reservation'}
          </button>
        </div>
      </section>
    {:else if tab === 'admin' && admin}
      <section class="card">
        <div class="section-head">
          <h2>Resources</h2>
          <span class="muted">{resources.length} resource(s)</span>
        </div>
        <div class="table-wrap">
          <table>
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
                  <td><span class:available={Number(r.statusId) === 1}>{Number(r.statusId) === 1 ? 'Available' : 'Unavailable'}</span></td>
                  <td>
                    <button class="small" on:click={() => toggleResource(r)}>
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
