import { create } from "zustand";
import { apiClient } from "../api/client";
import { subscribeRunStream } from "../api/sse";
import type {
  AgentNodeId,
  ApprovalDecision,
  ChangedFile,
  CheckpointItem,
  ExecutionLogResponse,
  NodeRuntimeStatus,
  PendingApproval,
  ReviewIssue,
  RunStatus,
  RunSummary,
  SandboxExecutionRecord,
  TerminalLine,
  TimelineEvent,
} from "../api/types";
import {
  MOCK_AST_CONTEXTS,
  MOCK_CHANGED_FILES,
  MOCK_DIFF_HASH,
  MOCK_FILES,
  MOCK_RAW_DIFF,
  MOCK_REVIEW_ISSUES,
  applyMockPatch,
  buildMockReplaySteps,
  buildMockReviseSteps,
  buildMockWorkflowSteps,
  type MockStreamStep,
} from "../mocks/mockStream";
import { STATUS_LABEL } from "../components/common/status";

export type WorkbenchMode = "live" | "mock";
export type BottomTab = "patch" | "raw" | "source" | "terminal" | "executions";
export type DrawerTab = "approval" | "timeline" | "checkpoints";

export interface NodeViewState {
  status: NodeRuntimeStatus;
  retry: number;
  summary: string;
}

/** All UI state that belongs to a single run (thread). Views are isolated per thread_id. */
export interface RunView {
  threadId: string;
  runId: string;
  repoPath: string;
  prId: string;
  status: RunStatus;
  tokenUsed: number;
  tokenBudget: number;
  retryCount: number;
  maxRetries: number;
  diffHash: string;
  cacheHit: boolean;
  astContexts: string[];
  changedFiles: ChangedFile[];
  reviewIssues: ReviewIssue[];
  proposedPatch: string;
  patchSummary: string;
  patchValidationError: string | null;
  patchApplied: boolean;
  appliedFiles: string[];
  circuitBreakerReason: string | null;
  finalReport: string;
  rawDiff: string;
  nodeStates: Record<AgentNodeId, NodeViewState>;
  terminalLines: TerminalLine[];
  timeline: TimelineEvent[];
  checkpoints: CheckpointItem[];
  executions: SandboxExecutionRecord[];
  pendingApproval: PendingApproval | null;
  reviseCount: number;
}

export interface FilePreview {
  path: string;
  content: string;
  truncated: boolean;
}

export interface LogModalState {
  open: boolean;
  loading: boolean;
  execId: string | null;
  data: ExecutionLogResponse | null;
  error: string | null;
}

export interface RunOptions {
  tokenBudget: number;
  maxRetries: number;
}

const TERMINAL_STATUSES: ReadonlySet<RunStatus> = new Set([
  "completed",
  "rejected",
  "circuit_broken",
  "failed",
]);

export const isTerminalStatus = (status: RunStatus) => TERMINAL_STATUSES.has(status);

export const initialNodeStates = (): Record<AgentNodeId, NodeViewState> => ({
  diff_planner: { status: "idle", retry: 0, summary: "读取 PR 变更" },
  code_reviewer: { status: "idle", retry: 0, summary: "审查改动" },
  sandbox_runner: { status: "idle", retry: 0, summary: "在隔离容器里跑测试" },
  self_healing_fixer: { status: "idle", retry: 0, summary: "测试失败时写补丁" },
  hitl_gate: { status: "idle", retry: 0, summary: "合入前由你审批" },
});

export function createRunView(seed: Partial<RunView> & Pick<RunView, "threadId">): RunView {
  return {
    runId: "",
    repoPath: "",
    prId: "",
    status: "queued",
    tokenUsed: 0,
    tokenBudget: 12000,
    retryCount: 0,
    maxRetries: 3,
    diffHash: "",
    cacheHit: false,
    astContexts: [],
    changedFiles: [],
    reviewIssues: [],
    proposedPatch: "",
    patchSummary: "",
    patchValidationError: null,
    patchApplied: false,
    appliedFiles: [],
    circuitBreakerReason: null,
    finalReport: "",
    rawDiff: "",
    nodeStates: initialNodeStates(),
    terminalLines: [],
    timeline: [],
    checkpoints: [],
    executions: [],
    pendingApproval: null,
    reviseCount: 0,
    ...seed,
  };
}

export const EMPTY_VIEW: RunView = createRunView({ threadId: "" });

const CLOSED_LOG_MODAL: LogModalState = {
  open: false,
  loading: false,
  execId: null,
  data: null,
  error: null,
};

