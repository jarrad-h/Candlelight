<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from '../lib/api';

  // D2: the panel only calls debug_commands through the debug route (present only with CANDLELIGHT_DEBUG=1).
  let { sessionId, onrefresh }: { sessionId: string | null; onrefresh: () => void } = $props();
  let commands = $state<{ name: string; usage: string; help: string }[]>([]);
  let line = $state('');
  let output = $state('');
  let busy = $state(false);

  const quick = ['packet', 'prompt', 'beats', 'agent-output', 'gm-view', 'ledger', 'journal', 'saves', 'cost'];
  const changesState = new Set(['seed', 'force-roll', 'jump', 'flag', 'load', 'reload']);

  onMount(() => {
    api.debugCommands().then((r) => (commands = r.commands)).catch(() => {});
  });

  async function run(name: string, args: string[]) {
    busy = true;
    try {
      const needsSession = commands.find((c) => c.name === name)?.usage.includes('<session>');
      const full = needsSession && sessionId ? [sessionId, ...args] : args;
      const r = await api.debug(name, full);
      output = r.output;
      if (r.ok && changesState.has(name)) onrefresh();
    } catch (e) {
      output = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  function submit(e: SubmitEvent) {
    e.preventDefault();
    const parts = line.trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return;
    run(parts[0], parts.slice(1));
  }
</script>

<aside class="debug">
  <h3>Debug {sessionId ? `· ${sessionId}` : ''}</h3>
  <div class="quick">
    {#each quick as q (q)}<button disabled={busy} onclick={() => run(q, [])}>{q}</button>{/each}
  </div>
  <form onsubmit={submit}>
    <input bind:value={line} placeholder="force-roll 05 · jump med_bay · flag x clear" />
    <button type="submit" disabled={busy}>Run</button>
  </form>
  <p class="muted small">The session ID is added for session commands. <code>help</code> lists all.</p>
  <pre>{output}</pre>
</aside>

<style>
  .debug { background: #0a0c0b; border-left: 1px solid var(--line); padding: 0.75rem; height: 100vh; position: sticky;
    top: 0; display: flex; flex-direction: column; gap: 0.5rem; }
  .quick { display: flex; flex-wrap: wrap; gap: 0.3rem; }
  .quick button { font-size: 0.8rem; padding: 0.2rem 0.4rem; }
  form { display: flex; gap: 0.4rem; }
  form input { flex: 1; min-width: 0; }
  pre { flex: 1; overflow: auto; white-space: pre-wrap; font-size: 0.78rem; margin: 0; }
  .small { font-size: 0.8rem; margin: 0; }
</style>
