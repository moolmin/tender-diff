export type AppMode = 'live' | 'demo';

export function parseAppMode(value: string | undefined): AppMode {
  if (value === undefined || value === 'live') return 'live';
  if (value === 'demo') return 'demo';
  throw new Error(`Invalid VITE_APP_MODE: ${value}. Expected live or demo.`);
}
