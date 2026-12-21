<script>
  export let limits = null;
  // Pending form hours are only meaningful while the reservation form is open;
  // pass null to show just the weekly usage summary.
  export let pendingHours = null;

  function fmtHours(value) {
    if (value === null || value === undefined || isNaN(Number(value))) return '—';
    const hours = Number(value);
    if (hours === 0) return '0h';
    return `${hours.toFixed(1)}h`;
  }
</script>

{#if limits}
  <div class="card bg-light border p-3 reservation-stats">
    <div class="d-flex justify-content-between">
      <span>Weekly limit</span>
      <strong>{fmtHours(limits.maxHoursPerWeek)}</strong>
    </div>
    <div class="d-flex justify-content-between">
      <span>Used this week</span>
      <strong>{fmtHours(limits.usedHoursThisWeek)}</strong>
    </div>
    <div class="d-flex justify-content-between">
      <span>Remaining</span>
      <strong>{fmtHours(limits.remainingHoursThisWeek)}</strong>
    </div>
    {#if pendingHours !== null}
      <div class="d-flex justify-content-between">
        <span>This reservation</span>
        <strong class:text-danger={limits.remainingHoursThisWeek !== null && pendingHours > limits.remainingHoursThisWeek}>{fmtHours(pendingHours)}</strong>
      </div>
    {/if}
  </div>
{/if}
