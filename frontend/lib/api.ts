import type {
  ErrorDetail,
  Relationship,
  RelationshipCreate,
  RelationshipUpdate,
  SuggestionsResponse,
  WorkspaceOverview,
  WorkspaceState,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8010").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code: string,
    public readonly details: ErrorDetail[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

interface ErrorEnvelope {
  error?: { code?: string; message?: string; details?: ErrorDetail[] };
}

export async function toApiError(response: Response): Promise<ApiError> {
  let body: ErrorEnvelope = {};
  try {
    body = (await response.json()) as ErrorEnvelope;
  } catch {
    // Non-JSON error body: fall through to a generic message.
  }
  return new ApiError(
    body.error?.message ?? `Request failed (${response.status}).`,
    response.status,
    body.error?.code ?? "http_error",
    body.error?.details ?? [],
  );
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError(
      "Cannot reach the server. Make sure the backend is running.",
      0,
      "network_error",
    );
  }
  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const json = (body: unknown): RequestInit => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  uploadWorkspace(files: File[]): Promise<WorkspaceOverview> {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request("/api/workspaces", { method: "POST", body: form });
  },
  getWorkspace(id: string): Promise<WorkspaceState> {
    return request(`/api/workspaces/${encodeURIComponent(id)}`);
  },
  deleteWorkspace(id: string): Promise<void> {
    return request(`/api/workspaces/${encodeURIComponent(id)}`, { method: "DELETE" });
  },
  resetConversation(id: string): Promise<void> {
    return request(`/api/workspaces/${encodeURIComponent(id)}/reset`, { method: "POST" });
  },
  suggestions(id: string): Promise<SuggestionsResponse> {
    return request(`/api/workspaces/${encodeURIComponent(id)}/suggestions`);
  },
  addRelationship(id: string, body: RelationshipCreate): Promise<Relationship> {
    return request(`/api/workspaces/${encodeURIComponent(id)}/relationships`, {
      method: "POST",
      ...json(body),
    });
  },
  updateRelationship(id: string, relId: string, body: RelationshipUpdate): Promise<Relationship> {
    return request(
      `/api/workspaces/${encodeURIComponent(id)}/relationships/${encodeURIComponent(relId)}`,
      { method: "PATCH", ...json(body) },
    );
  },
};
