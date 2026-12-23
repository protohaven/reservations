<script>
  // Swatches that name the area each colour on the calendar/timeline stands
  // for, so the colour coding is readable at a glance.
  export let items = [];
  export let label = 'Area colours';
  // Called with the clicked area's name: the legend doubles as a shortcut for
  // the top-level area filter.
  export let onSelect = null;
  // Areas currently filtered on, so an active entry can read as pressed.
  export let selected = [];
</script>

{#if items.length}
  <ul class="area-legend" aria-label={label}>
    {#each items as item (item.area)}
      <li class="area-legend-item">
        <button
          type="button"
          class="area-legend-button"
          aria-pressed={selected.includes(item.area) ? 'true' : 'false'}
          title={`Filter by ${item.area}`}
          on:click={() => onSelect?.(item.area)}
        >
          <span class="area-legend-swatch" style={`background:${item.color}`} aria-hidden="true"></span>
          <span class="area-legend-name">{item.area}</span>
        </button>
      </li>
    {/each}
  </ul>
{/if}

<style>
  .area-legend {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.25rem 0.85rem;
    list-style: none;
    margin: 0;
    padding: 0;
    font-size: 0.72rem;
    color: #495057;
  }
  .area-legend-item { display: inline-flex; align-items: center; }
  .area-legend-button {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.1rem 0.3rem;
    border: 0;
    border-radius: 0.25rem;
    background: none;
    font: inherit;
    color: inherit;
    cursor: pointer;
  }
  .area-legend-button:hover { background: #eef8fc; }
  .area-legend-button:focus-visible {
    outline: 2px solid rgba(11, 92, 114, 0.45);
    outline-offset: 1px;
  }
  .area-legend-button[aria-pressed='true'] {
    background: #d8eef6;
    color: #0b5c72;
  }
  .area-legend-swatch {
    display: inline-block;
    width: 0.75rem;
    height: 0.75rem;
    border-radius: 0.2rem;
    flex: 0 0 auto;
    box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.12);
  }
  .area-legend-name { font-weight: 600; white-space: nowrap; }
</style>
