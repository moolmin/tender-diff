import { parseAppMode } from './app-mode-value';
export { parseAppMode } from './app-mode-value';
export type { AppMode } from './app-mode-value';

export const appMode = parseAppMode(import.meta.env.VITE_APP_MODE);
