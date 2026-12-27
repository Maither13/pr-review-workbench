import type {
  ApprovalRequest,
  ApprovalResponse,
  CheckpointListResponse,
  CreateRunRequest,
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
} from "./types";

/** Use Vite proxy in web dev; point straight at local FastAPI inside bundled Tauri windows. */
export const API_BASE = (() => {
  const override = (import.meta.env.VITE_API_BASE as string | undefined)?.trim();
  if (override) return override.replace(/\/+$/, "");
  if (typeof window !== "undefined") {
    const { protocol, hostname } = window.location;
    if (protocol === "tauri:" || hostname === "tauri.localhost") {
      return "http://127.0.0.1:8000";
    }
  }
  return "";
})();

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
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

export const apiClient = {
  health: () => requestJson<HealthResponse>("/health"),

  listRuns: () => requestJson<RunSummary[]>("/api/v1/runs"),

  createRun: (payload: CreateRunRequest) =>
    requestJson<RunSummary>("/api/v1/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getRunDetail: (threadId: string) => requestJson<RunDetail>(`/api/v1/runs/${enc(threadId)}`),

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

  readRepoFile: (threadId: string, relPath: string, maxLines = 400) =>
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
};
