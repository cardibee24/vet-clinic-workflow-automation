import { API_BASE_URL } from "../config";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

interface RequestOptions {
  method?: string;
  token?: string;
  body?: unknown;
}

async function failure(response: Response): Promise<ApiError> {
  const detail = await response
    .json()
    .then((data: { detail?: unknown }) => (typeof data.detail === "string" ? data.detail : undefined))
    .catch(() => undefined);
  return new ApiError(response.status, detail ?? `Request failed with status ${response.status}`);
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  if (!response.ok) {
    throw await failure(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return response.json();
}

/** Sends a file as the raw request body (logo, attachments); the server reads the type from Content-Type. */
export async function apiUpload<T>(path: string, token: string, file: Blob, method = "POST"): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  if (!response.ok) {
    throw await failure(response);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Downloads an authenticated file. Browsers can't attach a bearer token to <img>/<a>, so fetch it as a blob. */
export async function apiBlob(path: string, token: string): Promise<Blob> {
  const response = await fetch(`${API_BASE_URL}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) {
    throw await failure(response);
  }
  return response.blob();
}
