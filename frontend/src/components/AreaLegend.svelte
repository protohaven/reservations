<script>
  // Swatches that name the area each colour on the calendar/timeline stands
  // for, so the colour coding is readable at a glance.
  export let items = [];
  export let label = 'Area colours';
</script>

{#if items.length}
  <ul class="area-legend" aria-label={label}>
    {#each items as item (item.area)}
      <li class="area-legend-item">
        <span class="area-legend-swatch" style={`background:${item.color}`} aria-hidden="true"></span>
        <span class="area-legend-name">{item.area}</span>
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
  .area-legend-item { display: inline-flex; align-items: center; gap: 0.35rem; }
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
