import { Check, CircleHelp, CircleX, Clock3, FileText, Plus } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';

type ApiStatus = 'pending' | 'connected' | 'unavailable' | 'unknown';

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

const statusLabels: Record<ApiStatus, string> = {
  pending: 'Checking API connection…',
  connected: 'API connected',
  unavailable: 'API unavailable. Start the API server and reload the page.',
  unknown: 'API returned an unknown status.',
};

const apiStatusStyles: Record<ApiStatus, string> = {
  pending: 'text-status-pending',
  connected: 'text-status-connected',
  unavailable: 'text-status-unavailable',
  unknown: 'text-status-unknown',
};

const apiStatusIcons = {
  pending: Clock3,
  connected: Check,
  unavailable: CircleX,
  unknown: CircleHelp,
};

export function App() {
  const [status, setStatus] = useState<ApiStatus>('pending');

  useEffect(() => {
    const controller = new AbortController();

    async function checkHealth() {
      try {
        const response = await fetch(`${apiBaseUrl}/health`, { signal: controller.signal });
        if (!response.ok) throw new Error(`Health check failed: ${response.status}`);

        let data: unknown;
        try {
          data = await response.json();
        } catch {
          if (!controller.signal.aborted) setStatus('unknown');
          return;
        }
        if (
          typeof data !== 'object' ||
          data === null ||
          !('status' in data) ||
          data.status !== 'ok'
        ) {
          if (!controller.signal.aborted) setStatus('unknown');
          return;
        }

        if (!controller.signal.aborted) setStatus('connected');
      } catch {
        if (!controller.signal.aborted) setStatus('unavailable');
      }
    }

    void checkHealth();
    return () => controller.abort();
  }, []);

  const StatusIcon = apiStatusIcons[status];

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center px-6 py-16 sm:px-10">
      <div className="mb-10 flex items-center gap-3">
        <span className="flex size-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
          <FileText aria-hidden="true" className="size-5" />
        </span>
        <span className="text-lg font-semibold tracking-tight">TenderDiff</span>
      </div>

      <section className="rounded-xl border bg-card p-6 sm:p-8">
        <p className="mb-3 text-sm font-medium text-primary">Design system preview</p>
        <h1 className="max-w-xl text-3xl font-semibold tracking-tight sm:text-4xl">
          Evidence first. Changes in context.
        </h1>
        <p className="mt-4 max-w-xl text-base leading-7 text-muted-foreground">
          A clear view of what changed in a tender, what remains in force, and where each conclusion
          came from.
        </p>

        <div className="mt-8 flex flex-wrap gap-3">
          <Button>
            <Plus aria-hidden="true" className="size-4" /> New tender
          </Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="outline">Outline</Button>
          <Button variant="ghost">Ghost</Button>
          <Button disabled>Disabled</Button>
        </div>

        <div className="mt-8 grid gap-3 border-t pt-6 sm:grid-cols-2">
          <div className="rounded-lg bg-verification-verified/10 p-4">
            <div className="flex items-center gap-2 text-sm font-medium text-verification-verified">
              <Check aria-hidden="true" className="size-4 text-verification-verified" />
              Source verified
            </div>
            <p className="mt-1 font-mono text-xs text-muted-foreground">ITT-2026-041 · p. 12</p>
          </div>
          <div className="rounded-lg bg-verification-review/10 p-4">
            <div className="flex items-center gap-2 text-sm font-medium text-verification-review">
              <CircleHelp aria-hidden="true" className="size-4" /> Needs human review
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              Two amendments list different delivery dates; confirm which date applies.
            </p>
          </div>
        </div>

        <p
          role="status"
          className={`mt-6 flex items-center gap-2 text-sm ${apiStatusStyles[status]}`}
        >
          <StatusIcon aria-hidden="true" className="size-4" />
          {statusLabels[status]}
        </p>
      </section>
    </main>
  );
}
