import type { ErrorEnvelope } from "@/types/api";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL?.trim() || "/api/v1"
).replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "api_error") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const url = `${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`;
  let response: Response;
  try {
    response = await fetch(url, {
      headers: {
        "Content-Type": "application/json",
        ...options.headers,
      },
      ...options,
    });
  } catch (err) {
    if (options.signal?.aborted || (err instanceof DOMException && err.name === "AbortError")) {
      throw err;
    }
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiError(
        "The request to the TERRAIN backend timed out. Please try again.",
        0,
        "request_timeout",
      );
    }
    throw new ApiError(
      "Backend unavailable: cannot reach the TERRAIN API server. Verify FastAPI is running on http://127.0.0.1:8000.",
      0,
      "backend_unavailable",
    );
  }

  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`;
    let code = `http_${response.status}`;
    let parsedEnvelope = false;
    try {
      const payload = (await response.json()) as Partial<ErrorEnvelope>;
      if (payload.error?.message) {
        message = payload.error.message;
        parsedEnvelope = true;
      }
      if (payload.error?.code) {
        code = payload.error.code;
        parsedEnvelope = true;
      }
    } catch {
      // Response body was not JSON (e.g. Vite proxy error when FastAPI is stopped).
    }
    if (!parsedEnvelope && (response.status === 500 || response.status === 502 || response.status === 503 || response.status === 504)) {
      message =
        "Backend unavailable: cannot reach the TERRAIN API server. Verify FastAPI is running on http://127.0.0.1:8000.";
      code = "backend_unavailable";
    }
    throw new ApiError(message, response.status, code);
  }

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiError(
      "Received an invalid response from the TERRAIN API server.",
      response.status,
      "invalid_response",
    );
  }
}
