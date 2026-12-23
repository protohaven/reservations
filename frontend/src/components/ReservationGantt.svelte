<script>
  // Horizontal timeline ("Gantt") of reservations: one row per tool, a bar per
  // booking, and optional vertical anchors for a start/end time or for "now".
  // Shared by the reservation modal and the Reservations list.
  export let rows = [];
  export let bars = [];
  export let windowStart = 0;
  export let windowEnd = 0;
  // [{ id, kind: 'start' | 'end' | 'now', at, label }]
  export let anchors = [];
  // Shaded band for the reservation being created/edited: { start, end }.
  export let selection = null;
  // Row (or '*' for every row) to emphasise, e.g. when a list row is hovered.
  export let highlightRow = null;
  // Called with the hovered row id, '*' for a day-wide item (an anchor), or
  // null when nothing is hovered any more.
  export let onHover = null;
  export let ariaLabel = 'Reservation timeline';
  export let emptyMessage = 'No reservations';
  // 'large' is the day view's hero timeline: taller rows, wider bars and more
  // of them in view before the chart scrolls. 'compact' is the modal timeline.
  export let size = 'compact';

  const TIME_ZONE = 'America/New_York';
  const LOCALE = 'en-US';
  const MINUTE = 60000;
  const HOUR = 60 * MINUTE;
  // Rows beyond this many scroll inside the timeline so a busy day (or a
  // whole area of tools) never pushes the page around.
  const MAX_VISIBLE_ROWS = 5;
  const MAX_VISIBLE_ROWS_LARGE = 8;
  const TICK_STEPS = [
    15 * MINUTE,
    30 * MINUTE,
    HOUR,
    2 * HOUR,
    3 * HOUR,
    6 * HOUR,
    12 * HOUR,
    24 * HOUR
  ];

  let activeTooltip = null;
  // Width of the plotting area, measured so labels thin out on narrow screens
  // instead of piling on top of each other.
  let trackWidth = 0;

  function fmt(ms, options) {
    return new Intl.DateTimeFormat(LOCALE, { timeZone: TIME_ZONE, ...options }).format(new Date(ms));
  }

  function tickLabel(at, step, multiDay) {
    if (step >= 24 * HOUR) return fmt(at, { month: 'short', day: 'numeric' });
    if (step >= 12 * HOUR) return fmt(at, { month: 'short', day: 'numeric', hour: 'numeric' });
    // A window spanning several days would otherwise repeat the same hour with
    // nothing to tell the days apart.
    if (multiDay && step >= 6 * HOUR) return fmt(at, { weekday: 'short', hour: 'numeric' });
    if (step < HOUR) return fmt(at, { hour: 'numeric', minute: '2-digit' });
    return fmt(at, { hour: 'numeric' });
  }

  // Ticks are measured from the start of the window so a day's axis always
  // begins at opening time even when the step would not divide the epoch there
  // (a two hour step on a UTC-aligned grid lands on 11am in Eastern time).
  function buildTicks(start, end, width) {
    const span = Math.max(1, end - start);
    // Room for one label every 55px or so, capped at the eight that fit a wide
    // chart comfortably.
    const maxTicks = width ? Math.min(8, Math.max(2, Math.floor(width / 55))) : 8;
    const step =
      TICK_STEPS.find((candidate) => span / candidate <= Math.max(1, maxTicks - 1)) || 24 * HOUR;
    const multiDay = span > 24 * HOUR;
    const count = Math.floor(span / step + 1e-6);
    const ticks = [];
    for (let i = 0; i <= count; i += 1) {
      const at = start + i * step;
      ticks.push({ at, left: ((at - start) / span) * 100, label: tickLabel(at, step, multiDay) });
    }
    return ticks;
  }

  // Takes its inputs as arguments so Svelte tracks them in the reactive
  // assignment rather than only on first render.
  function buildGeometry(rowList, barList, start, end, anchorList, band, width) {
    const span = Math.max(1, end - start);
    const pct = (ms) => Math.min(100, Math.max(0, ((ms - start) / span) * 100));
    const byRow = new Map((rowList || []).map((row) => [row.id, []]));
    for (const bar of barList || []) {
      const list = byRow.get(bar.rowId);
      if (!list) continue;
      const from = Math.max(bar.start, start);
      const to = Math.min(bar.end, end);
      if (to <= from) continue;
      const left = pct(from);
      list.push({ ...bar, left, width: Math.max(pct(to) - left, 0.6) });
    }
    const bandFrom = band ? Math.max(band.start, start) : 0;
    const bandTo = band ? Math.min(band.end, end) : 0;
    return {
      rows: (rowList || []).map((row) => ({
        ...row,
        bars: (byRow.get(row.id) || []).sort((a, b) => a.start - b.start)
      })),
      ticks: buildTicks(start, end, width),
      anchors: (anchorList || [])
        .filter((anchor) => anchor.at >= start && anchor.at <= end)
        .map((anchor) => {
          const left = pct(anchor.at);
          return {
            ...anchor,
            left,
            // A label that hangs off the line would spill past the chart when
            // the anchor sits on the opening or closing edge of the window.
            labelInside: left < 18 ? 'right' : left > 82 ? 'left' : null
          };
        }),
      selection:
        band && bandTo > bandFrom
          ? { left: pct(bandFrom), width: Math.max(pct(bandTo) - pct(bandFrom), 0.6) }
          : null
    };
  }

  $: geometry = buildGeometry(rows, bars, windowStart, windowEnd, anchors, selection, trackWidth);
  $: large = size === 'large';
  $: maxVisibleRows = large ? MAX_VISIBLE_ROWS_LARGE : MAX_VISIBLE_ROWS;

  function hover(rowId) {
    if (typeof onHover === 'function') onHover(rowId);
  }

  function barLabel(bar) {
    return [bar.title, bar.detail, bar.conflict ? 'Conflicts with this reservation' : null]
      .filter(Boolean)
      .join(' — ');
  }
