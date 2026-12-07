export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly body?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export function apiErrorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.code === 'demo_snapshot_missing'
    ? error.message
    : fallback;
}

export async function apiFetchWithStatus<T>(
  path: string,
  init: RequestInit = {},
): Promise<{ status: number; data: T }> {
  if (import.meta.env.VITE_APP_MODE === 'demo') {
    return (await import('@/demo/replay')).replay<T>(path, init);
  }
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: { Accept: 'application/json', ...init.headers },
    });
  } catch {
    throw new ApiError(0, 'network_error', 'Unable to connect to the API.');
  }

  const body: unknown = await response.json().catch(() => undefined);
  if (!response.ok) {
    if (
      body &&
      typeof body === 'object' &&
      'error' in body &&
      typeof body.error === 'object' &&
      body.error !== null &&
      'code' in body.error &&
      'message' in body.error &&
      typeof body.error.code === 'string' &&
      typeof body.error.message === 'string'
    ) {
      throw new ApiError(response.status, body.error.code, body.error.message, body);
    }
    throw new ApiError(response.status, 'http_error', 'The request was rejected.', body);
  }
  if (body === undefined)
    throw new ApiError(response.status, 'invalid_response', 'The response body could not be read.');
  return { status: response.status, data: body as T };
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await apiFetchWithStatus<T>(path, init)).data;
}

export const tenderPath = (tenderId: string) => `/api/tenders/${encodeURIComponent(tenderId)}`;

// List endpoints are offset-paginated with limit=100; a short page means the last page.
export const nextPageOffset = (lastPage: unknown[], _pages: unknown, offset: number) =>
  lastPage.length === 100 ? offset + 100 : undefined;
