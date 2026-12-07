/** Typed HTTP client matching existing FastAPI endpoints (never invents routes). */

import type {
  AuthSessionResponse,
  HealthResponse,
  InvestigateAcceptedResponse,
  InvestigateRequest,
  InvestigationDetail,
  InvestigationListResponse,
  InvestigationStatus,
  LoginRequest,
  RegisterRequest,
  ResponseLanguage,
  UserProfile,
} from "../types/moa";

export class ApiClientError extends Error {
  readonly statusCode: number;
  readonly errorCode: string;

  constructor(message: string, statusCode: number, errorCode = "api_error") {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
    this.errorCode = errorCode;
  }
}

async function parseJsonOrThrow<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`;
    let errorCode = "http_error";
    try {
      const body = (await response.json()) as {
        error?: {
          code?: string;
          message?: string;
          details?: Array<{ msg?: string; loc?: Array<string | number> }>;
        };
        detail?: string;
      };
      if (body?.error?.details && Array.isArray(body.error.details) && body.error.details.length > 0) {
        const firstDetail = body.error.details[0]?.msg;
        if (firstDetail) {
          message = firstDetail.replace(/^Value error,\s*/i, "");
        } else if (body.error.message) {
          message = body.error.message;
        }
        errorCode = body.error.code ?? errorCode;
      } else if (body?.error?.message) {
        message = body.error.message;
        errorCode = body.error.code ?? errorCode;
      } else if (typeof body?.detail === "string") {
        message = body.detail;
      }
    } catch {
      // ignore non-JSON body
    }
    throw new ApiClientError(message, response.status, errorCode);
  }
  return (await response.json()) as T;
}

export async function startInvestigation(
  payload: InvestigateRequest,
  signal?: AbortSignal,
): Promise<InvestigateAcceptedResponse> {
  const response = await fetch("/api/investigate", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return parseJsonOrThrow<InvestigateAcceptedResponse>(response);
}

export async function getInvestigation(
  investigationId: string,
  signal?: AbortSignal,
): Promise<InvestigationDetail> {
  const response = await fetch(
    `/api/investigate/${encodeURIComponent(investigationId)}`,
    { credentials: "include", signal },
  );
  return parseJsonOrThrow<InvestigationDetail>(response);
}

export async function listInvestigations(
  params: { limit?: number; offset?: number; status?: InvestigationStatus } = {},
  signal?: AbortSignal,
): Promise<InvestigationListResponse> {
  const search = new URLSearchParams();
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  if (params.status) search.set("status", params.status);

  const query = search.toString();
  const url = query ? `/api/investigations?${query}` : "/api/investigations";
  const response = await fetch(url, { credentials: "include", signal });
  return parseJsonOrThrow<InvestigationListResponse>(response);
}

export async function deleteInvestigation(
  investigationId: string,
): Promise<void> {
  const response = await fetch(
    `/api/investigate/${encodeURIComponent(investigationId)}`,
    {
      method: "DELETE",
      credentials: "include",
    },
  );
  if (!response.ok) {
    await parseJsonOrThrow<unknown>(response);
  }
}

export async function clearInvestigations(): Promise<{ deleted_count: number }> {
  const response = await fetch("/api/investigations", {
    method: "DELETE",
    credentials: "include",
  });
  return parseJsonOrThrow<{ deleted_count: number }>(response);
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const response = await fetch("/health", { credentials: "include", signal });
  // /health can return 503 with degraded JSON body
  if (response.status !== 200 && response.status !== 503) {
    return parseJsonOrThrow<HealthResponse>(response);
  }
  return (await response.json()) as HealthResponse;
}

export async function registerAccount(
  payload: RegisterRequest,
  signal?: AbortSignal,
): Promise<AuthSessionResponse> {
  const response = await fetch("/api/auth/register", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return parseJsonOrThrow<AuthSessionResponse>(response);
}

export async function loginAccount(
  payload: LoginRequest,
  signal?: AbortSignal,
): Promise<AuthSessionResponse> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  return parseJsonOrThrow<AuthSessionResponse>(response);
}

export async function logoutAccount(): Promise<void> {
  await fetch("/api/auth/logout", {
    method: "POST",
    credentials: "include",
  });
}

export async function fetchCurrentUser(
  signal?: AbortSignal,
): Promise<UserProfile | null> {
  const response = await fetch("/api/auth/me", {
    credentials: "include",
    signal,
  });
  if (response.status === 401) {
    return null;
  }
  return parseJsonOrThrow<UserProfile>(response);
}

export async function synthesizeVoiceTutorAudio(
  text: string,
  language: ResponseLanguage,
  signal?: AbortSignal,
): Promise<Blob> {
  const response = await fetch("/api/tts", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, language }),
    signal,
  });
  if (!response.ok) {
    throw new ApiClientError(
      `TTS failed with HTTP ${response.status}`,
      response.status,
      "tts_error",
    );
  }
  return response.blob();
}
