import { useEffect, useState } from 'react';

type ApiStatus = 'checking' | 'connected' | 'unavailable';

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

const statusLabels: Record<ApiStatus, string> = {
  checking: 'Checking API connection...',
  connected: 'API connected.',
  unavailable: 'API unavailable. Start the API server and reload the page.',
};

export function App() {
  const [status, setStatus] = useState<ApiStatus>('checking');

  useEffect(() => {
    const controller = new AbortController();

    async function checkHealth() {
      try {
        const response = await fetch(`${apiBaseUrl}/health`, { signal: controller.signal });
        if (!response.ok) {
          throw new Error(`Health check failed: ${response.status}`);
        }

        const data: unknown = await response.json();
        if (
          typeof data !== 'object' ||
          data === null ||
          !('status' in data) ||
          data.status !== 'ok'
        ) {
          throw new Error('Unexpected health response.');
        }

        if (!controller.signal.aborted) {
          setStatus('connected');
        }
      } catch {
        if (!controller.signal.aborted) {
          setStatus('unavailable');
        }
      }
    }

    void checkHealth();
    return () => controller.abort();
  }, []);

  return (
    <main>
      <h1>TenderDiff</h1>
      <p>Evidence-first procurement change intelligence.</p>
      <p role="status">{statusLabels[status]}</p>
    </main>
  );
}
