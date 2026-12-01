<script lang="ts">
  import type { SheetView } from '../lib/types';

  let { sheet }: { sheet: SheetView } = $props();
</script>

<aside class="panel">
  <h2>{sheet.name || 'Unnamed'}</h2>
  {#if sheet.stats.length}
    <h3>Stats</h3>
    <dl>{#each sheet.stats as s (s.id)}<dt>{s.name}</dt><dd>{s.value}</dd>{/each}</dl>
  {/if}
  {#if sheet.saves.length}
    <h3>Saves</h3>
    <dl>{#each sheet.saves as s (s.id)}<dt>{s.name}</dt><dd>{s.value}</dd>{/each}</dl>
  {/if}
  {#if sheet.resources.length}
    <h3>Condition</h3>
    <dl>
      {#each sheet.resources as r (r.id)}<dt>{r.name}</dt><dd>{r.value}{r.max !== null ? ` / ${r.max}` : ''}</dd>{/each}
    </dl>
  {/if}
  {#if sheet.conditions.length}
    <h3>Afflictions</h3>
    <ul>{#each sheet.conditions as c (c.id)}<li class="bad">{c.text}</li>{/each}</ul>
  {/if}
  {#if sheet.skills.length}
    <h3>Skills</h3>
    <p>{sheet.skills.join(', ')}</p>
  {/if}
  {#if sheet.items.length}
    <h3>Gear</h3>
    <ul>{#each sheet.items as item, i (i)}<li>{item}</li>{/each}</ul>
  {/if}
  {#each Object.entries(sheet.fields) as [k, v] (k)}<p><span class="muted">{k}:</span> {v}</p>{/each}
</aside>

<style>
  dl { display: grid; grid-template-columns: 1fr auto; margin: 0 0 0.75rem; gap: 0.1rem 1rem; }
  dt { color: var(--muted); }
  dd { margin: 0; text-align: right; }
  ul { padding-left: 1.2rem; margin: 0 0 0.75rem; }
  .bad { color: var(--bad); }
</style>
