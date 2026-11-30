<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from './lib/api';
  import type { Config, PlayerView } from './lib/types';
  import Home from './components/Home.svelte';
  import Creation from './components/Creation.svelte';
  import Play from './components/Play.svelte';
  import DebugPanel from './components/DebugPanel.svelte';

  let config = $state<Config | null>(null);
  let sessionId = $state<string | null>(null);
  let view = $state<PlayerView | null>(null);
  let error = $state('');
  let showDebug = $state(false);
  let started = $state(false);

  function fromHash(): string | null {
    const m = location.hash.match(/^#\/s\/([a-f0-9]+)$/);
    return m ? m[1] : null;
  }

  async function open(id: string) {
    try {
      const r = await api.session(id);
      sessionId = r.session;
      view = r.view;
      started = r.view.turn > 0 || r.view.creation === null;
      if (location.hash !== `#/s/${id}`) location.hash = `#/s/${id}`;
    } catch (e) {
      error = (e as Error).message;
      sessionId = null;
      location.hash = '';
    }
  }

  function leave() {
    sessionId = null;
    view = null;
    location.hash = '';
  }

  onMount(() => {
    api.config().then((c) => (config = c)).catch((e) => (error = `Backend not reachable: ${e.message}`));
    const id = fromHash();
    if (id) open(id);
    const onHash = () => {
      const h = fromHash();
      if (h && h !== sessionId) open(h);
      if (!h) leave();
    };
    addEventListener('hashchange', onHash);
    return () => removeEventListener('hashchange', onHash);
  });
</script>

<div class="shell" class:with-debug={showDebug && config?.debug}>
  <main>
    <header>
      <h1>Candlelight</h1>
      {#if sessionId}<button onclick={leave}>Sessions</button>{/if}
      {#if config?.debug}
        <button onclick={() => (showDebug = !showDebug)}>{showDebug ? 'Hide' : 'Show'} debug</button>
        <span class="muted">backend: {config.backend}</span>
      {/if}
    </header>
    {#if error}<p class="error">{error}</p>{/if}
    {#if !config}
      <p class="muted">Connecting…</p>
    {:else if !sessionId || !view}
      <Home {config} onopen={open} />
    {:else if view.creation}
      <Creation {sessionId} {view} onchange={(v) => (view = v)} />
    {:else}
      <Play {sessionId} {view} {started} onchange={(v) => (view = v)} onstarted={() => (started = true)} />
    {/if}
  </main>
  {#if showDebug && config?.debug}
    <DebugPanel {sessionId} onrefresh={() => sessionId && open(sessionId)} />
  {/if}
</div>

<style>
  .shell { display: grid; grid-template-columns: 1fr; min-height: 100vh; }
  .shell.with-debug { grid-template-columns: 1fr 420px; }
  main { padding: 1rem 1.5rem; max-width: 1150px; width: 100%; margin: 0 auto; }
  header { display: flex; gap: 0.75rem; align-items: center; margin-bottom: 1rem; }
  header h1 { margin: 0 auto 0 0; }
  .error { color: var(--bad); }
</style>
