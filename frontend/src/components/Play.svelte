<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { api, playTurn } from '../lib/api';
  import { addError, addEvent, addNarration, addPlayer, endStream, type LogEntry } from '../lib/log';
  import { inputFor } from '../lib/choices';
  import type { Choice, PlayerInput, PlayerView, VisibleNpc } from '../lib/types';
  import Sheet from './Sheet.svelte';

  // V1: streamed narration, choice buttons plus free text, roll results, character sheet.
  let { sessionId, view, onchange }: {
    sessionId: string; view: PlayerView; onchange: (v: PlayerView) => void;
  } = $props();

  let log = $state<LogEntry[]>([]);
  let text = $state('');
  let picked = $state<Choice | null>(null);  // V10: the choice whose text is in the box
  let input: HTMLInputElement | undefined = $state();
  let busy = $state(false);
  let saveName = $state('');
  let notice = $state('');
  let scroller: HTMLElement | undefined = $state();

  async function scroll() {
    await tick();
    scroller?.scrollTo({ top: scroller.scrollHeight, behavior: 'smooth' });
  }

  async function send(input: PlayerInput, shown: string) {
    if (busy) return;
    busy = true;
    notice = '';
    log = addPlayer(log, shown);
    await playTurn(sessionId, input, {
      narration: (t) => { log = addNarration(log, t); scroll(); },
      event: (e) => { log = addEvent(log, e); scroll(); },
      state: (v) => onchange(v),
      error: (m) => { log = addError(log, m); },
      done: () => { log = endStream(log); busy = false; scroll(); },
    });
  }

  function npcNote(n: VisibleNpc): string {
    const state = n.status === 'ok' ? '' : n.status;
    return [n.impression, state].filter(Boolean).join(', ');
  }

  function submit(e: SubmitEvent) {
    e.preventDefault();
    const inp = inputFor(text, picked, view.choices);
    if (!inp) return;
    const shown = text.trim();
    text = '';
    picked = null;
    send(inp, shown);
  }

  async function pick(c: Choice) {
    if (c.kind === 'roll') {
      send({ kind: 'choice', choice: c.id }, '');
      return;
    }
    text = c.label;  // V10: edit it, or send it as it is
    picked = c;
    await tick();
    input?.focus();
  }

  async function save() {
    const name = saveName.trim();
    if (!name) return;
    try {
      await api.save(sessionId, name);
      notice = `Saved “${name}”.`;
      saveName = '';
    } catch (e) {
      notice = (e as Error).message;
    }
  }

  onMount(async () => {
    try {
      const past = await fetch(`/api/sessions/${sessionId}/log`).then((r) => r.json());
      let restored: LogEntry[] = [];
      for (const t of past as { player: string; narration: string; events: LogEntry[] }[]) {
        restored = addPlayer(restored, t.player);
        for (const e of t.events) restored = addEvent(restored, e as never);
        if (t.narration) restored = endStream(addNarration(restored, t.narration));
      }
      log = restored;
    } catch {
      /* no history */
    }
    if (view.turn === 0 && !log.length) {  // the opening scene, also after a reload before it ran
      await send({ kind: 'start' }, '');
    }
    scroll();
  });
</script>

