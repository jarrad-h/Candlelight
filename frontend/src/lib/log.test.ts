import { describe, expect, it } from 'vitest';
import { addError, addEvent, addNarration, addPlayer, endStream, type LogEntry } from './log';

describe('chat log', () => {
  it('appends streamed narration to one entry until something else arrives', () => {
    let log: LogEntry[] = addPlayer([], 'look around');
    log = addNarration(log, 'You ');
    log = addNarration(log, 'see.');
    expect(log).toEqual([
      { kind: 'player', text: 'look around' },
      { kind: 'narration', text: 'You see.', streaming: true },
    ]);
    log = addEvent(log, { kind: 'check', text: 'Wits: rolled 05', data: {} });
    log = addNarration(log, 'Next');
    expect(log.map((e) => e.kind)).toEqual(['player', 'narration', 'event', 'narration']);
    expect(log[1]).toMatchObject({ streaming: false });
  });

  it('closes the stream on error and done', () => {
    const log = addError(addNarration([], 'x'), 'boom');
    expect(log[0]).toMatchObject({ streaming: false });
    expect(endStream(addNarration([], 'y'))[0]).toMatchObject({ streaming: false });
  });

  it('skips empty player lines (start turn)', () => {
    expect(addPlayer([], '')).toEqual([]);
  });
});
