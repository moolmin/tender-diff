import type { ReactNode } from 'react';

// Workspaces use the available width: tables and comparisons benefit from it, and the
// content edge stays aligned with the breadcrumb instead of drifting on wide screens.
export function PageContainer({ children }: { children: ReactNode }) {
  return <div className="w-full min-w-0">{children}</div>;
}
