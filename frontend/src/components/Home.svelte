<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from '../lib/api';
  import type { Config, SessionRow } from '../lib/types';

  let { config, onopen }: { config: Config; onopen: (id: string) => void } = $props();
  let sessions = $state<SessionRow[]>([]);
  let scenario = $state('');
  let dial = $state('');
  let seed = $state('');
  let busy = $state(false);
  let error = $state('');

  onMount(() => {
    scenario = config.scenarios[0]?.id ?? '';
    api.sessions().then((s) => (sessions = s)).catch(() => {});
  });

  async function start() {
    busy = true;
    error = '';
    try {
      const r = await api.newSession(scenario, dial || null, config.debug && seed ? Number(seed) : null);
      onopen(r.session);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<section class="panel">
  <h2>New session</h2>
  <label>Adventure
    <select bind:value={scenario}>
      {#each config.scenarios as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
    </select>
  </label>
  <label>Crunch dial
    <select bind:value={dial}>
      <option value="">Adventure default</option>
      {#each config.dials as d (d.id)}<option value={d.id}>{d.name}</option>{/each}
    </select>
  </label>
  {#if config.debug}
    <label>Seed (debug) <input bind:value={seed} inputmode="numeric" size="10" /></label>
  {/if}
  <p class="muted">{config.scenarios.find((s) => s.id === scenario)?.overview}</p>
  <button class="primary" onclick={start} disabled={busy || !scenario}>Begin</button>
  {#if error}<p class="error">{error}</p>{/if}
</section>

{#if sessions.length}
  <section class="panel">
    <h2>Resume</h2>
    <ul>
      {#each sessions as s (s.id)}
        <li>
          <button onclick={() => onopen(s.id)}>{s.title}</button>
          <span class="muted">{s.dial} · {new Date(s.updated * 1000).toLocaleString()}</span>
        </li>
      {/each}
    </ul>
  </section>
{/if}

<style>
  section { margin-bottom: 1rem; }
  label { display: block; margin: 0.5rem 0; }
  label select, label input { margin-left: 0.5rem; }
  ul { list-style: none; padding: 0; margin: 0; }
  li { display: flex; gap: 0.75rem; align-items: center; margin: 0.35rem 0; }
  .error { color: var(--bad); }
</style>
