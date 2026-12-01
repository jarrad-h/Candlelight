// The chat log as a pure reducer over turn events, so the UI logic is testable without a DOM.

import type { GameEvent } from './types';

export type LogEntry =
  | { kind: 'player'; text: string }
  | { kind: 'narration'; text: string; streaming: boolean }
  | { kind: 'event'; event: GameEvent }
  | { kind: 'error'; text: string };

export function addPlayer(log: LogEntry[], text: string): LogEntry[] {
  return text ? [...log, { kind: 'player', text }] : log;
}

export function addNarration(log: LogEntry[], delta: string): LogEntry[] {
  const last = log[log.length - 1];
  if (last && last.kind === 'narration' && last.streaming) {
    return [...log.slice(0, -1), { ...last, text: last.text + delta }];
  }
  return [...log, { kind: 'narration', text: delta, streaming: true }];
}

export function addEvent(log: LogEntry[], event: GameEvent): LogEntry[] {
  return [...endStream(log), { kind: 'event', event }];
}

export function addError(log: LogEntry[], text: string): LogEntry[] {
  return [...endStream(log), { kind: 'error', text }];
}

export function endStream(log: LogEntry[]): LogEntry[] {
  return log.map((e) => (e.kind === 'narration' && e.streaming ? { ...e, streaming: false } : e));
}

/** Short label for a roll-like event in the log. */
export function eventLabel(event: GameEvent): string {
  return event.text;
}
