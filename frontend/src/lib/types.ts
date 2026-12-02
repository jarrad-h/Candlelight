// Mirrors backend/candlelight/engine/view.py (PlayerView) and the API payloads.

export interface VisibleFact { id: string; text: string }
export interface VisibleExit { to: string; name: string; open: boolean; locked_text: string }
export interface VisibleNpc {
  // E12: a stranger shows by descriptor; the attitude only as an impression once engaged
  id: string; name: string; description: string; impression: string; introduced: boolean;
  following: boolean; remote: boolean; status: string; facts: VisibleFact[];
}
export interface VisibleNode {
  id: string; name: string; description: string; details: VisibleFact[]; exits: VisibleExit[]; npcs: VisibleNpc[];
}
export interface MapNode { id: string; name: string; knowledge: string }
export interface SheetValue { id: string; name: string; value: number; max: number | null }
export interface SheetView {
  name: string; stats: SheetValue[]; saves: SheetValue[]; resources: SheetValue[]; skills: string[];
  conditions: VisibleFact[]; items: string[]; fields: Record<string, string>;
}
export interface CreationOption { id: string; name: string; description: string }
export interface CreationView {
  step: number; total: number; id: string; name: string; kind: 'roll' | 'choice' | 'derived' | 'text';
  text: string; dice: string | null; choose: number; options: CreationOption[]; log: string[];
}
export interface Choice { id: string; label: string; kind: 'action' | 'roll' }
export interface PlayerView {
  module: string; module_name: string; overview: string; turn: number; clock: string; dial: string;
  sheet: SheetView; creation: CreationView | null; node: VisibleNode | null; map: MapNode[];
  clues: VisibleFact[]; choices: Choice[]; pending_check: { label: string; reason: string; committed: boolean } | null;
  ending: { id: string; name: string; text: string } | null;
}
export interface GameEvent { kind: string; text: string; data: Record<string, unknown> }
export interface Config {
  debug: boolean; backend: string;
  scenarios: { id: string; name: string; overview: string }[];
  dials: { id: string; name: string; description: string }[];
}
export interface SessionRow { id: string; scenario: string; title: string; dial: string; updated: number }
export type PlayerInput =
  | { kind: 'text'; text: string }
  | { kind: 'choice'; choice: string }
  | { kind: 'roll' }
  | { kind: 'start' };