</script>

<div
  class="gantt"
  class:large
  class:scrolls={geometry.rows.length > maxVisibleRows}
  style={`--max-rows:${maxVisibleRows}`}
  role="group"
  aria-label={ariaLabel}
>
  {#if geometry.rows.length}
    <div class="gantt-axis" aria-hidden="true">
      <span class="gantt-label gantt-label-spacer"></span>
      <div class="gantt-track" bind:clientWidth={trackWidth}>
        {#each geometry.ticks as tick (`${tick.at}`)}
          <span class="gantt-tick" style={`left:${tick.left}%`}>{tick.label}</span>
        {/each}
      </div>
    </div>
  {/if}
  <div class="gantt-body">
    <div class="gantt-labels">
      {#each geometry.rows as row (row.id)}
        <button
          type="button"
          class="gantt-label gantt-row-label"
          class:highlight={highlightRow === row.id || highlightRow === '*'}
          title={row.label}
          on:mouseenter={() => hover(row.id)}
          on:mouseleave={() => hover(null)}
          on:focus={() => hover(row.id)}
          on:blur={() => hover(null)}
        >{row.label}</button>
      {/each}
    </div>
    <div class="gantt-tracks">
      {#each geometry.rows as row (row.id)}
        <div
          class="gantt-row"
          class:highlight={highlightRow === row.id || highlightRow === '*'}
          data-gantt-row={row.id}
        >
          <div class="gantt-track">
            {#each geometry.ticks as tick (`${tick.at}`)}
              <span class="gantt-gridline" style={`left:${tick.left}%`} aria-hidden="true"></span>
            {/each}
            {#each row.bars as bar (`${bar.id}`)}
              <button
                type="button"
                class="gantt-bar"
                class:conflict={bar.conflict}
                class:mine={bar.mine}
                class:other={bar.mine === false}
                style={`left:${bar.left}%; width:${bar.width}%${bar.color ? `; background:${bar.color}` : ''}`}
                aria-label={barLabel(bar)}
                data-gantt-bar={bar.id}
                data-gantt-tool={bar.rowId}
                on:mouseenter={() => {
                  activeTooltip = bar.id;
                  hover(bar.rowId);
                }}
                on:mouseleave={() => {
                  activeTooltip = null;
                  hover(null);
                }}
                on:focus={() => {
                  activeTooltip = bar.id;
                  hover(bar.rowId);
                }}
                on:blur={() => {
                  activeTooltip = null;
                  hover(null);
                }}
              >
                <span class="gantt-tooltip" class:show={activeTooltip === bar.id} role="tooltip">
                  <strong class="gantt-tooltip-title">{bar.title}</strong>
                  {#if bar.detail}<span class="gantt-tooltip-detail">{bar.detail}</span>{/if}
                  {#if bar.conflict}<span class="gantt-tooltip-conflict">Conflict</span>{/if}
                </span>
              </button>
            {/each}
          </div>
        </div>
      {/each}
      <div class="gantt-overlay">
        {#if geometry.selection}
          <span
            class="gantt-selection"
            style={`left:${geometry.selection.left}%; width:${geometry.selection.width}%`}
            aria-hidden="true"
          ></span>
        {/if}
        {#each geometry.anchors as anchor (anchor.id)}
          <button
            type="button"
            class="gantt-anchor gantt-anchor-{anchor.kind}"
            class:label-right={anchor.labelInside === 'right'}
            class:label-left={anchor.labelInside === 'left'}
            style={`left:${anchor.left}%`}
            data-gantt-anchor={anchor.kind}
            aria-label={anchor.label || anchor.kind}
            title={anchor.label || anchor.kind}
            on:mouseenter={() => hover('*')}
            on:mouseleave={() => hover(null)}
            on:focus={() => hover('*')}
            on:blur={() => hover(null)}
          >
            {#if anchor.label}<span class="gantt-anchor-label">{anchor.label}</span>{/if}
          </button>
        {/each}
      </div>
    </div>
  </div>
  {#if !geometry.rows.length}
    <p class="text-muted small mb-0">{emptyMessage}</p>
  {/if}
</div>

<style>
  .gantt {
    --row-height: 1.25rem;
    --bar-height: 0.75rem;
    --label-width: 8.5rem;
    --axis-height: 1rem;
    --tick-size: 0.65rem;
    font-size: 0.72rem;
    color: #495057;
  }
  .gantt.large {
    --bar-radius: 0.35rem;
    --row-height: 2.1rem;
    --bar-height: 1.35rem;
    --label-width: 10.5rem;
    --axis-height: 1.4rem;
    --tick-size: 0.78rem;
    font-size: 0.85rem;
  }
  .gantt-axis,
  .gantt-body { display: flex; align-items: stretch; }
  .gantt-label {
    flex: 0 0 var(--label-width);
    width: var(--label-width);
    padding-right: 0.5rem;
  }
  .gantt-axis { height: var(--axis-height); }
  .gantt.scrolls .gantt-body {
    max-height: calc(var(--row-height) * var(--max-rows) + 6px);
    overflow-y: auto;
    overflow-x: hidden;
  }
  .gantt-axis .gantt-track { border-bottom: 1px solid #dee2e6; }
  .gantt-tick {
    position: absolute;
    bottom: 0.1rem;
    transform: translateX(-50%);
    white-space: nowrap;
    font-size: var(--tick-size);
    line-height: 1;
    color: #6c757d;
  }
  /* The first and last ticks sit on the window edges, so keep their labels
     inside the chart instead of centring them on the edge. */
  .gantt-tick:first-child { transform: none; }
  .gantt-tick:last-child { transform: translateX(-100%); }
  .gantt-labels { display: flex; flex-direction: column; }
  .gantt-row-label {
    /* The label column stacks vertically, so the shared flex-basis (a width in
       the axis row) must not become a height here. */
    flex: 0 0 auto;
    border: 0;
    background: none;
    font: inherit;
    color: inherit;
    text-align: left;
    cursor: default;
    height: var(--row-height);
    line-height: var(--row-height);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 600;
  }
  .gantt-row-label.highlight { color: #0b5c72; }
  .gantt-track { position: relative; flex: 1 1 auto; min-width: 0; }
  .gantt-tracks { position: relative; flex: 1 1 auto; min-width: 0; }
  /* Each row is its own containing block, so its track (and the bars on it)
     can only ever land beside that row's label. */
  .gantt-row { position: relative; height: var(--row-height); }
  .gantt-row .gantt-track { position: absolute; inset: 0; }
  .gantt-row.highlight { background: #eef8fc; }
  .gantt-gridline {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 0;
    border-left: 1px solid #f1f3f5;
  }
  .gantt-bar {
    position: absolute;
    border: 0;
    padding: 0;
    font: inherit;
    top: 50%;
    transform: translateY(-50%);
    height: var(--bar-height);
    min-width: 2px;
    border-radius: var(--bar-radius, 0.25rem);
    background: #68c8e1;
    cursor: default;
  }
  .gantt-bar:hover,
  .gantt-bar:focus-visible { z-index: 3; box-shadow: 0 0 0 2px rgba(11, 92, 114, 0.45); }
  .gantt-bar.mine { box-shadow: inset 3px 0 0 rgba(255, 255, 255, 0.75); }
  /* Other members' bars arrive already desaturated from the area colour, so
     they need no extra filter here; only a softer edge keeps them behind. */
  .gantt-bar.other { opacity: 0.92; }
  .gantt-bar.conflict {
    background-image: repeating-linear-gradient(
      45deg,
      rgba(255, 255, 255, 0.4) 0,
      rgba(255, 255, 255, 0.4) 4px,
      transparent 4px,
      transparent 8px
    );
    outline: 2px solid #dc3545;
    outline-offset: 1px;
  }
  .gantt-tooltip {
    display: none;
    position: absolute;
    bottom: calc(100% + 5px);
    left: 50%;
    transform: translateX(-50%);
    flex-direction: column;
    gap: 0.05rem;
    padding: 0.2rem 0.45rem;
    border-radius: 0.25rem;
    background: #212529;
    color: #fff;
    white-space: nowrap;
    font-size: 0.7rem;
    z-index: 6;
    pointer-events: auto;
  }
  .gantt-tooltip.show { display: flex; }
  /* In a scrolling timeline the first row's tooltip opens downwards so the
     scroll viewport cannot clip it. */
  .gantt.scrolls .gantt-row:first-child .gantt-tooltip {
    bottom: auto;
    top: calc(100% + 0.3rem);
  }
  .gantt.large .gantt-tooltip { font-size: 0.8rem; padding: 0.3rem 0.55rem; }
  /* On a phone the label column would swallow half the chart, so the day view
     gives the tools a narrower column and keeps the time for the bars. */
  @media (max-width: 576px) {
    .gantt.large {
      --label-width: 7rem;
      --tick-size: 0.7rem;
    }
  }
  .gantt.large .gantt-gridline { border-left-color: #e9ecef; }
  .gantt-tooltip-title { font-weight: 600; }
  .gantt-tooltip-detail { color: #dee2e6; font-weight: 400; }
  .gantt-tooltip-conflict { color: #ffb3ba; font-weight: 600; }
  .gantt-overlay {
    position: absolute;
    inset: 0;
    pointer-events: none;
  }
  .gantt-selection {
    position: absolute;
    top: 0;
    bottom: 0;
    background: rgba(104, 200, 225, 0.16);
    border-left: 1px dashed rgba(11, 92, 114, 0.55);
    border-right: 1px dashed rgba(11, 92, 114, 0.55);
  }
  .gantt-anchor {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 0;
    padding: 0;
    background: none;
    border: 0;
    border-left: 2px solid #0b5c72;
    pointer-events: auto;
    cursor: default;
  }
  .gantt-anchor-end { border-left-style: dashed; border-left-color: #495057; }
  .gantt-anchor-now {
    border-left-color: #dc3545;
    box-shadow: 0 0 0 1px rgba(220, 53, 69, 0.15);
  }
  .gantt-anchor-label {
    position: absolute;
    top: 0;
    padding: 0 0.25rem;
    border-radius: 0.2rem;
    background: rgba(255, 255, 255, 0.9);
    color: #0b5c72;
    font-size: 0.62rem;
    font-weight: 700;
    line-height: 1.1rem;
    white-space: nowrap;
    /* The label hangs over the bars beside the anchor, so let the mouse reach
       whatever is underneath it instead of swallowing the hover. */
    pointer-events: none;
  }
  .gantt-anchor-start .gantt-anchor-label { right: 0.15rem; }
  .gantt-anchor-end .gantt-anchor-label { left: 0.15rem; color: #495057; }
  .gantt-anchor-now .gantt-anchor-label {
    left: 0.15rem;
    color: #b02a37;
  }
  .gantt-anchor.label-right .gantt-anchor-label { left: 0.15rem; right: auto; }
  .gantt-anchor.label-left .gantt-anchor-label { right: 0.15rem; left: auto; }
</style>
