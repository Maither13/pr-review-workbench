import type {
  ApprovalRequest,
  ApprovalResponse,
  CancelRunResponse,
  CheckpointListResponse,
  CreateRunRequest,
  DeleteRunResponse,
  DemoResetResponse,
  ExecutionLogResponse,
  HealthResponse,
  LLMSettingsResponse,
  LLMSettingsUpdateRequest,
  LLMTestRequest,
  LLMTestResponse,
  ReplayRunRequest,
  ReplayRunResponse,
  RepoFileResponse,
  RunDetail,
  RunDiffResponse,
  RunSummary,
  SandboxSettingsResponse,
  SandboxSettingsUpdateRequest,
  WorkspaceListResponse,
} from "./types";

export function isTauriRuntime(): boolean {
  if (typeof window === "undefined") return false;
  const w = window as unknown as { __TAURI_INTERNALS__?: unknown };
  const { protocol, hostname } = window.location;
  return Boolean(w.__TAURI_INTERNALS__) || protocol === "tauri:" || hostname === "tauri.localhost";
}

function computeInitialApiBase(): string {
  const override = (import.meta.env.VITE_API_BASE as string | undefined)?.trim();
  if (override) return override.replace(/\/+$/, "");
  if (isTauriRuntime()) {
    return "http://127.0.0.1:8000";
  }
  return "";
}

let resolvedApiBase: string = computeInitialApiBase();
let apiBaseInitPromise: Promise<string> | null = null;

/** Resolve dynamic sidecar port from Tauri IPC when running inside the desktop shell. */
export async function initApiBase(): Promise<string> {
  const override = (import.meta.env.VITE_API_BASE as string | undefined)?.trim();
  if (override) {
    resolvedApiBase = override.replace(/\/+$/, "");
    return resolvedApiBase;
  }
  if (!isTauriRuntime()) {
    return resolvedApiBase;
  }
  if (!apiBaseInitPromise) {
    apiBaseInitPromise = (async () => {
      try {
        const { invoke } = await import("@tauri-apps/api/core");
        const dynamicBase = await invoke<string>("get_api_base");
        if (typeof dynamicBase === "string" && dynamicBase.trim()) {
          resolvedApiBase = dynamicBase.trim().replace(/\/+$/, "");
        }
      } catch {
        // Keep fallback http://127.0.0.1:8000 in non-Tauri or older shells.
      }
      return resolvedApiBase;
    })();
  }
  return apiBaseInitPromise;
}

export function getApiBase(): string {
  return resolvedApiBase;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${getApiBase()}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (body?.detail) {
        detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // Non-JSON error body; keep status text.
    }
    throw new Error(`HTTP ${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;

export interface ListRunsParams {
  limit?: number;
  offset?: number;
  status?: string;
  q?: string;
}

export const apiClient = {
  health: () => requestJson<HealthResponse>("/health"),

  listRuns: (params?: ListRunsParams) => {
    const sp = new URLSearchParams();
    if (params?.limit !== undefined) sp.set("limit", String(params.limit));
    if (params?.offset !== undefined) sp.set("offset", String(params.offset));
    if (params?.status) sp.set("status", params.status);
    if (params?.q) sp.set("q", params.q);
    const qs = sp.toString();
    return requestJson<RunSummary[]>(`/api/v1/runs${qs ? `?${qs}` : ""}`);
  },

  createRun: (payload: CreateRunRequest) =>
    requestJson<RunSummary>("/api/v1/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getRunDetail: (threadId: string) => requestJson<RunDetail>(`/api/v1/runs/${enc(threadId)}`),

  cancelRun: (threadId: string) =>
    requestJson<CancelRunResponse>(`/api/v1/runs/${enc(threadId)}/cancel`, {
      method: "POST",
    }),

  deleteRun: (threadId: string) =>
    requestJson<DeleteRunResponse>(`/api/v1/runs/${enc(threadId)}`, {
      method: "DELETE",
    }),

  approveRun: (threadId: string, payload: ApprovalRequest) =>
    requestJson<ApprovalResponse>(`/api/v1/runs/${enc(threadId)}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getCheckpoints: (threadId: string) =>
    requestJson<CheckpointListResponse>(`/api/v1/runs/${enc(threadId)}/checkpoints`),

  replayRun: (threadId: string, payload: ReplayRunRequest) =>
    requestJson<ReplayRunResponse>(`/api/v1/runs/${enc(threadId)}/replay`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getRunDiff: (threadId: string) => requestJson<RunDiffResponse>(`/api/v1/runs/${enc(threadId)}/diff`),

  readRepoFile: (threadId: string, relPath: string, maxLines = 2000) =>
    requestJson<RepoFileResponse>(
      `/api/v1/runs/${enc(threadId)}/files?path=${enc(relPath)}&max_lines=${maxLines}`
    ),

  getExecutionLog: (threadId: string, execId: string) =>
    requestJson<ExecutionLogResponse>(`/api/v1/runs/${enc(threadId)}/executions/${enc(execId)}/log`),

  getLLMSettings: () => requestJson<LLMSettingsResponse>("/api/v1/settings/llm"),

  updateLLMSettings: (payload: LLMSettingsUpdateRequest) =>
    requestJson<LLMSettingsResponse>("/api/v1/settings/llm", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  testLLMSettings: (payload: LLMTestRequest) =>
    requestJson<LLMTestResponse>("/api/v1/settings/llm/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSandboxSettings: () => requestJson<SandboxSettingsResponse>("/api/v1/settings/sandbox"),

  updateSandboxSettings: (payload: SandboxSettingsUpdateRequest) =>
    requestJson<SandboxSettingsResponse>("/api/v1/settings/sandbox", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  listWorkspaces: () => requestJson<WorkspaceListResponse>("/api/v1/settings/workspaces"),

  addWorkspace: (path: string) =>
    requestJson<WorkspaceListResponse>("/api/v1/settings/workspaces", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),

  removeWorkspace: (path: string) =>
    requestJson<WorkspaceListResponse>(`/api/v1/settings/workspaces?path=${enc(path)}`, {
      method: "DELETE",
    }),

  resetDemoRepo: () =>
    requestJson<DemoResetResponse>("/api/v1/demo/reset", {
      method: "POST",
    }),
};