<div class="layout">
  <section class="story">
    <div class="log" bind:this={scroller}>
      {#each log as entry, i (i)}
        {#if entry.kind === 'player'}
          <p class="player">&gt; {entry.text}</p>
        {:else if entry.kind === 'narration'}
          <p class="narration">{entry.text}{#if entry.streaming}<span class="caret">▍</span>{/if}</p>
        {:else if entry.kind === 'event'}
          <p class="event ev-{entry.event.kind}"
            class:fail={entry.event.data.success === false}
            class:crit={entry.event.data.critical === true}>{entry.event.text}</p>
        {:else}
          <p class="error">{entry.text}</p>
        {/if}
      {/each}
      {#if busy && !log.length}<p class="muted">…</p>{/if}
    </div>

    {#if view.ending}
      <div class="panel ending">
        <h2>{view.ending.name}</h2>
        <p>{view.ending.text}</p>
      </div>
    {:else}
      {#if view.pending_check}
        <p class="pending">Roll needed: {view.pending_check.label} — {view.pending_check.reason}{view.pending_check.committed ? ' (no backing out now)' : ''}</p>
      {/if}
      <div class="choices">
        {#each view.choices as c (c.id)}
          <button class:primary={c.kind === 'roll'} disabled={busy}
            onclick={() => pick(c)}>{c.label}</button>
        {/each}
      </div>
      <form onsubmit={submit}>
        <input bind:this={input} bind:value={text} placeholder="What do you do?" maxlength="500" disabled={busy} />
        <button type="submit" disabled={busy || !text.trim()}>Act</button>
      </form>
    {/if}
  </section>

  <div class="side">
    {#if view.node}
      <section class="panel">
        {#if view.clock}<p class="clock">{view.clock}</p>{/if}
        <h3>{view.node.name}</h3>
        {#if view.node.description}<p class="room">{view.node.description}</p>{/if}
        {#if view.node.details.length}
          <ul class="details">{#each view.node.details as d (d.id)}<li>{d.text}</li>{/each}</ul>
        {/if}
        {#if view.node.npcs.length}
          <h4>Here</h4>
          <ul>
            {#each view.node.npcs as n (n.id)}
              <li>
                <strong class:stranger={!n.introduced}>{n.name}</strong>
                {#if n.following}<span class="with">with you</span>{/if}
                {#if n.remote}<span class="with">on the comms</span>{/if}
                {#if npcNote(n)}<span class="muted">({npcNote(n)})</span>{/if}
                {#if !n.introduced && n.description && n.description !== n.name}<br /><span class="muted small">{n.description}</span>{/if}
              </li>
            {/each}
          </ul>
        {/if}
        <h4>Ways out</h4>
        <ul class="exits">
          {#each view.node.exits as x (x.to)}<li class:locked={!x.open}>{x.name}{!x.open && x.locked_text ? ` — ${x.locked_text}` : ''}</li>{/each}
        </ul>
      </section>
    {/if}
    {#if view.clues.length}
      <section class="panel">
        <h3>Clues</h3>
        <ul>{#each view.clues as c (c.id)}<li>{c.text}</li>{/each}</ul>
      </section>
    {/if}
    <Sheet sheet={view.sheet} />
    <section class="panel">
      <h3>Save</h3>
      <input bind:value={saveName} placeholder="Save name" maxlength="60" size="16" />
      <button onclick={save} disabled={!saveName.trim()}>Save</button>
      {#if notice}<p class="muted">{notice}</p>{/if}
      <p class="muted">Turn {view.turn} · dial {view.dial}</p>
    </section>
  </div>
</div>

<style>
  .layout { display: grid; grid-template-columns: 1fr 320px; gap: 1rem; align-items: start; }
  .story { display: flex; flex-direction: column; height: calc(100vh - 5rem); }
  .log { flex: 1; overflow-y: auto; padding-right: 0.5rem; }
  .player { color: var(--accent); margin: 1rem 0 0.25rem; }
  .narration { white-space: pre-wrap; margin: 0.25rem 0 0.75rem; }
  .event { margin: 0.15rem 0; font-size: 0.9rem; color: var(--muted); border-left: 2px solid var(--line); padding-left: 0.5rem; }
  .ev-check, .ev-roll, .ev-table { color: var(--good); border-color: var(--good); }
  .event.fail { color: var(--bad); border-color: var(--bad); }
  .event.crit { font-weight: 700; }
  .ev-reveal { color: var(--text); }
  .caret { color: var(--accent); }
  .error { color: var(--bad); }
  .pending { color: var(--accent); margin: 0.5rem 0; }
  .choices { display: flex; flex-wrap: wrap; gap: 0.5rem; margin: 0.5rem 0; }
  form { display: flex; gap: 0.5rem; }
  form input { flex: 1; }
  .side { display: flex; flex-direction: column; gap: 0.75rem; }
  .exits { padding-left: 1.2rem; margin: 0; }
  .room { margin: 0 0 0.5rem; font-size: 0.9rem; }
  .details { font-size: 0.85rem; color: var(--muted); margin-bottom: 0.5rem; }
  h4 { margin: 0.5rem 0 0.2rem; font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
  .locked { color: var(--muted); }
  .clock { float: right; margin: 0; font-family: monospace; color: var(--accent); }
  .stranger { font-style: italic; font-weight: 400; }
  .with { margin-left: 0.4rem; font-size: 0.75rem; color: var(--good); border: 1px solid var(--good); border-radius: 3px; padding: 0 0.3rem; }
  .small { font-size: 0.8rem; }
  .ending h2 { color: var(--accent); }
  ul { padding-left: 1.2rem; margin: 0; }
  @media (max-width: 800px) { .layout { grid-template-columns: 1fr; } .story { height: auto; } }
</style>
