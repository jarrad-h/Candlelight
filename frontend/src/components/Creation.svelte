<script lang="ts">
  import { api } from '../lib/api';
  import type { PlayerView } from '../lib/types';
  import Sheet from './Sheet.svelte';

  // V2: the wizard follows the compiled creation procedure; N9 flavour arrives on its own.
  let { sessionId, view, onchange }: { sessionId: string; view: PlayerView; onchange: (v: PlayerView) => void } =
    $props();
  let name = $state('');
  let picked = $state<string[]>([]);
  let flavour = $state('');
  let busy = $state(false);
  let error = $state('');
  let lastRoll = $state('');

  const step = $derived(view.creation!);

  $effect(() => {
    const id = step.id;
    flavour = '';
    picked = [];
    api.flavour(sessionId).then((r) => {
      if (step.id === id) flavour = r.text;
    }).catch(() => {});
  });

  async function act(body: { action: string; options?: string[]; name?: string }) {
    busy = true;
    error = '';
    try {
      const r = await api.creation(sessionId, body);
      lastRoll = r.events.map((e) => e.text).join(' · ');
      onchange(r.view);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  function toggle(id: string) {
    picked = picked.includes(id) ? picked.filter((p) => p !== id) : [...picked, id].slice(-step.choose);
  }
</script>

<div class="layout">
  <section class="panel">
    <h3>Character creation · step {step.step} of {step.total}</h3>
    {#if !view.sheet.name}
      <label>Name <input bind:value={name} maxlength="60" /></label>
      <button onclick={() => act({ action: 'name', name })} disabled={busy || !name.trim()}>Set name</button>
    {/if}
    <h2>{step.name}</h2>
    {#if step.text}<p>{step.text}</p>{/if}
    {#if flavour}<p class="flavour">{flavour}</p>{/if}

    {#if step.kind === 'roll'}
      <button class="primary" onclick={() => act({ action: 'roll' })} disabled={busy}>Roll {step.dice ?? ''}</button>
    {:else if step.kind === 'choice'}
      <p class="muted">Choose {step.choose}.</p>
      {#each step.options as o (o.id)}
        <button class="option" class:selected={picked.includes(o.id)} onclick={() => toggle(o.id)}>
          <strong>{o.name}</strong>{#if o.description}<span class="muted"> — {o.description}</span>{/if}
        </button>
      {/each}
      <button class="primary" onclick={() => act({ action: 'choose', options: picked })}
        disabled={busy || picked.length !== step.choose}>Confirm</button>
    {:else}
      <button class="primary" onclick={() => act({ action: 'continue' })} disabled={busy}>Continue</button>
    {/if}
    {#if lastRoll}<p class="muted">{lastRoll}</p>{/if}
    {#if error}<p class="error">{error}</p>{/if}
    {#if step.log.length}
      <h3>So far</h3>
      <ul>{#each step.log as line, i (i)}<li>{line}</li>{/each}</ul>
    {/if}
  </section>
  <Sheet sheet={view.sheet} />
</div>

<style>
  .layout { display: grid; grid-template-columns: 1fr 300px; gap: 1rem; align-items: start; }
  .flavour { font-style: italic; color: var(--accent); }
  .option { display: block; width: 100%; text-align: left; margin: 0.35rem 0; }
  .option.selected { border-color: var(--accent); }
  label { display: block; margin-bottom: 0.5rem; }
  ul { padding-left: 1.2rem; margin: 0; }
  .error { color: var(--bad); }
  @media (max-width: 800px) { .layout { grid-template-columns: 1fr; } }
</style>
