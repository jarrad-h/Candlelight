import { describe, expect, it } from 'vitest';
import { parseBlock, SseParser } from './sse';

describe('SseParser', () => {
  it('splits messages across chunk boundaries', () => {
    const p = new SseParser();
    expect(p.push('event: narration\ndata: {"text": "Hel')).toEqual([]);
    const out = p.push('lo"}\n\nevent: done\ndata: {}\n\n');
    expect(out).toEqual([
      { event: 'narration', data: { text: 'Hello' } },
      { event: 'done', data: {} },
    ]);
  });

  it('handles CRLF and multi-line data', () => {
    const p = new SseParser();
    expect(p.push('event: x\r\ndata: a\r\ndata: b\r\n\r\n')).toEqual([{ event: 'x', data: 'a\nb' }]);
  });

  it('ignores blocks without data', () => {
    expect(parseBlock(': keepalive')).toBeNull();
  });
});
