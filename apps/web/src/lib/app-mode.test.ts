import { describe, expect, it } from 'vitest';
import { parseAppMode } from './app-mode';

describe('app mode', () => {
  it.each([
    [undefined, 'live'],
    ['live', 'live'],
    ['demo', 'demo'],
  ] as const)('parses %s as %s', (input, expected) => {
    expect(parseAppMode(input)).toBe(expected);
  });

  it('rejects unknown modes', () => {
    expect(() => parseAppMode('preview')).toThrow('Invalid VITE_APP_MODE: preview');
    expect(() => parseAppMode('')).toThrow('Invalid VITE_APP_MODE');
  });
});
