export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

// The backend answers errors as {"error": {code, message, details}}. The OpenAPI schema
// does not describe that shape, so it is read by hand here.
export async function toApiError(response: Response): Promise<ApiError> {
  const body = (await response.json().catch(() => null)) as {
    error?: { code?: string; message?: string; details?: unknown };
  } | null;
  return new ApiError(
    response.status,
    body?.error?.code ?? 'unknown_error',
    body?.error?.message ?? `Request failed (${response.status})`,
    body?.error?.details,
  );
}

export const UNREACHABLE = 'Cannot reach the server. Check your connection and try again.';

/** Text that is safe to show to the user. */
export function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return UNREACHABLE;
  const first = Array.isArray(error.details) ? (error.details[0] as { message?: string }) : null;
  return first?.message ?? error.message;
}

/** The plan stopped the request, so paying for Pro would help. */
export function needsUpgrade(error: unknown): boolean {
  return error instanceof ApiError && error.code === 'upgrade_required';
}
