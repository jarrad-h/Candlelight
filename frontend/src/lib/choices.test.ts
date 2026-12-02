import { describe, expect, it } from 'vitest';
import { inputFor } from './choices';
import type { Choice } from './types';

const choices: Choice[] = [
  { id: 'c1', label: 'Search the lockers', kind: 'action' },
  { id: 'c2', label: 'Call out', kind: 'action' },
];

describe('V10 editable choices', () => {
  it('sends an unedited choice as that choice', () => {
    expect(inputFor('Search the lockers', choices[0], choices)).toEqual({ kind: 'choice', choice: 'c1' });
  });
  it('ignores surrounding whitespace', () => {
    expect(inputFor('  Search the lockers ', choices[0], choices)).toEqual({ kind: 'choice', choice: 'c1' });
  });
  it('sends an edited choice as free text', () => {
    expect(inputFor('Search the lockers quietly', choices[0], choices)).toEqual({
      kind: 'text', text: 'Search the lockers quietly',
    });
  });
  it('sends typed text as free text', () => {
    expect(inputFor('Run', null, choices)).toEqual({ kind: 'text', text: 'Run' });
  });
  it('treats a choice no longer offered as free text', () => {
    expect(inputFor('Call out', choices[1], [choices[0]])).toEqual({ kind: 'text', text: 'Call out' });
  });
  it('sends nothing for empty text', () => {
    expect(inputFor('  ', choices[0], choices)).toBeNull();
  });
});
