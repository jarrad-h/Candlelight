// V10: editable choices. Clicking a suggested choice puts its text in the input box; sent
// unedited it is that choice (no Intent Parser call), edited it is free text.

import type { Choice, PlayerInput } from './types';

export function inputFor(text: string, picked: Choice | null, choices: Choice[]): PlayerInput | null {
  const t = text.trim();
  if (!t) return null;
  if (picked && t === picked.label.trim() && choices.some((c) => c.id === picked.id)) {
    return { kind: 'choice', choice: picked.id };
  }
  return { kind: 'text', text: t };
}
