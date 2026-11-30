// Thin client for the Candlelight API. Turns stream as server-sent events over a POST.

import { SseParser } from './sse';
import type { Config, CreationView, GameEvent, PlayerInput, PlayerView, SessionRow } from './types';

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

const post = (url: string, body: unknown) =>
  fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const api = {
  config: () => fetch('/api/config').then((r) => json<Config>(r)),
  sessions: () => fetch('/api/sessions').then((r) => json<SessionRow[]>(r)),
  newSession: (scenario: string, dial: string | null, seed: number | null) =>
    post('/api/sessions', { scenario, dial, seed }).then((r) => json<{ session: string; view: PlayerView }>(r)),
  session: (id: string) => fetch(`/api/sessions/${id}`).then((r) => json<{ session: string; view: PlayerView }>(r)),
  creation: (id: string, action: { action: string; options?: string[]; name?: string }) =>
    post(`/api/sessions/${id}/creation`, action).then((r) => json<{ events: GameEvent[]; view: PlayerView }>(r)),
  flavour: (id: string) => fetch(`/api/sessions/${id}/creation/flavour`).then((r) => json<{ text: string }>(r)),
  save: (id: string, name: string) => post(`/api/sessions/${id}/save`, { name }).then((r) => json<unknown>(r)),
  saves: (id: string) => fetch(`/api/sessions/${id}/saves`).then((r) => json<{ name: string; turn: number }[]>(r)),
  load: (id: string, name: string) =>
    post(`/api/sessions/${id}/load`, { name }).then((r) => json<{ session: string; view: PlayerView }>(r)),
  debug: (command: string, args: string[]) =>
    post('/api/debug/command', { command, args }).then((r) => json<{ ok: boolean; output: string }>(r)),
  debugCommands: () =>
    fetch('/api/debug/commands').then((r) => json<{ commands: { name: string; usage: string; help: string }[] }>(r)),
};

export interface TurnHandlers {
  narration: (text: string) => void;
  event: (event: GameEvent) => void;
  state: (view: PlayerView) => void;
  error: (message: string) => void;
  done: () => void;
}

export async function playTurn(id: string, input: PlayerInput, on: TurnHandlers): Promise<void> {
  const res = await post(`/api/sessions/${id}/turn`, input);
  if (!res.ok || !res.body) {
    on.error(`The turn failed (${res.status}).`);
    on.done();
    return;
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  let finished = false;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    for (const msg of parser.push(value)) {
      const data = msg.data as Record<string, unknown>;
      if (msg.event === 'narration') on.narration(String(data.text ?? ''));
      else if (msg.event === 'event') on.event(data as unknown as GameEvent);
      else if (msg.event === 'state') on.state(data as unknown as PlayerView);
      else if (msg.event === 'error') on.error(String(data.message ?? 'error'));
      if (msg.event === 'done' || msg.event === 'error') finished = true;
    }
  }
  if (!finished) on.error('The connection closed before the turn finished.');
  on.done();
}

export type { CreationView };