const nowTime = () => new Date().toLocaleTimeString("zh-CN", { hour12: false });
const uid = (prefix: string) => `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
const errText = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

// ---- Module-level side-effect registries (not part of reactive state) ----
let unsubscribeStream: (() => void) | null = null;
const mockTimers = new Map<string, number[]>();
const mockLogs = new Map<string, string>();
const mockFileOverrides = new Map<string, string>();

function clearStream() {
  if (unsubscribeStream) {
    unsubscribeStream();
    unsubscribeStream = null;
  }
}

function clearAllMockTimers() {
  for (const timers of mockTimers.values()) {
    for (const t of timers) window.clearTimeout(t);
  }
  mockTimers.clear();
}

interface WorkbenchStore {
  mode: WorkbenchMode;
  backendHealthy: boolean | null;
  backendInfo: string | null;
  runs: RunSummary[];
  views: Record<string, RunView>;
  activeThreadId: string | null;
  bottomTab: BottomTab;
  sidebarOpen: boolean;
  drawerOpen: boolean;
  drawerTab: DrawerTab;
  newRunOpen: boolean;
  settingsOpen: boolean;
  seenApprovalId: string | null;
  selectedFile: string | null;
  focusLine: number | null;
  filePreview: FilePreview | null;
  filePreviewLoading: boolean;
  rawDiffLoading: boolean;
  logModal: LogModalState;
  isStarting: boolean;
  isSubmittingApproval: boolean;
  isReplaying: boolean;
  errorMessage: string | null;
  notice: string | null;

  setMode: (mode: WorkbenchMode) => void;
  checkBackendAndInit: (opts?: { silentFallback?: boolean }) => Promise<boolean>;
  refreshRuns: (silent?: boolean) => Promise<void>;
  selectRun: (threadId: string) => Promise<void>;
  startRun: (repoPath: string, prId: string, options: RunOptions) => Promise<void>;
  submitApproval: (decision: ApprovalDecision, feedback: string, applyPatch: boolean) => Promise<void>;
  replayFromCheckpoint: (checkpointId: string, instruction: string, maxRetries: number) => Promise<void>;
  setBottomTab: (tab: BottomTab) => void;
  toggleSidebar: () => void;
  openDrawer: (tab?: DrawerTab) => void;
  closeDrawer: () => void;
  toggleDrawer: (tab?: DrawerTab) => void;
  setDrawerTab: (tab: DrawerTab) => void;
  setNewRunOpen: (open: boolean) => void;
  setSettingsOpen: (open: boolean) => void;
  refreshHealth: () => Promise<void>;
  selectFile: (path: string, line?: number) => Promise<void>;
  loadRawDiff: () => Promise<void>;
  openFullLog: (execId: string) => Promise<void>;
  closeLogModal: () => void;
  dismissError: () => void;
  dismissNotice: () => void;
}

export const useRunStore = create<WorkbenchStore>((set, get) => {
  const syncTimers = new Map<string, number>();
  const followupTimers = new Set<number>();

  const clearAllSyncTimers = () => {
    for (const timer of syncTimers.values()) window.clearTimeout(timer);
    syncTimers.clear();
    for (const timer of followupTimers) window.clearTimeout(timer);
    followupTimers.clear();
  };

  const scheduleFollowupSync = (threadId: string, delay: number) => {
    const id = window.setTimeout(() => {
      followupTimers.delete(id);
      if (get().mode === "live" && get().activeThreadId === threadId) {
        void syncDetail(threadId);
      }
    }, delay);
    followupTimers.add(id);
  };

  /** Patch a run view by thread id (works for background threads too) and mirror key fields into the run list. */
  const patchView = (
    threadId: string,
    updater: Partial<RunView> | ((v: RunView) => Partial<RunView>)
  ) => {
    set((state) => {
      const current = state.views[threadId];
      if (!current) return {};
      const partial = typeof updater === "function" ? updater(current) : updater;
      const next: RunView = { ...current, ...partial };
      const runs = state.runs.map((r) =>
        r.thread_id === threadId
          ? {
              ...r,
              status: next.status,
              token_used: next.tokenUsed,
              retry_count: next.retryCount,
              max_retries: next.maxRetries,
            }
          : r
      );
      return { views: { ...state.views, [threadId]: next }, runs };
    });
  };

  const pushTimeline = (v: RunView, evt: Omit<TimelineEvent, "id" | "timestamp">): TimelineEvent[] => {
    // 审批挂起会先后收到 node_state(waiting) 与 hitl_interrupt 两条事件，只保留前一条，避免过程列表重复。
    const last = v.timeline[v.timeline.length - 1];
    if (evt.event === "hitl_interrupt" && last?.node === "hitl_gate" && last.status === "waiting") return v.timeline;
    return [...v.timeline, { ...evt, id: uid("evt"), timestamp: nowTime() }];
  };

  // ------------------------------------------------------------------ Live mode
  const loadRawDiffFor = async (threadId: string) => {
    try {
      const res = await apiClient.getRunDiff(threadId);
      patchView(threadId, (v) => ({
        rawDiff: res.raw_diff,
        proposedPatch: res.proposed_patch || v.proposedPatch,
        diffHash: res.diff_hash || v.diffHash,
      }));
    } catch {
      // Raw diff is best-effort; detail panel still works without it.
    }
  };

  const inferNodeStates = (
    status: RunStatus,
    retryCount: number,
    hasFiles: boolean,
    hasIssues: boolean,
    executions: SandboxExecutionRecord[],
    hasPatch: boolean
  ): Record<AgentNodeId, NodeViewState> => {
    const ns = initialNodeStates();
    const lastExec = executions[executions.length - 1];
    if (status === "completed") {
      ns.diff_planner = { status: "completed", retry: 0, summary: "" };
      ns.code_reviewer = { status: "completed", retry: 0, summary: "" };
      ns.sandbox_runner = { status: "completed", retry: retryCount, summary: "" };
      if (retryCount > 0 || hasPatch) {
        ns.self_healing_fixer = { status: "completed", retry: retryCount, summary: "" };
      }
      ns.hitl_gate = { status: "completed", retry: retryCount, summary: "" };
      return ns;
    }
    if (status === "awaiting_approval") {
      ns.diff_planner = { status: "completed", retry: 0, summary: "" };
      ns.code_reviewer = { status: "completed", retry: 0, summary: "" };
      ns.sandbox_runner = {
        status: lastExec && lastExec.exit_code !== 0 ? "failed" : "completed",
        retry: retryCount,
        summary: "",
      };
      if (retryCount > 0 || hasPatch) {
        ns.self_healing_fixer = { status: "completed", retry: retryCount, summary: "" };
      }
      ns.hitl_gate = { status: "waiting", retry: retryCount, summary: "" };
      return ns;
    }
    if (status === "rejected" || status === "circuit_broken" || status === "failed") {
      if (hasFiles) ns.diff_planner = { status: "completed", retry: 0, summary: "" };
      if (hasIssues || executions.length > 0) ns.code_reviewer = { status: "completed", retry: 0, summary: "" };
      if (executions.length > 0) {
        ns.sandbox_runner = {
          status: lastExec && lastExec.exit_code === 0 ? "completed" : "failed",
          retry: retryCount,
          summary: "",
        };
      }
      if (retryCount > 0 || hasPatch) {
        ns.self_healing_fixer = {
          status: status === "circuit_broken" ? "failed" : "completed",
          retry: retryCount,
          summary: "",
        };
      }
      if (status === "rejected") ns.hitl_gate = { status: "failed", retry: retryCount, summary: "" };
    }
    return ns;
  };

  const syncDetail = async (threadId: string) => {
    try {
      const [detail, ckpt] = await Promise.all([
        apiClient.getRunDetail(threadId),
        apiClient.getCheckpoints(threadId),
      ]);
      const pa = detail.pending_approval;
      const openApproval = pa && !pa.resolved_at ? pa : null;
      // DB status may lag behind the interrupt event; an open approval implies the graph is suspended.
      const status: RunStatus =
        openApproval && detail.status === "running" ? "awaiting_approval" : detail.status;

      patchView(threadId, (v) => {
        const allIdle = Object.values(v.nodeStates).every((n) => n.status === "idle");
        const nextNodeStates =
          allIdle && status !== "queued" && status !== "running"
            ? inferNodeStates(
                status,
                detail.retry_count,
                (detail.changed_files ?? []).length > 0,
                (detail.review_issues ?? []).length > 0,
                detail.sandbox_executions ?? [],
                Boolean(detail.proposed_patch)
              )
            : v.nodeStates;
        return {
          runId: detail.run_id,
          repoPath: detail.repo_path,
          prId: detail.pr_id,
          status,
          tokenUsed: detail.token_used,
          tokenBudget: detail.token_budget,
          retryCount: detail.retry_count,
          maxRetries: detail.max_retries,
          diffHash: detail.diff_hash ?? "",
          cacheHit: Boolean(detail.cache_hit),
          astContexts: detail.ast_contexts ?? [],
          changedFiles: detail.changed_files ?? [],
          reviewIssues: detail.review_issues ?? [],
          proposedPatch: detail.proposed_patch ?? "",
          patchSummary: detail.patch_summary ?? "",
          patchValidationError: detail.patch_validation_error ?? null,
          patchApplied: Boolean(detail.patch_applied),
          appliedFiles: detail.applied_files ?? [],
          circuitBreakerReason: detail.circuit_breaker_reason ?? null,
          finalReport: detail.final_report ?? "",
          checkpoints: ckpt.checkpoints,
          executions: detail.sandbox_executions ?? [],
          pendingApproval: openApproval,
          nodeStates: nextNodeStates,
        };
      });

      const view = get().views[threadId];
      if (detail.diff_hash && view && !view.rawDiff) {
        void loadRawDiffFor(threadId);
      }
    } catch {
      // Transient fetch failures are recovered by the next SSE-triggered sync.
    }
  };

  const scheduleSync = (threadId: string, delay = 250) => {
    const existing = syncTimers.get(threadId);
    if (existing) window.clearTimeout(existing);
    syncTimers.set(
      threadId,
      window.setTimeout(() => {
        syncTimers.delete(threadId);
        void syncDetail(threadId);
      }, delay)
    );
  };

  const attachLiveStream = (threadId: string) => {
    clearStream();
    unsubscribeStream = subscribeRunStream(threadId, {
      onOpen: () => {
        // Server replays the full history on every connection; reset stream-derived state to stay idempotent.
        patchView(threadId, { nodeStates: initialNodeStates(), timeline: [], terminalLines: [] });
      },
      onNodeState: (data) => {
        const node = data.node as AgentNodeId;
        const status = (data.status as NodeRuntimeStatus) || "running";
        const retry = Number(data.retry ?? 0);
        const summary = String(data.summary ?? "");
        const tokenUsed = data.token_used !== undefined ? Number(data.token_used) : undefined;

        patchView(threadId, (v) => ({
          status:
            status === "waiting" ? "awaiting_approval" : isTerminalStatus(v.status) ? v.status : "running",
          retryCount: Math.max(v.retryCount, retry),
          tokenUsed: tokenUsed ?? v.tokenUsed,
          pendingApproval: node === "hitl_gate" && status !== "waiting" ? null : v.pendingApproval,
          nodeStates:
            node in v.nodeStates ? { ...v.nodeStates, [node]: { status, retry, summary } } : v.nodeStates,
          timeline: pushTimeline(v, { event: "node_state", node, status, summary }),
        }));
        if (status !== "running") scheduleSync(threadId);
      },
      onSandboxLog: (data) => {
        const line = String(data.line ?? "");
        const level = (data.level as TerminalLine["level"]) || "info";
        const retry = Number(data.retry ?? 0);
        patchView(threadId, (v) => ({
          terminalLines: [...v.terminalLines, { id: uid("log"), line, level, retry, timestamp: nowTime() }],
        }));
      },
      onHitlInterrupt: (data) => {
        const pending: PendingApproval = {
          approval_id: String(data.approval_id ?? ""),
          patch_diff: String(data.patch_diff ?? ""),
          summary: String(data.summary ?? ""),
          issues_count: Number(data.issues_count ?? 0),
          circuit_breaker_reason: (data.circuit_breaker_reason as string | null) ?? null,
          created_at: new Date().toISOString(),
        };
        patchView(threadId, (v) => {
          const terminal = isTerminalStatus(v.status);
          return {
            status: terminal ? v.status : "awaiting_approval",
            pendingApproval: terminal ? null : pending,
            proposedPatch: pending.patch_diff.startsWith("#") ? v.proposedPatch : pending.patch_diff,
            timeline: pushTimeline(v, {
              event: "hitl_interrupt",
              node: "hitl_gate",
              status: "waiting",
              summary: `等待你审批（${pending.approval_id}）`,
            }),
          };
        });
        if (get().activeThreadId === threadId && get().seenApprovalId !== pending.approval_id) {
          set({ drawerOpen: true, drawerTab: "approval", seenApprovalId: pending.approval_id });
        }
        // Pull immediately so the approval card gets the latest execution list without flashing stale "未通过".
        void syncDetail(threadId);
        scheduleSync(threadId);
        scheduleFollowupSync(threadId, 900);
      },
      onRunFinished: (data) => {
        const status = (data.status as RunStatus) || "completed";
        const finalReport = String(data.final_report ?? "");
        patchView(threadId, (v) => ({
          status,
          finalReport: finalReport || v.finalReport,
          pendingApproval: null,
          timeline: pushTimeline(v, {
            event: "run_finished",
            status,
            summary: finalReport || `任务结束：${STATUS_LABEL[status] ?? status}`,
          }),
        }));
        scheduleSync(threadId, 150);
      },
    });
  };

  // ------------------------------------------------------------------ Mock mode
  const applyMockStep = (threadId: string, step: MockStreamStep) => {
    const ckpt = step.checkpoint ? { ...step.checkpoint, created_at: new Date().toISOString() } : null;

    if (step.event === "node_state") {
      const node = step.data.node as AgentNodeId;
      const status = step.data.status as NodeRuntimeStatus;
      const retry = Number(step.data.retry ?? 0);
      const summary = String(step.data.summary ?? "");
      const tokenUsed = step.data.token_used !== undefined ? Number(step.data.token_used) : undefined;
      if (step.execution) mockLogs.set(step.execution.exec_id, step.execution.log);

      patchView(threadId, (v) => {
        const extra: Partial<RunView> = {};
        if (node === "diff_planner" && status === "completed") {
          extra.changedFiles = MOCK_CHANGED_FILES;
          extra.astContexts = MOCK_AST_CONTEXTS;
          extra.rawDiff = MOCK_RAW_DIFF;
          extra.diffHash = MOCK_DIFF_HASH;
        }
        if (node === "code_reviewer" && status === "completed") {
          extra.reviewIssues = MOCK_REVIEW_ISSUES;
        }
        if (node === "self_healing_fixer" && status === "completed" && step.patch) {
          extra.proposedPatch = step.patch;
          extra.patchSummary = summary;
        }
        if (step.execution) {
          const ex = step.execution;
          extra.executions = [
            ...v.executions,
            {
              exec_id: ex.exec_id,
              run_id: v.runId,
              container_id: ex.container_id,
              exit_code: ex.exit_code,
              log_summary: ex.log,
              archive_path: `mock://sandbox_logs/${ex.exec_id}.log`,
              duration_ms: ex.duration_ms,
              created_at: new Date().toISOString(),
            },
          ];
        }
        return {
          ...extra,
          status: status === "waiting" ? "awaiting_approval" : "running",
          retryCount: Math.max(v.retryCount, retry),
          tokenUsed: tokenUsed ?? v.tokenUsed,
          nodeStates: { ...v.nodeStates, [node]: { status, retry, summary } },
          timeline: pushTimeline(v, { event: "node_state", node, status, summary }),
          checkpoints: ckpt ? [...v.checkpoints, ckpt] : v.checkpoints,
        };
      });
      return;
    }

    if (step.event === "sandbox_log") {
      patchView(threadId, (v) => ({
        terminalLines: [
          ...v.terminalLines,
          {
            id: uid("log"),
            line: String(step.data.line ?? ""),
            level: (step.data.level as TerminalLine["level"]) || "info",
            retry: v.nodeStates.sandbox_runner.retry,
            timestamp: nowTime(),
          },
        ],
      }));
      return;
    }

    const pending: PendingApproval = {
      approval_id: String(step.data.approval_id ?? ""),
      patch_diff: String(step.data.patch_diff ?? ""),
      summary: String(step.data.summary ?? ""),
      issues_count: Number(step.data.issues_count ?? 0),
      created_at: new Date().toISOString(),
    };
    patchView(threadId, (v) => ({
      status: "awaiting_approval",
      pendingApproval: pending,
      proposedPatch: pending.patch_diff || v.proposedPatch,
      timeline: pushTimeline(v, {
        event: "hitl_interrupt",
        node: "hitl_gate",
        status: "waiting",
        summary: `等待你审批（${pending.approval_id}）`,
      }),
      checkpoints: ckpt ? [...v.checkpoints, ckpt] : v.checkpoints,
    }));
    if (get().activeThreadId === threadId && get().seenApprovalId !== pending.approval_id) {
      set({ drawerOpen: true, drawerTab: "approval", seenApprovalId: pending.approval_id });
    }
  };

  const runMockSteps = (threadId: string, steps: MockStreamStep[]) => {
    let elapsed = 0;
    const timers = mockTimers.get(threadId) ?? [];
    for (const step of steps) {
      elapsed += step.delayMs;
      timers.push(window.setTimeout(() => applyMockStep(threadId, step), elapsed));
    }
    mockTimers.set(threadId, timers);
  };

  const mockFileContent = (threadId: string, path: string): string | undefined =>
    mockFileOverrides.get(`${threadId}::${path}`) ?? MOCK_FILES[path];

  // ------------------------------------------------------------------ Store
  return {
    mode: "live",
    backendHealthy: null,
    backendInfo: null,
    runs: [],
    views: {},
    activeThreadId: null,
    bottomTab: "patch",
    sidebarOpen: true,
    drawerOpen: false,
    drawerTab: "timeline",
    newRunOpen: false,
    settingsOpen: false,
    seenApprovalId: null,
    selectedFile: null,
    focusLine: null,
    filePreview: null,
    filePreviewLoading: false,
    rawDiffLoading: false,
    logModal: CLOSED_LOG_MODAL,
    isStarting: false,
    isSubmittingApproval: false,
    isReplaying: false,
    errorMessage: null,
    notice: null,

    setMode: (mode) => {
      clearStream();
      clearAllSyncTimers();
      clearAllMockTimers();
      set({
        mode,
        runs: [],
        views: {},
        activeThreadId: null,
        drawerOpen: false,
        newRunOpen: false,
        seenApprovalId: null,
        selectedFile: null,
        focusLine: null,
        filePreview: null,
        logModal: CLOSED_LOG_MODAL,
        errorMessage: null,
        notice: mode === "mock" ? "已切换到演示数据（浏览器内模拟完整流程）" : null,
      });
      if (mode === "live") void get().refreshRuns();
    },

    checkBackendAndInit: async (opts) => {
      const silentFallback = opts?.silentFallback ?? false;
      try {
        const health = await apiClient.health();
        set({
          backendHealthy: true,
          backendInfo: `LLM: ${health.llm_provider}${health.llm_model ? ` (${health.llm_model})` : ""} · Sandbox: ${health.sandbox_mode}${health.sandbox_mode === "docker" && health.sandbox_image ? ` (${health.sandbox_image})` : ""}`,
          mode: "live",
          notice: null,
        });
        await get().refreshRuns();
        return true;
      } catch {
        if (silentFallback) {
          return false;
        }
        set({
          backendHealthy: false,
          backendInfo: null,
          mode: "mock",
          notice: "未检测到后端（:8000），已切换到演示数据",
        });
        return false;
      }
    },

    refreshRuns: async (silent = false) => {
      if (get().mode !== "live") return;
      try {
        const serverRuns = await apiClient.listRuns();
        const { activeThreadId, views } = get();
        const runs = serverRuns.map((r) => {
          const v = views[r.thread_id];
          return v && r.thread_id === activeThreadId
            ? { ...r, status: v.status, token_used: v.tokenUsed, retry_count: v.retryCount }
            : r;
        });
        set({ runs, backendHealthy: true });
        if (!activeThreadId && runs.length > 0) {
          await get().selectRun(runs[0].thread_id);
        }
      } catch (err) {
        set({ backendHealthy: false });
        if (!silent) set({ errorMessage: errText(err, "加载任务列表失败") });
      }
    },

    selectRun: async (threadId) => {
      if (get().mode === "mock") {
        set({ activeThreadId: threadId, selectedFile: null, filePreview: null, focusLine: null });
        return;
      }

      clearStream();
      clearAllSyncTimers();
      const summary = get().runs.find((r) => r.thread_id === threadId);
      const view = createRunView({
        threadId,
        runId: summary?.run_id ?? "",
        repoPath: summary?.repo_path ?? "",
        prId: summary?.pr_id ?? "",
        status: summary?.status ?? "queued",
        tokenUsed: summary?.token_used ?? 0,
        tokenBudget: summary?.token_budget ?? 12000,
        retryCount: summary?.retry_count ?? 0,
        maxRetries: summary?.max_retries ?? 3,
      });
      set((s) => ({
        activeThreadId: threadId,
        views: { ...s.views, [threadId]: view },
        selectedFile: null,
        filePreview: null,
        focusLine: null,
      }));

      await syncDetail(threadId);
      if (get().activeThreadId === threadId) attachLiveStream(threadId);
    },

    startRun: async (repoPath, prId, options) => {
      if (get().mode === "live") {
        set({ isStarting: true, newRunOpen: false });
        try {
          const created = await apiClient.createRun({
            repo_path: repoPath,
            pr_id: prId,
            token_budget: options.tokenBudget,
            max_retries: options.maxRetries,
          });
          set((s) => ({
            runs: [created, ...s.runs.filter((r) => r.thread_id !== created.thread_id)],
            notice: `已创建任务 ${created.pr_id}（${created.thread_id}）`,
          }));
          await get().selectRun(created.thread_id);
        } catch (err) {
          set({ errorMessage: errText(err, "启动任务失败") });
        } finally {
          set({ isStarting: false });
        }
        return;
      }

      const threadId = uid("thr");
      const runId = uid("run");
      const now = new Date().toISOString();
      const summary: RunSummary = {
        run_id: runId,
        thread_id: threadId,
        repo_path: repoPath,
        pr_id: prId,
        status: "running",
        token_used: 0,
        token_budget: options.tokenBudget,
        retry_count: 0,
        max_retries: options.maxRetries,
        created_at: now,
        updated_at: now,
      };
      const view = createRunView({
        threadId,
        runId,
        repoPath,
        prId,
        status: "running",
        tokenBudget: options.tokenBudget,
        maxRetries: options.maxRetries,
      });
      set((s) => ({
        runs: [summary, ...s.runs],
        views: { ...s.views, [threadId]: view },
        activeThreadId: threadId,
        bottomTab: "patch",
        newRunOpen: false,
        drawerTab: "timeline",
        selectedFile: null,
        filePreview: null,
        focusLine: null,
      }));
      runMockSteps(threadId, buildMockWorkflowSteps(threadId));
    },

    submitApproval: async (decision, feedback, applyPatch) => {
      const { mode, activeThreadId } = get();
      if (!activeThreadId) return;
      const view = get().views[activeThreadId];
      const pending = view?.pendingApproval;
      if (!view || !pending) return;

      if (decision === "revise" && !feedback.trim()) {
        set({ errorMessage: "打回重修时请先填写修改意见" });
        return;
      }

      set({ isSubmittingApproval: true });

      if (mode === "live") {
        try {
          await apiClient.approveRun(activeThreadId, {
            approval_id: pending.approval_id,
            decision,
            feedback,
            apply_patch: decision === "approve" ? applyPatch : undefined,
          });
          patchView(activeThreadId, { pendingApproval: null, status: "running" });
          set({
            notice:
              decision === "revise"
                ? "已打回，正在按你的意见重新生成补丁"
                : decision === "approve"
                  ? "审批已提交，继续执行"
                  : "已驳回该补丁",
          });
        } catch (err) {
          set({ errorMessage: errText(err, "提交审批失败") });
        } finally {
          set({ isSubmittingApproval: false });
        }
        return;
      }

      // ---- Mock mode
      const threadId = activeThreadId;
      if (decision === "revise") {
        const reviseRound = view.reviseCount + 1;
        const lastCkpt = view.checkpoints[view.checkpoints.length - 1]?.checkpoint_id ?? null;
        const reviseSummary = `已打回重修（第 ${reviseRound} 次）`;
        patchView(threadId, (v) => ({
          pendingApproval: null,
          status: "running",
          reviseCount: reviseRound,
          maxRetries: Math.max(v.maxRetries, v.retryCount + 1),
          nodeStates: {
            ...v.nodeStates,
            hitl_gate: { status: "completed", retry: v.retryCount, summary: reviseSummary },
          },
          timeline: pushTimeline(v, {
            event: "node_state",
            node: "hitl_gate",
            status: "completed",
            summary: `${reviseSummary}：${feedback}`,
          }),
        }));
        runMockSteps(
          threadId,
          buildMockReviseSteps(threadId, {
            retry: view.retryCount,
            reviseRound,
            feedback,
            parentCheckpointId: lastCkpt,
            tokenBase: view.tokenUsed,
          })
        );
        set({ isSubmittingApproval: false, notice: "已打回，正在按你的备注重新改补丁" });
        return;
      }

      const isApprove = decision === "approve";
      const willApply = isApprove && applyPatch && view.proposedPatch.trim().length > 0;
      if (willApply) {
        const original = mockFileContent(threadId, "auth.py") ?? "";
        mockFileOverrides.set(`${threadId}::auth.py`, applyMockPatch(original, view.proposedPatch));
      }
      const finalStatus: RunStatus = isApprove
        ? "completed"
        : view.circuitBreakerReason
          ? "circuit_broken"
          : "rejected";
      const finalReport = isApprove
        ? `已批准补丁。共修复 ${view.retryCount} 轮，用了 ${view.tokenUsed.toLocaleString()} Token。` +
          (willApply ? " 已写入 auth.py。" : "") +
          (feedback ? ` 备注：${feedback}` : "")
        : `已驳回补丁。` + (feedback ? ` 理由：${feedback}` : "");

      patchView(threadId, (v) => ({
        status: finalStatus,
        finalReport,
        pendingApproval: null,
        patchApplied: willApply,
        appliedFiles: willApply ? ["auth.py"] : [],
        nodeStates: {
          ...v.nodeStates,
          hitl_gate: {
            status: "completed",
            retry: v.retryCount,
            summary: isApprove ? (willApply ? "已批准，补丁已写入" : "已批准") : "已驳回",
          },
        },
        timeline: pushTimeline(v, {
          event: "run_finished",
          node: "hitl_gate",
          status: finalStatus,
          summary: finalReport,
        }),
      }));
      set({ isSubmittingApproval: false, notice: isApprove ? "审批通过，任务已完成" : "已驳回该补丁" });
      if (willApply && get().selectedFile === "auth.py") void get().selectFile("auth.py");
    },

    replayFromCheckpoint: async (checkpointId, instruction, maxRetries) => {
      const { mode, activeThreadId } = get();
      if (!activeThreadId) return;
      set({ isReplaying: true });

      if (mode === "live") {
        try {
          const res = await apiClient.replayRun(activeThreadId, {
            checkpoint_id: checkpointId,
            max_retries: maxRetries,
            instruction_override: instruction,
          });
          await get().refreshRuns(true);
          set({ notice: `已从 ${checkpointId} 分支出新任务 ${res.new_thread_id}` });
          await get().selectRun(res.new_thread_id);
        } catch (err) {
          set({ errorMessage: errText(err, "从快照重跑失败") });
        } finally {
          set({ isReplaying: false });
        }
        return;
      }

      // ---- Mock mode
      const source = get().views[activeThreadId];
      const ckpt = source?.checkpoints.find((c) => c.checkpoint_id === checkpointId);
      if (!source || !ckpt) {
        set({ isReplaying: false, errorMessage: `未找到快照 ${checkpointId}` });
        return;
      }

      const threadId = uid("thr");
      const runId = uid("run");
      const now = new Date().toISOString();
      const tokenBase = Number(ckpt.state.token_used ?? 0) || 0;
      const reuseSummary = `复用快照 ${checkpointId}`;
      const nodeStates = initialNodeStates();
      nodeStates.diff_planner = { status: "completed", retry: 0, summary: reuseSummary };
      nodeStates.code_reviewer = { status: "completed", retry: 0, summary: reuseSummary };
      const prId = `${source.prId}@replay`;

      const view = createRunView({
        threadId,
        runId,
        repoPath: source.repoPath,
        prId,
        status: "running",
        tokenUsed: tokenBase,
        tokenBudget: source.tokenBudget,
        maxRetries,
        diffHash: source.diffHash,
        cacheHit: source.cacheHit,
        astContexts: source.astContexts,
        changedFiles: source.changedFiles,
        reviewIssues: source.reviewIssues,
        rawDiff: source.rawDiff,
        nodeStates,
        timeline: [
          {
            id: uid("evt"),
            event: "system",
            summary:
              `从 ${source.threadId} 的快照 ${checkpointId} 重跑` +
              (instruction ? `，要求：${instruction}` : ""),
            timestamp: nowTime(),
          },
        ],
      });
      const summary: RunSummary = {
        run_id: runId,
        thread_id: threadId,
        repo_path: source.repoPath,
        pr_id: prId,
        status: "running",
        token_used: tokenBase,
        token_budget: source.tokenBudget,
        retry_count: 0,
        max_retries: maxRetries,
        created_at: now,
        updated_at: now,
      };
      set((s) => ({
        runs: [summary, ...s.runs],
        views: { ...s.views, [threadId]: view },
        activeThreadId: threadId,
        bottomTab: "patch",
        newRunOpen: false,
        drawerTab: "timeline",
        selectedFile: null,
        filePreview: null,
        focusLine: null,
        isReplaying: false,
        notice: `已从 ${checkpointId} 分支出新任务 ${threadId}`,
      }));
      runMockSteps(
        threadId,
        buildMockReplaySteps(threadId, { instruction, sourceCheckpointId: checkpointId, tokenBase })
      );
    },

    setBottomTab: (tab) => {
      set({ bottomTab: tab });
      if (tab === "raw") void get().loadRawDiff();
    },

    toggleSidebar: () => set((s) => ({ sidebarOpen: !s.sidebarOpen })),
    openDrawer: (tab) =>
      set((s) => ({ drawerOpen: true, drawerTab: tab ?? s.drawerTab })),
    closeDrawer: () => set({ drawerOpen: false }),
    toggleDrawer: (tab) =>
      set((s) => {
        if (!s.drawerOpen) return { drawerOpen: true, drawerTab: tab ?? s.drawerTab };
        if (tab && s.drawerTab !== tab) return { drawerTab: tab };
        return { drawerOpen: false };
      }),
    setDrawerTab: (tab) => set({ drawerTab: tab }),
    setNewRunOpen: (open) => set({ newRunOpen: open }),
    setSettingsOpen: (open) => set({ settingsOpen: open }),
    refreshHealth: async () => {
      try {
        const health = await apiClient.health();
        set({
          backendHealthy: true,
          backendInfo: `LLM: ${health.llm_provider}${health.llm_model ? ` (${health.llm_model})` : ""} · Sandbox: ${health.sandbox_mode}${health.sandbox_mode === "docker" && health.sandbox_image ? ` (${health.sandbox_image})` : ""}`,
        });
      } catch {
        set({ backendHealthy: false, backendInfo: null });
      }
    },

    selectFile: async (path, line) => {
      const { mode, activeThreadId } = get();
      set({ selectedFile: path, focusLine: line ?? null, bottomTab: "source" });
      if (!activeThreadId) return;

      if (mode === "mock") {
        const content = mockFileContent(activeThreadId, path);
        set({
          filePreview: {
            path,
            content: content ?? `# ${path} 不在 Mock 演示仓库中`,
            truncated: false,
          },
          filePreviewLoading: false,
        });
        return;
      }

      set({ filePreviewLoading: true });
      try {
        const res = await apiClient.readRepoFile(activeThreadId, path);
        if (get().selectedFile === path && get().activeThreadId === activeThreadId) {
          set({ filePreview: { path: res.path, content: res.content, truncated: res.truncated } });
        }
      } catch (err) {
        if (get().selectedFile === path && get().activeThreadId === activeThreadId) {
          set({ filePreview: null, errorMessage: errText(err, `读取 ${path} 失败`) });
        }
      } finally {
        if (get().selectedFile === path && get().activeThreadId === activeThreadId) {
          set({ filePreviewLoading: false });
        }
      }
    },

    loadRawDiff: async () => {
      const { mode, activeThreadId } = get();
      if (mode !== "live" || !activeThreadId) return;
      const view = get().views[activeThreadId];
      if (view?.rawDiff) return;
      set({ rawDiffLoading: true });
      await loadRawDiffFor(activeThreadId);
      set({ rawDiffLoading: false });
    },

    openFullLog: async (execId) => {
      const { mode, activeThreadId } = get();
      if (!activeThreadId) return;
      set({ logModal: { open: true, loading: true, execId, data: null, error: null } });

      if (mode === "mock") {
        const view = get().views[activeThreadId];
        const record = view?.executions.find((e) => e.exec_id === execId);
        const log = mockLogs.get(execId);
        set({
          logModal: {
            open: true,
            loading: false,
            execId,
            data:
              record && log
                ? {
                    thread_id: activeThreadId,
                    exec_id: execId,
                    exit_code: record.exit_code,
                    container_id: record.container_id,
                    duration_ms: record.duration_ms,
                    full_log: log,
                    from_archive: true,
                  }
                : null,
            error: record && log ? null : "未找到该次执行的归档日志",
          },
        });
        return;
      }

      try {
        const data = await apiClient.getExecutionLog(activeThreadId, execId);
        set({ logModal: { open: true, loading: false, execId, data, error: null } });
      } catch (err) {
        set({
          logModal: { open: true, loading: false, execId, data: null, error: errText(err, "读取完整日志失败") },
        });
      }
    },

    closeLogModal: () => set({ logModal: CLOSED_LOG_MODAL }),
    dismissError: () => set({ errorMessage: null }),
    dismissNotice: () => set({ notice: null }),
  };
});

/** Selector hook returning the view of the active run (stable reference until that view changes). */
export const useActiveView = (): RunView =>
  useRunStore((s) => (s.activeThreadId ? (s.views[s.activeThreadId] ?? EMPTY_VIEW) : EMPTY_VIEW));
